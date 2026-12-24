"""Tests du module Anniversaires (sans Discord)."""
from __future__ import annotations

from datetime import date, datetime, time, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import discord
import pytest
from discord import app_commands

from discordiabot.modules.birthdays import logic
from discordiabot.modules.birthdays.cog import BirthdaysCog

PARIS = ZoneInfo("Europe/Paris")
TODAY = date(2026, 11, 30)


def paris(y, mo, d, h=0, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=PARIS).astimezone(timezone.utc)


# --- logique pure -----------------------------------------------------------------------------
def test_validate_ok_and_errors():
    assert logic.validate_birthday(15, 3, None, TODAY) == []
    assert logic.validate_birthday(15, 3, 1990, TODAY) == []
    assert logic.validate_birthday(31, 4, None, TODAY)  # 31 avril
    assert logic.validate_birthday(32, 1, None, TODAY)
    assert logic.validate_birthday(1, 13, None, TODAY)
    assert logic.validate_birthday(0, 1, None, TODAY)
    assert logic.validate_birthday("x", 1, None, TODAY)


def test_validate_feb29_and_years():
    assert logic.validate_birthday(29, 2, None, TODAY) == []
    assert logic.validate_birthday(29, 2, 2000, TODAY) == []
    assert "29 février" in logic.validate_birthday(29, 2, 2001, TODAY)[0]
    assert logic.validate_birthday(30, 2, None, TODAY)
    assert logic.validate_birthday(1, 1, 1899, TODAY)
    assert logic.validate_birthday(1, 1, 1900, TODAY) == []
    assert logic.validate_birthday(1, 1, 2013, TODAY) == []  # 2026 - 13
    assert logic.validate_birthday(1, 1, 2014, TODAY)
    assert logic.validate_birthday(1, 1, "", TODAY) == []


def test_compute_age():
    assert logic.compute_age(30, 11, 1990, TODAY) == 36
    assert logic.compute_age(1, 12, 1990, TODAY) == 35
    assert logic.compute_age(1, 1, None, TODAY) is None
    # 29/02 : l'âge augmente le 28/02 des années non bissextiles
    assert logic.compute_age(29, 2, 2000, date(2027, 2, 27)) == 26
    assert logic.compute_age(29, 2, 2000, date(2027, 2, 28)) == 27
    assert logic.compute_age(29, 2, 2000, date(2028, 2, 28)) == 27
    assert logic.compute_age(29, 2, 2000, date(2028, 2, 29)) == 28


def test_is_birthday_today_feb29():
    assert logic.is_birthday_today(30, 11, TODAY)
    assert not logic.is_birthday_today(29, 11, TODAY)
    assert logic.is_birthday_today(29, 2, date(2027, 2, 28))
    assert not logic.is_birthday_today(28, 2, date(2027, 2, 27))
    assert logic.is_birthday_today(28, 2, date(2027, 2, 28))
    assert not logic.is_birthday_today(29, 2, date(2028, 2, 28))
    assert logic.is_birthday_today(29, 2, date(2028, 2, 29))


def test_upcoming_wraps_year():
    rows = [
        {"user_id": 1, "username": "Jan", "day": 5, "month": 1, "year": 2000},
        {"user_id": 2, "username": "Dec", "day": 25, "month": 12, "year": None},
        {"user_id": 3, "username": "Today", "day": 30, "month": 11, "year": 1990},
        {"user_id": 4, "username": "Past", "day": 1, "month": 11, "year": None},
        {"user_id": 5, "username": "Leap", "day": 29, "month": 2, "year": 2004},
    ]
    out = logic.upcoming(rows, TODAY, 10)
    assert [r["username"] for r in out] == ["Today", "Dec", "Jan", "Leap", "Past"]
    assert out[0]["days_until"] == 0 and out[0]["age_next"] == 36
    assert out[2]["next_date"] == date(2027, 1, 5) and out[2]["age_next"] == 27
    assert out[3]["next_date"] == date(2027, 2, 28)
    assert out[4]["next_date"] == date(2027, 11, 1) and out[4]["age_next"] is None
    assert len(logic.upcoming(rows, TODAY, 2)) == 2


def test_should_announce():
    t = time(9, 0)
    assert not logic.should_announce(datetime(2026, 11, 30, 8, 59), t, False)
    assert logic.should_announce(datetime(2026, 11, 30, 9, 0), t, False)
    assert logic.should_announce(datetime(2026, 11, 30, 23, 30), "09:00", False)  # rattrapage
    assert not logic.should_announce(datetime(2026, 11, 30, 10, 0), t, True)
    assert logic.should_announce(datetime(2026, 11, 30, 9, 0), "nimporte", False)  # repli 09:00


