"""Accès à la table automod_hits (journal des détections)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from discordiabot.db import Database
from discordiabot.i18n import available_locales, lazy_gettext, raw_gettext, using

SCHEMA = """
CREATE TABLE IF NOT EXISTS automod_hits (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ts              TEXT NOT NULL,
    user_id         TEXT NOT NULL,
    user_name       TEXT NOT NULL DEFAULT '',
    channel_id      TEXT NOT NULL DEFAULT '',
    filter          TEXT NOT NULL,
    detail          TEXT NOT NULL DEFAULT '',
    content_excerpt TEXT NOT NULL DEFAULT '',
    actions         TEXT NOT NULL DEFAULT '',
    category        TEXT NOT NULL DEFAULT '',
    severity        INTEGER NOT NULL DEFAULT 0,
    term            TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS automod_hits_ts ON automod_hits(ts);
CREATE INDEX IF NOT EXISTS automod_hits_filter ON automod_hits(filter);
"""

#: colonnes ajoutées après la première version (migration douce des bases existantes)
NEW_COLUMNS = {
    "category": "TEXT NOT NULL DEFAULT ''",
    "severity": "INTEGER NOT NULL DEFAULT 0",
    "term": "TEXT NOT NULL DEFAULT ''",
}

TS_FORMAT = "%Y-%m-%d %H:%M:%S"
EXCERPT_MAX = 300
#: textes d'actions écrits dans la colonne « actions » (dans la langue du serveur au moment de l'écriture)
_DELETED = lazy_gettext("message supprimé")
_SANCTIONS = (lazy_gettext("avertissement n° %(n)s"), lazy_gettext("exclusion de %(d)s"), lazy_gettext("expulsion"))


def _like_patterns(*texts: Any) -> tuple[str, ...]:
    """Motifs LIKE reconnaissant ces textes dans chaque langue disponible (les jokers remplacent les variables)."""
    import re

    out: list[str] = []
    for code in available_locales():
        with using(code):
            for text in texts:
                pat = "%" + re.sub(r"%\(\w+\)s", "%", raw_gettext(text.message)) + "%"
                if pat not in out:
                    out.append(pat)
    return tuple(out)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def fmt_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(TS_FORMAT)


async def migrate(db: Database) -> None:
    cols = {r["name"] for r in await db.fetchall("PRAGMA table_info(automod_hits)")}
    for name, ddl in NEW_COLUMNS.items():
        if name not in cols:
            await db.execute(f"ALTER TABLE automod_hits ADD COLUMN {name} {ddl}")


class HitRepo:
    def __init__(self, db: Database):
        self.db = db

    async def add(self, *, user_id: Any, user_name: str, channel_id: Any, filter: str, detail: str,
                  content: str, actions: list[str] | str, now: datetime | None = None, category: str = "",
                  severity: int = 0, term: str = "") -> int:
        excerpt = (content or "").replace("\n", " ")
        if len(excerpt) > EXCERPT_MAX:
            excerpt = excerpt[:EXCERPT_MAX - 1] + "…"
        acts = actions if isinstance(actions, str) else ",".join(actions)
        return await self.db.execute(
            "INSERT INTO automod_hits(ts, user_id, user_name, channel_id, filter, detail, content_excerpt, actions,"
            " category, severity, term) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (fmt_ts(now or utcnow()), str(user_id), user_name or "", str(channel_id or ""), filter,
             detail or "", excerpt, acts, category or "", int(severity or 0), (term or "")[:100]),
        )

    async def recent(self, limit: int = 100, filter: str | None = None, user: str | None = None,
                     category: str | None = None) -> list[dict[str, Any]]:
        where, params = [], []
        if filter:
            where.append("filter = ?")
            params.append(filter)
        if user:
            where.append("user_id = ?")
            params.append(str(user))
        if category:
            where.append("category = ?")
            params.append(category)
        sql = "SELECT * FROM automod_hits" + (" WHERE " + " AND ".join(where) if where else "")
        return await self.db.fetchall(sql + " ORDER BY ts DESC, id DESC LIMIT ?", (*params, limit))

    async def stats(self, days: int = 7, now: datetime | None = None) -> dict[str, int]:
        since = fmt_ts((now or utcnow()) - timedelta(days=days))
        rows = await self.db.fetchall(
            "SELECT filter, COUNT(*) AS n FROM automod_hits WHERE ts >= ? GROUP BY filter ORDER BY n DESC",
            (since,))
        return {r["filter"]: r["n"] for r in rows}

    async def top_sources(self, days: int = 7, limit: int = 6, now: datetime | None = None) -> list[dict[str, Any]]:
        """Filtres les plus déclenchés, les mots détaillés par catégorie de dictionnaire."""
        since = fmt_ts((now or utcnow()) - timedelta(days=days))
        return await self.db.fetchall(
            "SELECT filter, category, COUNT(*) AS n FROM automod_hits WHERE ts >= ?"
            " GROUP BY filter, category ORDER BY n DESC LIMIT ?", (since, limit))

    async def top_users(self, days: int = 7, limit: int = 5, now: datetime | None = None) -> list[dict[str, Any]]:
        since = fmt_ts((now or utcnow()) - timedelta(days=days))
        return await self.db.fetchall(
            "SELECT user_id, MAX(user_name) AS user_name, COUNT(*) AS n, MAX(severity) AS max_sev, MAX(ts) AS last_ts"
            " FROM automod_hits WHERE ts >= ? GROUP BY user_id ORDER BY n DESC, last_ts DESC LIMIT ?",
            (since, limit))

    async def summary(self, days: int = 7, now: datetime | None = None) -> dict[str, int]:
        since = fmt_ts((now or utcnow()) - timedelta(days=days))
        deleted_p, sanction_p = _like_patterns(_DELETED), _like_patterns(*_SANCTIONS)
        deleted = " OR ".join("actions LIKE ?" for _p in deleted_p)
        sanction = " OR ".join("actions LIKE ?" for _p in sanction_p)
        row = await self.db.fetchone(
            "SELECT COUNT(*) AS hits, COUNT(DISTINCT user_id) AS users,"
            f" SUM(CASE WHEN {deleted} THEN 1 ELSE 0 END) AS deleted,"
            f" SUM(CASE WHEN {sanction} THEN 1 ELSE 0 END) AS sanctions"
            " FROM automod_hits WHERE ts >= ?", (*deleted_p, *sanction_p, since))
        return {k: int((row or {}).get(k) or 0) for k in ("hits", "users", "deleted", "sanctions")}

    async def purge(self, keep_days: int = 90) -> None:
        await self.db.execute("DELETE FROM automod_hits WHERE ts < ?",
                              (fmt_ts(utcnow() - timedelta(days=keep_days)),))
