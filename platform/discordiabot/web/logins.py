"""Page Connexions : qui s'est connecté au tableau de bord, quand, depuis quelle adresse IP, et les refus.

Une adresse IP est une donnée personnelle : elle n'est écrite que dans ``web_logins`` et chaque ligne est effacée au bout
de ``RETENTION_DAYS`` jours. Le journal d'audit garde qui et quand, jamais l'adresse.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, Request

from discordiabot.i18n import _, lazy_gettext
from discordiabot.web import auth, security

if TYPE_CHECKING:
    from discordiabot.core import Core

log = logging.getLogger("discordiabot.web.logins")

RETENTION_DAYS = 30
#: tentatives anonymes répétées depuis une même adresse : une seule ligne par quart d'heure
REPEAT_MINUTES = 15
HISTORY_LIMIT = 200
FILTERS = {"": "", "ok": "WHERE result = 'ok'", "refus": "WHERE result = 'refused'"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS web_logins (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL DEFAULT (datetime('now')),
    method  TEXT NOT NULL CHECK (method IN ('discord', 'password')),
    result  TEXT NOT NULL CHECK (result IN ('ok', 'refused')),
    reason  TEXT NOT NULL DEFAULT '',
    user_id TEXT NOT NULL DEFAULT '',
    name    TEXT NOT NULL DEFAULT '',
    ip      TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS web_logins_ts ON web_logins(ts);
"""

REASONS: dict[str, Any] = {
    "password": lazy_gettext("Mot de passe incorrect"),
    "blocked": lazy_gettext("Adresse bloquée après trop d'échecs"),
    "state": lazy_gettext("Lien de connexion expiré ou invalide"),
    "discord": lazy_gettext("Refusée par Discord"),
    "not_member": lazy_gettext("Pas membre du serveur"),
    "no_rights": lazy_gettext("Aucun droit sur le tableau de bord"),
}
_REPEATED = ("blocked", "state")


# --- écriture ----------------------------------------------------------------------------------
async def record(request: Request, method: str, reason: str = "", user_id: str = "", name: str = "") -> None:
    """Note une connexion réussie (sans ``reason``) ou refusée. Un échec d'écriture n'empêche jamais de se connecter."""
    core: Core = request.app.state.core
    try:
        await auth.ensure_schema(core.db)
        ip = security.client_ip(request, core.settings.trusted_proxy)
        if reason in _REPEATED and await core.db.fetchone(
                "SELECT 1 FROM web_logins WHERE ip = ? AND reason = ? AND ts >= datetime('now', ?)",
                (ip, reason, f"-{REPEAT_MINUTES} minutes")):
            return
        await core.db.execute(
            "INSERT INTO web_logins(method, result, reason, user_id, name, ip) VALUES (?, ?, ?, ?, ?, ?)",
            (method, "refused" if reason else "ok", reason, str(user_id), str(name)[:100], ip[:64]))
    except Exception:
        log.exception("connexion non notée")


async def purge(core: "Core") -> int:
    """Efface les connexions de plus de ``RETENTION_DAYS`` jours."""
    await auth.ensure_schema(core.db)
    return await core.db.execute_count("DELETE FROM web_logins WHERE ts < datetime('now', ?)", (f"-{RETENTION_DAYS} days",))


async def adopt_audit(db) -> None:
    """Reprise unique : les connexions récentes du journal d'audit passent dans ``web_logins``, et les adresses IP que
    d'anciennes versions écrivaient dans ce journal (conservé un an) en sont retirées."""
    recent = "ts >= datetime('now', ?)"
    days = (f"-{RETENTION_DAYS} days",)
    insert = "INSERT INTO web_logins(ts, method, result, reason, user_id, name, ip) SELECT ts, "
    source = "FROM dashboard_audit WHERE action = "
    await db.execute(insert + "CASE details WHEN 'Discord' THEN 'discord' ELSE 'password' END, 'ok', '', "
                     "CASE details WHEN 'Discord' THEN actor_id ELSE '' END, "
                     "CASE details WHEN 'Discord' THEN actor ELSE '' END, '' " + source + "'login' AND " + recent, days)
    await db.execute(insert + "'password', 'refused', 'password', '', '', "
                     "replace(replace(details, 'mot de passe incorrect (', ''), ')', '') " + source
                     + "'login_failed' AND details LIKE 'mot de passe incorrect (%)' AND " + recent, days)
    await db.execute(insert + "'password', 'refused', 'blocked', '', '', replace(details, ' bloquée', '') " + source
                     + "'login_blocked' AND details LIKE '% bloquée' AND " + recent, days)
    await db.execute(insert + "'discord', 'refused', CASE WHEN details LIKE '%aucun droit' THEN 'no_rights' "
                     "WHEN details LIKE '%pas membre du serveur' THEN 'not_member' ELSE 'state' END, actor_id, "
                     "CASE actor WHEN 'anonyme' THEN '' ELSE actor END, '' " + source + "'login_refused' AND " + recent, days)
    await db.execute("UPDATE dashboard_audit SET details = 'mot de passe incorrect' WHERE action = 'login_failed'")
    await db.execute("UPDATE dashboard_audit SET details = 'trop d''échecs' WHERE action = 'login_blocked'")


