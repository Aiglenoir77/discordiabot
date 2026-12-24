"""Accès à la table customcmds_commands."""
from __future__ import annotations

import json
from typing import Any

from discordiabot.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS customcmds_commands (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    name              TEXT NOT NULL UNIQUE COLLATE NOCASE,
    description       TEXT NOT NULL DEFAULT '',
    trigger_type      TEXT NOT NULL DEFAULT 'prefix',
    aliases           TEXT NOT NULL DEFAULT '[]',
    response_type     TEXT NOT NULL DEFAULT 'text',
    content           TEXT NOT NULL DEFAULT '',
    embed_title       TEXT NOT NULL DEFAULT '',
    embed_description TEXT NOT NULL DEFAULT '',
    embed_color       TEXT NOT NULL DEFAULT '#5865F2',
    embed_image_url   TEXT NOT NULL DEFAULT '',
    embed_footer      TEXT NOT NULL DEFAULT '',
    reply             INTEGER NOT NULL DEFAULT 0,
    delete_trigger    INTEGER NOT NULL DEFAULT 0,
    ephemeral         INTEGER NOT NULL DEFAULT 0,
    dm                INTEGER NOT NULL DEFAULT 0,
    add_role_ids      TEXT NOT NULL DEFAULT '[]',
    remove_role_ids   TEXT NOT NULL DEFAULT '[]',
    toggle_role_ids   TEXT NOT NULL DEFAULT '[]',
    allowed_role_ids  TEXT NOT NULL DEFAULT '[]',
    allowed_channel_ids TEXT NOT NULL DEFAULT '[]',
    cooldown_seconds  INTEGER NOT NULL DEFAULT 0,
    uses              INTEGER NOT NULL DEFAULT 0,
    enabled           INTEGER NOT NULL DEFAULT 1,
    created_at        TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

LIST_FIELDS = ("aliases", "add_role_ids", "remove_role_ids", "toggle_role_ids", "allowed_role_ids",
               "allowed_channel_ids")
BOOL_FIELDS = ("reply", "delete_trigger", "ephemeral", "dm", "enabled")
TEXT_FIELDS = ("name", "description", "trigger_type", "response_type", "content", "embed_title",
               "embed_description", "embed_color", "embed_image_url", "embed_footer")
EDITABLE = TEXT_FIELDS + LIST_FIELDS + BOOL_FIELDS + ("cooldown_seconds",)


def _decode(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    for f in LIST_FIELDS:
        try:
            value = json.loads(row.get(f) or "[]")
        except (TypeError, ValueError):
            value = []
        row[f] = [str(v) for v in value] if isinstance(value, list) else []
    for f in BOOL_FIELDS:
        row[f] = bool(row.get(f))
    return row


def _encode(data: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for f in EDITABLE:
        if f not in data:
            continue
        v = data[f]
        if f in LIST_FIELDS:
            v = json.dumps([str(x) for x in v or []])
        elif f in BOOL_FIELDS:
            v = int(bool(v))
        elif f == "cooldown_seconds":
            v = max(0, int(v or 0))
        else:
            v = str(v or "")
        out[f] = v
    return out


class CommandRepo:
    def __init__(self, db: Database):
        self.db = db

    async def list(self) -> list[dict[str, Any]]:
        rows = await self.db.fetchall("SELECT * FROM customcmds_commands ORDER BY name")
        return [_decode(r) for r in rows]

    async def get(self, cmd_id: int) -> dict[str, Any] | None:
        return _decode(await self.db.fetchone("SELECT * FROM customcmds_commands WHERE id = ?", (cmd_id,)))

    async def get_by_name(self, name: str) -> dict[str, Any] | None:
        return _decode(await self.db.fetchone(
            "SELECT * FROM customcmds_commands WHERE name = ? COLLATE NOCASE", (name,)))

    async def find_prefix(self, word: str) -> dict[str, Any] | None:
        """Commande active à préfixe dont le nom ou un alias vaut ``word``."""
        word = word.lower()
        rows = await self.db.fetchall(
            "SELECT * FROM customcmds_commands WHERE enabled = 1 AND trigger_type IN ('prefix', 'both')")
        for r in map(_decode, rows):
            if r["name"].lower() == word or word in r["aliases"]:
                return r
        return None

    async def slash_commands(self) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT * FROM customcmds_commands WHERE enabled = 1 AND trigger_type IN ('slash', 'both') "
            "ORDER BY id")
        return [_decode(r) for r in rows]

    async def create(self, data: dict[str, Any]) -> int:
        enc = _encode(data)
        cols = ", ".join(enc)
        marks = ", ".join("?" for _ in enc)
        return await self.db.execute(f"INSERT INTO customcmds_commands({cols}) VALUES ({marks})",
                                     tuple(enc.values()))

    async def update(self, cmd_id: int, data: dict[str, Any]) -> None:
        enc = _encode(data)
        if not enc:
            return
        sets = ", ".join(f"{k} = ?" for k in enc)
        await self.db.execute(f"UPDATE customcmds_commands SET {sets} WHERE id = ?", (*enc.values(), cmd_id))

    async def delete(self, cmd_id: int) -> None:
        await self.db.execute("DELETE FROM customcmds_commands WHERE id = ?", (cmd_id,))

    async def set_enabled(self, cmd_id: int, enabled: bool) -> None:
        await self.db.execute("UPDATE customcmds_commands SET enabled = ? WHERE id = ?", (int(enabled), cmd_id))

    async def increment_uses(self, cmd_id: int) -> int:
        await self.db.execute("UPDATE customcmds_commands SET uses = uses + 1 WHERE id = ?", (cmd_id,))
        row = await self.db.fetchone("SELECT uses FROM customcmds_commands WHERE id = ?", (cmd_id,))
        return int(row["uses"]) if row else 0

    async def taken_names(self, exclude_id: int | None = None) -> set[str]:
        """Noms et alias de toutes les commandes, sauf ``exclude_id``."""
        out: set[str] = set()
        for r in await self.list():
            if exclude_id is not None and r["id"] == exclude_id:
                continue
            out.add(r["name"].lower())
            out.update(r["aliases"])
        return out

    async def duplicate(self, cmd_id: int) -> int | None:
        """Copie désactivée, nommée « nom-copie » (suffixe numérique si besoin), sans alias ni compteur."""
        src = await self.get(cmd_id)
        if not src:
            return None
        taken = await self.taken_names()
        base = src["name"][:26]
        name = f"{base}-copie"
        n = 2
        while name in taken:
            name = f"{base}-copie{n}"[:32]
            n += 1
        data = {k: src[k] for k in EDITABLE}
        data.update(name=name, aliases=[], enabled=False)
        return await self.create(data)
