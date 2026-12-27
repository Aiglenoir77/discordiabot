"""Tests du module Économie & mini-jeux (sans Discord)."""
from __future__ import annotations

import asyncio
import random
import re
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import discord
import pytest

from discordiabot.modules.economy import EconomyError, logic
from discordiabot.modules.economy.views import (BJ_TEMPLATE, DUEL_TEMPLATE, QUIZ_TEMPLATE, SHOP_TEMPLATE, BlackjackButton,
                                        DuelButton, QuizButton, ShopSelect, blackjack_embed, quiz_embed, shop_embed,
                                        shop_view)
from discordiabot.modules.economy.web import questions_from_form

PARIS = ZoneInfo("Europe/Paris")
CMD = "1500000000000013865"
OLD = datetime(2020, 1, 1, tzinfo=timezone.utc)


def paris(y, mo, d, h=12, mi=0) -> float:
    return datetime(y, mo, d, h, mi, tzinfo=PARIS).timestamp()


def role(rid):
    return SimpleNamespace(id=int(rid), position=1)


def member(uid, *, roles=(), bot=False, guild=None, created=OLD, name=None):
    return SimpleNamespace(
        id=uid, bot=bot, display_name=name or f"Membre{uid}", name=name or f"m{uid}", mention=f"<@{uid}>",
        roles=[role(r) for r in roles], guild=guild, created_at=created,
        display_avatar=SimpleNamespace(url=None), add_roles=AsyncMock(), remove_roles=AsyncMock())


def guild_with(*role_ids, members=None):
    members = members or {}
    return SimpleNamespace(get_role=lambda rid: role(rid) if str(rid) in {str(r) for r in role_ids} else None,
                           get_member=lambda uid: members.get(int(uid)))


def channel(cid=CMD, parent=None):
    return SimpleNamespace(id=int(cid), parent_id=parent, send=AsyncMock())


class Script(random.Random):
    """Générateur dont choice / randint / random / choices suivent un script."""

    def __init__(self, choices=(), ints=(), floats=(), reels=None):
        super().__init__(0)
        self._c, self._i, self._f, self._reels = list(choices), list(ints), list(floats), reels

    def choice(self, seq):
        return self._c.pop(0) if self._c else seq[0]

    def randint(self, a, b):
        return self._i.pop(0) if self._i else a

    def random(self):
        return self._f.pop(0) if self._f else 0.0

    def choices(self, population, weights=None, k=1):
        return list(self._reels) if self._reels else [population[0]] * k


@pytest.fixture
async def eco(core):
    m = core.modules["economy"]
    await core.db.set_module_enabled("economy", True)
    cfg = await m.get_config()
    cfg["games"]["channels"] = [CMD]
    for g in ("coinflip", "dice", "slots", "blackjack", "duel"):  # désactivés par défaut : activés ici explicitement
        cfg["games"][g]["enabled"] = True
    await m.set_config(cfg)
    m.rng = random.Random(42)
    return m


async def bal(m, uid):
    return await m.repo.balance(uid)


# --- atomicité ---------------------------------------------------------------------------------
async def test_concurrent_debits_never_negative(eco):
    await eco.repo.credit(1, 500, "admin_give")
    results = await asyncio.gather(*[eco.repo.debit(1, 10, "test") for _ in range(100)])
    assert sum(r is not None for r in results) == 50
    assert await bal(eco, 1) == 0
    txs = await eco.repo.transactions(500, 1)
    assert sum(t["delta"] for t in txs) == 0


async def test_concurrent_games_and_transfers(eco):
    await eco.repo.credit(1, 300, "admin_give")
    eco.rng = Script(choices=["face"] * 200)  # pile ou face toujours perdu pour « pile »
    cfg = await eco.get_config()
    cfg["games"]["coinflip"]["cooldown"] = 0
    await eco.set_config(cfg)
    a = member(1)

    async def play():
        try:
            await eco.play_coinflip(a, 50, "pile", channel())
        except EconomyError:
            pass

    await asyncio.gather(*[play() for _ in range(30)],
                         *[eco.repo.transfer(1, 2, 20, 0) for _ in range(30)])
    assert await bal(eco, 1) >= 0
    total = await eco.core.db.fetchone("SELECT SUM(delta) AS s FROM economy_transactions WHERE user_id = '1'")
    assert total["s"] == await bal(eco, 1)


async def test_db_check_forbids_negative(eco):
    import sqlite3
    await eco.repo.credit(1, 5, "x")
    with pytest.raises(sqlite3.IntegrityError):
        await eco.repo._run([("UPDATE economy_wallets SET balance = -1 WHERE user_id = '1'", ())])
    assert await bal(eco, 1) == 5


# --- gains ---------------------------------------------------------------------------------------
def message(author, ch=None, guild=True):
    return SimpleNamespace(guild=object() if guild else None, author=author, channel=ch or channel(), webhook_id=None)


async def test_message_gain_cooldown_and_exclusions(eco):
    a = member(1)
    t0 = 1_700_000_000.0
    got = await eco.handle_message(message(a), now=t0, rng=Script(ints=[3]))
    assert got == 3 and await bal(eco, 1) == 3
    assert await eco.handle_message(message(a), now=t0 + 10) == 0       # délai de 60 s
    assert await eco.handle_message(message(a), now=t0 + 61, rng=Script(ints=[2])) == 2
    assert await eco.handle_message(message(member(9, bot=True)), now=t0) == 0
    cfg = await eco.get_config()
    cfg["message"]["excluded_channels"] = ["555"]
    await eco.set_config(cfg)
    assert await eco.handle_message(message(member(2), channel(555)), now=t0) == 0
    assert await eco.handle_message(message(member(2), channel(777, parent=555)), now=t0) == 0   # fil d'un salon exclu
    await eco.core.db.set_module_enabled("economy", False)
    assert await eco.handle_message(message(member(3)), now=t0) == 0


