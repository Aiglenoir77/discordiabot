"""Tests du module giveaways (sans Discord)."""
from __future__ import annotations

import json
import random
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from discordiabot.modules.giveaways import logic
from discordiabot.modules.giveaways.views import JOIN_TEMPLATE, LEAVE_TEMPLATE, build_embed, build_view, join_custom_id

UTC = timezone.utc
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


# --- tirage ----------------------------------------------------------------------------------------
def test_pick_no_duplicates_and_count():
    entries = [(str(i), 1) for i in range(20)]
    winners = logic.pick_winners(entries, 5, random.Random(1))
    assert len(winners) == 5 and len(set(winners)) == 5
    assert set(winners) <= {e[0] for e in entries}


def test_pick_count_greater_than_participants():
    winners = logic.pick_winners([("a", 1), ("b", 3)], 10, random.Random(2))
    assert sorted(winners) == ["a", "b"]
    assert logic.pick_winners([], 3, random.Random(0)) == []


def test_pick_duplicate_entries_and_exclude():
    winners = logic.pick_winners([("a", 1), ("a", 1), ("b", 1), ("c", 1)], 3, random.Random(3), exclude=["c"])
    assert sorted(winners) == ["a", "b"]


def test_pick_is_fair():
    rng = random.Random(42)
    entries = [(u, 1) for u in "abcd"]
    counts = Counter(logic.pick_winners(entries, 1, rng)[0] for _ in range(8000))
    for u in "abcd":
        assert 1800 < counts[u] < 2200, counts


def test_pick_weights():
    rng = random.Random(7)
    entries = [("booster", 2), ("normal", 1)]
    counts = Counter(logic.pick_winners(entries, 1, rng)[0] for _ in range(6000))
    ratio = counts["booster"] / counts["normal"]
    assert 1.8 < ratio < 2.2, counts


def test_pick_zero_weight_ignored():
    assert logic.pick_winners([("a", 0), ("b", 1)], 2, random.Random(0)) == ["b"]


def test_entry_weight():
    assert logic.entry_weight([1, 2], []) == 1
    assert logic.entry_weight([1, 2, 3], ["2", "3", "9"]) == 3
    assert logic.entry_weight(["5"], [5, 5]) == 2


# --- éligibilité -----------------------------------------------------------------------------------
def test_eligibility_role():
    ok, msg = logic.check_eligibility(member_role_ids=[1], required_role_id="2", required_role_name="VIP")
    assert not ok and "VIP" in msg
    assert logic.check_eligibility(member_role_ids=[1, 2], required_role_id="2") == (True, "")


def test_eligibility_level():
    ok, msg = logic.check_eligibility(member_role_ids=[], min_level=5, member_level=3)
    assert not ok and "niveau **5**" in msg
    assert logic.check_eligibility(member_role_ids=[], min_level=5, member_level=5)[0]
    # module Niveaux absent : condition ignorée
    assert logic.check_eligibility(member_role_ids=[], min_level=5, member_level=None)[0]


def test_eligibility_account_age():
    young = NOW - timedelta(days=2)
    ok, msg = logic.check_eligibility(member_role_ids=[], min_account_age_days=7, account_created_at=young, now=NOW)
    assert not ok and "7 jours" in msg
    old = NOW - timedelta(days=30)
    assert logic.check_eligibility(member_role_ids=[], min_account_age_days=7, account_created_at=old, now=NOW)[0]


# --- dates et formulaires --------------------------------------------------------------------------
def test_parse_end_duration_and_date():
    assert logic.parse_end("1h30m", None, NOW, "Europe/Paris") == NOW + timedelta(minutes=90)
    # 14:00 à Paris (UTC+1 en décembre) = 13:00 UTC
    assert logic.parse_end("", "2026-12-01T14:00", NOW, "Europe/Paris") == datetime(2026, 12, 1, 13, 0, tzinfo=UTC)
    with pytest.raises(logic.DurationError):
        logic.parse_end("", "2026-11-01T14:00", NOW, "Europe/Paris")
    with pytest.raises(logic.DurationError):
        logic.parse_end("", "", NOW, "Europe/Paris")
    with pytest.raises(logic.DurationError):
        logic.parse_end("100d", "", NOW, "Europe/Paris")
    with pytest.raises(logic.DurationError):
        logic.parse_end("abc", "", NOW, "Europe/Paris")


