"""Tests du module Niveaux & XP (sans connexion Discord)."""
from __future__ import annotations

import io
import random
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image

from discordiabot.modules.levels import MODULE, logic
from discordiabot.modules.levels.card import render_rank_card
from discordiabot.modules.levels.cog import LevelsCog
from discordiabot.modules.levels.logic import (
    apply_multiplier, can_gain_xp, is_on_cooldown, level_from_total_xp, multiplier, normalize_rewards,
    parse_id_list, parse_multipliers, render_levelup, reward_roles, role_changes, roll_xp,
    total_xp_for_level, voice_eligible, xp_for_level,
)

GUILD = 800000000000002000


# --- courbe ----------------------------------------------------------------------------------
@pytest.mark.parametrize("level, expected", [
    (0, 100), (1, 155), (2, 220), (3, 295), (4, 380), (5, 475), (10, 1100), (20, 3100), (50, 15100), (100, 55100),
])
def test_xp_for_level(level, expected):
    assert xp_for_level(level) == expected


def test_xp_for_level_negative():
    with pytest.raises(ValueError):
        xp_for_level(-1)
    with pytest.raises(ValueError):
        total_xp_for_level(-1)


@pytest.mark.parametrize("level, expected", [(0, 0), (1, 100), (2, 255), (3, 475), (4, 770), (5, 1150),
                                             (10, 4675)])
def test_total_xp_for_level(level, expected):
    assert total_xp_for_level(level) == expected


def test_total_xp_matches_sum():
    for n in range(0, 200):
        assert total_xp_for_level(n) == sum(xp_for_level(k) for k in range(n))


@pytest.mark.parametrize("xp, expected", [
    (0, (0, 0, 100)), (-50, (0, 0, 100)), (99, (0, 99, 100)), (100, (1, 0, 155)), (101, (1, 1, 155)),
    (254, (1, 154, 155)), (255, (2, 0, 220)), (474, (2, 219, 220)), (475, (3, 0, 295)), (1150, (5, 0, 475)),
    (4675, (10, 0, 1100)), (4674, (9, 954, 955)),
])
def test_level_from_total_xp(xp, expected):
    assert level_from_total_xp(xp) == expected


def test_level_roundtrip():
    for n in range(0, 150):
        total = total_xp_for_level(n)
        assert level_from_total_xp(total) == (n, 0, xp_for_level(n))
        if n:
            lvl, cur, req = level_from_total_xp(total - 1)
            assert lvl == n - 1 and cur == req - 1


def test_progress():
    assert logic.progress(0) == 0
    assert logic.progress(50) == 0.5
    assert 0 <= logic.progress(123456) < 1


# --- gain d'XP ----------------------------------------------------------------------------
def test_roll_xp_bounds():
    rng = random.Random(1)
    values = {roll_xp(15, 25, rng) for _ in range(500)}
    assert min(values) == 15 and max(values) == 25
    assert roll_xp(25, 15, rng) in range(15, 26)  # bornes inversées
    assert roll_xp(10, 10) == 10
    assert roll_xp(-5, 0) == 0


@pytest.mark.parametrize("last, now, cd, expected", [
    (None, 100, 60, False), (0, 100, 60, False), (50, 100, 60, True), (40, 100, 60, False),
    (41, 100, 60, True), (99, 100, 0, False), (100, 100, 60, True),
])
def test_cooldown(last, now, cd, expected):
    assert is_on_cooldown(last, now, cd) is expected


def test_multiplier():
    rm = {"1": 1.5, "2": 2, "3": 0.5}
    cm = {"10": 2}
    assert multiplier([], 99, rm, cm) == 1.0
    assert multiplier(["1"], 99, rm, cm) == 1.5
    assert multiplier([1, 2], 99, rm, cm) == 2.0  # le plus grand rôle
    assert multiplier([3], 99, rm, cm) == 0.5
    assert multiplier([1], 10, rm, cm) == 3.0
    assert multiplier([], "10", rm, cm) == 2.0
    assert multiplier([1], 10, None, None) == 1.0
    assert multiplier([1], 1, {"1": "abc"}, {}) == 1.0
    assert multiplier([1], 1, {"1": 99}, {}) == logic.MAX_MULTIPLIER
    assert multiplier([1], 1, {"1": "1,5"}, {}) == 1.5
    assert apply_multiplier(20, 1.5) == 30
    assert apply_multiplier(15, 0) == 0


def test_can_gain_xp():
    cfg = {"ignore_bots": True, "no_xp_channels": ["5"], "no_xp_roles": ["7"]}
    assert can_gain_xp(is_bot=False, channel_id=1, role_ids=[], cfg=cfg)
    assert not can_gain_xp(is_bot=True, channel_id=1, role_ids=[], cfg=cfg)
    assert can_gain_xp(is_bot=True, channel_id=1, role_ids=[], cfg={**cfg, "ignore_bots": False})
    assert not can_gain_xp(is_bot=False, channel_id=5, role_ids=[], cfg=cfg)
    assert not can_gain_xp(is_bot=False, channel_id=1, role_ids=[3, 7], cfg=cfg)