async def test_voice_tick(eco):
    def vm(uid, deaf=False):
        m = member(uid)
        m.voice = SimpleNamespace(self_deaf=deaf, deaf=False)
        return m
    vc = SimpleNamespace(id=10, members=[vm(1), vm(2), vm(3, deaf=True)])
    alone = SimpleNamespace(id=11, members=[vm(4)])
    afk = SimpleNamespace(id=12, members=[vm(5), vm(6)])
    g = SimpleNamespace(afk_channel=afk, voice_channels=[vc, alone, afk], stage_channels=[])
    assert await eco.voice_tick(g) == 2
    assert await bal(eco, 1) == 1 and await bal(eco, 3) == 0 and await bal(eco, 4) == 0 and await bal(eco, 5) == 0


async def test_daily_streak_paris_clock(eco):
    a = member(1)
    r1 = await eco.claim_daily(a, now=paris(2026, 12, 1, 23, 30))
    assert r1.ok and r1.amount == 100 and r1.streak == 1
    again = await eco.claim_daily(a, now=paris(2026, 12, 1, 23, 59))
    assert not again.ok and again.next_ts == paris(2026, 12, 2, 0, 0)
    r2 = await eco.claim_daily(a, now=paris(2026, 12, 2, 0, 5))   # minuit passé à Paris : nouveau jour
    assert r2.ok and r2.streak == 2 and r2.amount == 120 and r2.bonus == 20
    r3 = await eco.claim_daily(a, now=paris(2026, 12, 3, 8))
    assert r3.streak == 3 and r3.amount == 140
    r4 = await eco.claim_daily(a, now=paris(2026, 12, 5, 8))       # le 4 manqué
    assert r4.ok and r4.streak == 1 and r4.reset and r4.amount == 100
    assert await bal(eco, 1) == 100 + 120 + 140 + 100


def test_daily_utc_vs_paris_and_cap():
    cfg = {"base": 100, "streak_step": 20, "streak_max_days": 3}
    # 23:30 UTC le 1er décembre = 00:30 le 2 à Paris
    now = datetime(2026, 12, 1, 23, 30, tzinfo=timezone.utc).timestamp()
    assert logic.daily_claim("2026-12-01", 5, now, cfg).streak == 6
    assert logic.daily_claim("2026-12-01", 5, now, cfg).amount == 140   # plafond de série : 3 jours
    assert not logic.daily_claim("2026-12-02", 5, now, cfg).ok
    # passage à l'heure d'été (29 mars 2026) : la journée de 23 h compte normalement
    assert logic.daily_claim("2026-03-28", 1, paris(2026, 3, 29, 23, 0), cfg).streak == 2


async def test_work_cooldown(eco):
    a = member(1)
    amount, line = await eco.work(a, now=1000.0, rng=Script(ints=[100], choices=["Tu as testé un jeu"]))
    assert amount == 100 and line == "Tu as testé un jeu"
    with pytest.raises(EconomyError, match="reviens dans 3 h"):
        await eco.work(a, now=1000.0 + 3600)
    amount2, _ = await eco.work(a, now=1000.0 + 4 * 3600, rng=Script(ints=[60]))
    assert amount2 == 60 and await bal(eco, 1) == 160
    assert len(logic.WORK_LINES) >= 15


async def test_levelup_bonus_reads_levels_events(eco):
    db = eco.core.db
    await db.execute("INSERT INTO levels_events(ts, user_id, username, old_level, new_level) VALUES (1, '7', 'Ancien', 0, 5)")
    assert await eco.process_levelups() == 0           # premier passage : l'historique n'est pas payé
    assert await bal(eco, 7) == 0
    await db.execute("INSERT INTO levels_events(ts, user_id, username, old_level, new_level) VALUES (2, '8', 'Lina', 3, 4)")
    await db.execute("INSERT INTO levels_events(ts, user_id, username, old_level, new_level) VALUES (3, '9', 'Max', 1, 3)")
    assert await eco.process_levelups() == 2
    assert await bal(eco, 8) == 50 and await bal(eco, 9) == 100
    assert await eco.process_levelups() == 0           # pas de double paiement
    w = await eco.repo.wallet(8)
    assert w["username"] == "Lina"


async def test_levelup_ignored_without_levels(eco):
    eco.core.modules.pop("levels", None)
    assert await eco.process_levelups() == 0