def test_validate_form():
    data, errors = logic.validate_form({"prize": "Nitro", "channel_id": "123", "winners_count": "2",
                                        "bonus_role_ids": "5 6 x"})
    assert errors == [] and data["winners_count"] == 2 and data["bonus_role_ids"] == ["5", "6"]
    _, errors = logic.validate_form({"prize": "", "channel_id": "", "winners_count": "0"})
    assert len(errors) == 3


def test_announce_texts():
    assert "personne n'a participé" in logic.announce_text("Nitro", [])
    assert "<@1>" in logic.announce_text("Nitro", ["1"]) and "Tu remportes" in logic.announce_text("Nitro", ["1"])
    assert "Vous remportez" in logic.announce_text("Nitro", ["1", "2"])
    assert "nouveau gagnant" in logic.announce_text("Nitro", ["1"], reroll=True)


# --- composants ------------------------------------------------------------------------------------
def test_dynamic_item_regex():
    assert re.fullmatch(JOIN_TEMPLATE, join_custom_id(42))["id"] == "42"
    assert re.fullmatch(JOIN_TEMPLATE, "rbot:gw:abc") is None
    assert re.fullmatch(LEAVE_TEMPLATE, "rbot:gwleave:7")["id"] == "7"
    assert re.fullmatch(JOIN_TEMPLATE, "rbot:gwleave:7") is None


def test_embed_and_view():
    gw = {"id": 3, "prize": "Nitro", "description": "Bonne chance", "winners_count": 2, "host_id": "9",
          "ends_at_utc": "2026-12-02T12:00:00+00:00", "status": "running", "required_role_id": "5",
          "min_level": 3, "min_account_age_days": 7, "bonus_role_ids": '["6"]', "winners": "[]"}
    e = build_embed(gw, 12)
    fields = {f.name: f.value for f in e.fields}
    assert fields["Participants"] == "12" and "<t:" in fields["Fin"] and "<@&6>" in fields["Conditions"]
    assert "Niveau minimum" not in build_embed(gw, 0, levels_available=False).fields[-1].value
    view = build_view(gw)
    assert view.children[0].custom_id == "rbot:gw:3" and not view.children[0].item.disabled
    ended = {**gw, "status": "ended", "winners": '["1", "2"]', "ended_at_utc": "2026-12-02T12:00:00+00:00"}
    e = build_embed(ended, 12)
    assert "terminé" in e.title and "<@1>, <@2>" in e.fields[0].value
    assert build_view(ended).children[0].item.disabled


# --- module, avec faux salons ----------------------------------------------------------------------
class FakeMessage:
    def __init__(self):
        self.edit = AsyncMock()
        self.delete = AsyncMock()


class FakeChannel:
    def __init__(self, cid=555):
        self.id = cid
        self.sent: list[tuple[tuple, dict]] = []
        self.partial = FakeMessage()

    async def send(self, *args, **kwargs):
        self.sent.append((args, kwargs))
        return SimpleNamespace(id=1000 + len(self.sent))

    def get_partial_message(self, mid):
        return self.partial


def fake_bot(core, channel):
    bot = MagicMock()
    bot.is_ready.return_value = True
    bot.get_channel.return_value = channel
    bot.fetch_channel = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), "inconnu"))
    core.bot = bot
    return bot


async def _start(m, ends=None, **extra):
    data = {"prize": "Nitro", "description": "", "winners_count": 1, "channel_id": "555", "required_role_id": "",
            "min_level": 0, "min_account_age_days": 0, "bonus_role_ids": [], **extra}
    return await m.start(data, ends or datetime.now(UTC) + timedelta(hours=1), host_id=9)


def fake_interaction(user_id=1, roles=(), created=None, bot=False):
    member = MagicMock(spec=discord.Member)
    member.id = user_id
    member.bot = bot
    member.roles = [SimpleNamespace(id=r) for r in roles]
    member.created_at = created or datetime(2020, 1, 1, tzinfo=UTC)
    inter = MagicMock()
    inter.user = member
    inter.guild = MagicMock()
    inter.guild.get_role.return_value = SimpleNamespace(name="VIP")
    inter.response.is_done.return_value = False
    inter.response.send_message = AsyncMock()
    inter.response.edit_message = AsyncMock()
    inter.followup.send = AsyncMock()
    return inter


