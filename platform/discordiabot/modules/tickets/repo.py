"""Accès aux tables tickets_panels, tickets_categories et tickets (toujours via core.db, jamais mémorisé)."""
from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from .logic import db_time, id_list, normalize_questions

if TYPE_CHECKING:
    from discordiabot.core import Core

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets_panels (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    channel_id  TEXT NOT NULL DEFAULT '',
    message_id  TEXT NOT NULL DEFAULT '',
    title       TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    color       TEXT NOT NULL DEFAULT '#5865F2',
    style       TEXT NOT NULL DEFAULT 'buttons',
    enabled     INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS tickets_categories (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    panel_id            INTEGER NOT NULL REFERENCES tickets_panels(id) ON DELETE CASCADE,
    label               TEXT NOT NULL DEFAULT '',
    emoji               TEXT NOT NULL DEFAULT '',
    description         TEXT NOT NULL DEFAULT '',
    staff_role_ids      TEXT NOT NULL DEFAULT '[]',
    discord_category_id TEXT NOT NULL DEFAULT '',
    name_template       TEXT NOT NULL DEFAULT 'ticket-{number}-{username}',
    welcome_message     TEXT NOT NULL DEFAULT '',
    questions           TEXT NOT NULL DEFAULT '[]',
    position            INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS tickets_categories_panel ON tickets_categories(panel_id, position);
CREATE TABLE IF NOT EXISTS tickets (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    number          INTEGER NOT NULL UNIQUE,
    panel_id        INTEGER,
    category_id     INTEGER,
    category_label  TEXT NOT NULL DEFAULT '',
    staff_role_ids  TEXT NOT NULL DEFAULT '[]',
    channel_id      TEXT NOT NULL DEFAULT '',
    author_id       TEXT NOT NULL,
    author_name     TEXT NOT NULL DEFAULT '',
    claimed_by      TEXT NOT NULL DEFAULT '',
    claimed_by_name TEXT NOT NULL DEFAULT '',
    claimed_at      TEXT,
    status          TEXT NOT NULL DEFAULT 'open',
    opened_at       TEXT NOT NULL DEFAULT (datetime('now')),
    closed_at       TEXT,
    closed_by       TEXT NOT NULL DEFAULT '',
    closed_by_name  TEXT NOT NULL DEFAULT '',
    close_reason    TEXT NOT NULL DEFAULT '',
    answers         TEXT NOT NULL DEFAULT '[]',
    transcript_path TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS tickets_channel ON tickets(channel_id);
CREATE INDEX IF NOT EXISTS tickets_author ON tickets(author_id, status);
CREATE INDEX IF NOT EXISTS tickets_status ON tickets(status, opened_at);
"""

PANEL_FIELDS = ("channel_id", "title", "description", "color", "style", "enabled")
CATEGORY_FIELDS = ("label", "emoji", "description", "staff_role_ids", "discord_category_id", "name_template",
                   "welcome_message", "questions")


def _decode_category(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    row["staff_role_ids"] = id_list(row.get("staff_role_ids") or "[]")
    row["questions"] = normalize_questions(row.get("questions") or "[]")
    return row


def _decode_ticket(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    row["staff_role_ids"] = id_list(row.get("staff_role_ids") or "[]")
    try:
        answers = json.loads(row.get("answers") or "[]")
    except ValueError:
        answers = []
    row["answers"] = answers if isinstance(answers, list) else []
    return row


class TicketsRepo:
    def __init__(self, core: "Core"):
        self.core = core

    @property
    def db(self):
        return self.core.db

    # --- panneaux --------------------------------------------------------------------------
    async def list_panels(self) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT p.*, (SELECT COUNT(*) FROM tickets_categories c WHERE c.panel_id = p.id) AS category_count"
            " FROM tickets_panels p ORDER BY p.id"
        )

    async def get_panel(self, panel_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM tickets_panels WHERE id = ?", (int(panel_id),))

    async def create_panel(self, data: dict[str, Any]) -> int:
        values = {k: data[k] for k in PANEL_FIELDS if k in data}
        cols = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        return await self.db.execute(f"INSERT INTO tickets_panels({cols}) VALUES ({marks})", tuple(values.values()))

    async def update_panel(self, panel_id: int, data: dict[str, Any]) -> None:
        values = {k: data[k] for k in PANEL_FIELDS if k in data}
        if values:
            sets = ", ".join(f"{k} = ?" for k in values)
            await self.db.execute(f"UPDATE tickets_panels SET {sets} WHERE id = ?", (*values.values(), int(panel_id)))

    async def set_message(self, panel_id: int, message_id: Any) -> None:
        await self.db.execute("UPDATE tickets_panels SET message_id = ? WHERE id = ?",
                              (str(message_id or ""), int(panel_id)))

    async def clear_message(self, message_id: Any) -> None:
        await self.db.execute("UPDATE tickets_panels SET message_id = '' WHERE message_id = ?", (str(message_id),))

    async def delete_panel(self, panel_id: int) -> None:
        await self.db.execute("DELETE FROM tickets_categories WHERE panel_id = ?", (int(panel_id),))
        await self.db.execute("DELETE FROM tickets_panels WHERE id = ?", (int(panel_id),))

    # --- catégories ------------------------------------------------------------------------
    async def categories(self, panel_id: int) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT * FROM tickets_categories WHERE panel_id = ? ORDER BY position, id", (int(panel_id),))
        return [_decode_category(r) for r in rows]

    async def get_category(self, category_id: int) -> dict[str, Any] | None:
        return _decode_category(
            await self.db.fetchone("SELECT * FROM tickets_categories WHERE id = ?", (int(category_id),)))

    async def all_categories(self) -> list[dict[str, Any]]:
        rows = await self.db.fetchall("SELECT * FROM tickets_categories ORDER BY panel_id, position, id")
        return [_decode_category(r) for r in rows]

    async def save_categories(self, panel_id: int, categories: list[dict[str, Any]]) -> list[int]:
        """Remplace les catégories du panneau en conservant les ids existants (boutons publiés valides)."""
        existing = {c["id"] for c in await self.categories(panel_id)}
        kept: list[int] = []
        for position, cat in enumerate(categories):
            values = (
                str(cat.get("label") or ""), str(cat.get("emoji") or ""), str(cat.get("description") or ""),
                json.dumps(id_list(cat.get("staff_role_ids") or [])), str(cat.get("discord_category_id") or ""),
                str(cat.get("name_template") or ""), str(cat.get("welcome_message") or ""),
                json.dumps(normalize_questions(cat.get("questions") or []), ensure_ascii=False),
            )
            cat_id = cat.get("id")
            if cat_id in existing and cat_id not in kept:
                await self.db.execute(
                    "UPDATE tickets_categories SET label = ?, emoji = ?, description = ?, staff_role_ids = ?,"
                    " discord_category_id = ?, name_template = ?, welcome_message = ?, questions = ?, position = ?"
                    " WHERE id = ?", (*values, position, cat_id))
            else:
                cat_id = await self.db.execute(
                    "INSERT INTO tickets_categories(panel_id, label, emoji, description, staff_role_ids,"
                    " discord_category_id, name_template, welcome_message, questions, position)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (int(panel_id), *values, position))
            kept.append(cat_id)
        for stale in existing - set(kept):
            await self.db.execute("DELETE FROM tickets_categories WHERE id = ?", (stale,))
        return kept

    # --- tickets ---------------------------------------------------------------------------
    async def next_number(self) -> int:
        row = await self.db.fetchone("SELECT COALESCE(MAX(number), 0) + 1 AS n FROM tickets")
        return int(row["n"])

    async def create_ticket(self, *, number: int, panel_id: int | None, category: dict[str, Any], author_id: Any,
                            author_name: str, answers: list[dict[str, Any]], opened_at: str | None = None) -> int:
        return await self.db.execute(
            "INSERT INTO tickets(number, panel_id, category_id, category_label, staff_role_ids, author_id,"
            " author_name, answers, opened_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (int(number), panel_id, category.get("id"), str(category.get("label") or ""),
             json.dumps(id_list(category.get("staff_role_ids") or [])), str(author_id), str(author_name),
             json.dumps(answers, ensure_ascii=False), opened_at or db_time()),
        )

    async def delete_ticket(self, ticket_id: int) -> None:
        await self.db.execute("DELETE FROM tickets WHERE id = ?", (int(ticket_id),))

    async def set_channel(self, ticket_id: int, channel_id: Any) -> None:
        await self.db.execute("UPDATE tickets SET channel_id = ? WHERE id = ?", (str(channel_id), int(ticket_id)))

    async def get_ticket(self, ticket_id: int) -> dict[str, Any] | None:
        return _decode_ticket(await self.db.fetchone("SELECT * FROM tickets WHERE id = ?", (int(ticket_id),)))

    async def ticket_by_channel(self, channel_id: Any) -> dict[str, Any] | None:
        return _decode_ticket(await self.db.fetchone(
            "SELECT * FROM tickets WHERE channel_id = ? AND channel_id != '' ORDER BY id DESC LIMIT 1",
            (str(channel_id),)))

    async def count_open(self, author_id: Any, category_id: int | None = None) -> int:
        sql = "SELECT COUNT(*) AS n FROM tickets WHERE author_id = ? AND status = 'open'"
        params: tuple = (str(author_id),)
        if category_id is not None:
            sql += " AND category_id = ?"
            params += (int(category_id),)
        return int((await self.db.fetchone(sql, params))["n"])

    async def last_opened_at(self, author_id: Any) -> str | None:
        row = await self.db.fetchone("SELECT MAX(opened_at) AS t FROM tickets WHERE author_id = ?", (str(author_id),))
        return row["t"] if row else None

    async def claim(self, ticket_id: int, user_id: Any, user_name: str) -> None:
        await self.db.execute(
            "UPDATE tickets SET claimed_by = ?, claimed_by_name = ?, claimed_at = ? WHERE id = ?",
            (str(user_id), str(user_name), db_time(), int(ticket_id)))

    async def close(self, ticket_id: int, *, closed_by: Any, closed_by_name: str, reason: str,
                    transcript_path: str = "") -> None:
        await self.db.execute(
            "UPDATE tickets SET status = 'closed', closed_at = ?, closed_by = ?, closed_by_name = ?,"
            " close_reason = ?, transcript_path = ? WHERE id = ?",
            (db_time(), str(closed_by or ""), str(closed_by_name or ""), str(reason or ""), str(transcript_path or ""),
             int(ticket_id)))

    async def list_tickets(self, *, status: str = "", category_id: int | None = None, query: str = "",
                           limit: int = 200) -> list[dict[str, Any]]:
        where, params = [], []
        if status in ("open", "closed"):
            where.append("status = ?")
            params.append(status)
        if category_id is not None:
            where.append("category_id = ?")
            params.append(int(category_id))
        if query:
            where.append("(author_name LIKE ? OR author_id = ? OR CAST(number AS TEXT) = ? OR close_reason LIKE ?)")
            like = f"%{query}%"
            params += [like, query, query.lstrip("#0") or "0", like]
        sql = "SELECT * FROM tickets"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(int(limit))
        return [_decode_ticket(r) for r in await self.db.fetchall(sql, tuple(params))]

    async def stats(self) -> dict[str, Any]:
        open_count = (await self.db.fetchone("SELECT COUNT(*) AS n FROM tickets WHERE status = 'open'"))["n"]
        closed_30 = (await self.db.fetchone(
            "SELECT COUNT(*) AS n FROM tickets WHERE status = 'closed' AND closed_at >= datetime('now', '-30 days')"
        ))["n"]
        claim = await self.db.fetchone(
            "SELECT AVG((julianday(claimed_at) - julianday(opened_at)) * 86400) AS s, COUNT(*) AS n FROM tickets"
            " WHERE claimed_at IS NOT NULL AND opened_at >= datetime('now', '-30 days')")
        resolve = await self.db.fetchone(
            "SELECT AVG((julianday(closed_at) - julianday(opened_at)) * 86400) AS s FROM tickets"
            " WHERE status = 'closed' AND closed_at >= datetime('now', '-30 days')")
        total = (await self.db.fetchone("SELECT COUNT(*) AS n FROM tickets"))["n"]
        return {"open": open_count, "closed_30d": closed_30, "avg_claim_seconds": claim["s"],
                "claimed_30d": claim["n"], "avg_resolve_seconds": resolve["s"], "total": total}
