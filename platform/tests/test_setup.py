"""Page Configuration : contrôles, réglages de départ, rappel à l'accueil et erreur « redirect_uri » évitée."""
from __future__ import annotations

import dataclasses
import sqlite3
from types import SimpleNamespace

import discord
import pytest

from discordiabot import main
from discordiabot.web import setup
from tests._forms import form_data

GUILD = 800000000000002000
LOG_CHANNEL = 800000000000000107


def fake_bot(guild, redirects=None, app_id=123):
    async def application_info():
        return {} if redirects is None else {"redirect_uris": redirects}
    return SimpleNamespace(is_ready=lambda: True, get_guild=lambda i: guild, get_channel=lambda i: None, application_id=app_id,
                           http=SimpleNamespace(application_info=application_info), tree=SimpleNamespace(get_commands=lambda: []))


def fake_guild(perms: discord.Permissions, bot_position=3, write=True):
    def role(pos, default=False, managed=False):
        return SimpleNamespace(id=pos + 10, name=f"r{pos}", position=pos, managed=managed, is_default=lambda: default, permissions=perms,
                               color="#000000")
    roles = [role(0, default=True), role(1), role(2), role(bot_position, managed=True), role(8)]
    me = SimpleNamespace(guild_permissions=perms, top_role=roles[3])
    channel = SimpleNamespace(id=LOG_CHANNEL, name="journal", permissions_for=lambda m: discord.Permissions(
        view_channel=True, send_messages=write, embed_links=True))
    return SimpleNamespace(id=GUILD, name="Démo", me=me, roles=roles, owner_id=1, member_count=3, channels=[channel],
                           get_channel=lambda i: channel if i == LOG_CHANNEL else None)


ALL = discord.Permissions.all_channel() | discord.Permissions.general() | discord.Permissions.membership()


@pytest.fixture
def client(client_factory, monkeypatch):
    with client_factory(["logs", "levels", "welcome", "music"]) as c:
        monkeypatch.setattr(c.core, "text_channels", lambda: [{"id": str(LOG_CHANNEL), "name": "journal", "category": ""}])
        yield c


def configure(c, **changes):
    c.core.settings = dataclasses.replace(c.core.settings, **changes)


def rows(c, key):
    """États des contrôles d'une étape, dans l'ordre affiché."""
    html = c.get("/setup").text.split(f'id="{key}"')[1].split("</section>")[0]
    return [part.split('"')[0] for part in html.split('<span class="dot ')[1:]], html


# --- page et droits ---------------------------------------------------------------------------
def test_page_lists_steps_without_secret(client):
    configure(client, discord_client_id="123", discord_client_secret="tres-secret", token="jeton-secret")
    html = client.get("/setup").text
    for key in ("bot", "login", "basics", "extensions", "team"):
        assert f'id="{key}"' in html
    assert "tres-secret" not in html and "jeton-secret" not in html
    assert 'href="/setup"' in client.get("/").text


def test_page_reserved_to_managers(client, monkeypatch):
    from discordiabot.web import auth
    monkeypatch.setattr(auth, "is_manager", lambda user: False)

    async def allowed(core, user):
        return {"levels"}
    monkeypatch.setattr(auth, "allowed_modules", allowed)
    assert client.get("/setup").status_code == 403
    assert client.post("/setup/basics", data={"locale": "en"}).status_code == 403
    assert 'href="/setup"' not in client.get("/").text


def test_login_required(client):
    client.post("/logout")
    assert client.get("/setup", follow_redirects=False).headers["location"] == "/login"


# --- étape « bot » ----------------------------------------------------------------------------
@pytest.mark.parametrize("error, text", [("token", "refuse le jeton"), ("intents", "Server Members Intent"), ("", "pas connecté à Discord")])
def test_bot_failure_is_explained(client, error, text):
    configure(client, token="x")
    client.core.bot_error = error
    states, html = rows(client, "bot")
    assert states == ["error"] and text in html


def test_missing_token(client):
    assert "DISCORD_TOKEN est vide" in rows(client, "bot")[1]


def test_bot_absent_from_server_gets_invite_link(client):
    client.core.bot = fake_bot(None)
    states, html = rows(client, "bot")
    assert states == ["error"] and "oauth2/authorize?client_id=123" in html and f"guild_id={GUILD}" in html