async def export_member(core: "Core", user_id: int) -> list[dict[str, Any]]:
    await auth.ensure_schema(core.db)
    return await core.db.fetchall("SELECT ts, method, result, reason, name, ip FROM web_logins WHERE user_id = ? ORDER BY id",
                                  (str(user_id),))


# --- lecture -----------------------------------------------------------------------------------
async def summary(db) -> dict[str, int]:
    return dict(await db.fetchone(
        "SELECT COUNT(CASE WHEN result = 'ok' THEN 1 END) AS ok, COUNT(CASE WHEN result = 'refused' THEN 1 END) AS refused, "
        "COUNT(DISTINCT CASE WHEN result = 'ok' THEN method || user_id END) AS people, "
        "COUNT(DISTINCT NULLIF(ip, '')) AS ips FROM web_logins"))


async def by_person(db) -> list[dict[str, Any]]:
    """Une ligne par personne connectée ; le nom est celui de sa dernière connexion (``MAX(id)`` choisit la ligne)."""
    return await db.fetchall(
        "SELECT MAX(id), method, user_id, name, ts, ip, COUNT(*) AS n, COUNT(DISTINCT NULLIF(ip, '')) AS ips "
        "FROM web_logins WHERE result = 'ok' GROUP BY method, user_id ORDER BY MAX(id) DESC LIMIT ?", (HISTORY_LIMIT,))


async def by_ip(db) -> list[dict[str, Any]]:
    """Une ligne par adresse, avec les personnes qui s'y sont connectées (nom vide : mot de passe de secours)."""
    rows = await db.fetchall(
        "SELECT ip, MAX(ts) AS ts, COUNT(CASE WHEN result = 'ok' THEN 1 END) AS ok, "
        "COUNT(CASE WHEN result = 'refused' THEN 1 END) AS refused FROM web_logins WHERE ip != '' "
        "GROUP BY ip ORDER BY MAX(id) DESC LIMIT ?", (HISTORY_LIMIT,))
    people: dict[str, list[dict[str, Any]]] = {}
    for p in await db.fetchall("SELECT ip, method, name, MAX(id) FROM web_logins WHERE result = 'ok' AND ip != '' "
                               "GROUP BY ip, method, user_id ORDER BY MAX(id) DESC"):
        people.setdefault(p["ip"], []).append(p)
    return [{**r, "people": people.get(r["ip"], [])} for r in rows]


def proxy_ignored(request: Request, trusted: frozenset[str]) -> bool:
    """Vrai derrière un proxy absent de TRUSTED_PROXY : toutes les visites semblent alors venir de lui."""
    return "x-forwarded-for" in request.headers and bool(request.client) and request.client.host not in trusted


def build_router() -> APIRouter:
    from discordiabot.web.deps import get_core, render, require_login, require_manager

    router = APIRouter()

    @router.get("/logins", dependencies=[Depends(require_login), Depends(require_manager)])
    async def logins_page(request: Request, resultat: str = ""):
        core = get_core(request)
        await purge(core)
        chosen = resultat if resultat in FILTERS else ""
        entries = await core.db.fetchall(f"SELECT * FROM web_logins {FILTERS[chosen]} ORDER BY id DESC LIMIT ?", (HISTORY_LIMIT,))
        return render(request, "logins.html", totals=await summary(core.db), entries=entries, chosen=chosen, reasons=REASONS,
                      people=await by_person(core.db), addresses=await by_ip(core.db), days=RETENTION_DAYS, limit=HISTORY_LIMIT,
                      filters=[("", _("Toutes")), ("ok", _("Réussies")), ("refus", _("Refusées"))],
                      proxy_ignored=proxy_ignored(request, core.settings.trusted_proxy))

    return router
