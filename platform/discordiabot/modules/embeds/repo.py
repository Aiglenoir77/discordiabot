"""Accès SQLite du constructeur d'embeds (modèles enregistrés et messages publiés)."""
from __future__ import annotations

import json
from typing import Any

from discordiabot.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS embeds_templates (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    payload    TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS embeds_posts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    template_id INTEGER REFERENCES embeds_templates(id) ON DELETE SET NULL,
    channel_id  TEXT NOT NULL,
    message_id  TEXT NOT NULL,
    ts          TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS embeds_posts_template ON embeds_posts(template_id);
"""


def _tpl(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    try:
        row["payload"] = json.loads(row["payload"] or "{}")
    except json.JSONDecodeError:
        row["payload"] = {}
    return row


class Repo:
    def __init__(self, db: Database):
        self.db = db

    # --- modèles -------------------------------------------------------------------------
    async def list_templates(self) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT t.*, (SELECT COUNT(*) FROM embeds_posts p WHERE p.template_id = t.id) AS posts "
            "FROM embeds_templates t ORDER BY t.updated_at DESC, t.id DESC"
        )
        return [_tpl(r) for r in rows]

    async def get_template(self, template_id: int) -> dict[str, Any] | None:
        return _tpl(await self.db.fetchone("SELECT * FROM embeds_templates WHERE id = ?", (template_id,)))

    async def create_template(self, name: str, payload: dict) -> int:
        return await self.db.execute(
            "INSERT INTO embeds_templates(name, payload) VALUES (?, ?)",
            (name, json.dumps(payload, ensure_ascii=False)),
        )

    async def update_template(self, template_id: int, name: str, payload: dict) -> None:
        await self.db.execute(
            "UPDATE embeds_templates SET name = ?, payload = ?, updated_at = datetime('now') WHERE id = ?",
            (name, json.dumps(payload, ensure_ascii=False), template_id),
        )

    async def delete_template(self, template_id: int) -> None:
        await self.db.execute("DELETE FROM embeds_templates WHERE id = ?", (template_id,))

    # --- publications ----------------------------------------------------------------------
    async def add_post(self, template_id: int | None, channel_id: int | str, message_id: int | str) -> int:
        return await self.db.execute(
            "INSERT INTO embeds_posts(template_id, channel_id, message_id) VALUES (?, ?, ?)",
            (template_id, str(channel_id), str(message_id)),
        )

    async def get_post(self, post_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM embeds_posts WHERE id = ?", (post_id,))

    async def find_post(self, channel_id: int | str, message_id: int | str) -> dict[str, Any] | None:
        return await self.db.fetchone(
            "SELECT * FROM embeds_posts WHERE channel_id = ? AND message_id = ? ORDER BY id DESC LIMIT 1",
            (str(channel_id), str(message_id)),
        )

    async def touch_post(self, post_id: int, template_id: int | None) -> None:
        await self.db.execute(
            "UPDATE embeds_posts SET template_id = ?, ts = datetime('now') WHERE id = ?", (template_id, post_id)
        )

    async def delete_post(self, post_id: int) -> None:
        await self.db.execute("DELETE FROM embeds_posts WHERE id = ?", (post_id,))

    async def posts(self, template_id: int | None = None, limit: int = 50) -> list[dict[str, Any]]:
        sql = ("SELECT p.*, t.name AS template_name FROM embeds_posts p "
               "LEFT JOIN embeds_templates t ON t.id = p.template_id")
        params: tuple = ()
        if template_id is not None:
            sql += " WHERE p.template_id = ?"
            params = (template_id,)
        sql += " ORDER BY p.ts DESC, p.id DESC LIMIT ?"
        return await self.db.fetchall(sql, params + (limit,))