@pytest.mark.parametrize("kw, expected", [
    (dict(channel_id=1, afk_channel_id=9, self_deaf=False, deaf=False, other_humans=1), True),
    (dict(channel_id=1, afk_channel_id=9, self_deaf=False, deaf=False, other_humans=0), False),
    (dict(channel_id=9, afk_channel_id=9, self_deaf=False, deaf=False, other_humans=3), False),
    (dict(channel_id=1, afk_channel_id=None, self_deaf=True, deaf=False, other_humans=3), False),
    (dict(channel_id=1, afk_channel_id=None, self_deaf=False, deaf=True, other_humans=3), False),
])
def test_voice_eligible(kw, expected):
    assert voice_eligible(**kw) is expected


# --- rôles récompenses ----------------------------------------------------------------------
REWARDS = [{"level": 10, "role_id": "100"}, {"level": 5, "role_id": "50"}, {"level": 20, "role_id": "200"}]


def test_normalize_rewards():
    raw = REWARDS + [{"level": "x", "role_id": "1"}, {"level": 0, "role_id": "1"}, {"level": 5, "role_id": "50"},
                     {"level": 3, "role_id": "abc"}, {"level": " 2 ", "role_id": "7"}]
    assert normalize_rewards(raw) == [{"level": 2, "role_id": "7"}, {"level": 5, "role_id": "50"},
                                      {"level": 10, "role_id": "100"}, {"level": 20, "role_id": "200"}]


@pytest.mark.parametrize("level, keep, have, drop", [
    (0, False, set(), {"50", "100", "200"}),
    (4, True, set(), {"50", "100", "200"}),
    (5, False, {"50"}, {"100", "200"}),
    (12, False, {"100"}, {"50", "200"}),
    (12, True, {"50", "100"}, {"200"}),
    (99, False, {"200"}, {"50", "100"}),
    (99, True, {"50", "100", "200"}, set()),
])
def test_reward_roles(level, keep, have, drop):
    assert reward_roles(REWARDS, level, keep) == (have, drop)


def test_reward_roles_same_level():
    rewards = [{"level": 5, "role_id": "1"}, {"level": 5, "role_id": "2"}, {"level": 1, "role_id": "3"}]
    assert reward_roles(rewards, 6, False) == ({"1", "2"}, {"3"})


def test_role_changes():
    add, remove = role_changes(["50", "999"], REWARDS, 12, False)
    assert add == {"100"} and remove == {"50"}
    add, remove = role_changes([50, 100], REWARDS, 3, True)  # XP retirée : tout part
    assert add == set() and remove == {"50", "100"}


# --- divers ---------------------------------------------------------------------------------------
def test_render_levelup():
    t = "GG {user} ({username}) niveau {level}, {xp} XP {inconnu}"
    assert render_levelup(t, user="<@1>", username="Bob", level=3, xp=500) == \
        "GG <@1> (Bob) niveau 3, 500 XP {inconnu}"
    assert "niveau 2" in render_levelup(None, user="u", username="b", level=2, xp=1)
    assert render_levelup("{user} {", user="U", username="b", level=1, xp=1) == "U {"


def test_parse_helpers():
    assert parse_id_list(["1, 2 3", "<#4>", "abc", "1"]) == ["1", "2", "3", "4"]
    assert parse_multipliers(["1", "2", "x", "3", "4"], ["1.5", "abc", "2", "", "1"]) == {"1": 1.5, "4": 1.0}
    assert logic.format_xp(999) == "999" and logic.format_xp(12345) == "12,3 k"
    assert logic.format_xp(2_500_000) == "2,5 M"


# --- carte de rang ----------------------------------------------------------------------------
def _png_ok(data: bytes) -> Image.Image:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    img = Image.open(io.BytesIO(data))
    assert img.format == "PNG" and img.size == (934, 282)
    return img


def test_render_rank_card_without_avatar():
    _png_ok(render_rank_card({"username": "Exampleplayer", "level": 7, "rank": 2, "xp": 120,
                              "xp_required": 690, "total_xp": 3000, "avatar": None}))


def test_render_rank_card_with_avatar_and_long_name():
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (255, 0, 0)).save(buf, format="PNG")
    img = _png_ok(render_rank_card({"username": "Un pseudo vraiment très très très long 🎮" * 3, "level": 120,
                                    "rank": 12345, "xp": 99999, "xp_required": 100000, "avatar": buf.getvalue()}))
    # l'avatar rouge est bien dessiné au centre de son disque
    assert img.convert("RGB").getpixel((50 + 90, 141))[0] > 200


def test_render_rank_card_bad_avatar_and_empty():
    _png_ok(render_rank_card({"avatar": b"pas une image"}))
    _png_ok(render_rank_card({}))


def test_render_rank_card_font_fallback(monkeypatch):
    from discordiabot.modules.levels import card

    card._font.cache_clear()
    monkeypatch.setattr(card, "FONT_DIR", "/nexistepas/")
    try:
        _png_ok(render_rank_card({"username": "x", "level": 1, "xp": 5, "xp_required": 155}))
    finally:
        card._font.cache_clear()