def test_templates_and_config():
    cfg = {"message_template": "{user} a {age} ans sur {server}", "message_template_no_age": "Bravo {username} {x}",
           "show_age": True}
    vals = {"user": "<@1>", "username": "Ray", "server": "RF"}
    assert logic.announcement_text(cfg, vals, 30) == "<@1> a 30 ans sur RF"
    assert logic.announcement_text(cfg, vals, None) == "Bravo Ray {x}"
    assert logic.announcement_text({**cfg, "show_age": False}, vals, 30) == "Bravo Ray {x}"
    assert logic.format_date(1, 3) == "1er mars" and logic.format_date(15, 8, 1990) == "15 août 1990"
    data, errors = logic.validate_config({"announce_time": "8:05", "channel_id": "123", "message_template": "a",
                                          "message_template_no_age": "b", "embed_color": "#ff00aa",
                                          "show_age": "on"})
    assert errors == [] and data["announce_time"] == "08:05" and data["embed_color"] == "#FF00AA"
    assert data["show_age"] and not data["dm_enabled"]
    _, errors = logic.validate_config({"announce_time": "25:00", "channel_id": "abc", "message_template": ""})
    assert len(errors) == 3


# --- boucle avec horloge simulée -----------------------------------------------------------------
class FakeMember:
    def __init__(self, uid, name="Membre"):
        self.id = uid
        self.name = self.display_name = name
        self.mention = f"<@{uid}>"
        self.bot = False
        self.roles = []
        self.guild = None
        self.display_avatar = SimpleNamespace(url="https://cdn/avatar.png")
        self.send = AsyncMock()

        async def add_roles(role, reason=None):
            self.roles.append(role)

        async def remove_roles(role, reason=None):
            self.roles.remove(role)

        self.add_roles = AsyncMock(side_effect=add_roles)
        self.remove_roles = AsyncMock(side_effect=remove_roles)


def setup_guild(core, members, role=None):
    channel = MagicMock()
    channel.send = AsyncMock()
    guild = SimpleNamespace(id=core.settings.guild_id, name="Example Guild", members=list(members))
    guild.get_member = lambda uid: next((m for m in guild.members if m.id == uid), None)
    guild.get_role = lambda rid: role if role is not None and role.id == rid else None
    for m in members:
        m.guild = guild
    bot = MagicMock()
    bot.is_ready.return_value = True
    bot.get_guild.return_value = guild
    bot.get_channel.return_value = channel
    core.bot = bot
    core.emit_log = AsyncMock()
    return guild, channel


@pytest.mark.asyncio
async def test_tick_announces_once_and_removes_role(core):
    m = core.modules["birthdays"]
    await core.db.set_module_enabled("birthdays", True)
    role = SimpleNamespace(id=555, name="🎂 Anniversaire")
    alice, bob, gone = FakeMember(1, "Alice"), FakeMember(2, "Bob"), FakeMember(3, "Parti")
    guild, channel = setup_guild(core, [alice, bob], role)
    await m.update_config(channel_id="800000000000003002", role_id="555", dm_enabled=True)
    await m.repo.upsert(1, "Alice", 30, 11, 1990)
    await m.repo.upsert(2, "Bob", 30, 11, None)
    await m.repo.upsert(3, "Parti", 30, 11, None)  # a quitté le serveur
    await m.repo.upsert(4, "Autre", 1, 12, None)

    assert await m.tick(paris(2026, 11, 30, 8, 59)) == 0
    assert channel.send.await_count == 0
    assert await m.tick(paris(2026, 11, 30, 9, 0)) == 2
    assert channel.send.await_count == 2
    first = channel.send.await_args_list[0].kwargs
    assert first["content"] == "<@1>" and "36 ans" in first["embed"].description
    second = channel.send.await_args_list[1].kwargs["embed"].description
    assert "ans" not in second.split("!")[0] and "Example Guild" in second
    assert role in alice.roles and role in bob.roles
    alice.send.assert_awaited()
    core.emit_log.assert_awaited()
    assert core.emit_log.await_args.args[1] == "birthdays"
    # pas de double annonce le même jour
    assert await m.tick(paris(2026, 11, 30, 9, 1)) == 0
    assert await m.tick(paris(2026, 11, 30, 18, 0)) == 0
    assert channel.send.await_count == 2
    assert await m.repo.get(3) is not None  # date conservée
    # le lendemain : rôle retiré avant l'heure d'annonce
    assert await m.tick(paris(2026, 12, 1, 0, 1)) == 0
    assert role not in alice.roles and role not in bob.roles
    assert await m.tick(paris(2026, 12, 1, 9, 0)) == 0  # membre 4 absent du serveur
    hist = await m.repo.history()
    assert {h["user_id"] for h in hist} == {1, 2} and all(h["role_removed"] for h in hist)


