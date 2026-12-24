"""Connexion Discord (OAuth2 simulé, sans réseau), droits par module et journal d'audit."""
from __future__ import annotations

import base64
import dataclasses
import json
import sqlite3
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

from discordiabot.web import auth

GUILD_OWNER = "100"
ADMIN_ROLE = "900"
MOD_ROLE = "1500000000000006000"

USERS = {
    "owner": ({"id": GUILD_OWNER, "username": "boss", "global_name": "Boss", "avatar": None}, {"roles": []}),
    "admin": ({"id": "200", "username": "adm", "global_name": "Admin Bob", "avatar": "abc"}, {"roles": [ADMIN_ROLE]}),
    "mod": ({"id": "300", "username": "modo", "global_name": "Modo Max", "avatar": None}, {"roles": [MOD_ROLE]}),
    "nobody": ({"id": "400", "username": "lambda", "global_name": "Lambda", "avatar": None}, {"roles": ["1"]}),
    "outsider": ({"id": "500", "username": "out", "global_name": "Out", "avatar": None}, None),
    "solo": ({"id": "600", "username": "solo", "global_name": "Solo", "avatar": None}, {"roles": []}),
}


class FakeOAuth:
    """Remplace les appels HTTP à Discord : le « code » désigne l'utilisateur simulé."""

    def __init__(self):
        self.calls = []

    def authorize_url(self, state):
        return "https://discord.com/oauth2/authorize?state=" + state

    async def exchange_code(self, code):
        self.calls.append(("exchange", code))
        if code not in USERS:
            raise auth.OAuthError("Discord a refusé le code de connexion (HTTP 400).")
        return "jeton-" + code

    async def fetch_user(self, token):
        return USERS[token.removeprefix("jeton-")][0]

    async def fetch_member(self, token, guild_id):
        return USERS[token.removeprefix("jeton-")][1]


#: modules stables utilisés ici (les modules en cours d'écriture par ailleurs n'interfèrent pas)
NAMES = ["moderation", "automod", "logs", "tickets", "giveaways", "polls", "levels", "welcome", "rules"]


@pytest.fixture
def web(client_factory, tmp_path, monkeypatch):
    """Client déconnecté, OAuth configuré et simulé ; propriétaire et rôle admin connus (dernier état)."""
    monkeypatch.setattr(auth, "PRESET_ROLE_ID", MOD_ROLE)
    with client_factory(NAMES) as client:
        yield from _prepare(client, tmp_path)


def _prepare(client, tmp_path):
    core = client.core
    core.settings = dataclasses.replace(core.settings, discord_client_id="123", discord_client_secret="s3cret",
                                        public_url="http://testserver")
    client.app.state.oauth = FakeOAuth()
    con = sqlite3.connect(tmp_path / "web.db")
    con.execute("INSERT OR IGNORE INTO web_permissions(kind, target_id, label, modules) VALUES ('role', ?, ?, ?)",
                (MOD_ROLE, auth.PRESET_LABEL, json.dumps(auth.PRESET_MODULES)))
    con.execute("INSERT OR REPLACE INTO web_meta(key, value) VALUES ('guild_facts', ?)",
                (json.dumps({"owner_id": GUILD_OWNER, "admin_roles": [ADMIN_ROLE]}),))
    con.commit()
    con.close()
    client.post("/logout")
    client.db_path = tmp_path / "web.db"
    yield client


def discord_login(c, who):
    r = c.get("/auth/discord", follow_redirects=False)
    assert r.status_code == 303
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    return c.get(f"/auth/callback?code={who}&state={state}", follow_redirects=False)


def logged_in(c) -> bool:
    return c.get("/", follow_redirects=False).status_code != 303


def session_data(c) -> dict:
    raw = c.cookies.get("discordiabot_session")
    payload = raw.split(".")[0]
    return json.loads(base64.b64decode(payload + "=" * (-len(payload) % 4)))


def audit_rows(c):
    con = sqlite3.connect(c.db_path)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute("SELECT * FROM dashboard_audit ORDER BY id")]
    con.close()
    return rows