# --- dépôt ------------------------------------------------------------------------------------
async def test_repo(core):
    repo = core.modules["levels"].repo
    assert await repo.get(1) is None and await repo.rank(1) is None
    assert await repo.add_xp(1, 150, username="A", avatar_url="http://a", message_ts=10.0) == (0, 150)
    row = await repo.get(1)
    assert row["level"] == 1 and row["messages"] == 1 and row["last_message_ts"] == 10.0 and row["username"] == "A"
    await repo.add_xp(2, 500, username="B", voice_minutes=1)
    await repo.add_xp(3, 150, username="C")
    row2 = await repo.get(2)
    assert row2["voice_minutes"] == 1 and row2["messages"] == 0 and row2["level"] == 3
    assert await repo.rank(2) == 1 and await repo.rank(1) == 2 and await repo.rank(3) == 3
    assert [r["user_id"] for r in await repo.top(10)] == ["2", "1", "3"]
    assert [r["user_id"] for r in await repo.top(1, 1)] == ["1"]
    assert await repo.count() == 3
    # retrait sous zéro impossible, mise à jour du pseudo
    assert await repo.add_xp(1, -1000, username="A2") == (150, 0)
    row = await repo.get(1)
    assert row["xp"] == 0 and row["level"] == 0 and row["username"] == "A2" and row["avatar_url"] == "http://a"
    assert await repo.count() == 2
    assert await repo.set_xp(3, 475) == (150, 475)
    assert (await repo.get(3))["level"] == 3
    assert await repo.reset(3) and (await repo.get(3))["xp"] == 0
    assert not await repo.reset(42)
    assert await repo.reset_all() == 3 and await repo.count() == 0


# --- gestion des messages (objets factices) ------------------------------------------------------------
def _role(rid):
    return SimpleNamespace(id=rid)


def _member(uid=1, roles=(), bot=False, guild=None):
    return SimpleNamespace(
        id=uid, bot=bot, display_name=f"Membre{uid}", name=f"m{uid}", mention=f"<@{uid}>",
        display_avatar=SimpleNamespace(url=f"https://cdn/{uid}.png", read=AsyncMock(return_value=None)),
        roles=[_role(r) for r in roles], guild=guild, send=AsyncMock(),
        add_roles=AsyncMock(), remove_roles=AsyncMock(),
    )


def _guild():
    return SimpleNamespace(id=GUILD, get_role=lambda rid: _role(rid))


def _message(author, channel_id=500, parent_id=None):
    channel = SimpleNamespace(id=channel_id, parent_id=parent_id, send=AsyncMock())
    return SimpleNamespace(id=1, guild=_guild(), author=author, channel=channel, webhook_id=None)


async def test_handle_message(core):
    module = core.modules["levels"]
    core.emit_log = AsyncMock()
    member = _member(guild=_guild())
    msg = _message(member)
    assert await module.handle_message(msg, now=1000) == 0  # module désactivé

    await core.db.set_module_enabled("levels", True)
    await module.update_config(xp_min=20, xp_max=20, cooldown=60)
    assert await module.handle_message(msg, now=1000) == 20
    assert await module.handle_message(msg, now=1030) == 0  # cooldown
    assert await module.handle_message(msg, now=1061) == 20
    row = await module.repo.get(1)
    assert row["xp"] == 40 and row["messages"] == 2 and row["username"] == "Membre1"
    assert row["avatar_url"] == "https://cdn/1.png"
    msg.channel.send.assert_not_awaited()

    # passage de niveau : annonce dans le salon courant + log
    for t in (2000, 3000, 4000):
        await module.handle_message(msg, now=t)
    assert (await module.repo.get(1))["xp"] == 100
    msg.channel.send.assert_awaited_once()
    assert "<@1>" in msg.channel.send.await_args.args[0] and "niveau 1" in msg.channel.send.await_args.args[0]
    core.emit_log.assert_awaited_once()
    assert core.emit_log.await_args.args[1] == "levels"


async def test_handle_message_filters_and_multipliers(core):
    module = core.modules["levels"]
    core.emit_log = AsyncMock()
    await core.db.set_module_enabled("levels", True)
    await module.update_config(xp_min=10, xp_max=10, cooldown=0, no_xp_channels=["666"], no_xp_roles=["7"],
                               role_multipliers={"8": 1.5}, channel_multipliers={"501": 2})
    assert await module.handle_message(_message(_member(bot=True)), now=1) == 0
    assert await module.handle_message(_message(_member(), channel_id=666), now=1) == 0
    assert await module.handle_message(_message(_member(), channel_id=1, parent_id=666), now=1) == 0  # fil
    assert await module.handle_message(_message(_member(roles=[7])), now=1) == 0
    assert await module.handle_message(_message(_member(roles=[8])), now=1) == 15
    assert await module.handle_message(_message(_member(roles=[8]), channel_id=501), now=2) == 30
    assert await module.handle_message(_message(_member(uid=2), channel_id=9, parent_id=501), now=2) == 20
    dm = _message(_member())
    dm.guild = None
    assert await module.handle_message(dm, now=3) == 0