@pytest.fixture
async def gwm(core):
    m = core.modules["giveaways"]
    await core.db.set_module_enabled("giveaways", True)
    m.refresh_delay = 0
    m.rng = random.Random(0)
    return m


@pytest.mark.asyncio
async def test_start_requires_bot(gwm):
    from discordiabot.modules.giveaways import GiveawayError

    with pytest.raises(GiveawayError):
        await _start(gwm)


@pytest.mark.asyncio
async def test_join_leave_and_conditions(gwm, core):
    ch = FakeChannel()
    fake_bot(core, ch)
    gw = await _start(gwm, required_role_id="7", bonus_role_ids=["8"], min_account_age_days=3)
    assert gw["message_id"] == "1001" and gw["host_id"] == "9"
    gid = gw["id"]

    inter = fake_interaction(1, roles=[])
    await gwm.handle_join(inter, gid)
    assert "VIP" in inter.response.send_message.call_args.args[0]

    inter = fake_interaction(1, roles=[7], created=datetime.now(UTC) - timedelta(days=1))
    await gwm.handle_join(inter, gid)
    assert "au moins **3 jours**" in inter.response.send_message.call_args.args[0]

    inter = fake_interaction(1, roles=[7, 8])
    await gwm.handle_join(inter, gid)
    assert "2 entrées" in inter.response.send_message.call_args.args[0]
    entries = await gwm.repo.entries(gid)
    assert [(e["user_id"], e["weight"]) for e in entries] == [("1", 2)]

    # reclic : proposition de retrait avec bouton
    inter = fake_interaction(1, roles=[7, 8])
    await gwm.handle_join(inter, gid)
    kwargs = inter.response.send_message.call_args.kwargs
    assert kwargs["ephemeral"] and kwargs["view"].children[0].custom_id == f"rbot:gwleave:{gid}"

    inter = fake_interaction(1)
    await gwm.handle_leave(inter, gid)
    assert "ne participes plus" in inter.response.edit_message.call_args.kwargs["content"]
    assert await gwm.repo.count(gid) == 0

    # anti-rebond : le message est réédité après le délai
    import asyncio
    await asyncio.sleep(0.01)
    assert ch.partial.edit.await_count >= 1


@pytest.mark.asyncio
async def test_join_level_condition(gwm, core):
    fake_bot(core, FakeChannel())
    gw = await _start(gwm, min_level=5)
    await core.db.execute("INSERT INTO levels_members(user_id, level) VALUES ('1', 2)")
    inter = fake_interaction(1)
    await gwm.handle_join(inter, gw["id"])
    assert "niveau **5**" in inter.response.send_message.call_args.args[0]
    await core.db.execute("UPDATE levels_members SET level = 6 WHERE user_id = '1'")
    inter = fake_interaction(1)
    await gwm.handle_join(inter, gw["id"])
    assert "Participation enregistrée" in inter.response.send_message.call_args.args[0]


@pytest.mark.asyncio
async def test_join_when_disabled_or_ended(gwm, core):
    fake_bot(core, FakeChannel())
    gw = await _start(gwm)
    await core.db.set_module_enabled("giveaways", False)
    inter = fake_interaction()
    await gwm.handle_join(inter, gw["id"])
    assert "désactivés" in inter.response.send_message.call_args.args[0]
    await core.db.set_module_enabled("giveaways", True)
    await gwm.cancel(gw["id"])
    inter = fake_interaction()
    await gwm.handle_join(inter, gw["id"])
    assert "terminé" in inter.response.send_message.call_args.args[0]