def test_permissions_follow_active_modules(client):
    base = discord.Permissions(**{n: True for n in setup.BASE_PERMISSIONS})
    client.core.bot = fake_bot(fake_guild(base))
    assert rows(client, "bot")[0] == ["ok", "ok", "ok"]
    client.post("/modules/music/toggle")
    states, html = rows(client, "bot")
    assert states[1] == "warn" and "Parler (vocal)" in html and "Gérer les rôles" not in html
    client.core.bot = fake_bot(fake_guild(discord.Permissions(administrator=True)))
    assert rows(client, "bot")[0][1] == "ok"


def test_invite_link_keeps_current_permissions(client):
    client.core.bot = fake_bot(fake_guild(discord.Permissions(manage_guild=True)))
    url = setup.invite_url(client.core, ["send_messages"])
    value = discord.Permissions(int(url.split("permissions=")[1].split("&")[0]))
    assert value.manage_guild and value.send_messages and not value.administrator


def test_role_at_the_bottom(client):
    client.core.bot = fake_bot(fake_guild(ALL, bot_position=1))
    states, html = rows(client, "bot")
    assert states[2] == "warn" and "tout en bas" in html
    client.core.bot = fake_bot(fake_guild(ALL))
    assert "2 rôles sur 3" in rows(client, "bot")[1]


def test_module_permissions_exist_and_are_named():
    from discordiabot.core import discover_modules
    for cls in discover_modules():
        for name in cls.bot_permissions:
            assert name in discord.Permissions.VALID_FLAGS, (cls.name, name)
            assert name in setup.PERMISSION_LABELS, (cls.name, name)
    assert set(setup.BASE_PERMISSIONS) <= set(setup.PERMISSION_LABELS)


# --- étape « connexion » et redirect_uri ------------------------------------------------------
OAUTH = {"discord_client_id": "123", "discord_client_secret": "s"}


def go(c, path="/auth/discord"):
    return c.get(path, follow_redirects=False).headers["location"]


def test_default_public_url_is_explained_before_discord(client):
    configure(client, **OAUTH)  # PUBLIC_URL laissé à http://localhost:8790
    assert go(client) == "/login"
    client.post("/logout")
    assert go(client) == "/login"
    assert "PUBLIC_URL=http://testserver" in client.get("/login").text


def test_login_starts_from_public_url(client):
    configure(client, **OAUTH, public_url="http://autre.example:8790")
    assert go(client) == "http://autre.example:8790/auth/discord?suite=1"
    assert go(client, "/auth/discord?suite=1").startswith("https://discord.com/")  # jamais de boucle
    configure(client, public_url="http://testserver:80")
    assert go(client).startswith("https://discord.com/")


def test_undeclared_redirect_is_explained_before_discord(client):
    configure(client, **OAUTH, public_url="http://testserver")
    client.core.bot = fake_bot(None, ["https://ancien.example/auth/callback"])
    assert go(client) == "/login"
    client.post("/logout")
    go(client)
    assert "http://testserver/auth/callback" in client.get("/login").text


@pytest.mark.parametrize("redirects, app_id, state", [
    (["http://testserver/auth/callback"], 123, "ok"), (["http://x/auth/callback"], 123, "error"), ([], 123, "error"), (None, 123, "off"),
    (["http://x/auth/callback"], 999, "off")])
def test_redirect_row(client, redirects, app_id, state):
    configure(client, **OAUTH, public_url="http://testserver")
    client.core.bot = fake_bot(None, redirects, app_id)
    assert rows(client, "login")[0][2] == state
    if state == "off" or not redirects:  # doute : on laisse Discord répondre
        assert go(client).startswith("https://discord.com/")


def test_discord_silence_does_not_block(client):
    configure(client, **OAUTH, public_url="http://testserver")
    client.core.bot = fake_bot(None)

    async def down():
        raise OSError("coupé")
    client.core.bot.http.application_info = down
    assert go(client).startswith("https://discord.com/")


def test_unrecognised_proxy(client):
    configure(client, **OAUTH, public_url="https://testserver")
    states, html = rows(client, "login")
    assert states[1] == "warn" and "TRUSTED_PROXY=" in html


def test_weak_password(client):
    assert rows(client, "login")[0] == ["off", "warn"]
    configure(client, dashboard_password="un-long-mot-de-passe")
    assert rows(client, "login")[0] == ["off", "ok"]