@pytest.mark.asyncio
async def test_tick_catch_up_and_feb29(core):
    m = core.modules["birthdays"]
    await core.db.set_module_enabled("birthdays", True)
    await m.update_config(channel_id="800000000000003002")
    leap = FakeMember(7, "Bissextile")
    _, channel = setup_guild(core, [leap])
    await m.update_config(embed_enabled=False)
    await m.repo.upsert(7, "Bissextile", 29, 2, 2000)
    # 2027 non bissextile : annoncé le 28/02, rattrapage à 15 h (bot hors ligne à 9 h)
    assert await m.tick(paris(2027, 2, 27, 15, 0)) == 0
    assert await m.tick(paris(2027, 2, 28, 15, 0)) == 1
    assert "27 ans" in channel.send.await_args.kwargs["content"]
    assert await m.tick(paris(2027, 3, 1, 9, 0)) == 0


@pytest.mark.asyncio
async def test_tick_offline_or_disabled(core):
    m = core.modules["birthdays"]
    await m.repo.upsert(1, "A", 30, 11, None)
    assert await m.tick(paris(2026, 11, 30, 10, 0)) == 0  # hors ligne
    a = FakeMember(1)
    _, channel = setup_guild(core, [a])
    assert await m.tick(paris(2026, 11, 30, 10, 0)) == 0  # module désactivé
    channel.send.assert_not_awaited()


@pytest.mark.asyncio
async def test_tick_send_error_is_recorded(core):
    m = core.modules["birthdays"]
    await core.db.set_module_enabled("birthdays", True)
    a = FakeMember(1)
    _, channel = setup_guild(core, [a])
    channel.send.side_effect = discord.Forbidden(MagicMock(status=403), "non")
    await m.repo.upsert(1, "A", 30, 11, None)
    assert await m.tick(paris(2026, 11, 30, 10, 0)) == 1
    assert (await m.repo.history())[0]["status"].startswith("erreur")
    assert await m.tick(paris(2026, 11, 30, 10, 1)) == 0  # pas de rafale de réessais


@pytest.mark.asyncio
async def test_announce_now(core):
    m = core.modules["birthdays"]
    ok, text = await m.announce_now()
    assert not ok and "hors ligne" in text
    a = FakeMember(1)
    _, channel = setup_guild(core, [a])
    await m.update_config(channel_id="800000000000003002")
    today = m.today()
    await m.repo.upsert(1, "A", today.day, today.month, None)
    ok, text = await m.announce_now()
    assert ok and "1 anniversaire" in text
    ok, text = await m.announce_now()
    assert ok and "Aucun" in text
    ok, _ = await m.announce_now(force=True)
    assert ok and channel.send.await_count == 2


# --- commandes ---------------------------------------------------------------------------------
def interaction(user, guild=None):
    response = SimpleNamespace(send_message=AsyncMock(), is_done=MagicMock(return_value=False))
    return SimpleNamespace(user=user, guild=guild, response=response, followup=SimpleNamespace(send=AsyncMock()))


def last(inter):
    call = inter.response.send_message.await_args
    return call.args[0] if call.args else call.kwargs.get("embed").description, call.kwargs


MARS = app_commands.Choice(name="mars", value=3)


