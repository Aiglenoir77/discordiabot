"""Accès SQLite du module polls (tables polls et polls_votes)."""
from __future__ import annotations

import json
from typing import Any

from discordiabot.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS polls (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    channel_id       TEXT NOT NULL DEFAULT '',
    message_id       TEXT,
    question         TEXT NOT NULL DEFAULT '',
    options          TEXT NOT NULL DEFAULT '[]',
    multiple         INTEGER NOT NULL DEFAULT 0,
    anonymous        INTEGER NOT NULL DEFAULT 1,
    live_results     INTEGER NOT NULL DEFAULT 1,
    ends_at_utc      TEXT,
    required_role_id TEXT NOT NULL DEFAULT '',
    status           TEXT NOT NULL DEFAULT 'running',
    created_by       TEXT,
    ended_at_utc     TEXT,
    created_at       TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS polls_due ON polls(status, ends_at_utc);
CREATE TABLE IF NOT EXISTS polls_votes (
    poll_id      INTEGER NOT NULL,
    user_id      TEXT NOT NULL,
    option_index INTEGER NOT NULL,
    ts           TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (poll_id, user_id, option_index)
);
"""

FIELDS = ("channel_id", "question", "options", "multiple", "anonymous", "live_results", "ends_at_utc",
          "required_role_id", "created_by")


class Repo:
    def __init__(self, db: Database):
        self.db = db

    async def create(self, data: dict[str, Any]) -> int:
        values = dict(data)
        values["options"] = json.dumps(list(values.get("options") or []), ensure_ascii=False)
        for k in ("multiple", "anonymous", "live_results"):
            if k in values:
                values[k] = int(bool(values[k]))
        cols = [f for f in FIELDS if f in values]
        return await self.db.execute(
            f"INSERT INTO polls({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
            tuple(values[c] for c in cols),
        )

    async def get(self, pid: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM polls WHERE id = ?", (pid,))

    async def list(self) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT p.*, (SELECT COUNT(DISTINCT user_id) FROM polls_votes v WHERE v.poll_id = p.id) AS voters "
            "FROM polls p ORDER BY p.status = 'running' DESC, p.id DESC"
        )

    async def delete(self, pid: int) -> None:
        await self.db.execute("DELETE FROM polls_votes WHERE poll_id = ?", (pid,))
        await self.db.execute("DELETE FROM polls WHERE id = ?", (pid,))

    async def set_message(self, pid: int, message_id: int | str) -> None:
        await self.db.execute("UPDATE polls SET message_id = ? WHERE id = ?", (str(message_id), pid))

    async def close(self, pid: int, ended_at: str) -> None:
        await self.db.execute("UPDATE polls SET status = 'ended', ended_at_utc = ? WHERE id = ?", (ended_at, pid))

    async def due(self, now_iso: str) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM polls WHERE status = 'running' AND ends_at_utc IS NOT NULL AND ends_at_utc <= ? "
            "ORDER BY ends_at_utc", (now_iso,),
        )

    # --- votes -----------------------------------------------------------------------------------
    async def votes(self, pid: int) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM polls_votes WHERE poll_id = ? ORDER BY ts, user_id", (pid,)
        )

    async def user_choice(self, pid: int, user_id: int | str) -> set[int]:
        rows = await self.db.fetchall(
            "SELECT option_index FROM polls_votes WHERE poll_id = ? AND user_id = ?", (pid, str(user_id))
        )
        return {int(r["option_index"]) for r in rows}

    async def set_choice(self, pid: int, user_id: int | str, choice: set[int]) -> None:
        """Remplace les votes du membre par ``choice`` (garde l'horodatage des votes conservés)."""
        uid = str(user_id)
        current = await self.user_choice(pid, uid)
        for idx in current - set(choice):
            await self.db.execute(
                "DELETE FROM polls_votes WHERE poll_id = ? AND user_id = ? AND option_index = ?", (pid, uid, idx)
            )
        for idx in sorted(set(choice) - current):
            await self.db.execute(
                "INSERT OR IGNORE INTO polls_votes(poll_id, user_id, option_index) VALUES (?, ?, ?)", (pid, uid, idx)
            )
