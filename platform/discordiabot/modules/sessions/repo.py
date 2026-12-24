"""Accès SQLite du module sessions (sessions_games, sessions, sessions_participants)."""
from __future__ import annotations

import json
from typing import Any

from discordiabot.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions_games (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    image_url  TEXT NOT NULL DEFAULT '',
    color      TEXT NOT NULL DEFAULT '#6B97FF',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sessions (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    game             TEXT NOT NULL,
    description      TEXT NOT NULL DEFAULT '',
    starts_at_utc    TEXT NOT NULL,
    duration_min     INTEGER NOT NULL DEFAULT 120,
    slots            INTEGER NOT NULL DEFAULT 5,
    organizer_id     TEXT,
    role_id          TEXT NOT NULL DEFAULT '',
    channel_id       TEXT NOT NULL DEFAULT '',
    message_id       TEXT,
    thread_id        TEXT,
    voice_channel_id TEXT,
    voice_used       INTEGER NOT NULL DEFAULT 0,
    event_id         TEXT,
    status           TEXT NOT NULL DEFAULT 'planned',
    locked           INTEGER NOT NULL DEFAULT 0,
    recurrence       TEXT NOT NULL DEFAULT '',
    parent_id        INTEGER,
    next_generated   INTEGER NOT NULL DEFAULT 0,
    reminders_sent   TEXT NOT NULL DEFAULT '[]',
    started_at_utc   TEXT,
    ended_at_utc     TEXT,
    created_at       TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS sessions_due ON sessions(status, starts_at_utc);
CREATE TABLE IF NOT EXISTS sessions_participants (
    session_id INTEGER NOT NULL,
    user_id    TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'going',
    ts         TEXT NOT NULL,
    PRIMARY KEY (session_id, user_id)
);
"""

FIELDS = ("game", "description", "starts_at_utc", "duration_min", "slots", "organizer_id", "role_id", "channel_id",
          "recurrence", "parent_id", "locked")
UPDATABLE = FIELDS + ("message_id", "thread_id", "voice_channel_id", "voice_used", "event_id", "status",
                      "next_generated", "reminders_sent", "started_at_utc", "ended_at_utc")


class Repo:
    def __init__(self, db: Database):
        self.db = db

    # --- jeux ----------------------------------------------------------------------------------------
    async def games(self) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM sessions_games ORDER BY name COLLATE NOCASE")

    async def game_by_name(self, name: str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM sessions_games WHERE name = ? COLLATE NOCASE", (name.strip(),))

    async def upsert_game(self, name: str, color: str, image_url: str) -> int:
        existing = await self.game_by_name(name)
        if existing:
            await self.db.execute("UPDATE sessions_games SET name = ?, color = ?, image_url = ? WHERE id = ?",
                                  (name, color, image_url, existing["id"]))
            return int(existing["id"])
        return await self.db.execute("INSERT INTO sessions_games(name, color, image_url) VALUES (?, ?, ?)",
                                     (name, color, image_url))

    async def delete_game(self, gid: int) -> dict[str, Any] | None:
        row = await self.db.fetchone("SELECT * FROM sessions_games WHERE id = ?", (gid,))
        if row:
            await self.db.execute("DELETE FROM sessions_games WHERE id = ?", (gid,))
        return row

    # --- sessions ------------------------------------------------------------------------------------
    async def create(self, data: dict[str, Any]) -> int:
        cols = [f for f in FIELDS if f in data]
        return await self.db.execute(
            f"INSERT INTO sessions({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
            tuple(data[c] for c in cols),
        )

    async def get(self, sid: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM sessions WHERE id = ?", (sid,))

    async def update(self, sid: int, **values: Any) -> None:
        cols = [k for k in values if k in UPDATABLE]
        if not cols:
            return
        params = [json.dumps(values[c]) if isinstance(values[c], list) else values[c] for c in cols]
        await self.db.execute(f"UPDATE sessions SET {', '.join(c + ' = ?' for c in cols)} WHERE id = ?",
                              (*params, sid))

    async def delete(self, sid: int) -> None:
        await self.db.execute("DELETE FROM sessions_participants WHERE session_id = ?", (sid,))
        await self.db.execute("DELETE FROM sessions WHERE id = ?", (sid,))

    _LIST = ("SELECT s.*, "
             "(SELECT COUNT(*) FROM sessions_participants p WHERE p.session_id = s.id AND p.status = 'going') AS going, "
             "(SELECT COUNT(*) FROM sessions_participants p WHERE p.session_id = s.id AND p.status = 'waitlist') AS waiting, "
             "(SELECT COUNT(*) FROM sessions_participants p WHERE p.session_id = s.id AND p.status = 'maybe') AS maybes "
             "FROM sessions s")

    async def upcoming(self, limit: int = 200) -> list[dict[str, Any]]:
        return await self.db.fetchall(self._LIST + " WHERE s.status IN ('planned', 'live') ORDER BY s.starts_at_utc "
                                      "LIMIT ?", (limit,))

    async def past(self, limit: int = 50) -> list[dict[str, Any]]:
        return await self.db.fetchall(self._LIST + " WHERE s.status IN ('done', 'cancelled') "
                                      "ORDER BY s.starts_at_utc DESC LIMIT ?", (limit,))

    async def between(self, start_iso: str, end_iso: str) -> list[dict[str, Any]]:
        return await self.db.fetchall(self._LIST + " WHERE s.starts_at_utc >= ? AND s.starts_at_utc < ? "
                                      "ORDER BY s.starts_at_utc", (start_iso, end_iso))

    async def active(self) -> list[dict[str, Any]]:
        """Sessions que la boucle doit surveiller (prévues, en cours, ou terminées avec un vocal à nettoyer)."""
        return await self.db.fetchall(
            "SELECT * FROM sessions WHERE status IN ('planned', 'live') "
            "OR (voice_channel_id IS NOT NULL AND voice_channel_id != '') ORDER BY starts_at_utc")

    async def by_voice(self, channel_id: int | str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM sessions WHERE voice_channel_id = ?", (str(channel_id),))

    async def for_user(self, user_id: int | str) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            self._LIST + " LEFT JOIN sessions_participants me ON me.session_id = s.id AND me.user_id = ? "
            "WHERE s.status IN ('planned', 'live') AND (s.organizer_id = ? OR me.status IN ('going', 'maybe', 'waitlist')) "
            "ORDER BY s.starts_at_utc", (str(user_id), str(user_id)))

    # --- participants --------------------------------------------------------------------------------
    async def participants(self, sid: int) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM sessions_participants WHERE session_id = ? ORDER BY ts, user_id", (sid,))

    async def participant(self, sid: int, user_id: int | str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM sessions_participants WHERE session_id = ? AND user_id = ?",
                                      (sid, str(user_id)))

    async def set_participant(self, sid: int, user_id: int | str, status: str, ts: str) -> None:
        await self.db.execute(
            "INSERT INTO sessions_participants(session_id, user_id, status, ts) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(session_id, user_id) DO UPDATE SET status = excluded.status, ts = excluded.ts",
            (sid, str(user_id), status, ts))