async def test_levelup_targets_and_rewards(core):
    module = core.modules["levels"]
    core.emit_log = AsyncMock()
    fixed = SimpleNamespace(send=AsyncMock())
    core.channel = MagicMock(return_value=fixed)
    await module.update_config(levelup_target="channel", levelup_channel="777",
                               levelup_message="{username} -> {level}",
                               rewards=[{"level": 1, "role_id": "11"}, {"level": 3, "role_id": "33"}])
    member = _member(guild=_guild())
    res = await module.grant_xp(member, 100)
    assert res["level"] == 1 and res["old_level"] == 0
    fixed.send.assert_awaited_once()
    assert fixed.send.await_args.args[0] == "Membre1 -> 1"
    core.channel.assert_called_with("777")
    assert {r.id for r in member.add_roles.await_args.args} == {11}

    # niveau 3 : 33 ajouté, 11 retiré (seul le plus haut conservé)
    member.roles = [_role(11)]
    await module.update_config(levelup_target="dm")
    await module.grant_xp(member, 375)
    member.send.assert_awaited_once()
    assert {r.id for r in member.add_roles.await_args.args} == {33}
    assert {r.id for r in member.remove_roles.await_args.args} == {11}

    # garder les anciens + retrait d'XP : tout est retiré
    member.roles = [_role(11), _role(33)]
    member.add_roles.reset_mock(); member.remove_roles.reset_mock()
    await module.update_config(keep_old_rewards=True, levelup_target="none")
    res = await module.grant_xp(member, 0, set_to=0)
    assert res["level"] == 0
    assert {r.id for r in member.remove_roles.await_args.args} == {11, 33}
    member.add_roles.assert_not_awaited()

    # annonces désactivées
    await module.update_config(levelup_enabled=False, levelup_target="dm")
    member.send.reset_mock()
    await module.grant_xp(member, 100)
    member.send.assert_not_awaited()


async def test_voice_tick(core):
    module = core.modules["levels"]
    core.emit_log = AsyncMock()

    def vm(uid, self_deaf=False, bot=False):
        m = _member(uid, bot=bot)
        m.voice = SimpleNamespace(self_deaf=self_deaf, deaf=False)
        return m

    afk = SimpleNamespace(id=99, members=[vm(10), vm(11)], send=AsyncMock())
    alone = SimpleNamespace(id=2, members=[vm(20), vm(21, bot=True)], send=AsyncMock())
    duo = SimpleNamespace(id=3, members=[vm(30), vm(31), vm(32, self_deaf=True)], send=AsyncMock())
    guild = SimpleNamespace(afk_channel=afk, voice_channels=[afk, alone, duo], stage_channels=[])
    assert await module.voice_tick(guild) == 0  # désactivé
    await core.db.set_module_enabled("levels", True)
    assert await module.voice_tick(guild) == 2
    r30 = await module.repo.get(30)
    assert r30["xp"] == 10 and r30["voice_minutes"] == 1 and r30["messages"] == 0
    assert await module.repo.get(32) is None and await module.repo.get(10) is None
    assert await module.repo.get(20) is None
    await module.update_config(voice_enabled=False)
    assert await module.voice_tick(guild) == 0


# --- cog ------------------------------------------------------------------------------------
def test_cog_commands_declared(core):
    cog = core.modules["levels"].cog()
    cmds = {c.name: c for c in cog.get_app_commands()}
    assert set(cmds) == {"rank", "leaderboard", "xp"}
    assert cmds["xp"].default_permissions.manage_guild
    assert all(c.guild_only for c in cmds.values())
    assert cmds["xp"].get_parameter("quantite").display_name == "quantité"
    import discord
    from discord import app_commands

    tree = app_commands.CommandTree(discord.Client(intents=discord.Intents.none()))
    for c in cmds.values():
        payload = c.to_dict(tree)
        assert payload["name"] == c.name and payload["description"]


def _interaction(user):
    response = SimpleNamespace(is_done=MagicMock(return_value=False), send_message=AsyncMock(), defer=AsyncMock())

    async def defer(**kw):
        response.is_done.return_value = True
    response.defer.side_effect = defer
    return SimpleNamespace(guild=_guild(), user=user, response=response,
                           followup=SimpleNamespace(send=AsyncMock()))


async def test_rank_and_xp_commands(core):
    from discord import app_commands

    module = core.modules["levels"]
    core.emit_log = AsyncMock()
    cog = LevelsCog(module)
    admin = _member(uid=1)
    target = _member(uid=2, guild=_guild())

    inter = _interaction(admin)
    await cog.rank.callback(cog, inter, None)
    assert "désactivé" in inter.response.send_message.await_args.args[0]

    await core.db.set_module_enabled("levels", True)
    choice = app_commands.Choice(name="ajouter", value="ajouter")
    inter = _interaction(admin)
    await cog.xp.callback(cog, inter, choice, target, 300)
    assert (await module.repo.get(2))["xp"] == 300
    assert "300" in inter.response.send_message.await_args.args[0]
    inter = _interaction(admin)
    await cog.xp.callback(cog, inter, app_commands.Choice(name="retirer", value="retirer"), target, 50)
    assert (await module.repo.get(2))["xp"] == 250
    inter = _interaction(admin)
    await cog.xp.callback(cog, inter, app_commands.Choice(name="définir", value="definir"), target, 1000)
    assert (await module.repo.get(2))["level"] == level_from_total_xp(1000)[0]

    inter = _interaction(admin)
    await cog.rank.callback(cog, inter, target)
    f = inter.followup.send.await_args.kwargs["file"]
    assert f.filename == "rang.png"
    _png_ok(f.fp.read())

    inter = _interaction(admin)
    await module.update_config(public_url="http://10.0.0.1:8790/")
    await cog.leaderboard.callback(cog, inter)
    embed = inter.response.send_message.await_args.kwargs["embed"]
    assert "<@2>" in embed.description and embed.url == "http://10.0.0.1:8790/public/levels"


