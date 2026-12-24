"""Accès aux tables tempvoice_hubs et tempvoice_channels."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from discordiabot.db import Database

from . import logic

SCHEMA = """
CREATE TABLE IF NOT EXISTS tempvoice_hubs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    hub_channel_id TEXT NOT NULL UNIQUE,
    category_id    TEXT,
    name_template  TEXT NOT NULL DEFAULT '🎮│Squad de {username}',
    user_limit     INTEGER NOT NULL DEFAULT 0,
    bitrate        INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tempvoice_channels (
    channel_id TEXT PRIMARY KEY,
    hub_id     INTEGER,
    owner_id   TEXT NOT NULL,
    created_at TEXT NOT NULL,
    number     INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS tempvoice_channels_owner ON tempvoice_channels(owner_id);
"""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class TempVoiceRepo:
    """``bitrate`` est stocké en kbit/s (0 = débit par défaut du serveur)."""

    def __init__(self, db: Database):
        self.db = db

    # --- hubs ------------------------------------------------------------------------------
    async def list_hubs(self) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM tempvoice_hubs ORDER BY id")

    async def get_hub(self, hub_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM tempvoice_hubs WHERE id = ?", (int(hub_id),))

    async def hub_by_channel(self, channel_id: int | str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM tempvoice_hubs WHERE hub_channel_id = ?", (str(channel_id),))

    async def add_hub(self, hub_channel_id: int | str, *, category_id: int | str | None = None,
                      name_template: str = logic.DEFAULT_TEMPLATE, user_limit: int = 0,
                      bitrate: int = 0) -> int:
        return await self.db.execute(
            "INSERT INTO tempvoice_hubs(hub_channel_id, category_id, name_template, user_limit, bitrate)"
            " VALUES (?, ?, ?, ?, ?)",
            (str(hub_channel_id), str(category_id) if category_id else None,
             name_template or logic.DEFAULT_TEMPLATE, logic.clamp_user_limit(user_limit),
             logic.clamp_bitrate_kbps(bitrate)),
        )

    async def update_hub(self, hub_id: int, *, category_id: int | str | None, name_template: str,
                         user_limit: int, bitrate: int) -> None:
        await self.db.execute(
            "UPDATE tempvoice_hubs SET category_id = ?, name_template = ?, user_limit = ?, bitrate = ?"
            " WHERE id = ?",
            (str(category_id) if category_id else None, name_template or logic.DEFAULT_TEMPLATE,
             logic.clamp_user_limit(user_limit), logic.clamp_bitrate_kbps(bitrate), int(hub_id)),
        )

    async def delete_hub(self, hub_id: int) -> None:
        await self.db.execute("DELETE FROM tempvoice_hubs WHERE id = ?", (int(hub_id),))

    # --- salons temporaires ----------------------------------------------------------------
    async def list_channels(self) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM tempvoice_channels ORDER BY created_at, channel_id")

    async def get_channel(self, channel_id: int | str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM tempvoice_channels WHERE channel_id = ?", (str(channel_id),))

    async def add_channel(self, channel_id: int | str, *, hub_id: int | None, owner_id: int | str,
                          number: int) -> None:
        await self.db.execute(
            "INSERT OR REPLACE INTO tempvoice_channels(channel_id, hub_id, owner_id, created_at, number)"
            " VALUES (?, ?, ?, ?, ?)",
            (str(channel_id), hub_id, str(owner_id), _now(), int(number)),
        )

    async def remove_channel(self, channel_id: int | str) -> None:
        await self.db.execute("DELETE FROM tempvoice_channels WHERE channel_id = ?", (str(channel_id),))

    async def set_owner(self, channel_id: int | str, owner_id: int | str) -> None:
        await self.db.execute("UPDATE tempvoice_channels SET owner_id = ? WHERE channel_id = ?",
                              (str(owner_id), str(channel_id)))

    async def owned_by(self, owner_id: int | str) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM tempvoice_channels WHERE owner_id = ?", (str(owner_id),))

    async def count_channels(self) -> int:
        row = await self.db.fetchone("SELECT COUNT(*) AS n FROM tempvoice_channels")
        return int(row["n"]) if row else 0

    async def numbers_for_hub(self, hub_id: int | None) -> list[int]:
        rows = await self.db.fetchall("SELECT number FROM tempvoice_channels WHERE hub_id IS ?", (hub_id,))
        return [r["number"] for r in rows]