# --- page de connexion -------------------------------------------------------------------
@pytest.fixture
def client(client_factory):
    with client_factory(NAMES) as c:
        yield c


def test_login_page_without_oauth_shows_password_only(client):
    client.post("/logout")
    html = client.get("/login").text
    assert "/auth/discord" not in html and 'name="password"' in html
    r = client.get("/auth/discord", follow_redirects=False)
    assert r.headers["location"] == "/login"


def test_login_page_with_oauth(web):
    html = web.get("/login").text
    assert "Se connecter avec Discord" in html and "mot de passe de secours" in html


def test_authorize_url_and_redirect_uri():
    o = auth.DiscordOAuth("123", "x", "http://192.0.2.10:8790/auth/callback")
    q = parse_qs(urlparse(o.authorize_url("abc")).query)
    assert q["scope"] == ["identify guilds.members.read"] and q["state"] == ["abc"]
    assert q["redirect_uri"] == ["http://192.0.2.10:8790/auth/callback"] and q["response_type"] == ["code"]


# --- flux OAuth ---------------------------------------------------------------------------
def test_invalid_state_refused(web):
    web.get("/auth/discord", follow_redirects=False)
    r = web.get("/auth/callback?code=owner&state=pirate", follow_redirects=False)
    assert r.headers["location"] == "/login"
    assert not logged_in(web)
    assert "expiré ou invalide" in web.get("/login").text
    assert web.app.state.oauth.calls == []  # code jamais échangé


def test_state_is_single_use(web):
    r = web.get("/auth/discord", follow_redirects=False)
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    web.get(f"/auth/callback?code=owner&state={state}")
    web.post("/logout")
    r = web.get(f"/auth/callback?code=owner&state={state}", follow_redirects=False)
    assert not logged_in(web)


def test_cancel_on_discord(web):
    web.get("/auth/discord", follow_redirects=False)
    r = web.get("/auth/callback?error=access_denied&state=x", follow_redirects=False)
    assert r.headers["location"] == "/login"
    assert "Connexion annulée sur Discord" in web.get("/login").text


def test_non_member_refused(web):
    discord_login(web, "outsider")
    assert not logged_in(web)
    assert "pas membre du serveur" in web.get("/login").text


def test_owner_and_admin_get_everything(web):
    for who in ("owner", "admin"):
        r = discord_login(web, who)
        assert r.headers["location"] == "/"
        assert web.get("/access").status_code == 200
        for name in web.core.modules:
            assert web.get(f"/modules/{name}").status_code == 200, name
        web.post("/logout")


def test_moderator_limited_to_preset(web):
    discord_login(web, "mod")
    allowed = set(auth.PRESET_MODULES) & set(web.core.modules)
    assert allowed
    for name in web.core.modules:
        code = web.get(f"/modules/{name}").status_code
        assert code == (200 if name in allowed else 403), name
    assert web.post("/modules/levels/toggle", follow_redirects=False).status_code == 403
    assert web.post("/modules/moderation/toggle", follow_redirects=False).status_code == 303
    assert web.get("/access").status_code == 403
    home = web.get("/").text
    assert 'href="/modules/moderation"' in home and 'href="/modules/levels"' not in home
    assert 'href="/access"' not in home and "Modo Max" in home
    page = web.get("/modules/levels")
    assert "accès non autorisé" in page.text and 'href="/modules/levels"' not in page.text


def test_member_without_rights_sees_staff_message(web):
    r = discord_login(web, "nobody")
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert not logged_in(web)
    assert "Accès réservé au staff" in web.get("/login").text


def test_token_not_kept_in_session(web):
    discord_login(web, "mod")
    data = session_data(web)
    assert "jeton" not in json.dumps(data) and "oauth_state" not in data
    assert data["user"]["user_id"] == "300" and data["user"]["roles"] == [MOD_ROLE]