# --- portefeuille ------------------------------------------------------------------------------
async def test_pay_tax_cap_and_guards(eco):
    a, b = member(1), member(2)
    await eco.repo.credit(1, 10_000, "admin_give")
    cfg = await eco.get_config()
    cfg["pay"].update(tax_percent=10, daily_cap=1000, min_account_days=7)
    await eco.set_config(cfg)
    now = paris(2026, 12, 1, 10)
    res = await eco.pay(a, b, 500, now=now)
    assert res == {"amount": 500, "tax": 50, "balance": 9450}
    assert await bal(eco, 2) == 500
    with pytest.raises(EconomyError, match="Plafond quotidien"):
        await eco.pay(a, b, 600, now=now + 60)
    await eco.pay(a, b, 500, now=now + 120)            # pile le plafond
    res = await eco.pay(a, b, 100, now=paris(2026, 12, 2, 0, 1))  # nouveau jour à Paris
    assert res["amount"] == 100
    with pytest.raises(EconomyError, match="toi-même"):
        await eco.pay(a, a, 10, now=now)
    with pytest.raises(EconomyError, match="bots"):
        await eco.pay(a, member(3, bot=True), 10, now=now)
    young = member(4, created=datetime.fromtimestamp(now - 86400, timezone.utc))
    with pytest.raises(EconomyError, match="moins de 7 jours"):
        await eco.pay(a, young, 10, now=now)
    with pytest.raises(EconomyError, match="Solde insuffisant"):
        await eco.pay(member(5), a, 10, now=now)
    kinds = [t["reason"] for t in await eco.repo.transactions(50, 1)]
    assert "tax" in kinds and "pay_out" in kinds


def test_tax_rounding():
    assert logic.tax_for(99, 5) == 4
    assert logic.tax_for(100, 0) == 0
    assert logic.tax_for(100, 90) == 50       # plafonné à 50 %


async def test_admin_adjust_logs(eco):
    eco.core.emit_log = AsyncMock()
    a = member(1)
    assert await eco.admin_adjust("donner", a, 300) == (0, 300)
    assert await eco.admin_adjust("retirer", a, 500) == (300, 0)        # jamais sous 0
    assert await eco.admin_adjust("definir", a, 42) == (0, 42)
    assert eco.core.emit_log.await_count == 3
    assert eco.core.emit_log.await_args.args[1] == "economy"


# --- boutique ----------------------------------------------------------------------------------
async def add_item(eco, **kw):
    data = {"name": "Article", "kind": "role", "price": 100, "role_id": "500", "enabled": 1, "stock": None,
            "per_member_limit": 0, "required_role": "", "duration_days": 7, "duration_hours": 24, "xp_multiplier": 1.5}
    data.update(kw)
    return await eco.repo.save_item(data)


async def test_shop_stock_and_limit(eco):
    g = guild_with(500)
    iid = await add_item(eco, stock=2, per_member_limit=1)
    a, b, c = member(1, guild=g), member(2, guild=g), member(3, guild=g)
    for m in (a, b, c):
        await eco.repo.credit(m.id, 1000, "admin_give")
    res = await eco.buy_item(a, iid)
    assert res["balance"] == 900
    a.add_roles.assert_awaited()
    a.roles.append(role(500))
    with pytest.raises(EconomyError, match="déjà ce rôle"):
        await eco.buy_item(a, iid)
    await eco.buy_item(b, iid)
    with pytest.raises(EconomyError, match="Rupture"):
        await eco.buy_item(c, iid)
    assert (await eco.repo.item(iid))["stock"] == 0
    assert await bal(eco, 3) == 1000


async def test_shop_limit_required_role_and_balance(eco):
    g = guild_with(600)
    iid = await add_item(eco, kind="temp_role", role_id="600", per_member_limit=1, required_role="77", price=300)
    a = member(1, guild=g, roles=[77])
    with pytest.raises(EconomyError, match="Solde insuffisant"):
        await eco.buy_item(a, iid)
    await eco.repo.credit(1, 1000, "admin_give")
    with pytest.raises(EconomyError, match="rôle requis"):
        await eco.buy_item(member(2, guild=g), iid)
    await eco.buy_item(a, iid, now=1000.0)
    with pytest.raises(EconomyError, match="Limite atteinte"):
        await eco.buy_item(a, iid, now=1001.0)


async def test_temp_role_expires_and_is_removed(eco):
    target = member(1)
    g = guild_with(600, members={1: target})
    target.guild = g
    eco.core.guild = lambda: g
    iid = await add_item(eco, kind="temp_role", role_id="600", duration_days=3)
    await eco.repo.credit(1, 1000, "admin_give")
    res = await eco.buy_item(target, iid, now=1000.0)
    assert res["expires"] == 1000.0 + 3 * 86400
    assert await eco.expire_purchases(now=1000.0 + 86400) == 0
    target.remove_roles.assert_not_awaited()
    assert await eco.expire_purchases(now=1000.0 + 3 * 86400 + 1) == 1
    target.remove_roles.assert_awaited_once()
    assert await eco.repo.inventory(1) == []


async def test_color_swap_and_refund_on_failure(eco):
    g = guild_with(801, 802)
    red = await add_item(eco, kind="color", role_id="801", name="Rouge")
    blue = await add_item(eco, kind="color", role_id="802", name="Bleu")
    a = member(1, guild=g, roles=[801])
    await eco.repo.credit(1, 1000, "admin_give")
    await eco.buy_item(a, blue)
    removed = a.remove_roles.await_args.args
    assert [r.id for r in removed] == [801]
    # le bot ne peut pas donner le rôle : remboursement et stock rendu
    b = member(2, guild=g)
    b.add_roles = AsyncMock(side_effect=discord.HTTPException(MagicMock(status=403), "Missing Permissions"))
    await eco.repo.credit(2, 100, "admin_give")
    with pytest.raises(EconomyError, match="remboursé"):
        await eco.buy_item(b, red)
    assert await bal(eco, 2) == 100
    assert await eco.repo.inventory(2) == []


