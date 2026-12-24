"""Page Connexions : chaque issue notée avec son adresse IP, effacée au bout de 30 jours, jamais dans le journal d'audit."""
from __future__ import annotations

import asyncio
import json
import sqlite3

import pytest

from discordiabot import main
from discordiabot.web import auth
from tests.test_auth import _prepare, audit_rows, discord_login
from tests.test_security import make_client

PROXY = frozenset({"10.0.0.5"})


@pytest.fixture
def web(client_factory, tmp_path):
    with client_factory(["levels", "logs"]) as client:
        yield from _prepare(client, tmp_path)


def rows(path):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    out = [dict(r) for r in con.execute("SELECT * FROM web_logins ORDER BY id")]
    con.close()
    return out


def last(c):
    r = rows(c.db_path)[-1]
    return r["method"], r["result"], r["reason"], r["user_id"], r["name"], r["ip"]


# --- ce qui est noté ----------------------------------------------------------------------------
def test_every_outcome_is_recorded(web):
    discord_login(web, "admin")
    assert last(web) == ("discord", "ok", "", "200", "Admin Bob", "testclient")
    web.post("/logout")
    discord_login(web, "nobody")
    assert last(web) == ("discord", "refused", "no_rights", "400", "Lambda", "testclient")
    discord_login(web, "outsider")
    assert last(web) == ("discord", "refused", "not_member", "500", "Out", "testclient")
    discord_login(web, "code-inconnu")
    assert last(web)[:4] == ("discord", "refused", "discord", "")
    web.get("/auth/callback?code=admin&state=faux")
    assert last(web)[:4] == ("discord", "refused", "state", "")
    web.post("/login", data={"password": "non"})
    assert last(web)[:5] == ("password", "refused", "password", "", "")
    web.post("/login", data={"password": "test"})
    assert last(web) == ("password", "ok", "", "", "", "testclient")


def test_cancelled_login_is_not_an_attempt(web):
    before = len(rows(web.db_path))
    web.get("/auth/callback?error=access_denied")
    assert len(rows(web.db_path)) == before


def test_repeated_anonymous_attempts_take_one_row(web):
    for _ in range(12):  # cinq échecs, puis l'adresse est bloquée
        web.post("/login", data={"password": "non"})
        web.get("/auth/callback?code=admin&state=faux")
    reasons = [r["reason"] for r in rows(web.db_path)]
    assert (reasons.count("password"), reasons.count("blocked"), reasons.count("state")) == (5, 1, 1)


def test_ip_comes_from_trusted_proxy_only(tmp_path):
    for peer, seen in (("10.0.0.5", "203.0.113.7"), ("6.6.6.6", "6.6.6.6")):
        folder = tmp_path / peer
        folder.mkdir()
        with make_client(folder, login=False, peer=peer, trusted_proxy=PROXY) as c:
            head = {"x-forwarded-for": "1.2.3.4, 203.0.113.7"}
            c.post("/login", data={"password": "test"}, headers=head)
            assert rows(folder / "s.db")[-1]["ip"] == seen
            html = c.get("/logins", headers=head).text
            assert ("TRUSTED_PROXY" in html) is (peer == "6.6.6.6")


def test_login_survives_a_failed_write(web, monkeypatch):
    async def boom(*a, **k):
        raise sqlite3.OperationalError("disque plein")
    real = web.core.db.execute
    monkeypatch.setattr(web.core.db, "execute", lambda sql, p=(): boom() if "web_logins" in sql else real(sql, p))
    assert discord_login(web, "admin").headers["location"] == "/"
    assert web.get("/access").status_code == 200


# --- confidentialité ----------------------------------------------------------------------------
def test_audit_log_never_holds_an_address(web, monkeypatch):
    monkeypatch.setattr("discordiabot.web.security.client_ip", lambda *a: "203.0.113.9")
    for _ in range(7):
        web.post("/login", data={"password": "non"})
    assert {r["ip"] for r in rows(web.db_path)[1:]} == {"203.0.113.9"}
    assert "203.0.113.9" not in json.dumps(audit_rows(web))


@pytest.mark.asyncio
async def test_rows_are_erased_after_thirty_days(core):
    await auth.ensure_schema(core.db)
    for age in (0, 29, 31):
        await core.db.execute("INSERT INTO web_logins(ts, method, result, ip) VALUES (datetime('now', ?), 'password', 'ok', ?)",
                              (f"-{age} days", f"192.0.2.{age}"))
    task = asyncio.create_task(main.forget_logins(core))  # la même tâche qu'en production
    await asyncio.sleep(0.2)
    task.cancel()
    assert [r["ip"] for r in await core.db.fetchall("SELECT ip FROM web_logins ORDER BY id")] == ["192.0.2.0", "192.0.2.29"]


