"""Accès SQLite du module Anniversaires (tables birthdays et birthdays_announced).

Toujours construit à la volée à partir de ``core.db`` : ne jamais garder de référence à la base.
"""
from __future__ import annotations

from typing import Any

from discordiabot.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS birthdays (
    user_id    INTEGER PRIMARY KEY,
    username   TEXT NOT NULL DEFAULT '',
    day        INTEGER NOT NULL,
    month      INTEGER NOT NULL,
    year       INTEGER,
    timezone   TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS birthdays_announced (
    user_id      INTEGER NOT NULL,
    date_local   TEXT NOT NULL,
    ts           TEXT NOT NULL DEFAULT (datetime('now')),
    status       TEXT NOT NULL DEFAULT '',
    role_id      TEXT NOT NULL DEFAULT '',
    role_removed INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, date_local)
);
"""


class Repo:
    def __init__(self, db: Database):
        self.db = db

    # --- anniversaires -------------------------------------------------------------------
    async def get(self, user_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM birthdays WHERE user_id = ?", (int(user_id),))

    async def list(self) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM birthdays ORDER BY month, day, username")

    async def upsert(self, user_id: int, username: str, day: int, month: int, year: int | None,
                     timezone: str | None = None) -> None:
        await self.db.execute(
            """INSERT INTO birthdays(user_id, username, day, month, year, timezone)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET username = excluded.username, day = excluded.day,
                   month = excluded.month, year = excluded.year,
                   timezone = COALESCE(excluded.timezone, birthdays.timezone), updated_at = datetime('now')""",
            (int(user_id), username or "", int(day), int(month), year, timezone),
        )

    async def set_username(self, user_id: int, username: str) -> None:
        await self.db.execute("UPDATE birthdays SET username = ? WHERE user_id = ?", (username, int(user_id)))

    async def delete(self, user_id: int) -> bool:
        existed = await self.get(user_id) is not None
        await self.db.execute("DELETE FROM birthdays WHERE user_id = ?", (int(user_id),))
        return existed

    # --- annonces -------------------------------------------------------------------------
    async def announced(self, user_id: int, date_local: str) -> bool:
        row = await self.db.fetchone(
            "SELECT 1 AS x FROM birthdays_announced WHERE user_id = ? AND date_local = ?", (int(user_id), date_local)
        )
        return row is not None

    async def mark_announced(self, user_id: int, date_local: str, status: str = "", role_id: str = "") -> bool:
        """Enregistre l'annonce ; renvoie False si elle existait déjà (jamais deux fois le même jour)."""
        before = await self.announced(user_id, date_local)
        if before:
            return False
        await self.db.execute(
            "INSERT OR IGNORE INTO birthdays_announced(user_id, date_local, status, role_id) VALUES (?, ?, ?, ?)",
            (int(user_id), date_local, status, role_id or ""),
        )
        return True

    async def update_announced(self, user_id: int, date_local: str, status: str, role_id: str = "") -> None:
        await self.db.execute(
            "UPDATE birthdays_announced SET status = ?, role_id = ?, ts = datetime('now')"
            " WHERE user_id = ? AND date_local = ?",
            (status, role_id or "", int(user_id), date_local),
        )

    async def forget_announced(self, user_id: int, date_local: str) -> None:
        await self.db.execute(
            "DELETE FROM birthdays_announced WHERE user_id = ? AND date_local = ?", (int(user_id), date_local)
        )

    async def roles_to_remove(self, today_local: str) -> list[dict[str, Any]]:
        """Rôles d'anniversaire attribués un jour précédent et pas encore retirés."""
        return await self.db.fetchall(
            "SELECT * FROM birthdays_announced WHERE role_id != '' AND role_removed = 0 AND date_local < ?",
            (today_local,),
        )

    async def mark_role_removed(self, user_id: int, date_local: str) -> None:
        await self.db.execute(
            "UPDATE birthdays_announced SET role_removed = 1 WHERE user_id = ? AND date_local = ?",
            (int(user_id), date_local),
        )

    async def history(self, limit: int = 30) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            """SELECT a.*, b.username FROM birthdays_announced a LEFT JOIN birthdays b ON b.user_id = a.user_id
               ORDER BY a.date_local DESC, a.ts DESC LIMIT ?""",
            (limit,),
        )