# --- web ------------------------------------------------------------------------------------
def test_web_settings_page_and_save(client_factory):
    with client_factory(["levels"]) as c:
        r = c.get("/modules/levels")
        assert r.status_code == 200 and "Niveaux & XP" in r.text and "Rôles récompenses" in r.text
        r = c.post("/modules/levels/settings", data={
            "xp_min": "30", "xp_max": "10", "cooldown": "45", "voice_enabled": "on", "voice_xp_per_minute": "7",
            "ignore_bots": "on", "no_xp_channels": "1, 2", "no_xp_roles": ["3"],
            "rmult_id": ["4", ""], "rmult_value": ["1.5", "2"], "cmult_id": ["5"], "cmult_value": ["2"],
            "levelup_enabled": "on", "levelup_target": "channel", "levelup_channel": "6",
            "levelup_message": "GG {user}", "reward_level": ["10", "5", ""], "reward_role": ["100", "50", "9"],
            "public_url": "http://192.0.2.10:8790",
        }, follow_redirects=False)
        assert r.status_code == 303
        r = c.get("/modules/levels")
        assert "enregistrés" in r.text and "GG {user}" in r.text


def test_web_settings_persisted(client_factory):
    with client_factory(["levels"]) as c:
        c.post("/modules/levels/settings", data={
            "xp_min": "30", "xp_max": "10", "cooldown": "45", "levelup_target": "dm",
            "reward_level": ["10", "5"], "reward_role": ["100", "50"],
            "rmult_id": ["4"], "rmult_value": ["1.5"], "no_xp_channels": "1, 2",
        })
        cfg = c.portal.call(c.core.modules["levels"].get_config)
        assert cfg["xp_min"] == 10 and cfg["xp_max"] == 30 and cfg["cooldown"] == 45
        assert cfg["voice_enabled"] is False and cfg["levelup_target"] == "dm"
        assert cfg["rewards"] == [{"level": 5, "role_id": "50"}, {"level": 10, "role_id": "100"}]
        assert cfg["role_multipliers"] == {"4": 1.5} and cfg["no_xp_channels"] == ["1", "2"]

        # salon fixe sans salon : refusé
        r = c.post("/modules/levels/settings", data={"levelup_target": "channel"})
        assert "Choisissez un salon" in r.text
        r = c.post("/modules/levels/settings", data={"public_url": "ftp://x"})
        assert "http://" in r.text


def test_web_leaderboard_and_resets(client_factory):
    with client_factory(["levels"]) as c:
        module = c.core.modules["levels"]

        async def seed():
            for uid in range(1, 31):
                await module.repo.add_xp(uid, uid * 100, username=f"Joueur{uid}", avatar_url="")
        c.portal.call(seed)
        r = c.get("/modules/levels")
        assert "Joueur30" in r.text and "Page 1 / 2" in r.text and "Joueur1<" not in r.text
        r = c.get("/modules/levels?page=2")
        assert "Joueur1<" in r.text

        r = c.post("/modules/levels/reset/30")
        assert "XP de Joueur30 réinitialisée" in r.text
        assert c.portal.call(module.repo.get, 30)["xp"] == 0
        r = c.post("/modules/levels/reset/999")
        assert "introuvable" in r.text

        r = c.post("/modules/levels/reset-all", data={"confirm": "non"})
        assert "Confirmation manquante" in r.text and c.portal.call(module.repo.count) == 29
        r = c.post("/modules/levels/reset-all", data={"confirm": "RESET"})
        assert "réinitialisée" in r.text and c.portal.call(module.repo.count) == 0


def test_public_router(client_factory):
    with client_factory(["levels"]) as c:
        module = c.core.modules["levels"]
        c.app.include_router(module.public_router(), prefix="/public/levels")
        c.portal.call(lambda: module.repo.add_xp(42, 1234, username="Public<b>", avatar_url=""))
        # connecté : bloc content
        r = c.get("/public/levels")
        assert r.status_code == 200 and "Public&lt;b&gt;" in r.text and "Classement" in r.text
        # déconnecté : bloc public, sans redirection vers /login
        c.post("/logout")
        r = c.get("/public/levels", follow_redirects=False)
        assert r.status_code == 200 and "Public&lt;b&gt;" in r.text
        assert "Réinitialiser" not in r.text and "<code>42</code>" not in r.text
        assert c.get("/modules/levels", follow_redirects=False).status_code == 303


# =====================================================================================
# Refonte : préréglages, boost, messages aléatoires, événements, carte, CSV
# =====================================================================================
import json as _json
import time as _time


def test_presets():
    assert set(logic.PRESETS) == {"classique", "rapide", "detendu"}
    assert (logic.PRESETS["classique"]["xp_min"], logic.PRESETS["classique"]["xp_max"],
            logic.PRESETS["classique"]["cooldown"]) == (15, 25, 60)
    assert (logic.PRESETS["rapide"]["xp_min"], logic.PRESETS["rapide"]["xp_max"]) == (25, 40)
    assert logic.PRESETS["detendu"]["cooldown"] == 90
    assert logic.preset_for({"xp_min": 15, "xp_max": 25, "cooldown": 60}) == "classique"
    assert logic.preset_for({"xp_min": 25, "xp_max": 40, "cooldown": 45}) == "rapide"
    assert logic.preset_for({"xp_min": 1, "xp_max": 2, "cooldown": 3}) is None