# --- étape « langue et journal » --------------------------------------------------------------
def test_basics_saves_language_and_log(client):
    client.core.bot = fake_bot(fake_guild(ALL))
    client.post("/setup/basics", data={"locale": "fr", "log_channel": str(LOG_CHANNEL), "log_enabled": "on"})
    states, html = rows(client, "basics")
    assert states == ["ok"] and "#journal" in html
    before = client.get("/setup").text
    client.post("/setup/basics", data=form_data(before, "/setup/basics"))
    assert form_data(client.get("/setup").text, "/setup/basics") == form_data(before, "/setup/basics")
    client.core.bot = fake_bot(fake_guild(ALL, write=False))
    states, html = rows(client, "basics")
    assert states == ["error"] and "ne peut pas écrire" in html


@pytest.mark.parametrize("data, text", [
    ({"locale": "fr", "log_enabled": "on"}, "Choisissez un salon pour activer"), ({"locale": "xx"}, "Langue inconnue"),
    ({"locale": "fr", "log_channel": "42"}, "Salon inconnu"), ({"locale": "fr", "log_channel": "abc"}, "Salon inconnu")])
def test_basics_refuses_bad_values(client, data, text):
    assert text in client.post("/setup/basics", data=data).text
    assert rows(client, "basics")[0] == ["warn"]


def test_community_name_is_shown_and_optional(client):
    client.core.bot = fake_bot(fake_guild(ALL))
    client.post("/modules/levels/toggle")
    assert "<h1>Démo</h1>" in client.get("/public/levels").text
    html = client.post("/setup/basics", data={"locale": "fr", "community_name": "  Les\n<Renards>  "}).text
    assert 'value="Les &lt;Renards&gt;"' in html and "<Renards>" not in html
    for path in ("/", "/public/levels"):
        assert "Les &lt;Renards&gt;" in client.get(path).text
    client.post("/setup/basics", data={"locale": "fr"})  # champ absent : nom gardé
    assert client.core.community_name == "Les <Renards>"
    client.post("/setup/basics", data={"locale": "fr", "community_name": " "})
    assert client.core.community_name == "Démo"
    client.core.bot = None
    assert client.core.community_name == client.core.settings.brand_name


def test_community_name_length_and_other_errors(client):
    client.post("/setup/basics", data={"locale": "xx", "community_name": "Perdu"})
    assert client.core.custom_community_name == ""
    client.post("/setup/basics", data={"locale": "fr", "community_name": "é" * 200})
    assert client.core.community_name == "é" * 60


async def test_community_name_survives_restart(core):
    await core.set_community_name("Les Renards")
    assert await core.db.get_setting("community_name") == "Les Renards"


# --- rappel à l'accueil -----------------------------------------------------------------------
def test_home_reminder_until_dismissed(client):
    assert "Première configuration" in client.get("/").text
    client.post("/setup/done")
    assert "Première configuration" not in client.get("/").text
    assert "Ne plus me le rappeler" not in client.get("/setup").text


def test_complete_installation_is_never_reminded(client, tmp_path):
    configure(client, dashboard_password="un-long-mot-de-passe")
    client.core.bot = fake_bot(fake_guild(ALL))
    client.post("/setup/basics", data={"locale": "fr", "log_channel": str(LOG_CHANNEL), "log_enabled": "on"})
    assert "Première configuration" not in client.get("/").text
    client.core.bot = None  # panne plus tard : pas de retour du rappel
    assert "Première configuration" not in client.get("/").text
    con = sqlite3.connect(tmp_path / "web.db")
    assert con.execute("SELECT value FROM web_meta WHERE key = 'setup_done'").fetchone() == ("1",)
    con.close()


# --- démarrage refusé par Discord -------------------------------------------------------------
@pytest.mark.parametrize("exc, reason", [(discord.LoginFailure("non"), "token"), (discord.PrivilegedIntentsRequired(None), "intents")])
async def test_refused_start_keeps_dashboard_open(exc, reason):
    import asyncio
    closed = []

    async def start(token):
        raise exc

    async def close():
        closed.append(True)
    core = SimpleNamespace(bot=SimpleNamespace(start=start, close=close), bot_error="")
    task = asyncio.create_task(main.run_bot(core, "x"))
    await asyncio.sleep(0.01)
    assert core.bot_error == reason and closed and not task.done()
    task.cancel()


async def test_other_errors_still_stop_the_process():
    async def start(token):
        raise OSError("réseau")
    with pytest.raises(OSError):
        await main.run_bot(SimpleNamespace(bot=SimpleNamespace(start=start), bot_error=""), "x")
