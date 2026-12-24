"""Accès à la table moderation_infractions."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from discordiabot.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS moderation_infractions (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    ts               TEXT NOT NULL,
    guild_id         TEXT NOT NULL,
    user_id          TEXT NOT NULL,
    user_name        TEXT NOT NULL DEFAULT '',
    moderator_id     TEXT NOT NULL DEFAULT '',
    moderator_name   TEXT NOT NULL DEFAULT '',
    action           TEXT NOT NULL,
    reason           TEXT NOT NULL DEFAULT '',
    duration_seconds INTEGER,
    expires_at       TEXT,
    active           INTEGER NOT NULL DEFAULT 1,
    source           TEXT NOT NULL DEFAULT 'discord'
);
CREATE INDEX IF NOT EXISTS moderation_infractions_user ON moderation_infractions(guild_id, user_id, action);
CREATE INDEX IF NOT EXISTS moderation_infractions_ts ON moderation_infractions(ts);
"""

TS_FORMAT = "%Y-%m-%d %H:%M:%S"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def fmt_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(TS_FORMAT)


class InfractionRepo:
    def __init__(self, db: Database):
        self.db = db

    async def add(
        self,
        *,
        guild_id: int | str,
        user_id: int | str,
        user_name: str,
        moderator_id: int | str,
        moderator_name: str,
        action: str,
        reason: str = "",
        duration_seconds: int | None = None,
        source: str = "discord",
        now: datetime | None = None,
    ) -> int:
        now = now or utcnow()
        expires = fmt_ts(now + timedelta(seconds=duration_seconds)) if duration_seconds else None
        return await self.db.execute(
            "INSERT INTO moderation_infractions(ts, guild_id, user_id, user_name, moderator_id, moderator_name,"
            " action, reason, duration_seconds, expires_at, active, source)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (fmt_ts(now), str(guild_id), str(user_id), user_name or "", str(moderator_id or ""),
             moderator_name or "", action, reason or "", duration_seconds, expires, source),
        )

    async def get(self, infraction_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM moderation_infractions WHERE id = ?", (infraction_id,))

    @staticmethod
    def _where(guild_id: Any = None, user: str | None = None, action: str | None = None,
               active_only: bool = False) -> tuple[str, list[Any]]:
        clauses, params = [], []
        if guild_id is not None:
            clauses.append("guild_id = ?")
            params.append(str(guild_id))
        if user:
            user = user.strip()
            clauses.append("(user_id = ? OR user_name LIKE ?)")
            params += [user, f"%{user}%"]
        if action:
            clauses.append("action = ?")
            params.append(action)
        if active_only:
            clauses.append("active = 1")
        return (" WHERE " + " AND ".join(clauses)) if clauses else "", params

    async def list(self, *, guild_id: Any = None, user: str | None = None, action: str | None = None,
                   active_only: bool = False, limit: int = 25, offset: int = 0) -> list[dict[str, Any]]:
        where, params = self._where(guild_id, user, action, active_only)
        return await self.db.fetchall(
            f"SELECT * FROM moderation_infractions{where} ORDER BY id DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )

    async def count(self, *, guild_id: Any = None, user: str | None = None, action: str | None = None,
                    active_only: bool = False) -> int:
        where, params = self._where(guild_id, user, action, active_only)
        row = await self.db.fetchone(f"SELECT COUNT(*) AS n FROM moderation_infractions{where}", tuple(params))
        return int(row["n"]) if row else 0

    async def revoke(self, infraction_id: int) -> bool:
        """Désactive une entrée active. Renvoie False si absente ou déjà inactive."""
        row = await self.get(infraction_id)
        if not row or not row["active"]:
            return False
        await self.db.execute("UPDATE moderation_infractions SET active = 0 WHERE id = ?", (infraction_id,))
        return True

    async def deactivate(self, guild_id: int | str, user_id: int | str, action: str) -> None:
        """Désactive toutes les entrées actives d'un type (ex. timeouts levés, bans révoqués)."""
        await self.db.execute(
            "UPDATE moderation_infractions SET active = 0 WHERE guild_id = ? AND user_id = ? AND action = ?"
            " AND active = 1",
            (str(guild_id), str(user_id), action),
        )

    async def count_active_warns(self, guild_id: int | str, user_id: int | str) -> int:
        row = await self.db.fetchone(
            "SELECT COUNT(*) AS n FROM moderation_infractions WHERE guild_id = ? AND user_id = ?"
            " AND action = 'warn' AND active = 1",
            (str(guild_id), str(user_id)),
        )
        return int(row["n"]) if row else 0

    async def warned_members(self, guild_id: int | str, limit: int = 5) -> tuple[list[dict[str, Any]], int]:
        """Membres ayant des avertissements actifs (les plus avertis d'abord) et leur nombre total."""
        rows = await self.db.fetchall(
            "SELECT user_id, COUNT(*) AS n, MAX(id) AS last_id FROM moderation_infractions"
            " WHERE guild_id = ? AND action = 'warn' AND active = 1 GROUP BY user_id ORDER BY n DESC, last_id DESC",
            (str(guild_id),),
        )
        top = rows[:limit]
        for r in top:
            last = await self.get(r["last_id"])
            r["user_name"], r["ts"] = (last["user_name"] or r["user_id"], last["ts"]) if last else (r["user_id"], "")
        return top, len(rows)

    async def stats(self, days: int = 30, now: datetime | None = None,
                    guild_id: Any = None) -> dict[str, int]:
        since = fmt_ts((now or utcnow()) - timedelta(days=days))
        sql = "SELECT action, COUNT(*) AS n FROM moderation_infractions WHERE ts >= ?"
        params: list[Any] = [since]
        if guild_id is not None:
            sql += " AND guild_id = ?"
            params.append(str(guild_id))
        rows = await self.db.fetchall(sql + " GROUP BY action ORDER BY n DESC", tuple(params))
        return {r["action"]: r["n"] for r in rows}