async def test_xp_boost_needs_levels(eco):
    iid = await add_item(eco, kind="xp_boost", role_id="", xp_multiplier=2.0, duration_hours=24)
    await eco.repo.credit(1, 1000, "admin_give")
    with pytest.raises(EconomyError, match="Niveaux est inactif"):
        await eco.buy_item(member(1), iid)
    await eco.core.db.set_module_enabled("levels", True)
    res = await eco.buy_item(member(1), iid, now=1000.0)
    assert res["expires"] == 1000.0 + 86400
    assert await eco.repo.active_boost(1, 2000.0) == 2.0
    # le boost ajoute l'XP via le module Niveaux, au rythme de son délai
    levels = eco.core.modules["levels"]
    levels.grant_xp = AsyncMock()
    ch = channel(123)
    await eco._xp_boost(message(member(1), ch), 2000.0)
    await eco._xp_boost(message(member(1), ch), 2010.0)
    assert levels.grant_xp.await_count == 1
    assert levels.grant_xp.await_args.args[1] == 20     # moyenne 20 XP × (2 - 1)
    assert await eco.repo.active_boost(1, 1000.0 + 86401) == 1.0


async def test_custom_item_notifies_staff(eco):
    staff = SimpleNamespace(send=AsyncMock())
    eco.core.channel = MagicMock(return_value=staff)
    cfg = await eco.get_config()
    cfg["staff_channel"] = "999"
    await eco.set_config(cfg)
    iid = await add_item(eco, kind="custom", role_id="", name="Pseudo personnalisé")
    await eco.repo.credit(1, 500, "admin_give")
    await eco.buy_item(member(1), iid)
    assert "Pseudo personnalisé" in staff.send.await_args.args[0]


def test_shop_embed_and_view():
    cfg = dict(logic.DEFAULT_CONFIG)
    items = [{"id": 1, "name": "VIP", "kind": "temp_role", "price": 2500, "role_id": "5", "duration_days": 7,
              "duration_hours": 24, "xp_multiplier": 1.5, "stock": 3, "required_role": "", "description": "Accès VIP",
              "emoji": "⭐", "enabled": 1}]
    e = shop_embed(items, cfg, 1234, True)
    assert "1 234" in e.description and "VIP" in e.fields[0].name
    view = shop_view(items, cfg)
    assert view.children[0].custom_id == "rbot:eco:shop"
    assert shop_view([], cfg) is None


# --- mini-jeux ---------------------------------------------------------------------------------
async def fund(eco, uid=1, amount=1000):
    await eco.repo.credit(uid, amount, "admin_give")


async def test_coinflip_win_and_lose(eco):
    await fund(eco)
    a = member(1)
    win = await eco.play_coinflip(a, 100, "pile", channel(), now=1000.0, rng=Script(choices=["pile"]))
    assert win["won"] and win["delta"] == 97 and win["balance"] == 1097     # avantage maison 3 %
    with pytest.raises(EconomyError, match="Patiente"):
        await eco.play_coinflip(a, 100, "pile", channel(), now=1005.0)
    lose = await eco.play_coinflip(a, 100, "pile", channel(), now=1020.0, rng=Script(choices=["face"]))
    assert not lose["won"] and lose["balance"] == 997


async def test_mini_jeux_desactives_par_defaut(core):
    m = core.modules["economy"]
    cfg = await m.get_config()
    assert all(not cfg["games"][g]["enabled"] for g in ("coinflip", "dice", "slots", "blackjack", "duel"))


async def test_game_guards(eco):
    await fund(eco)
    a = member(1)
    with pytest.raises(EconomyError, match="se jouent dans"):
        await eco.play_dice(a, 50, channel(42), now=1000.0)
    with pytest.raises(EconomyError, match="Mise entre"):
        await eco.play_dice(a, 5000, channel(), now=1000.0)
    await eco.play_dice(a, 50, channel(1, parent=int(CMD)), now=1000.0, rng=Script(ints=[1, 1, 1, 1]))  # fil autorisé
    poor = member(2)
    with pytest.raises(EconomyError, match="Solde insuffisant"):
        await eco.play_dice(poor, 50, channel(), now=1000.0)
    assert await bal(eco, 2) == 0
    cfg = await eco.get_config()
    cfg["games"]["dice"]["enabled"] = False
    await eco.set_config(cfg)
    with pytest.raises(EconomyError, match="désactivé"):
        await eco.play_dice(a, 50, channel(), now=2000.0)


async def test_dice_outcomes(eco):
    await fund(eco)
    a = member(1)
    win = await eco.play_dice(a, 100, channel(), now=1000.0, rng=Script(ints=[6, 5, 2, 3]))
    assert win["outcome"] == "win" and win["delta"] == 97 and win["balance"] == 1097
    tie = await eco.play_dice(a, 100, channel(), now=2000.0, rng=Script(ints=[3, 4, 5, 2]))
    assert tie["outcome"] == "tie" and tie["balance"] == 1097
    lose = await eco.play_dice(a, 100, channel(), now=3000.0, rng=Script(ints=[1, 1, 6, 6]))
    assert lose["outcome"] == "lose" and lose["balance"] == 997


async def test_slots(eco):
    await fund(eco)
    a = member(1)
    jackpot = await eco.play_slots(a, 100, channel(), now=1000.0, rng=Script(reels=["7️⃣", "7️⃣", "7️⃣"]))
    expected = int(100 * 150 * logic.slot_scale(0.03))
    assert jackpot["payout"] == expected and jackpot["balance"] == 1000 - 100 + expected
    nothing = await eco.play_slots(a, 100, channel(), now=2000.0, rng=Script(reels=["🍒", "🍋", "🍇"]))
    assert nothing["payout"] == 0 and nothing["delta"] == -100
    pair = logic.slots(100, 0.03, Script(reels=["🍒", "🔔", "🍒"]))
    assert pair["payout"] == int(100 * 1.5 * logic.slot_scale(0.03))


