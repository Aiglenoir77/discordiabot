"""Accès SQLite du module scheduler (tables scheduler_messages et scheduler_runs)."""
from __future__ import annotations

from typing import Any

from discordiabot.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS scheduler_messages (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    title             TEXT NOT NULL DEFAULT '',
    channel_id        TEXT NOT NULL DEFAULT '',
    content           TEXT NOT NULL DEFAULT '',
    embed_enabled     INTEGER NOT NULL DEFAULT 0,
    embed_title       TEXT NOT NULL DEFAULT '',
    embed_description TEXT NOT NULL DEFAULT '',
    embed_color       TEXT NOT NULL DEFAULT '#5865f2',
    embed_image_url   TEXT NOT NULL DEFAULT '',
    embed_footer      TEXT NOT NULL DEFAULT '',
    mention           TEXT NOT NULL DEFAULT '',
    schedule_type     TEXT NOT NULL DEFAULT 'once',
    run_at            TEXT,
    time_of_day       TEXT,
    weekdays          TEXT,
    day_of_month      INTEGER,
    interval_minutes  INTEGER,
    enabled           INTEGER NOT NULL DEFAULT 1,
    next_run_utc      TEXT,
    last_run_utc      TEXT,
    last_status       TEXT NOT NULL DEFAULT '',
    created_at        TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS scheduler_messages_due ON scheduler_messages(enabled, next_run_utc);
CREATE TABLE IF NOT EXISTS scheduler_runs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER,
    ts         TEXT NOT NULL,
    status     TEXT NOT NULL,
    error      TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS scheduler_runs_ts ON scheduler_runs(ts);
"""

#: colonnes modifiables depuis le formulaire
FIELDS = (
    "title", "channel_id", "content", "embed_enabled", "embed_title", "embed_description", "embed_color",
    "embed_image_url", "embed_footer", "mention", "schedule_type", "run_at", "time_of_day", "weekdays",
    "day_of_month", "interval_minutes", "enabled",
)


class Repo:
    def __init__(self, db: Database):
        self.db = db

    async def list(self) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM scheduler_messages ORDER BY enabled DESC, next_run_utc IS NULL, next_run_utc, id"
        )

    async def get(self, message_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM scheduler_messages WHERE id = ?", (message_id,))

    async def create(self, data: dict[str, Any], next_run_utc: str | None) -> int:
        cols = [f for f in FIELDS if f in data]
        sql = (
            f"INSERT INTO scheduler_messages({', '.join(cols)}, next_run_utc) "
            f"VALUES ({', '.join('?' for _ in cols)}, ?)"
        )
        return await self.db.execute(sql, (*[data[c] for c in cols], next_run_utc))

    async def update(self, message_id: int, data: dict[str, Any], next_run_utc: str | None) -> None:
        cols = [f for f in FIELDS if f in data]
        sets = ", ".join(f"{c} = ?" for c in cols)
        await self.db.execute(
            f"UPDATE scheduler_messages SET {sets}, next_run_utc = ? WHERE id = ?",
            (*[data[c] for c in cols], next_run_utc, message_id),
        )

    async def delete(self, message_id: int) -> None:
        await self.db.execute("DELETE FROM scheduler_messages WHERE id = ?", (message_id,))

    async def set_enabled(self, message_id: int, enabled: bool, next_run_utc: str | None) -> None:
        await self.db.execute(
            "UPDATE scheduler_messages SET enabled = ?, next_run_utc = ? WHERE id = ?",
            (int(enabled), next_run_utc, message_id),
        )

    async def due(self, now_iso: str) -> list[dict[str, Any]]:
        # ISO UTC à décalage fixe (+00:00) : l'ordre lexical = l'ordre chronologique
        return await self.db.fetchall(
            "SELECT * FROM scheduler_messages WHERE enabled = 1 AND next_run_utc IS NOT NULL "
            "AND next_run_utc <= ? ORDER BY next_run_utc",
            (now_iso,),
        )

    async def after_run(
        self, message_id: int, *, next_run_utc: str | None, enabled: bool,
        last_run_utc: str | None, last_status: str,
    ) -> None:
        await self.db.execute(
            "UPDATE scheduler_messages SET next_run_utc = ?, enabled = ?, "
            "last_run_utc = COALESCE(?, last_run_utc), last_status = ? WHERE id = ?",
            (next_run_utc, int(enabled), last_run_utc, last_status, message_id),
        )

    async def set_last(self, message_id: int, last_run_utc: str, last_status: str) -> None:
        await self.db.execute(
            "UPDATE scheduler_messages SET last_run_utc = ?, last_status = ? WHERE id = ?",
            (last_run_utc, last_status, message_id),
        )

    async def record_run(self, message_id: int, ts: str, status: str, error: str = "") -> None:
        await self.db.execute(
            "INSERT INTO scheduler_runs(message_id, ts, status, error) VALUES (?, ?, ?, ?)",
            (message_id, ts, status, error[:500]),
        )

    async def runs(self, limit: int = 50) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT r.*, m.title AS title FROM scheduler_runs r "
            "LEFT JOIN scheduler_messages m ON m.id = r.message_id ORDER BY r.ts DESC, r.id DESC LIMIT ?",
            (limit,),
        )