def test_boost_factor():
    now = 1000.0
    assert logic.boost_factor({}, now) == 1.0
    assert logic.boost_factor({"boost": {"multiplier": 2, "ends_at": 2000}}, now) == 2.0
    assert logic.boost_factor({"boost": {"multiplier": 2, "ends_at": 999}}, now) == 1.0  # terminé
    assert logic.boost_factor({"boost": {"multiplier": "x", "ends_at": 2000}}, now) == 1.0
    assert logic.boost_factor({"boost": {"multiplier": 50, "ends_at": 2000}}, now) == logic.MAX_MULTIPLIER
    assert logic.boost_active({"boost": {"multiplier": 1.5, "ends_at": 2000}}, now)
    assert logic.format_factor(1.5) == "×1,5" and logic.format_factor(2.0) == "×2"


def test_random_levelup_messages():
    cfg = {"levelup_message": "A {level}", "levelup_random": False, "levelup_variants": ["B", "C"]}
    assert logic.levelup_messages(cfg) == ["A {level}"]
    cfg["levelup_random"] = True
    assert logic.levelup_messages(cfg) == ["A {level}", "B", "C"]
    rng = random.Random(3)
    assert {logic.pick_levelup_message(cfg, rng) for _ in range(100)} == {"A {level}", "B", "C"}
    assert logic.levelup_messages({"levelup_message": ""})[0] == logic.DEFAULT_LEVELUP_MESSAGE
    assert logic.parse_variants("x\n\n y \nx\n") == ["x", "y"]


def test_simulate_and_curve():
    cfg = {"xp_min": 15, "xp_max": 25, "cooldown": 60, "voice_xp_per_minute": 10, "voice_enabled": True}
    sim = logic.simulate(cfg, 5)
    assert sim["total_xp"] == 1150 and sim["messages"] == 58  # 1150 / 20 arrondi au-dessus
    assert sim["chat_hours"] == round(58 * 60 / 3600, 1) and sim["voice_hours"] == round(1150 / 600, 1)
    assert logic.simulate({**cfg, "xp_min": 0, "xp_max": 0}, 5)["messages"] is None
    assert logic.simulate({**cfg, "voice_enabled": False}, 5)["voice_hours"] is None
    curve = logic.curve_svg_points(50)
    assert len(curve["line"].split()) == 51 and curve["top"] == total_xp_for_level(50)



def test_card_theme_and_render():
    t = logic.normalize_card_theme({"accent": "f00", "background": "inconnu", "image_url": "http://x"})
    assert t == {"accent": "#ff0000", "background": "nuit", "image_url": "", "show_rank": True,
                 "show_messages": False}
    assert logic.normalize_card_theme({"image_url": "https://x/y.png"})["image_url"] == "https://x/y.png"
    buf = io.BytesIO()
    Image.new("RGB", (300, 100), (0, 200, 0)).save(buf, format="PNG")
    for key in logic.CARD_BACKGROUNDS:
        _png_ok(render_rank_card({"username": "X", "level": 3, "messages": 12}, {"background": key}))
    img = _png_ok(render_rank_card({"username": "X", "level": 3, "messages": 12},
                                   {"accent": "#ff0000", "show_rank": False, "show_messages": True},
                                   background_image=buf.getvalue()))
    # avatar de repli à la couleur d'accent
    r, g, b = img.convert("RGB").getpixel((50 + 20, 141))
    assert r > 200 and g < 80
    _png_ok(render_rank_card({}, None, background_image=b"pas une image"))


async def test_events_and_boost_in_gain(core):
    module = core.modules["levels"]
    core.emit_log = AsyncMock()
    await core.db.set_module_enabled("levels", True)
    await module.update_config(xp_min=10, xp_max=10, cooldown=0)
    member = _member(guild=_guild())
    assert await module.handle_message(_message(member), now=1000) == 10
    await module.update_config(boost={"multiplier": 2.0, "ends_at": 5000.0, "started_at": 0.0, "channel": "1"})
    assert await module.handle_message(_message(member), now=1001) == 20
    assert await module.handle_message(_message(member), now=6000) == 10  # boost terminé

    # boost aussi en vocal
    def vm(uid):
        m = _member(uid)
        m.voice = SimpleNamespace(self_deaf=False, deaf=False)
        return m
    chan = SimpleNamespace(id=3, members=[vm(40), vm(41)], send=AsyncMock())
    guild = SimpleNamespace(afk_channel=None, voice_channels=[chan], stage_channels=[])
    assert await module.voice_tick(guild, now=1000) == 2
    assert (await module.repo.get(40))["xp"] == 20

    # passage de niveau : événement enregistré
    res = await module.grant_xp(member, 200)
    assert res["level"] > res["old_level"]
    events = await module.repo.recent_events()
    assert events[0]["user_id"] == "1" and events[0]["new_level"] == res["level"]
    assert events[0]["old_level"] == res["old_level"] and events[0]["username"] == "Membre1"
    assert await module.repo.count_events_since(_time.time() - 60) == 1
    assert await module.repo.count_events_since(_time.time() + 60) == 0
    stats = await module.repo.stats()
    assert stats["members"] == 3 and stats["max_level"] == res["level"]
    await module.repo.reset_all()
    assert await module.repo.recent_events() == []