def test_slots_rtp_matches_house_edge():
    for edge in (0.0, 0.03, 0.1):
        rtp = logic.slot_base_rtp() * logic.slot_scale(edge)
        assert abs(rtp - (1 - edge)) < 1e-9


def test_coinflip_expectation_is_slightly_negative():
    rng = random.Random(1)
    total = sum(logic.coinflip(100, "pile", 0.03, rng)["delta"] for _ in range(20_000))
    assert -0.06 * 100 * 20_000 < total < 0.01 * 100 * 20_000


# --- blackjack ----------------------------------------------------------------------------------
def deck(*cards):
    """Paquet dont les cartes sortent dans l'ordre donné (joueur, joueur, croupier, croupier, puis tirages)."""
    return list(reversed(cards))


@pytest.mark.parametrize("cards, value, soft", [
    (["A♠", "K♥"], 21, True),
    (["A♠", "A♥"], 12, True),
    (["A♠", "A♥", "9♦"], 21, True),
    (["A♠", "9♥", "5♦"], 15, False),
    (["K♠", "Q♥", "2♦"], 22, False),
    (["A♠", "A♥", "A♦", "A♣"], 14, True),
    (["5♠", "6♥"], 11, False),
])
def test_hand_values(cards, value, soft):
    assert logic.hand_value(cards) == (value, soft)


def test_natural_blackjack_pays_3_to_2():
    g = logic.Blackjack.start(100, random.Random(0), 0.0, deck=deck("A♠", "K♥", "9♦", "7♣"))
    assert g.status == "blackjack" and g.payout == 250
    g2 = logic.Blackjack.start(100, random.Random(0), 0.0, deck=deck("A♠", "K♥", "A♦", "Q♣"))
    assert g2.status == "push" and g2.payout == 100
    g3 = logic.Blackjack.start(100, random.Random(0), 0.0, deck=deck("9♠", "K♥", "A♦", "Q♣"))
    assert g3.status == "lose" and g3.payout == 0


def test_dealer_draws_to_17():
    # croupier 6+5 = 11 → tire 3 (14) → tire 2 (16) → tire 4 (20) et s'arrête
    g = logic.Blackjack.start(100, random.Random(0), 0.0, deck=deck("10♠", "8♥", "6♦", "5♣", "3♠", "2♥", "4♦", "9♣"))
    g.stand()
    assert g.dealer == ["6♦", "5♣", "3♠", "2♥", "4♦"]
    assert logic.hand_value(g.dealer)[0] == 20 and g.status == "lose"
    # croupier 10+7 = 17 : reste
    g2 = logic.Blackjack.start(100, random.Random(0), 0.0, deck=deck("10♠", "9♥", "10♦", "7♣", "5♠"))
    g2.stand()
    assert g2.dealer == ["10♦", "7♣"] and g2.status == "win" and g2.payout == 200
    # croupier dépasse 21 : le joueur gagne
    g3 = logic.Blackjack.start(100, random.Random(0), 0.0, deck=deck("10♠", "2♥", "10♦", "6♣", "K♠"))
    g3.stand()
    assert g3.status == "win"


def test_hit_bust_and_auto_stand_on_21():
    g = logic.Blackjack.start(100, random.Random(0), 0.0, deck=deck("10♠", "6♥", "10♦", "7♣", "K♠"))
    g.hit()
    assert g.status == "bust" and g.payout == 0
    g2 = logic.Blackjack.start(100, random.Random(0), 0.0, deck=deck("5♠", "6♥", "10♦", "7♣", "K♠"))
    g2.hit()   # 21 : reste automatiquement
    assert g2.status == "win"
    restored = logic.Blackjack.from_json(g2.to_json())
    assert restored.player == g2.player and restored.status == "win"


async def test_blackjack_flow_and_expiry(eco):
    await fund(eco)
    a = member(1)
    gid, game = await eco.start_blackjack(a, 100, channel(), now=1000.0,
                                          deck=deck("10♠", "9♥", "10♦", "7♣", "5♠"))
    assert game.status == "playing" and await bal(eco, 1) == 900
    with pytest.raises(EconomyError, match="pas ta partie"):
        await eco.blackjack_action(gid, member(2), "stand")
    _, done = await eco.blackjack_action(gid, a, "stand")
    assert done.status == "win" and await bal(eco, 1) == 900 + 100 + 97
    with pytest.raises(EconomyError, match="terminée"):
        await eco.blackjack_action(gid, a, "hit")
    # partie abandonnée : remboursée après 2 min
    gid2, _ = await eco.start_blackjack(a, 50, channel(), now=2000.0, deck=deck("10♠", "6♥", "10♦", "7♣", "5♠"))
    assert await eco.expire_games(now=2000.0 + 60) == []
    expired = await eco.expire_games(now=2000.0 + 121)
    assert [g["id"] for g in expired] == [gid2]
    assert await bal(eco, 1) == 1097
    assert await eco.expire_games(now=9999.0) == []       # jamais remboursée deux fois


async def test_blackjack_natural_settles_immediately(eco):
    await fund(eco)
    gid, game = await eco.start_blackjack(member(1), 100, channel(), now=1000.0, deck=deck("A♠", "K♥", "9♦", "7♣"))
    assert game.status == "blackjack"
    assert await bal(eco, 1) == 900 + 100 + logic.apply_edge(150, 0.03)
    assert (await eco.repo.game(gid))["status"] == "done"


