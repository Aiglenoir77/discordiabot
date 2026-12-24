"""Tests de la page Membres (/members), des actions kick/ban et de l'option PRESENCE_INTENT."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
from fastapi.testclient import TestClient

from discordiabot import demo
from discordiabot.config import load_settings
from discordiabot.core import Core, RBot, discover_modules
from discordiabot.db import Database
from discordiabot.web import auth
from discordiabot.web.app import create_app
from tests.conftest import make_settings


def _guild_with_members(*, bot_kick=True, bot_ban=True, bot_admin=False, presence=False):
    state = MagicMock()
    state.self_id = 900
    state.user = SimpleNamespace(id=900)
    state.member_cache_flags = discord.MemberCacheFlags.all()
    state.cache_guild_expressions = False
    state.shard_count = None
    state.store_user = lambda data, **_: discord.User(state=state, data=data)

    perms_bot = 0
    if bot_admin:
        perms_bot |= 0x8
    if bot_kick:
        perms_bot |= 0x2
    if bot_ban:
        perms_bot |= 0x4

    roles = [
        {"id": "800000000000002000", "name": "@everyone", "position": 0, "permissions": "0"},
        {"id": "10", "name": "Membre", "position": 1, "permissions": "0"},
        {"id": "20", "name": "Modérateur", "position": 3, "permissions": "0"},
        {"id": "30", "name": "Admin", "position": 5, "permissions": "8"},
        {"id": "40", "name": "DiscordiaBot", "position": 4, "permissions": str(perms_bot)},
    ]
    for r in roles:
        r.update(hoist=True, managed=False, mentionable=False, color=0,
                 colors={"primary_color": 0, "secondary_color": None, "tertiary_color": None}, flags=0)

    chans = [
        {"id": "501", "type": 2, "name": "Vocal Chill", "position": 0, "permission_overwrites": [],
         "nsfw": False, "bitrate": 64000, "user_limit": 0},
    ]
    members = [
        {"user": {"id": "101", "username": "owner", "discriminator": "0", "global_name": "Chef", "avatar": None},
         "roles": ["30"], "joined_at": "2026-01-01T10:00:00+00:00", "flags": 0, "deaf": False, "mute": False},
        {"user": {"id": "102", "username": "modo", "discriminator": "0", "global_name": "Modo", "avatar": None},
         "roles": ["20"], "joined_at": "2026-01-02T10:00:00+00:00", "flags": 0, "deaf": False, "mute": False},
        {"user": {"id": "103", "username": "alice", "discriminator": "0", "global_name": "Alice", "avatar": None},
         "roles": ["10"], "joined_at": "2026-01-03T10:00:00+00:00", "flags": 0, "deaf": False, "mute": False},
        {"user": {"id": "104", "username": "bob", "discriminator": "0", "global_name": "Bob", "avatar": None},
         "roles": ["10"], "joined_at": "2026-01-04T10:00:00+00:00", "flags": 0, "deaf": False, "mute": False,
         "communication_disabled_until": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()},
        {"user": {"id": "105", "username": "admin2", "discriminator": "0", "global_name": "AdminBis", "avatar": None},
         "roles": ["30"], "joined_at": "2026-01-05T10:00:00+00:00", "flags": 0, "deaf": False, "mute": False},
        {"user": {"id": "900", "username": "rbot", "discriminator": "0", "global_name": "DiscordiaBot", "avatar": None, "bot": True},
         "roles": ["40"], "joined_at": "2026-01-01T10:00:00+00:00", "flags": 0, "deaf": False, "mute": False},
    ]
    presences = []
    if presence:
        presences = [
            {"user": {"id": "103"}, "status": "online", "activities": [], "client_status": {"desktop": "online"}},
            {"user": {"id": "104"}, "status": "dnd", "activities": [], "client_status": {"desktop": "dnd"}},
        ]
    guild = discord.Guild(state=state, data={
        "id": "800000000000002000", "name": "Guilde Test", "member_count": len(members),
        "roles": roles, "channels": chans, "members": members, "owner_id": "101",
        "voice_states": [
            {"channel_id": "501", "user_id": "103", "session_id": "s1", "deaf": False, "mute": False,
             "self_deaf": False, "self_mute": False, "suppress": False},
        ],
        "presences": presences,
    })
    voice_chan = guild.get_channel(501)
    alice = guild.get_member(103)
    assert alice.voice and alice.voice.channel == voice_chan
    return guild


def _build_app(tmp_path, *, guild=None, presence=False):
    s = make_settings(tmp_path)
    if presence:
        s = s.__class__(**{**s.__dict__, "presence_intent": True})
    classes = [cls for cls in discover_modules() if cls.name in ("moderation", "logs")]
    c = Core(s, Database(tmp_path / "members.db"))
    asyncio.run(c.start(classes, with_bot=False))
    asyncio.run(c.db.set_module_enabled("moderation", True))
    asyncio.run(c.db.close())
    c.db = Database(tmp_path / "members.db")
    if guild is not None:
        c.bot = SimpleNamespace(
            is_ready=lambda: True, is_closed=lambda: False,
            get_guild=lambda _i: guild, get_channel=guild.get_channel,
            user=guild.me,
        )
    app = create_app(c)

    @app.on_event("startup")
    async def _connect():
        await c.db.connect()

    @app.on_event("shutdown")
    async def _close():
        await c.db.close()

    return c, app


def test_presence_intent_setting_and_bot_intents(tmp_path, monkeypatch):
    monkeypatch.setenv("GUILD_ID", "800000000000002000")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("PRESENCE_INTENT", raising=False)
    s_off = load_settings()
    assert s_off.presence_intent is False
    c_off = Core(s_off, Database(tmp_path / "a.db"))
    assert RBot(c_off).intents.presences is False

    monkeypatch.setenv("PRESENCE_INTENT", "1")
    s_on = load_settings()
    assert s_on.presence_intent is True
    c_on = Core(s_on, Database(tmp_path / "b.db"))
    assert RBot(c_on).intents.presences is True


def test_members_requires_login_and_permissions(tmp_path, monkeypatch):
    guild = _guild_with_members()
    c, app = _build_app(tmp_path, guild=guild)
    with TestClient(app) as client:
        assert client.get("/members", follow_redirects=False).status_code == 303
        client.post("/login", data={"password": "test"}, follow_redirects=False)

        # Utilisateur non modérateur (aucun droit moderation) -> 403
        monkeypatch.setattr(auth, "current_user", AsyncMock(return_value={
            "method": "discord", "user_id": "103", "username": "Alice",
            "roles": ["10"], "is_owner": False, "is_admin": False,
        }))
        monkeypatch.setattr(auth, "allowed_modules", AsyncMock(return_value={"logs"}))
        assert client.get("/members").status_code == 403
        assert client.post("/members/104/kick").status_code == 403
        assert client.post("/members/104/ban").status_code == 403

        # Modérateur avec module moderation -> 200 + lien dans la barre et /search.json
        monkeypatch.setattr(auth, "current_user", AsyncMock(return_value={
            "method": "discord", "user_id": "102", "username": "Modo",
            "roles": ["20"], "is_owner": False, "is_admin": False,
        }))
        monkeypatch.setattr(auth, "allowed_modules", AsyncMock(return_value={"moderation"}))
        r = client.get("/members")
        assert r.status_code == 200
        assert 'href="/members"' in r.text
        assert "Alice" in r.text and "Bob" in r.text
        urls = {item["url"] for item in client.get("/search.json").json()}
        assert "/members" in urls


def test_members_disconnected_and_filters(tmp_path):
    _c_off, app_off = _build_app(tmp_path / "off", guild=None)
    with TestClient(app_off) as client:
        client.post("/login", data={"password": "test"}, follow_redirects=False)
        r = client.get("/members")
        assert r.status_code == 200 and "Bot hors ligne" in r.text

    guild = _guild_with_members(presence=True)
    _c, app = _build_app(tmp_path / "on", guild=guild, presence=True)
    with TestClient(app) as client:
        client.post("/login", data={"password": "test"}, follow_redirects=False)
        assert "En ligne" in client.get("/members?statut=online").text
        r_voice = client.get("/members?statut=voice")
        assert "Alice" in r_voice.text and "Bob" not in r_voice.text
        r_to = client.get("/members?statut=timeout")
        assert "Bob" in r_to.text and "Alice" not in r_to.text
        r_bots = client.get("/members?statut=bots")
        assert "DiscordiaBot" in r_bots.text and "Alice" not in r_bots.text
        r_q = client.get("/members?q=104")
        assert "Bob" in r_q.text and "Alice" not in r_q.text
        r_role = client.get("/members?role=20")
        assert "Modo" in r_role.text and "Alice" not in r_role.text


def test_members_kick_and_ban_guards_and_execution(tmp_path, monkeypatch):
    guild = _guild_with_members()
    c, app = _build_app(tmp_path, guild=guild)
    alice = guild.get_member(103)
    bob = guild.get_member(104)
    kick_mock = AsyncMock()
    send_mock = AsyncMock()
    ban_mock = AsyncMock()
    monkeypatch.setattr(discord.Member, "kick", kick_mock)
    monkeypatch.setattr(discord.Member, "send", send_mock)
    monkeypatch.setattr(discord.Guild, "ban", ban_mock)
    c.emit_log = AsyncMock()

    with TestClient(app) as client:
        client.post("/login", data={"password": "test"}, follow_redirects=False)
        # Modérateur connecté (position 3 < AdminBis position 5, mais > Alice position 1)
        monkeypatch.setattr(auth, "current_user", AsyncMock(return_value={
            "method": "discord", "user_id": "102", "username": "Modo",
            "roles": ["20"], "is_owner": False, "is_admin": False,
        }))
        monkeypatch.setattr(auth, "allowed_modules", AsyncMock(return_value={"moderation"}))

        # Cibles interdites : soi-même, propriétaire, bot, rôle supérieur, id invalide, absent
        for target_id in ("102", "101", "900", "105", "abc", "999999"):
            r = client.post(f"/members/{target_id}/kick", data={"reason": "test"})
            assert r.status_code == 200
        assert kick_mock.await_count == 0

        # Kick valide sur Alice avec MP et redirection sûre (open redirect ignoré)
        r_kick = client.post(
            "/members/103/kick",
            data={"reason": "Spam", "send_dm": "1", "next": "https://evil.example"},
            follow_redirects=False,
        )
        assert r_kick.status_code == 303 and r_kick.headers["location"] == "/members"
        send_mock.assert_awaited_once()
        kick_mock.assert_awaited_once()
        assert "Spam" in kick_mock.call_args.kwargs["reason"]
        assert c.emit_log.await_count == 1

        # Ban valide sur Bob avec suppression de 3 jours de messages
        r_ban = client.post(
            "/members/104/ban",
            data={"reason": "Insultes", "delete_days": "3", "next": "/members?q=bob"},
            follow_redirects=False,
        )
        assert r_ban.status_code == 303 and r_ban.headers["location"] == "/members?q=bob"
        ban_mock.assert_awaited_once()
        assert ban_mock.call_args.args[0] == bob
        assert ban_mock.call_args.kwargs["delete_message_seconds"] == 3 * 86400

    async def _check_db():
        await c.db.connect()
        rows = await c.db.fetchall("SELECT user_id, action, source, reason FROM moderation_infractions ORDER BY id")
        audits = await c.db.fetchall("SELECT action, details FROM dashboard_audit ORDER BY id")
        await c.db.close()
        return [dict(r) for r in rows], [dict(a) for a in audits]

    inf_rows, audit_rows = asyncio.run(_check_db())
    assert [(r["user_id"], r["action"], r["source"], r["reason"]) for r in inf_rows] == [
        ("103", "kick", "web", "Spam"),
        ("104", "ban", "web", "Insultes"),
    ]
    assert any(a["action"] == "member_kick" for a in audit_rows)
    assert any(a["action"] == "member_ban" for a in audit_rows)


def test_members_blocks_when_bot_lacks_discord_permission(tmp_path, monkeypatch):
    guild = _guild_with_members(bot_kick=False, bot_ban=False)
    _c, app = _build_app(tmp_path, guild=guild)
    kick_mock = AsyncMock()
    ban_mock = AsyncMock()
    monkeypatch.setattr(discord.Member, "kick", kick_mock)
    monkeypatch.setattr(discord.Guild, "ban", ban_mock)
    with TestClient(app) as client:
        client.post("/login", data={"password": "test"}, follow_redirects=False)
        r1 = client.post("/members/103/kick", data={"reason": "x"})
        r2 = client.post("/members/103/ban", data={"reason": "x"})
        assert "permission Discord" in r1.text and "permission Discord" in r2.text
        assert kick_mock.await_count == 0 and ban_mock.await_count == 0