@pytest.mark.asyncio
async def test_tick_ends_due_giveaways(gwm, core):
    ch = FakeChannel()
    fake_bot(core, ch)
    log_calls = []
    core.emit_log = AsyncMock(side_effect=lambda e, c="general": log_calls.append((e.title, c)))
    real_now = datetime.now(UTC)
    gw = await _start(gwm, ends=real_now + timedelta(minutes=5), winners_count=2)
    other = await _start(gwm, ends=real_now + timedelta(days=1))
    for uid in (1, 2, 3):
        await gwm.repo.add_entry(gw["id"], uid)

    assert await gwm.tick(real_now) == 0
    assert await gwm.tick(real_now + timedelta(minutes=6)) == 1
    row = await gwm.repo.get(gw["id"])
    winners = json.loads(row["winners"])
    assert row["status"] == "ended" and len(winners) == 2 and len(set(winners)) == 2
    args, kwargs = ch.sent[-1]
    assert "Félicitations" in args[0]
    assert {u.id for u in kwargs["allowed_mentions"].users} == {int(w) for w in winners}
    assert kwargs["allowed_mentions"].everyone is False and kwargs["allowed_mentions"].roles is False
    assert ch.partial.edit.await_count >= 1
    assert ("🏆 Giveaway terminé", "giveaways") in log_calls
    assert (await gwm.repo.get(other["id"]))["status"] == "running"
    # déjà terminé : rien à refaire
    assert await gwm.tick(real_now + timedelta(minutes=7)) == 0

    # relance : nouveau gagnant différent des précédents
    ok, _, new = await gwm.reroll(gw["id"], 1)
    assert ok and len(new) == 1 and new[0] not in winners
    ok, msg, _ = await gwm.reroll(gw["id"], 1)
    assert not ok and "Plus aucun participant" in msg


@pytest.mark.asyncio
async def test_end_without_participants(gwm, core):
    ch = FakeChannel()
    fake_bot(core, ch)
    gw = await _start(gwm)
    ok, msg = await gwm.end(gw["id"])
    assert ok and "aucun participant" in msg
    assert "personne n'a participé" in ch.sent[-1][0][0]
    ok, _ = await gwm.end(gw["id"])
    assert not ok


@pytest.mark.asyncio
async def test_tick_offline_or_disabled(gwm, core):
    assert await gwm.tick() == 0  # pas de bot
    fake_bot(core, FakeChannel())
    gw = await _start(gwm, ends=datetime.now(UTC) + timedelta(minutes=1))
    await core.db.set_module_enabled("giveaways", False)
    assert await gwm.tick(datetime.now(UTC) + timedelta(hours=1)) == 0
    assert (await gwm.repo.get(gw["id"]))["status"] == "running"


# --- web -------------------------------------------------------------------------------------------
def test_web_pages(client_factory):
    with client_factory(["giveaways"]) as c:
        r = c.get("/modules/giveaways")
        assert r.status_code == 200 and "Nouveau giveaway" in r.text
        # bot hors ligne : création refusée avec message
        r = c.post("/modules/giveaways/create", data={"prize": "Nitro", "channel_id": "555", "duration": "1h"})
        assert r.status_code == 422 and "hors ligne" in r.text
        r = c.post("/modules/giveaways/create", data={"prize": "", "channel_id": "", "duration": "zz"})
        assert r.status_code == 422 and "Le prix est obligatoire" in r.text and "Durée invalide" in r.text
        r = c.post("/modules/giveaways/config", data={"default_channel_id": "123"}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].endswith("#reglages")
        assert c.get("/modules/giveaways/999", follow_redirects=False).status_code == 303


def test_web_detail_and_actions(client_factory):
    with client_factory(["giveaways"]) as c:
        core = c.core
        m = core.modules["giveaways"]

        async def seed():
            gid = await m.repo.create({"prize": "Jeu Steam", "channel_id": "555", "winners_count": 1,
                                       "ends_at_utc": "2030-01-01T00:00:00+00:00", "bonus_role_ids": []})
            await m.repo.add_entry(gid, 11, 2)
            await m.repo.add_entry(gid, 12, 1)
            return gid

        gid = c.portal.call(seed)
        r = c.get(f"/modules/giveaways/{gid}")
        assert r.status_code == 200 and "Participants (2)" in r.text and "Utilisateur 11" in r.text
        assert "Jeu Steam" in c.get("/modules/giveaways").text
        # terminer hors ligne : refus
        r = c.post(f"/modules/giveaways/{gid}/end")
        assert "hors ligne" in r.text
        r = c.post(f"/modules/giveaways/{gid}/delete")
        assert "Termine ou annule" in r.text
        r = c.post(f"/modules/giveaways/{gid}/cancel")
        assert "annulé" in r.text
        r = c.post(f"/modules/giveaways/{gid}/delete")
        assert "supprimé" in r.text
        assert c.portal.call(m.repo.get, gid) is None