def test_blackjack_embed_hides_dealer_card():
    g = logic.Blackjack.start(100, random.Random(0), 0.0, deck=deck("10♠", "6♥", "10♦", "7♣", "5♠"))
    e = blackjack_embed(g, member(1), logic.DEFAULT_CONFIG)
    assert "??" in e.fields[1].value and "7♣" not in e.fields[1].value
    g.stand()
    e2 = blackjack_embed(g, member(1), logic.DEFAULT_CONFIG)
    assert "7♣" in e2.fields[1].value


# --- duel ----------------------------------------------------------------------------------------
async def test_duel_accept(eco):
    await fund(eco, 1)
    await fund(eco, 2)
    a, b = member(1), member(2)
    gid = await eco.create_duel(a, b, 100, channel(), now=1000.0)
    assert await bal(eco, 1) == 900
    with pytest.raises(EconomyError, match="Seul le membre défié"):
        await eco.answer_duel(gid, a, True, now=1001.0)
    with pytest.raises(EconomyError, match="ne te concerne pas"):
        await eco.answer_duel(gid, member(3), True, now=1001.0)
    res = await eco.answer_duel(gid, b, True, rng=Script(floats=[0.9]), now=1010.0)   # le défié gagne
    assert res["winner"] == "2" and res["payout"] == 194                   # pot 200 − 3 %
    assert await bal(eco, 1) == 900 and await bal(eco, 2) == 900 + 194
    with pytest.raises(EconomyError, match="déjà terminé"):
        await eco.answer_duel(gid, b, True, now=1020.0)


async def test_duel_refuse_insufficient_and_expiry(eco):
    await fund(eco, 1)
    a, b = member(1), member(2)
    with pytest.raises(EconomyError, match="pas assez"):
        await eco.create_duel(a, b, 100, channel(), now=1000.0)
    with pytest.raises(EconomyError, match="pas toi"):
        await eco.create_duel(a, a, 100, channel(), now=1000.0)
    await fund(eco, 2, 100)
    gid = await eco.create_duel(a, b, 100, channel(), now=1000.0)
    res = await eco.answer_duel(gid, b, False, now=1005.0)
    assert res["status"] == "refused" and await bal(eco, 1) == 1000
    gid2 = await eco.create_duel(a, b, 100, channel(), now=2000.0)
    await eco.repo.debit(2, 100, "test")          # le défié dépense tout entre-temps
    with pytest.raises(EconomyError, match="annulé"):
        await eco.answer_duel(gid2, b, True, now=2005.0)
    assert await bal(eco, 1) == 1000
    await fund(eco, 2, 50)
    gid3 = await eco.create_duel(a, b, 50, channel(), now=3000.0)
    assert [g["id"] for g in await eco.expire_games(now=3061.0)] == [gid3]
    assert await bal(eco, 1) == 1000


# --- défi du jour -------------------------------------------------------------------------------
def test_builtin_bank_and_rotation():
    bank = logic.builtin_questions()
    assert len(bank) >= 30
    assert all(len(q["choices"]) == 4 for q in bank)
    start = datetime(2026, 1, 1).date().toordinal()
    n = len(bank)
    first = start - start % n
    picked = [logic.question_index(datetime.fromordinal(first + i).date(), n) for i in range(n)]
    assert sorted(picked) == list(range(n))     # aucune répétition sur un cycle


async def test_quiz_first_mode(eco):
    now = paris(2026, 12, 1, 9)
    day, _, q = await eco.quiz_today(now=now)
    assert day == "20261201"
    wrong = (q["answer"] + 1) % len(q["choices"])
    r1 = await eco.answer_quiz(member(1), day, wrong, now=now)
    assert not r1["correct"] and r1["reward"] == 0
    with pytest.raises(EconomyError, match="déjà répondu"):
        await eco.answer_quiz(member(1), day, q["answer"], now=now + 1)
    r2 = await eco.answer_quiz(member(2), day, q["answer"], now=now + 2)
    r3 = await eco.answer_quiz(member(3), day, q["answer"], now=now + 3)
    assert r2["reward"] == 150 and r3["correct"] and r3["reward"] == 0
    with pytest.raises(EconomyError, match="terminé"):
        await eco.answer_quiz(member(4), day, q["answer"], now=paris(2026, 12, 2, 9))


async def test_quiz_all_mode_and_custom_bank(eco):
    cfg = await eco.get_config()
    cfg["quiz"].update(mode="all", reward=40,
                       questions=[{"q": "2 + 2 ?", "choices": ["3", "4"], "answer": 1}])
    await eco.set_config(cfg)
    now = paris(2026, 12, 1, 9)
    day, idx, q = await eco.quiz_today(now=now)
    assert idx == 0 and q["q"] == "2 + 2 ?"
    assert (await eco.answer_quiz(member(1), day, 1, now=now))["reward"] == 40
    assert (await eco.answer_quiz(member(2), day, 1, now=now))["reward"] == 40
    e = quiz_embed(q, cfg)
    assert "2 + 2" in e.description


def test_questions_from_form():
    class Form(dict):
        def getlist(self, k):
            return self.get(k, [])
    form = Form(q_text=["Q1", "Vide", "Q3"], q_c0=["a", "", ""], q_c1=["b", "", "x"], q_c2=["", "", "y"],
                q_c3=["", "", ""], q_answer=["1", "0", "2"])
    qs = questions_from_form(form)
    assert qs == [{"q": "Q1", "choices": ["a", "b"], "answer": 1}, {"q": "Q3", "choices": ["x", "y"], "answer": 1}]


