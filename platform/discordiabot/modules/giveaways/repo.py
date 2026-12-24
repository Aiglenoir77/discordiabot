"""Accès SQLite du module giveaways (tables giveaways et giveaways_entries)."""
from __future__ import annotations

import json
from typing import Any

from discordiabot.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS giveaways (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    channel_id           TEXT NOT NULL DEFAULT '',
    message_id           TEXT,
    prize                TEXT NOT NULL DEFAULT '',
    description          TEXT NOT NULL DEFAULT '',
    winners_count        INTEGER NOT NULL DEFAULT 1,
    host_id              TEXT,
    ends_at_utc          TEXT NOT NULL,
    required_role_id     TEXT NOT NULL DEFAULT '',
    min_level            INTEGER NOT NULL DEFAULT 0,
    min_account_age_days INTEGER NOT NULL DEFAULT 0,
    bonus_role_ids       TEXT NOT NULL DEFAULT '[]',
    status               TEXT NOT NULL DEFAULT 'running',
    winners              TEXT NOT NULL DEFAULT '[]',
    ended_at_utc         TEXT,
    created_at           TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS giveaways_due ON giveaways(status, ends_at_utc);
CREATE TABLE IF NOT EXISTS giveaways_entries (
    giveaway_id INTEGER NOT NULL,
    user_id     TEXT NOT NULL,
    weight      INTEGER NOT NULL DEFAULT 1,
    ts          TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (giveaway_id, user_id)
);
"""

FIELDS = ("channel_id", "prize", "description", "winners_count", "host_id", "ends_at_utc", "required_role_id",
          "min_level", "min_account_age_days", "bonus_role_ids")


class Repo:
    def __init__(self, db: Database):
        self.db = db

    async def create(self, data: dict[str, Any]) -> int:
        values = dict(data)
        values["bonus_role_ids"] = json.dumps(list(values.get("bonus_role_ids") or []))
        cols = [f for f in FIELDS if f in values]
        return await self.db.execute(
            f"INSERT INTO giveaways({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
            tuple(values[c] for c in cols),
        )

    async def get(self, gid: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM giveaways WHERE id = ?", (gid,))

    async def delete(self, gid: int) -> None:
        await self.db.execute("DELETE FROM giveaways_entries WHERE giveaway_id = ?", (gid,))
        await self.db.execute("DELETE FROM giveaways WHERE id = ?", (gid,))

    async def list(self, status: str | None = None) -> list[dict[str, Any]]:
        sql = ("SELECT g.*, (SELECT COUNT(*) FROM giveaways_entries e WHERE e.giveaway_id = g.id) AS entries "
               "FROM giveaways g")
        if status:
            return await self.db.fetchall(sql + " WHERE g.status = ? ORDER BY g.ends_at_utc", (status,))
        return await self.db.fetchall(sql + " ORDER BY g.status = 'running' DESC, g.ends_at_utc DESC")

    async def set_message(self, gid: int, message_id: int | str) -> None:
        await self.db.execute("UPDATE giveaways SET message_id = ? WHERE id = ?", (str(message_id), gid))

    async def finish(self, gid: int, status: str, winners: list[str], ended_at: str) -> None:
        await self.db.execute(
            "UPDATE giveaways SET status = ?, winners = ?, ended_at_utc = ? WHERE id = ?",
            (status, json.dumps(winners), ended_at, gid),
        )

    async def set_winners(self, gid: int, winners: list[str]) -> None:
        await self.db.execute("UPDATE giveaways SET winners = ? WHERE id = ?", (json.dumps(winners), gid))

    async def due(self, now_iso: str) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM giveaways WHERE status = 'running' AND ends_at_utc <= ? ORDER BY ends_at_utc", (now_iso,)
        )

    # --- participations --------------------------------------------------------------------------
    async def add_entry(self, gid: int, user_id: int | str, weight: int = 1) -> bool:
        """True si la participation est nouvelle."""
        existing = await self.has_entry(gid, user_id)
        if existing:
            return False
        await self.db.execute(
            "INSERT OR IGNORE INTO giveaways_entries(giveaway_id, user_id, weight) VALUES (?, ?, ?)",
            (gid, str(user_id), int(weight)),
        )
        return True

    async def remove_entry(self, gid: int, user_id: int | str) -> bool:
        if not await self.has_entry(gid, user_id):
            return False
        await self.db.execute("DELETE FROM giveaways_entries WHERE giveaway_id = ? AND user_id = ?",
                              (gid, str(user_id)))
        return True

    async def has_entry(self, gid: int, user_id: int | str) -> bool:
        return await self.db.fetchone(
            "SELECT 1 FROM giveaways_entries WHERE giveaway_id = ? AND user_id = ?", (gid, str(user_id))
        ) is not None

    async def entries(self, gid: int) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM giveaways_entries WHERE giveaway_id = ? ORDER BY ts, user_id", (gid,)
        )

    async def count(self, gid: int) -> int:
        row = await self.db.fetchone("SELECT COUNT(*) AS n FROM giveaways_entries WHERE giveaway_id = ?", (gid,))
        return int(row["n"]) if row else 0