@pytest.mark.asyncio
async def test_commands(core):
    m = core.modules["birthdays"]
    cog = BirthdaysCog(m)
    core.emit_log = AsyncMock()
    user = FakeMember(10, "Ray")
    user.guild_permissions = SimpleNamespace(manage_guild=False)

    inter = interaction(user)
    await cog.definir.callback(cog, inter, 15, MARS, 1990)
    assert "désactivé" in last(inter)[0]

    await core.db.set_module_enabled("birthdays", True)
    inter = interaction(user)
    await cog.definir.callback(cog, inter, 31, app_commands.Choice(name="avril", value=4), None)
    text, kw = last(inter)
    assert text.startswith("❌") and kw["ephemeral"]
    inter = interaction(user)
    await cog.definir.callback(cog, inter, 15, MARS, 2020)
    assert "année" in last(inter)[0]
    inter = interaction(user)
    await cog.definir.callback(cog, inter, 15, MARS, 1990)
    text, kw = last(inter)
    assert "15 mars 1990" in text and kw["ephemeral"]
    row = await m.repo.get(10)
    assert (row["day"], row["month"], row["year"], row["username"]) == (15, 3, 1990, "Ray")

    inter = interaction(user)
    await cog.voir.callback(cog, inter, None)
    text, _ = last(inter)
    assert "15 mars" in text and "ans)" in text
    await m.update_config(show_age=False)
    inter = interaction(user)
    await cog.voir.callback(cog, inter, None)
    assert "ans)" not in last(inter)[0]

    other = FakeMember(20, "Autre")
    inter = interaction(user)
    await cog.voir.callback(cog, inter, other)
    assert "n'a pas enregistré" in last(inter)[0]

    # admin-définir : permission requise
    inter = interaction(user)
    await cog.admin_definir.callback(cog, inter, other, 1, MARS, None)
    assert "Gérer le serveur" in last(inter)[0]
    assert await m.repo.get(20) is None
    user.guild_permissions = SimpleNamespace(manage_guild=True)
    inter = interaction(user)
    await cog.admin_definir.callback(cog, inter, other, 1, MARS, None)
    assert "1er mars" in last(inter)[0]
    assert (await m.repo.get(20))["month"] == 3
    core.emit_log.assert_awaited()

    guild = SimpleNamespace(get_member=lambda uid: user if uid == 10 else None)
    inter = interaction(user, guild)
    await cog.prochains.callback(cog, inter)
    text, _ = last(inter)
    assert "<@10>" in text and "<@20>" not in text  # membre absent filtré

    inter = interaction(user)
    await cog.supprimer.callback(cog, inter)
    assert "effacée" in last(inter)[0] and last(inter)[1]["ephemeral"]
    inter = interaction(user)
    await cog.supprimer.callback(cog, inter)
    assert "n'avais pas" in last(inter)[0]


# --- pages web ---------------------------------------------------------------------------------
def test_web_pages(client_factory):
    with client_factory(["birthdays"]) as c:
        r = c.get("/modules/birthdays")
        assert r.status_code == 200 and "Anniversaires" in r.text and "Annoncer aujourd'hui maintenant" in r.text

        r = c.post("/modules/birthdays/save", data={"user_id": "123456789012345678", "username": "Raymond",
                                                    "day": "29", "month": "2", "year": ""}, follow_redirects=True)
        assert "Raymond" in r.text and "29 février" in r.text
        r = c.post("/modules/birthdays/save", data={"user_id": "123456789012345678", "day": "29", "month": "2",
                                                    "year": "2001"}, follow_redirects=True)
        assert "n&#39;existe pas" in r.text or "n'existe pas" in r.text
        r = c.post("/modules/birthdays/save", data={"user_id": "", "day": "1", "month": "1"}, follow_redirects=True)
        assert "identifiant Discord valide" in r.text

        r = c.get("/modules/birthdays?edit=123456789012345678")
        assert "Modifier un anniversaire" in r.text
        r = c.post("/modules/birthdays/save", data={"user_id": "123456789012345678", "day": "3", "month": "4",
                                                    "year": "1985"}, follow_redirects=True)
        assert "3 avril 1985" in r.text and "Raymond" in r.text

        r = c.post("/modules/birthdays/config", data={
            "channel_id": "800000000000003002", "announce_time": "10:30", "message_template": "Bravo {user} {age}",
            "message_template_no_age": "Bravo {user}", "embed_color": "#123456", "role_id": "42",
        }, follow_redirects=True)
        assert "Réglages enregistrés" in r.text and "10:30" in r.text
        r = c.post("/modules/birthdays/config", data={"announce_time": "99:99"}, follow_redirects=True)
        assert "Heure d" in r.text

        r = c.post("/modules/birthdays/announce", follow_redirects=True)
        assert "hors ligne" in r.text

        r = c.post("/modules/birthdays/123456789012345678/delete", follow_redirects=True)
        assert "supprimé" in r.text
        r = c.post("/modules/birthdays/123456789012345678/delete", follow_redirects=True)
        assert "introuvable" in r.text


def test_web_connected_member_select(client_factory):
    with client_factory(["birthdays"]) as c:
        alice = FakeMember(111111111111111111, "Alice")
        guild, _ = setup_guild(c.core, [alice])
        guild.channels, guild.roles = [], []
        r = c.get("/modules/birthdays")
        assert r.status_code == 200 and 'name="member_id"' in r.text and "Alice" in r.text
        r = c.post("/modules/birthdays/save", data={"member_id": str(alice.id), "day": "30", "month": "11"},
                   follow_redirects=True)
        assert "Anniversaire de Alice enregistré" in r.text and "aujourd" in r.text
        r = c.post("/modules/birthdays/announce", follow_redirects=True)
        assert "annoncé" in r.text or "Aucun" in r.text