async def test_random_message_and_embed_announce(core):
    module = core.modules["levels"]
    core.emit_log = AsyncMock()
    await module.update_config(levelup_message="Principal {level}", levelup_random=True,
                               levelup_variants=["Variante {username}"], levelup_target="current")
    seen = set()
    for i in range(30):
        channel = SimpleNamespace(send=AsyncMock())
        await module.announce_levelup(_member(), 4, 100, await module.get_config(), channel)
        seen.add(channel.send.await_args.args[0])
    assert seen == {"Principal 4", "Variante Membre1"}
    await module.update_config(levelup_random=False, levelup_embed=True, card={"accent": "#ff0000"})
    channel = SimpleNamespace(send=AsyncMock())
    assert await module.announce_levelup(_member(), 4, 100, await module.get_config(), channel)
    kw = channel.send.await_args.kwargs
    assert channel.send.await_args.args[0] == "<@1>"
    assert kw["embed"].description == "Principal 4" and kw["embed"].color.value == 0xFF0000


async def test_start_boost_announce(core):
    module = core.modules["levels"]
    fixed = SimpleNamespace(send=AsyncMock())
    core.channel = MagicMock(return_value=fixed)
    assert not await module.start_boost(2.0, 9_999_999_999, announce=False, now=100)
    fixed.send.assert_not_awaited()  # rien n'est envoyé sans demande explicite
    cfg = await module.get_config()
    assert cfg["boost"]["multiplier"] == 2.0 and cfg["boost"]["channel"] == logic.DEFAULT_BOOST_CHANNEL
    assert await module.start_boost(1.5, 9_999_999_999, announce=True, now=100)
    core.channel.assert_called_with(logic.DEFAULT_BOOST_CHANNEL)
    assert "×1,5" in fixed.send.await_args.args[0]
    await module.stop_boost()
    assert logic.boost_factor(await module.get_config(), 200) == 1.0


async def test_repo_search(core):
    repo = core.modules["levels"].repo
    await repo.add_xp(1, 500, username="Alpha", avatar_url="", message_ts=1.0)
    await repo.add_xp(2, 300, username="Beta_x", avatar_url="")
    assert await repo.count("alp") == 1 and (await repo.top(10, 0, "beta"))[0]["rank"] == 2
    assert await repo.count("_") == 1  # le joker SQL est échappé
    assert await repo.count("2") == 1  # recherche par id exact


# --- web (refonte) -----------------------------------------------------------------------
def _txt(r) -> str:
    import html
    return html.unescape(r.text)


def _seed(c, n=5):
    module = c.core.modules["levels"]

    async def seed():
        for uid in range(1, n + 1):
            await module.repo.add_xp(uid, uid * 300, username=f"Joueur{uid}", avatar_url="", message_ts=float(uid))
    c.portal.call(seed)
    return module


def test_web_tabs_and_overview(client_factory):
    with client_factory(["levels"]) as c:
        r = c.get("/modules/levels")
        for tab in ("apercu", "classement", "reglages", "recompenses"):
            assert f'data-tab="{tab}"' in r.text and f'data-tab-panel="{tab}"' in r.text
        assert "Podium vide" in r.text and "Classique" in r.text and "Simulateur" in r.text
        assert "Personne n'a encore gagné d'XP" in r.text
        module = _seed(c)
        c.portal.call(lambda: module.repo.add_event(5, "Joueur5", 3, 4, _time.time()))
        r = c.get("/modules/levels")
        assert "Joueur5</b> passe au niveau 4" in r.text and 'class="lv-step p1"' in r.text
        assert "Rôles récompenses" in r.text


def test_web_preset_and_new_settings(client_factory):
    with client_factory(["levels"]) as c:
        c.post("/modules/levels/settings", data={
            "preset": "rapide", "xp_min": "1", "xp_max": "2", "cooldown": "3", "levelup_target": "current",
            "levelup_random": "on", "levelup_variants": "Un {user}\nDeux\n\nUn {user}", "levelup_embed": "on",
            "card_bg": "ocean", "card_accent": "#00ff00", "card_show_messages": "on",
            "card_image": "https://exemple.fr/fond.png", "tab": "carte",
        })
        cfg = c.portal.call(c.core.modules["levels"].get_config)
        assert (cfg["xp_min"], cfg["xp_max"], cfg["cooldown"]) == (25, 40, 45)
        assert cfg["levelup_random"] and cfg["levelup_variants"] == ["Un {user}", "Deux"] and cfg["levelup_embed"]
        assert cfg["card"] == {"accent": "#00ff00", "background": "ocean", "image_url": "https://exemple.fr/fond.png",
                               "show_rank": False, "show_messages": True}
        # sans champs de carte : le thème est conservé
        c.post("/modules/levels/settings", data={"xp_min": "15", "xp_max": "25", "cooldown": "60"})
        cfg = c.portal.call(c.core.modules["levels"].get_config)
        assert cfg["card"]["background"] == "ocean" and cfg["xp_min"] == 15
        r = c.post("/modules/levels/settings", data={"card_bg": "nuit", "card_image": "http://non"})
        assert "https://" in r.text


def test_web_card_preview(client_factory):
    with client_factory(["levels"]) as c:
        r = c.get("/modules/levels/card-preview.png?accent=%23ff0000&bg=braise&rank=0&messages=1&image=")
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
        _png_ok(r.content)
        r = c.get("/modules/levels/card-preview.png")
        _png_ok(r.content)
        c.post("/logout")
        assert c.get("/modules/levels/card-preview.png", follow_redirects=False).status_code == 303


