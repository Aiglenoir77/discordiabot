"""Accès SQLite du module Niveaux & XP."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .logic import level_from_total_xp

if TYPE_CHECKING:
    from discordiabot.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS levels_members (
    user_id         TEXT PRIMARY KEY,
    username        TEXT NOT NULL DEFAULT '',
    avatar_url      TEXT NOT NULL DEFAULT '',
    xp              INTEGER NOT NULL DEFAULT 0,
    level           INTEGER NOT NULL DEFAULT 0,
    messages        INTEGER NOT NULL DEFAULT 0,
    voice_minutes   INTEGER NOT NULL DEFAULT 0,
    last_message_ts REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS levels_members_xp ON levels_members(xp DESC);
CREATE TABLE IF NOT EXISTS levels_events (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        REAL NOT NULL,
    user_id   TEXT NOT NULL,
    username  TEXT NOT NULL DEFAULT '',
    old_level INTEGER NOT NULL DEFAULT 0,
    new_level INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS levels_events_ts ON levels_events(ts DESC);
"""


class LevelsRepo:
    def __init__(self, db: "Database"):
        self.db = db

    async def get(self, user_id: int | str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM levels_members WHERE user_id = ?", (str(user_id),))

    async def _ensure(self, user_id: str, username: str | None, avatar_url: str | None) -> None:
        await self.db.execute(
            "INSERT OR IGNORE INTO levels_members(user_id, username, avatar_url) VALUES (?, ?, ?)",
            (user_id, username or "", avatar_url or ""),
        )
        if username is not None or avatar_url is not None:
            await self.db.execute(
                "UPDATE levels_members SET username = COALESCE(?, username), avatar_url = COALESCE(?, avatar_url)"
                " WHERE user_id = ?",
                (username, avatar_url, user_id),
            )

    async def add_xp(self, user_id: int | str, amount: int, *, username: str | None = None,
                     avatar_url: str | None = None, message_ts: float | None = None,
                     voice_minutes: int = 0) -> tuple[int, int]:
        """Ajoute (ou retire si négatif) de l'XP. Renvoie (ancien total, nouveau total). Jamais sous 0."""
        uid = str(user_id)
        await self._ensure(uid, username, avatar_url)
        row = await self.get(uid)
        old = int(row["xp"])
        new = max(0, old + int(amount))
        level = level_from_total_xp(new)[0]
        await self.db.execute(
            "UPDATE levels_members SET xp = ?, level = ?, messages = messages + ?,"
            " voice_minutes = voice_minutes + ?, last_message_ts = COALESCE(?, last_message_ts)"
            " WHERE user_id = ?",
            (new, level, 1 if message_ts is not None else 0, int(voice_minutes), message_ts, uid),
        )
        return old, new

    async def set_xp(self, user_id: int | str, xp: int, *, username: str | None = None,
                     avatar_url: str | None = None) -> tuple[int, int]:
        uid = str(user_id)
        await self._ensure(uid, username, avatar_url)
        row = await self.get(uid)
        old = int(row["xp"])
        new = max(0, int(xp))
        await self.db.execute("UPDATE levels_members SET xp = ?, level = ? WHERE user_id = ?",
                              (new, level_from_total_xp(new)[0], uid))
        return old, new

    async def rank(self, user_id: int | str) -> int | None:
        """Position au classement (1 = premier), None si le membre n'a pas d'entrée."""
        row = await self.get(user_id)
        if not row:
            return None
        above = await self.db.fetchone(
            "SELECT COUNT(*) AS n FROM levels_members WHERE xp > ? OR (xp = ? AND user_id < ?)",
            (row["xp"], row["xp"], row["user_id"]),
        )
        return int(above["n"]) + 1

    @staticmethod
    def _search(search: str | None) -> tuple[str, tuple]:
        q = (search or "").strip()
        if not q:
            return "", ()
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        return " AND (username LIKE ? ESCAPE '\\' OR user_id = ?)", (like, q)

    async def top(self, limit: int = 10, offset: int = 0, search: str | None = None) -> list[dict[str, Any]]:
        """Membres classés (XP > 0) par XP décroissante. Avec ``search`` : filtre sur le pseudo ou l'id ;
        chaque ligne porte alors son rang global (clé ``rank``)."""
        where, params = self._search(search)
        rows = await self.db.fetchall(
            f"SELECT * FROM levels_members WHERE xp > 0{where} ORDER BY xp DESC, user_id ASC LIMIT ? OFFSET ?",
            (*params, int(limit), int(offset)),
        )
        if where:
            for r in rows:
                r["rank"] = await self.rank(r["user_id"])
        return rows

    async def count(self, search: str | None = None) -> int:
        where, params = self._search(search)
        row = await self.db.fetchone(f"SELECT COUNT(*) AS n FROM levels_members WHERE xp > 0{where}", params)
        return int(row["n"]) if row else 0

    async def all_ranked(self) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM levels_members WHERE xp > 0 ORDER BY xp DESC, user_id ASC")

    async def stats(self) -> dict[str, int]:
        row = await self.db.fetchone(
            "SELECT COUNT(*) AS members, COALESCE(SUM(xp), 0) AS xp, COALESCE(MAX(level), 0) AS max_level,"
            " COALESCE(SUM(messages), 0) AS messages, COALESCE(SUM(voice_minutes), 0) AS voice"
            " FROM levels_members WHERE xp > 0")
        return {k: int(v or 0) for k, v in (row or {}).items()}

    # --- passages de niveau ---------------------------------------------------------------
    async def add_event(self, user_id: int | str, username: str, old_level: int, new_level: int,
                        ts: float) -> None:
        await self.db.execute(
            "INSERT INTO levels_events(ts, user_id, username, old_level, new_level) VALUES (?, ?, ?, ?, ?)",
            (float(ts), str(user_id), username or "", int(old_level), int(new_level)))

    async def recent_events(self, limit: int = 10) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT e.*, m.avatar_url FROM levels_events e LEFT JOIN levels_members m ON m.user_id = e.user_id"
            " ORDER BY e.ts DESC, e.id DESC LIMIT ?", (int(limit),))

    async def count_events_since(self, ts: float) -> int:
        row = await self.db.fetchone("SELECT COUNT(*) AS n FROM levels_events WHERE ts >= ?", (float(ts),))
        return int(row["n"]) if row else 0

    async def reset(self, user_id: int | str) -> bool:
        cur = await self.get(user_id)
        if not cur:
            return False
        await self.db.execute(
            "UPDATE levels_members SET xp = 0, level = 0, messages = 0, voice_minutes = 0, last_message_ts = 0"
            " WHERE user_id = ?", (str(user_id),))
        return True

    async def reset_all(self) -> int:
        row = await self.db.fetchone("SELECT COUNT(*) AS n FROM levels_members")
        await self.db.execute("DELETE FROM levels_members")
        await self.db.execute("DELETE FROM levels_events")
        return int(row["n"]) if row else 0