def test_roles_rechecked_with_bot(web, monkeypatch):
    discord_login(web, "mod")
    assert web.get("/modules/moderation").status_code == 200
    everyone = SimpleNamespace(id=1, is_default=lambda: True)
    member = SimpleNamespace(id=300, roles=[everyone], display_name="Modo Max",
                             guild_permissions=SimpleNamespace(administrator=False))
    guild = SimpleNamespace(owner_id=int(GUILD_OWNER), roles=[], get_member=lambda uid: member if uid == 300 else None)
    monkeypatch.setattr(auth, "RECHECK_SECONDS", -1)
    web.core.guild = lambda: guild
    r = web.get("/modules/moderation")
    assert r.status_code == 403 and "Accès réservé au staff" in r.text
    member.roles = []  # plus membre du tout
    guild.get_member = lambda uid: None
    assert web.get("/", follow_redirects=False).status_code == 303


def test_manager_edits_rules(web):
    web.post("/login", data={"password": "test"})
    r = web.post("/access/rules", data={"kind": "user", "user_id": "600", "label": "Solo", "modules": ["levels"]})
    assert r.status_code == 200 and "Accès enregistrés" in r.text
    assert web.post("/access/rules", data={"kind": "user", "user_id": "abc", "modules": ["levels"]}).status_code == 200
    assert "Solo" in web.get("/access").text
    web.post("/logout")
    discord_login(web, "solo")
    assert web.get("/modules/levels").status_code == 200
    assert web.get("/modules/moderation").status_code == 403
    web.post("/logout")
    # « * » donne tout
    web.post("/login", data={"password": "test"})
    web.post("/access/rules", data={"kind": "user", "user_id": "600", "all": "on"})
    web.post("/logout")
    discord_login(web, "solo")
    assert web.get("/modules/moderation").status_code == 200


def test_rule_delete_and_preset(web):
    web.post("/login", data={"password": "test"})
    rules = web.get("/access").text
    assert "Appliquer le préréglage" not in rules  # posé à l'installation
    con = sqlite3.connect(web.db_path)
    rid = con.execute("SELECT id FROM web_permissions WHERE target_id = ?", (MOD_ROLE,)).fetchone()[0]
    con.close()
    web.post(f"/access/rules/{rid}/delete")
    assert "Appliquer le préréglage" in web.get("/access").text
    web.post("/access/preset")
    assert "Appliquer le préréglage" not in web.get("/access").text


# --- mot de passe, audit, pages publiques -------------------------------------------------
def test_password_still_works(web):
    r = web.post("/login", data={"password": "test"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert web.get("/access").status_code == 200
    assert "Mot de passe de secours" in web.get("/").text


def test_next_after_login(web):
    web.get("/modules/moderation", follow_redirects=False)
    r = web.post("/login", data={"password": "test"}, follow_redirects=False)
    assert r.headers["location"] == "/modules/moderation"


def test_audit_records_actor(web):
    discord_login(web, "mod")
    web.post("/modules/moderation/toggle")
    web.post("/logout")
    web.post("/login", data={"password": "nope"})
    web.post("/login", data={"password": "test"})
    rows = audit_rows(web)
    assert any(r["action"] == "login" and r["actor"] == "Modo Max" and r["actor_id"] == "300" for r in rows)
    assert any(r["action"] == "module_toggle" and r["actor"] == "Modo Max" for r in rows)
    assert any(r["action"] == "login_failed" and r["actor"] == "anonyme" for r in rows)
    assert any(r["action"] == "login" and r["actor"] == "mot de passe" for r in rows)
    # POST sans ligne d'audit propre : méthode + chemin
    web.post("/modules/nexistepas/toggle")
    assert audit_rows(web)[-1]["action"] == "POST"
    journal = web.get("/access").text
    assert "Modo Max" in journal and "module_toggle" in journal


def test_public_pages_without_login(client):
    client.post("/logout")
    public = [f"/public/{n}" for n, m in client.core.modules.items() if m.public_router() is not None]
    assert public
    for path in public:
        assert client.get(path, follow_redirects=False).status_code == 200, path
    assert client.get("/health").status_code == 200


def test_cookie_flags(client):
    r = client.post("/login", data={"password": "test"}, follow_redirects=False)
    cookie = r.headers["set-cookie"].lower()
    assert "samesite=lax" in cookie and "httponly" in cookie and "secure" not in cookie