# --- composants persistants ------------------------------------------------------------------------
def test_dynamic_item_templates():
    assert re.fullmatch(SHOP_TEMPLATE, "rbot:eco:shop")
    m = re.fullmatch(BJ_TEMPLATE, "rbot:eco:bj:42:hit")
    assert m and m["id"] == "42" and m["act"] == "hit"
    assert not re.fullmatch(BJ_TEMPLATE, "rbot:eco:bj:42:double")
    m = re.fullmatch(DUEL_TEMPLATE, "rbot:eco:duel:7:refuse")
    assert m and m["act"] == "refuse"
    m = re.fullmatch(QUIZ_TEMPLATE, "rbot:eco:quiz:20261201:3")
    assert m and m["day"] == "20261201" and m["choice"] == "3"
    assert not re.fullmatch(QUIZ_TEMPLATE, "rbot:eco:quiz:20261201:4")
    assert BlackjackButton(42, "stand").item.custom_id == "rbot:eco:bj:42:stand"
    assert DuelButton(7, "accept").item.custom_id == "rbot:eco:duel:7:accept"
    assert QuizButton("20261201", 2).item.custom_id == "rbot:eco:quiz:20261201:2"
    assert ShopSelect().item.custom_id == "rbot:eco:shop"
    for cid in ("rbot:eco:bj:1:hit", "rbot:eco:duel:1:accept", "rbot:eco:quiz:20260101:0", "rbot:eco:shop"):
        assert len(cid) <= 100


def test_simulate_day_defaults_are_balanced():
    sim = logic.simulate_day(logic.DEFAULT_CONFIG)
    assert sim["message"] == 120 and sim["voice"] == 60 and sim["daily"] == 220 and sim["work"] == 200
    assert 400 <= sim["total"] <= 800


async def test_disabled_module_refuses(eco):
    await eco.core.db.set_module_enabled("economy", False)
    with pytest.raises(EconomyError, match="désactivée"):
        await eco.claim_daily(member(1))
    with pytest.raises(EconomyError, match="désactivée"):
        await eco.play_coinflip(member(1), 10, "pile", channel())


# --- web -----------------------------------------------------------------------------------------
def test_pages_and_posts(client_factory):
    with client_factory(["economy"]) as c:
        r = c.get("/modules/economy")
        assert r.status_code == 200
        for text in ("Vue d'ensemble", "Gains", "Boutique", "Jeux et défis", "Défi du jour", "Membres", "Simulateur",
                     "Banque de questions", "Masse monétaire"):
            assert text in r.text
        assert "font-weight" not in r.text and "uppercase" not in r.text

        r = c.post("/modules/economy/settings/gains", data={
            "currency_name": "Pépites", "currency_symbol": "💰", "msg_enabled": "on", "msg_min": "5", "msg_max": "2",
            "msg_cooldown": "30", "daily_enabled": "on", "daily_base": "50", "daily_step": "10", "daily_max": "5",
            "work_cooldown": "6", "pay_tax": "80", "pay_cap": "100", "big_win": "500"}, follow_redirects=False)
        assert r.status_code == 303
        page = c.get("/modules/economy").text
        assert "Pépites" in page and "Réglages des gains enregistrés" in page

        r = c.post("/modules/economy/settings/games", data={
            "house_edge": "5", "game_channels": "123, 456", "coinflip_enabled": "on", "coinflip_min": "20",
            "coinflip_max": "10", "coinflip_cooldown": "5"})
        assert "Réglages des mini-jeux enregistrés" in r.text

        r = c.post("/modules/economy/shop/save", data={"name": "VIP", "kind": "temp_role", "role_id": "123",
                                                      "price": "2500", "duration_days": "7", "enabled": "on",
                                                      "stock": ""})
        assert "Article « VIP » ajouté" in r.text
        r = c.post("/modules/economy/shop/save", data={"name": "Sans rôle", "kind": "role", "price": "10"})
        assert "Choisissez le rôle" in r.text
        r = c.post("/modules/economy/shop/save", data={"item_id": "1", "name": "VIP+", "kind": "temp_role",
                                                      "role_id": "123", "price": "3000", "stock": "5", "enabled": "on"})
        assert "VIP+" in r.text and "Article « VIP+ » modifié" in r.text
        c.post("/modules/economy/shop/1/toggle")
        r = c.post("/modules/economy/quiz", data={"quiz_enabled": "on", "quiz_reward": "99", "quiz_mode": "all",
                                                 "q_text": ["Capitale ?"], "q_c0": ["Paris"], "q_c1": ["Lyon"],
                                                 "q_c2": [""], "q_c3": [""], "q_answer": ["0"]})
        assert "1 question" in r.text and "banque personnalisée" in r.text
        r = c.post("/modules/economy/quiz", data={"quiz_mode": "first", "restore": "1"})
        assert "banque intégrée" in r.text

        r = c.post("/modules/economy/member/42/adjust", data={"action": "donner", "amount": "250"},
                   follow_redirects=False)
        assert r.status_code == 303 and "member=42" in r.headers["location"]
        r = c.get("/modules/economy?member=42")
        assert "Ajuster le solde" in r.text and "Ajout par le staff" in r.text
        r = c.get("/modules/economy?q=42")
        assert r.status_code == 200
        c.post("/modules/economy/shop/1/delete")
        assert "VIP+" not in c.get("/modules/economy").text