def test_web_export_csv(client_factory):
    with client_factory(["levels"]) as c:
        _seed(c, 3)
        r = c.get("/modules/levels/export.csv")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        assert "attachment" in r.headers["content-disposition"]
        lines = r.content.decode("utf-8-sig").strip().splitlines()
        assert lines[0] == "rang;id;pseudo;niveau;xp;messages;minutes_vocal"
        assert lines[1].startswith("1;3;Joueur3;") and len(lines) == 4


def test_web_search_and_edit_xp(client_factory):
    with client_factory(["levels"]) as c:
        module = _seed(c)
        r = c.get("/modules/levels?q=Joueur2")
        assert "Joueur2</span>" in r.text and "Joueur4</span>" not in r.text
        assert "Aucun résultat" in c.get("/modules/levels?q=zzz").text
        r = c.post("/modules/levels/member/2/xp", data={"action": "add", "amount": "100"})
        assert "XP de Joueur2 : 600 → 700" in r.text
        c.post("/modules/levels/member/2/xp", data={"action": "remove", "amount": "50"})
        assert c.portal.call(module.repo.get, 2)["xp"] == 650
        c.post("/modules/levels/member/2/xp", data={"action": "set", "amount": "1150"})
        row = c.portal.call(module.repo.get, 2)
        assert row["xp"] == 1150 and row["level"] == 5 and row["username"] == "Joueur2"
        events = c.portal.call(module.repo.recent_events)
        assert events and events[0]["new_level"] == 5
        assert "invalide" in c.post("/modules/levels/member/999/xp", data={"action": "add", "amount": "1"}).text
        assert "invalide" in c.post("/modules/levels/member/2/xp", data={"action": "x", "amount": "1"}).text


def test_web_boost(client_factory):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    with client_factory(["levels"]) as c:
        module = c.core.modules["levels"]
        until = (datetime.now(ZoneInfo("Europe/Paris")) + timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M")
        assert "Multiplicateur invalide" in c.post("/modules/levels/boost", data={"multiplier": "5", "until": until}).text
        assert "Date de fin invalide" in c.post("/modules/levels/boost", data={"multiplier": "2", "until": "2020-01-01T10:00"}).text
        r = c.post("/modules/levels/boost", data={"multiplier": "2", "until": until, "announce": "on"})
        assert "XP boostée ×2 lancée" in r.text and "Annonce non publiée" in r.text  # bot hors ligne
        cfg = c.portal.call(module.get_config)
        assert logic.boost_active(cfg, _time.time()) and cfg["boost"]["channel"] == logic.DEFAULT_BOOST_CHANNEL
        r = c.get("/modules/levels")
        assert "×2 en cours" in r.text and "Arrêter l'événement" in r.text
        c.post("/modules/levels/boost/stop")
        assert not logic.boost_active(c.portal.call(module.get_config), _time.time())


def test_web_reset_all_keeps_confirmation(client_factory):
    with client_factory(["levels"]) as c:
        module = _seed(c, 2)
        r = c.get("/modules/levels")
        assert 'action="/modules/levels/reset-all"' in r.text and "RESET" in r.text
        c.post("/modules/levels/reset-all", data={"confirm": "reset"})
        assert c.portal.call(module.repo.count) == 2


def test_public_page_showcase(client_factory):
    with client_factory(["levels"]) as c:
        assert "Le classement est vide" in c.get("/public/levels").text
        module = _seed(c, 30)
        c.post("/logout")
        r = c.get("/public/levels", follow_redirects=False)
        assert r.status_code == 200 and 'class="hero"' in r.text and "class=\"card lv-step p1" in r.text
        assert r.text.count("data-ticker") == 1  # un seul compteur animé, dans le héros
        assert "Joueur30" in r.text and "Page 1 / 2" in r.text
        for forbidden in ("Modifier l'XP", "Réinitialiser", "/modules/levels", "100000"):
            assert forbidden not in r.text
        assert "spotlight" not in r.text
        r = c.get("/public/levels?page=2")
        assert "Joueur1<" in r.text and "class=\"card lv-step" not in r.text


def test_web_save_unchanged(client_factory):
    """Enregistrer la page telle qu'elle est affichée ne change aucun réglage, même dans les blocs repliés."""
    from _forms import form_data
    with client_factory(["levels"]) as c:
        module = c.core.modules["levels"]
        url = "/modules/levels/settings"
        c.post(url, data=form_data(c.get("/modules/levels").text, url))
        cfg = c.portal.call(module.get_config)
        data = form_data(c.get("/modules/levels").text, url)
        assert c.post(url, data=data).status_code == 200
        assert c.portal.call(module.get_config) == cfg
        data.pop("voice_enabled")
        c.post(url, data=data)
        assert c.portal.call(module.get_config) == {**cfg, "voice_enabled": False}


def test_voice_time():
    from discordiabot.modules.levels.web import voice_time

    assert [voice_time(n) for n in (0, 45, 60, 1908)] == ["0 min", "45 min", "1 h 00", "31 h 48"]


def test_web_member_actions_return_to_ranking(client_factory):
    with client_factory(["levels"]) as c:
        _seed(c)
        for path in ("/modules/levels/member/2/xp", "/modules/levels/reset/2"):
            r = c.post(path, data={"action": "add", "amount": "1"}, follow_redirects=False)
            assert r.headers["location"].endswith("#classement")