@pytest.mark.asyncio
async def test_previous_audit_log_is_adopted_once_and_cleaned(core):
    db = core.db
    old = [("login", "Discord", "Admin Bob", "200", 1), ("login", "mot de passe", "mot de passe", "", 2),
           ("login_failed", "mot de passe incorrect (203.0.113.9)", "anonyme", "", 3),
           ("login_blocked", "203.0.113.9 bloquée", "anonyme", "", 3),
           ("login_refused", "Out (500) : pas membre du serveur", "Out", "", 4),
           ("login_failed", "mot de passe incorrect (198.51.100.4)", "anonyme", "", 90), ("access_rule_save", "role x", "Admin Bob", "200", 1)]
    await auth.ensure_schema(db)
    await db.execute("DELETE FROM web_meta WHERE key = 'logins_adopted'")
    for action, details, actor, actor_id, age in old:
        await db.execute("INSERT INTO dashboard_audit(ts, action, details, actor, actor_id) VALUES (datetime('now', ?), ?, ?, ?, ?)",
                         (f"-{age} days", action, details, actor, actor_id))
    for _ in range(2):
        db._web_auth_ready = None
        await auth.ensure_schema(db)
    got = await db.fetchall("SELECT method, result, reason, user_id, name, ip FROM web_logins ORDER BY id")
    assert [tuple(r.values()) for r in got] == [
        ("discord", "ok", "", "200", "Admin Bob", ""), ("password", "ok", "", "", "", ""),
        ("password", "refused", "password", "", "", "203.0.113.9"), ("password", "refused", "blocked", "", "", "203.0.113.9"),
        ("discord", "refused", "not_member", "", "Out", "")]
    log = json.dumps(await db.fetchall("SELECT * FROM dashboard_audit"))
    assert "203.0.113" not in log and "198.51.100" not in log and "role x" in log


@pytest.mark.asyncio
async def test_member_can_export_but_not_erase_own_logins(core):
    await auth.ensure_schema(core.db)
    for uid in ("200", "300"):
        await core.db.execute("INSERT INTO web_logins(method, result, user_id, name, ip) VALUES ('discord', 'ok', ?, 'n', ?)",
                              (uid, "192.0.2." + uid[0]))
    assert [r["ip"] for r in (await core.export_member(200))["connexions"]["web_logins"]] == ["192.0.2.2"]
    await core.erase_member(200)
    assert "connexions" in await core.export_member(200)
    assert "connexions" not in await core.export_member(999)


# --- page ---------------------------------------------------------------------------------------
def test_page_reserved_to_managers(web):
    assert web.get("/logins", follow_redirects=False).headers["location"] == "/login"
    con = sqlite3.connect(web.db_path)
    con.execute("INSERT INTO web_permissions(kind, target_id, modules) VALUES ('user', '600', '[\"*\"]')")
    con.commit()
    con.close()
    discord_login(web, "solo")  # tous les modules, mais pas administrateur
    assert web.get("/logins").status_code == 403 and 'href="/logins"' not in web.get("/").text
    web.post("/logout")
    discord_login(web, "admin")
    assert web.get("/logins").status_code == 200 and 'href="/logins"' in web.get("/").text


def test_page_shows_totals_filters_and_escapes(web):
    con = sqlite3.connect(web.db_path)
    con.execute("DELETE FROM web_logins")
    con.executemany("INSERT INTO web_logins(method, result, reason, user_id, name, ip) VALUES (?, ?, ?, ?, ?, ?)", [
        ("discord", "ok", "", "7", "Ancien nom", "192.0.2.1"), ("discord", "ok", "", "7", "<b>Nova</b>", "192.0.2.2"),
        ("password", "ok", "", "", "", "192.0.2.2"), ("password", "refused", "password", "", "", "203.0.113.9")])
    con.commit()
    con.close()
    discord_login(web, "admin")
    html = web.get("/logins").text
    tiles = [t.split("<")[0] for t in html.split('<div class="v">')[1:]]
    assert tiles == ["4", "3", "4", "1"]
    assert "&lt;b&gt;Nova&lt;/b&gt;" in html and "<b>Nova" not in html
    people = html.split('data-tab-panel="personnes"')[1].split('data-tab-panel="adresses"')[0]
    assert "Ancien nom" not in people and "Mot de passe de secours" in people
    refused = web.get("/logins?resultat=refus").text.split('data-tab-panel="historique"')[1].split('data-tab-panel="personnes"')[0]
    assert "203.0.113.9" in refused and "192.0.2.1" not in refused and "Mot de passe incorrect" in refused
    assert web.get("/logins?resultat=1;DROP").status_code == 200
    assert "Wrong password" in web.get("/logins?lang=en").text