def test_settings_are_clamped(client_factory):
    with client_factory(["economy"]) as c:
        c.post("/modules/economy/settings/gains", data={"msg_min": "5", "msg_max": "2", "pay_tax": "80",
                                                       "work_cooldown": "0"})
        c.post("/modules/economy/settings/games", data={"house_edge": "99", "coinflip_min": "20", "coinflip_max": "10"})
        import asyncio

        # la base est ouverte dans la boucle du client : on la relit via une seconde connexion
        from discordiabot.db import Database
        db = Database(c.core.db.path)
        async def read2():
            await db.connect()
            row = await db.get_module_row("economy")
            await db.close()
            return row["config"]
        cfg = asyncio.run(read2())
        assert cfg["message"]["min"] == 2 and cfg["message"]["max"] == 5
        assert cfg["pay"]["tax_percent"] == 50 and cfg["work"]["cooldown_hours"] == 1
        assert cfg["games"]["house_edge"] == 20
        assert cfg["games"]["coinflip"]["min_bet"] == 10 and cfg["games"]["coinflip"]["max_bet"] == 20


def test_public_page(client_factory):
    with client_factory(["economy"]) as c:
        assert c.get("/public/economy").status_code == 404
        c.post("/modules/economy/member/42/adjust", data={"action": "donner", "amount": "250"})
        c.post("/modules/economy/settings/gains", data={"public_enabled": "on", "currency_name": "Pièces"})
        c.post("/logout")
        r = c.get("/public/economy")
        assert r.status_code == 200
        assert "250" in r.text and "Ajuster" not in r.text and "/modules/economy" not in r.text
        assert 'href="/modules' not in r.text


def test_web_save_unchanged(client_factory):
    """Enregistrer un onglet tel quel ne change rien, et la banque de questions intégrée le reste."""
    from _forms import form_data
    with client_factory(["economy"]) as c:
        module = c.core.modules["economy"]
        before = c.portal.call(module.get_config)
        for part in ("gains", "games"):
            url = f"/modules/economy/settings/{part}"
            assert c.post(url, data=form_data(c.get("/modules/economy").text, url)).status_code == 200
            assert c.portal.call(module.get_config) == before, part
        assert before["quiz"]["questions"] == []

        # une question incomplète partout : rien n'est enregistré, pas même les mini-jeux
        url = "/modules/economy/settings/games"
        data = form_data(c.get("/modules/economy").text, url)
        bad = {**data, "house_edge": ["9"], "q_text": [""] * len(data["q_text"])}
        assert "au moins une question" in c.post(url, data=bad).text
        assert c.portal.call(module.get_config) == before

        # une question modifiée crée la banque personnalisée, la restaurer garde le reste
        data["q_text"][0], data["quiz_reward"] = "Nouvelle question ?", ["77"]
        assert "Jeux et défis enregistrés" in c.post(url, data=data).text
        quiz = c.portal.call(module.get_config)["quiz"]
        assert quiz["questions"][0]["q"] == "Nouvelle question ?" and quiz["reward"] == 77
        c.post("/modules/economy/quiz", data=form_data(c.get("/modules/economy").text, "/modules/economy/quiz"))
        assert c.portal.call(module.get_config)["quiz"] == {**before["quiz"], "reward": 77}


@pytest.mark.asyncio
async def test_eco_hub_command_and_views(eco):
    from discordiabot.modules.economy.cog import EconomyCog
    from discordiabot.modules.economy.views import EcoHubView, MiniGamesView, _BetModal

    cog = EconomyCog(eco)
    resp = SimpleNamespace(send_message=AsyncMock(), send_modal=AsyncMock(), is_done=MagicMock(return_value=False))
    user = member(55, name="Player")
    inter = SimpleNamespace(guild=SimpleNamespace(id=1), user=user, locale="fr", response=resp,
                            followup=SimpleNamespace(send=AsyncMock()), channel=channel())

    await cog.eco.callback(cog, inter, None)
    kw = resp.send_message.await_args.kwargs
    assert "Portefeuille" in kw["embed"].title
    assert isinstance(kw["view"], EcoHubView)

    daily_inter = SimpleNamespace(guild=inter.guild, user=user, locale="fr",
                                  response=SimpleNamespace(send_message=AsyncMock(), is_done=MagicMock(return_value=False)),
                                  followup=SimpleNamespace(send=AsyncMock()), channel=inter.channel)
    await kw["view"].daily_btn.callback(daily_inter)
    assert "🎁" in daily_inter.response.send_message.await_args.args[0]

    games_inter = SimpleNamespace(guild=inter.guild, user=user, locale="fr",
                                  response=SimpleNamespace(send_message=AsyncMock(), is_done=MagicMock(return_value=False)),
                                  followup=SimpleNamespace(send=AsyncMock()), channel=inter.channel)
    await kw["view"].games_btn.callback(games_inter)
    mview = games_inter.response.send_message.await_args.kwargs["view"]
    assert isinstance(mview, MiniGamesView)

    await fund(eco, 55, 1000)
    modal = _BetModal(cog, "dice", "🎲 Dés")
    modal.bet_input._value = "10"
    bet_inter = SimpleNamespace(guild=inter.guild, user=user, locale="fr",
                                response=SimpleNamespace(send_message=AsyncMock(), is_done=MagicMock(return_value=False)),
                                followup=SimpleNamespace(send=AsyncMock()), channel=inter.channel)
    await modal.on_submit(bet_inter)
    assert "Dés" in bet_inter.response.send_message.await_args.kwargs["embed"].title
