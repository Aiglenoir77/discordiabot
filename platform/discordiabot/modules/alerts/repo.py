"""Accès SQLite du module alerts (tables alerts_feeds, alerts_seen, alerts_posts)."""
from __future__ import annotations

from typing import Any, Iterable

from discordiabot.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts_feeds (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    type            TEXT NOT NULL,
    source          TEXT NOT NULL,
    name            TEXT NOT NULL DEFAULT '',
    channel_id      TEXT NOT NULL DEFAULT '',
    mention         TEXT NOT NULL DEFAULT '',
    template        TEXT NOT NULL DEFAULT '',
    embed_enabled   INTEGER NOT NULL DEFAULT 1,
    ignore_shorts   INTEGER NOT NULL DEFAULT 0,
    edit_on_end     INTEGER NOT NULL DEFAULT 0,
    enabled         INTEGER NOT NULL DEFAULT 1,
    initialized     INTEGER NOT NULL DEFAULT 0,
    last_item_id    TEXT,
    last_seen       TEXT,
    last_check      TEXT,
    last_error      TEXT NOT NULL DEFAULT '',
    error_count     INTEGER NOT NULL DEFAULT 0,
    live_stream_id  TEXT,
    live_title      TEXT,
    live_message_id TEXT,
    live_channel_id TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS alerts_seen (
    feed_id INTEGER NOT NULL REFERENCES alerts_feeds(id) ON DELETE CASCADE,
    item_id TEXT NOT NULL,
    ts      TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (feed_id, item_id)
);
CREATE TABLE IF NOT EXISTS alerts_posts (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    feed_id   INTEGER,
    feed_name TEXT NOT NULL DEFAULT '',
    feed_type TEXT NOT NULL DEFAULT '',
    ts        TEXT NOT NULL,
    item_id   TEXT NOT NULL DEFAULT '',
    title     TEXT NOT NULL DEFAULT '',
    url       TEXT NOT NULL DEFAULT '',
    status    TEXT NOT NULL,
    error     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS alerts_posts_ts ON alerts_posts(ts);
"""

#: colonnes modifiables depuis le formulaire
FIELDS = ("type", "source", "name", "channel_id", "mention", "template", "embed_enabled", "ignore_shorts",
          "edit_on_end", "enabled")


class Repo:
    def __init__(self, db: Database):
        self.db = db

    # --- abonnements -------------------------------------------------------------------------
    async def list(self) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM alerts_feeds ORDER BY enabled DESC, type, name COLLATE NOCASE, id")

    async def list_enabled(self) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM alerts_feeds WHERE enabled = 1 ORDER BY id")

    async def get(self, feed_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM alerts_feeds WHERE id = ?", (feed_id,))

    async def create(self, data: dict[str, Any]) -> int:
        cols = [f for f in FIELDS if f in data]
        return await self.db.execute(
            f"INSERT INTO alerts_feeds({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
            tuple(data[c] for c in cols),
        )

    async def update(self, feed_id: int, data: dict[str, Any], reset: bool = False) -> None:
        """Met à jour les champs du formulaire ; ``reset`` (source changée) relance l'initialisation."""
        cols = [f for f in FIELDS if f in data]
        sets = ", ".join(f"{c} = ?" for c in cols)
        extra = (", initialized = 0, last_error = '', error_count = 0, live_stream_id = NULL, "
                 "live_message_id = NULL, live_channel_id = NULL, live_title = NULL") if reset else ""
        await self.db.execute(
            f"UPDATE alerts_feeds SET {sets}{extra} WHERE id = ?", (*[data[c] for c in cols], feed_id)
        )

    async def delete(self, feed_id: int) -> None:
        await self.db.execute("DELETE FROM alerts_seen WHERE feed_id = ?", (feed_id,))
        await self.db.execute("DELETE FROM alerts_feeds WHERE id = ?", (feed_id,))

    async def set_enabled(self, feed_id: int, enabled: bool) -> None:
        await self.db.execute("UPDATE alerts_feeds SET enabled = ? WHERE id = ?", (int(enabled), feed_id))

    async def set_fields(self, feed_id: int, **fields: Any) -> None:
        if not fields:
            return
        sets = ", ".join(f"{k} = ?" for k in fields)
        await self.db.execute(f"UPDATE alerts_feeds SET {sets} WHERE id = ?", (*fields.values(), feed_id))

    async def mark_ok(self, feed_id: int, ts: str) -> None:
        await self.db.execute(
            "UPDATE alerts_feeds SET last_check = ?, last_error = '', error_count = 0 WHERE id = ?", (ts, feed_id)
        )

    async def mark_error(self, feed_id: int, ts: str, error: str) -> int:
        """Enregistre un échec ; renvoie le nombre d'échecs consécutifs."""
        await self.db.execute(
            "UPDATE alerts_feeds SET last_check = ?, last_error = ?, error_count = error_count + 1 WHERE id = ?",
            (ts, error[:300], feed_id),
        )
        row = await self.db.fetchone("SELECT error_count FROM alerts_feeds WHERE id = ?", (feed_id,))
        return int(row["error_count"]) if row else 0

    # --- éléments déjà vus -------------------------------------------------------------------
    async def seen_ids(self, feed_id: int, item_ids: Iterable[str] | None = None) -> set[str]:
        ids = list(item_ids) if item_ids is not None else None
        if ids is not None and not ids:
            return set()
        if ids is None:
            rows = await self.db.fetchall("SELECT item_id FROM alerts_seen WHERE feed_id = ?", (feed_id,))
        else:
            out: set[str] = set()
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                rows = await self.db.fetchall(
                    f"SELECT item_id FROM alerts_seen WHERE feed_id = ? AND item_id IN ({', '.join('?' for _ in chunk)})",
                    (feed_id, *chunk),
                )
                out.update(r["item_id"] for r in rows)
            return out
        return {r["item_id"] for r in rows}

    async def mark_seen(self, feed_id: int, item_ids: Iterable[str], ts: str) -> None:
        assert self.db.conn
        rows = [(feed_id, i, ts) for i in item_ids if i]
        if not rows:
            return
        await self.db.conn.executemany(
            "INSERT OR IGNORE INTO alerts_seen(feed_id, item_id, ts) VALUES (?, ?, ?)", rows
        )
        await self.db.conn.commit()

    # --- historique --------------------------------------------------------------------------
    async def record_post(self, feed: dict[str, Any], ts: str, item: dict[str, Any] | None, status: str,
                          error: str = "") -> None:
        item = item or {}
        await self.db.execute(
            "INSERT INTO alerts_posts(feed_id, feed_name, feed_type, ts, item_id, title, url, status, error) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (feed.get("id"), feed.get("name") or "", feed.get("type") or "", ts, str(item.get("id") or ""),
             (item.get("title") or "")[:300], (item.get("url") or "")[:500], status, error[:500]),
        )

    async def posts(self, limit: int = 50) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM alerts_posts ORDER BY ts DESC, id DESC LIMIT ?", (limit,))
