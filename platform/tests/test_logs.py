"""Tests du module logs (sans Discord)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from discordiabot.modules.logs import DEFAULT_IGNORED
from discordiabot.modules.logs import embeds as E
from discordiabot.modules.logs.cog import LogsCog
from discordiabot.modules.logs.web import parse_ids

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def user(uid=111111111111111111, name="alice", bot=False, **kw):
    return SimpleNamespace(id=uid, name=name, mention=f"<@{uid}>", bot=bot,
                           display_avatar=SimpleNamespace(url="https://cdn.example/a.png"), **kw)


def chan(cid=222222222222222222, name="général", **kw):
    return SimpleNamespace(id=cid, name=name, mention=f"<#{cid}>", **kw)


def role(rid, name):
    return SimpleNamespace(id=rid, name=name, mention=f"<@&{rid}>", is_default=lambda: False,
                           colour=discord.Colour(0xFF0000))


# --- embeds -------------------------------------------------------------------------
def test_truncate():
    assert E.truncate("abc", 5) == "abc"
    out = E.truncate("x" * 5000, 4096)
    assert len(out) == 4096 and out.endswith("…")
    assert E.truncate(None, 3) == ""


def test_message_delete_embed_truncates_long_content():
    msg = SimpleNamespace(id=42, author=user(), channel=chan(), content="a" * 6000,
                          attachments=[SimpleNamespace(filename="x.png", url="https://cdn/x.png")],
                          created_at=NOW)
    e = E.build_message_delete_embed(msg)
    assert e.colour == E.RED
    assert len(e.description) <= 4096 and e.description.endswith("…")
    assert "<#222222222222222222>" in e.description
    assert e.author.name == "alice" and e.author.icon_url == "https://cdn.example/a.png"
    assert any("x.png" in f.value for f in e.fields)
    assert all(len(f.value) <= 1024 for f in e.fields)
    assert len(e) <= 6000


def test_message_delete_empty_content():
    msg = SimpleNamespace(id=1, author=user(), channel=chan(), content="", attachments=[], created_at=NOW)
    assert "aucun texte" in E.build_message_delete_embed(msg).description


def test_message_edit_embed():
    after = SimpleNamespace(id=7, author=user(), channel=chan(), content="nouveau " + "b" * 2000,
                            jump_url="https://discord.com/channels/1/2/7")
    e = E.build_message_edit_embed("ancien", after)
    assert e.colour == E.ORANGE
    assert "https://discord.com/channels/1/2/7" in e.description
    fields = {f.name: f.value for f in e.fields}
    assert fields["Avant"] == "ancien"
    assert len(fields["Après"]) <= 1024
    # contenu identique (embed qui se charge) → rien
    assert E.build_message_edit_embed("pareil", SimpleNamespace(content="pareil")) is None


def test_member_join_and_leave():
    m = user(created_at=NOW - timedelta(days=2))
    e = E.build_member_join_embed(m, 17, now=NOW)
    assert e.colour == E.GREEN and "111111111111111111" in e.footer.text
    assert any("moins de 7 jours" in f.value for f in e.fields)
    m2 = user(joined_at=NOW - timedelta(days=100), roles=[role(1, "Membre"), role(2, "VIP")])
    e2 = E.build_member_leave_embed(m2, 16)
    assert e2.colour == E.RED
    assert "<@&1>" in {f.name: f.value for f in e2.fields}["Rôles"]


def test_member_update():
    m = user()
    assert E.build_member_update_embed(m, "a", "a") is None
    e = E.build_member_update_embed(m, None, "Ali")
    assert e.title == "✏️ Pseudo modifié"
    e = E.build_member_update_embed(m, None, None, [role(5, "VIP")], [role(6, "Invité")])
    fields = {f.name: f.value for f in e.fields}
    assert fields["➕ Rôles ajoutés"] == "<@&5>" and fields["➖ Rôles retirés"] == "<@&6>"


def test_voice_embed():
    m, a, b = user(), chan(1, "Vocal 1"), chan(2, "Vocal 2")
    assert E.build_voice_embed(m, None, a).colour == E.GREEN
    assert E.build_voice_embed(m, a, None).colour == E.RED
    assert E.build_voice_embed(m, a, b).colour == E.ORANGE
    assert E.build_voice_embed(m, a, a) is None


def test_channel_role_ban_invite_embeds():
    c = chan(type=discord.ChannelType.voice, category=SimpleNamespace(name="Stats"))
    e = E.build_channel_embed(c, True)
    assert e.colour == E.GREEN and {f.name: f.value for f in e.fields}["Type"] == "Vocal"
    assert E.build_channel_embed(c, False).colour == E.RED
    assert E.build_role_embed(role(9, "VIP"), False).colour == E.RED
    b = E.build_ban_embed(user(), True, user(3, "modo"), "spam")
    assert b.colour == E.RED and {f.name: f.value for f in b.fields}["Raison"] == "spam"
    inv = SimpleNamespace(inviter=user(), channel=chan(), code="abc", max_uses=0, max_age=86400,
                          temporary=False, url="https://discord.gg/abc")
    e = E.build_invite_embed(inv)
    assert e.colour == E.BLUE and "abc" in e.description


# --- send_log, catégories, historique ---------------------------------------------
@pytest.fixture
def fake_channel(core):
    ch = SimpleNamespace(send=AsyncMock())
    core.channel = lambda cid: ch if str(cid) == "1500000000000012865" else None
    return ch


@pytest.mark.asyncio
async def test_defaults(core):
    cfg = await core.modules["logs"].settings()
    assert cfg["channel_id"] == ""
    assert all(cfg["events"].values()) and "moderation" in cfg["events"]
    assert cfg["ignored_channels"] == DEFAULT_IGNORED and cfg["ignore_bots"] is True


@pytest.mark.asyncio
async def test_send_log_sends_and_records(core, fake_channel):
    logs = core.modules["logs"]
    await logs.update_config(channel_id="1500000000000012865")
    embed = discord.Embed(title="Avertissement", description="alice a été averti")
    assert embed.timestamp is None
    await logs.send_log(embed, "moderation")
    fake_channel.send.assert_awaited_once()
    sent = fake_channel.send.call_args.kwargs["embed"]
    assert sent.timestamp is not None
    rows = await logs.recent()
    assert rows[0]["category"] == "moderation" and "Avertissement" in rows[0]["summary"]


@pytest.mark.asyncio
async def test_emit_log_through_core(core, fake_channel):
    await core.db.set_module_enabled("logs", True)
    await core.modules["logs"].update_config(channel_id="1500000000000012865")
    await core.emit_log(discord.Embed(title="x"), "welcome")
    fake_channel.send.assert_awaited_once()
    await core.db.set_module_enabled("logs", False)
    await core.emit_log(discord.Embed(title="y"), "welcome")
    assert fake_channel.send.await_count == 1


@pytest.mark.asyncio
async def test_disabled_category_and_unknown_category(core, fake_channel):
    logs = core.modules["logs"]
    await logs.update_config(channel_id="1500000000000012865")
    cfg = await logs.settings()
    cfg["events"]["rules"] = False
    await logs.set_config(cfg)
    await logs.send_log(discord.Embed(title="règlement"), "rules")
    fake_channel.send.assert_not_awaited()
    assert await logs.recent() == []
    await logs.send_log(discord.Embed(title="inconnu"), "nouvelle_categorie")
    fake_channel.send.assert_awaited_once()


@pytest.mark.asyncio
async def test_recorded_even_if_discord_fails(core):
    logs = core.modules["logs"]
    ch = SimpleNamespace(send=AsyncMock(side_effect=discord.HTTPException(SimpleNamespace(status=403, reason="x"), "non")))
    core.channel = lambda cid: ch
    await logs.send_log(discord.Embed(title="échec"), "general")  # ne lève pas
    assert len(await logs.recent()) == 1
    core.channel = lambda cid: None  # bot hors ligne
    assert await logs.dispatch(discord.Embed(title="horsligne"), "general") is False
    assert len(await logs.recent()) == 2


@pytest.mark.asyncio
async def test_purge_and_filter(core):
    logs = core.modules["logs"]
    await core.db.execute("INSERT INTO logs_entries(ts, category, event, summary) VALUES "
                          "(datetime('now','-40 days'), 'ban', 'ban', 'vieux')")
    await logs.record("voice", "voice", "récent")
    await logs.record("ban", "unban", "récent")
    assert await logs.purge_old(force=True) == 1
    rows = await logs.recent("ban")
    assert [r["summary"] for r in rows] == ["récent"]


# --- cog : filtres ------------------------------------------------------------------
@pytest.mark.asyncio
async def test_cog_filters(core, fake_channel):
    logs = core.modules["logs"]
    await core.db.set_module_enabled("logs", True)
    await logs.update_config(channel_id="1500000000000012865", ignored_channels=["1500000000000001000"])
    cog = LogsCog(logs)
    guild = SimpleNamespace(id=core.settings.guild_id, member_count=10)

    def msg(channel_id, author, before="a", after="b"):
        return (SimpleNamespace(content=before),
                SimpleNamespace(id=1, guild=guild, channel=chan(channel_id), author=author, content=after,
                                jump_url="u"))

    # salon de logs lui-même → ignoré
    await cog.on_message_edit(*msg(1500000000000012865, user()))
    # salon ignoré → ignoré
    await cog.on_message_edit(*msg(1500000000000001000, user()))
    # bot → ignoré
    await cog.on_message_edit(*msg(5, user(bot=True)))
    # contenu identique → ignoré
    await cog.on_message_edit(*msg(5, user(), "même", "même"))
    # autre serveur → ignoré
    other = SimpleNamespace(content="a"), SimpleNamespace(guild=SimpleNamespace(id=1), channel=chan(5),
                                                          author=user(), content="b")
    await cog.on_message_edit(*other)
    fake_channel.send.assert_not_awaited()
    # cas normal
    await cog.on_message_edit(*msg(5, user()))
    fake_channel.send.assert_awaited_once()
    rows = await logs.recent()
    assert rows[0]["event"] == "message_edit" and rows[0]["channel_id"] == "5"


@pytest.mark.asyncio
async def test_cog_never_raises(core):
    await core.db.set_module_enabled("logs", True)
    cog = LogsCog(core.modules["logs"])
    await cog.on_member_join(SimpleNamespace())  # objet incomplet : l'exception est captée


@pytest.mark.asyncio
async def test_cog_inactive_module(core, fake_channel):
    cog = LogsCog(core.modules["logs"])  # module désactivé par défaut
    m = user(created_at=NOW, guild=SimpleNamespace(id=core.settings.guild_id, member_count=3))
    await cog.on_member_join(m)
    fake_channel.send.assert_not_awaited()


# --- web ----------------------------------------------------------------------------
@pytest.fixture
def logs_client(tmp_path):
    """Client web limité au module logs (indépendant de l'état des autres modules)."""
    import asyncio

    from fastapi.testclient import TestClient

    from discordiabot.core import Core
    from discordiabot.db import Database
    from discordiabot.modules.logs import LogsModule
    from discordiabot.web.app import create_app
    from tests.conftest import make_settings

    c = Core(make_settings(tmp_path), Database(tmp_path / "logs.db"))
    asyncio.run(c.start([LogsModule], with_bot=False))
    asyncio.run(c.db.close())
    c.db = Database(tmp_path / "logs.db")
    app = create_app(c)

    @app.on_event("startup")
    async def _connect():
        await c.db.connect()

    @app.on_event("shutdown")
    async def _close():
        await c.db.close()

    with TestClient(app) as tc:
        assert tc.post("/login", data={"password": "test"}, follow_redirects=False).status_code == 303
        tc.core = c
        yield tc


def test_parse_ids():
    assert parse_ids("1500000000000001000, abc\n800000000000004003") == ["1500000000000001000", "800000000000004003"]


def test_web_page_and_save(logs_client):
    client = logs_client
    r = client.get("/modules/logs")
    assert r.status_code == 200 and "Journal (logs)" in r.text and "Envoyer un log de test" in r.text
    data = {
        "channel_id": "1500000000000012865",
        "event_member_join": "on", "event_moderation": "on",
        "ignored_extra": "1500000000000001000\n123456789012345678",
        "retention_days": "14",
    }
    r = client.post("/modules/logs", data=data, follow_redirects=False)
    assert r.status_code == 303
    logs = client.core.modules["logs"]
    cfg = client.portal.call(logs.settings)
    assert cfg["events"]["member_join"] and cfg["events"]["moderation"]
    assert not cfg["events"]["voice"] and not cfg["events"]["general"]
    assert cfg["ignored_channels"] == ["1500000000000001000", "123456789012345678"]
    assert cfg["ignore_bots"] is False and cfg["retention_days"] == 14
    assert "enregistrés" in client.get("/modules/logs").text


def test_web_test_button_and_filter(logs_client):
    client = logs_client
    r = client.post("/modules/logs/test", follow_redirects=False)
    assert r.status_code == 303
    page = client.get("/modules/logs").text
    assert "hors ligne" in page and "Log de test" in page
    r = client.get("/modules/logs?category=ban")
    assert r.status_code == 200 and "Aucun événement dans cette catégorie" in r.text
    r = client.get("/modules/logs?category=general")
    assert "Log de test" in r.text


# --- page : recherche, noms, jours ---------------------------------------------------
class _Guild:
    def get_member(self, i):
        return SimpleNamespace(display_name="Alice") if i == 111111111111111111 else None

    def get_channel_or_thread(self, i):
        return SimpleNamespace(name="général") if i == 222222222222222222 else None

    def get_role(self, i):
        return SimpleNamespace(name="Modo") if i == 333333333333333333 else None


def test_readable_summary():
    from discordiabot.modules.logs.web import readable

    text = "**<@111111111111111111>** a écrit dans <#222222222222222222> (`<@&333333333333333333>`), <@444444444444444444>"
    assert readable(text, _Guild()) == "@Alice a écrit dans #général (@Modo), 444444444444444444"
    assert readable("**<@111111111111111111>** parti", None) == "111111111111111111 parti"
    assert readable(None, None) == ""


def test_day_label():
    from datetime import date

    from discordiabot.modules.logs.web import _day_label

    today = date(2026, 12, 23)
    assert _day_label(today, today) == "Aujourd'hui" and _day_label(date(2026, 12, 22), today) == "Hier"
    assert _day_label(date(2026, 12, 1), today) == "mardi 1 décembre 2026"


def _fill(client, rows):
    async def go():
        for summary, uid in rows:
            await client.core.db.execute(
                "INSERT INTO logs_entries (category, summary, user_id) VALUES (?, ?, ?)", ("ban", summary, uid))
    client.portal.call(go)


def test_web_search_literal_and_by_id(logs_client):
    _fill(logs_client, [("remise de 100%", "1"), ("remise de 100 points", "2"), ("autre_chose", "3"), ("autreXchose", "4")])
    page = logs_client.get("/modules/logs", params={"q": "100%"}).text       # % et _ ne sont pas des jokers
    assert "remise de 100%" in page and "100 points" not in page
    page = logs_client.get("/modules/logs", params={"q": "autre_"}).text
    assert "autre_chose" in page and "autreXchose" not in page
    page = logs_client.get("/modules/logs", params={"q": "2"}).text          # id exact d'un membre
    assert "100 points" in page and "autre_chose" not in page
    assert "Aucun événement pour ces critères" in logs_client.get("/modules/logs?q=introuvable").text


def test_web_pager_keeps_criteria(logs_client):
    _fill(logs_client, [(f"evt-{i:03d}!", "1") for i in range(120)])
    first = logs_client.get("/modules/logs?category=ban&q=evt").text
    assert "evt-119!" in first and "evt-069!" not in first and "Page 1 / 3" in first
    assert "page=2&amp;category=ban&amp;q=evt#evenements" in first
    last = logs_client.get("/modules/logs?category=ban&q=evt&page=99").text   # page trop loin : la dernière
    assert "evt-000!" in last and "Page 3 / 3" in last and "Page suivante" not in last
    assert logs_client.get("/modules/logs?category=inconnue").status_code == 200


def test_web_returns_to_settings_tab(logs_client):
    for path in ("/modules/logs", "/modules/logs/test"):
        r = logs_client.post(path, data={}, follow_redirects=False)
        assert r.headers["location"] == "/modules/logs#reglages"
