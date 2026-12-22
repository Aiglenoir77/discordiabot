"""Accès SQLite asynchrone partagé par tous les modules."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import aiosqlite

CORE_SCHEMA = """
CREATE TABLE IF NOT EXISTS module_config (
    name    TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 0,
    config  TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS module_schema (
    module     TEXT PRIMARY KEY,
    version    INTEGER NOT NULL DEFAULT 0,
    applied_at TEXT
);
CREATE TABLE IF NOT EXISTS core_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dashboard_audit (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL DEFAULT (datetime('now')),
    action  TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT ''
);
"""


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self.conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = await aiosqlite.connect(self.path)
        self.conn.row_factory = aiosqlite.Row
        await self.conn.execute("PRAGMA journal_mode=WAL")
        await self.conn.execute("PRAGMA foreign_keys=ON")
        await self.executescript(CORE_SCHEMA)

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()
            self.conn = None

    async def executescript(self, sql: str) -> None:
        assert self.conn
        await self.conn.executescript(sql)
        await self.conn.commit()

    async def execute(self, sql: str, params: tuple | dict = ()) -> int:
        """Exécute une requête d'écriture ; renvoie lastrowid."""
        assert self.conn
        cur = await self.conn.execute(sql, params)
        await self.conn.commit()
        return cur.lastrowid

    async def execute_count(self, sql: str, params: tuple | dict = ()) -> int:
        """Exécute une requête d'écriture ; renvoie le nombre de lignes touchées."""
        assert self.conn
        cur = await self.conn.execute(sql, params)
        await self.conn.commit()
        return cur.rowcount

    async def fetchone(self, sql: str, params: tuple | dict = ()) -> dict[str, Any] | None:
        assert self.conn
        async with self.conn.execute(sql, params) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def fetchall(self, sql: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
        assert self.conn
        async with self.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    # --- configuration des modules -------------------------------------------------
    async def get_module_row(self, name: str) -> dict[str, Any] | None:
        row = await self.fetchone("SELECT * FROM module_config WHERE name = ?", (name,))
        if row:
            row["config"] = json.loads(row["config"] or "{}")
        return row

    async def enabled_modules(self) -> set[str]:
        return {row["name"] for row in await self.fetchall("SELECT name FROM module_config WHERE enabled = 1")}

    async def ensure_module(self, name: str, default_config: dict, enabled: bool = False) -> None:
        await self.execute(
            "INSERT OR IGNORE INTO module_config(name, enabled, config) VALUES (?, ?, ?)",
            (name, int(enabled), json.dumps(default_config)),
        )

    async def set_module_config(self, name: str, config: dict) -> None:
        await self.execute(
            "UPDATE module_config SET config = ? WHERE name = ?", (json.dumps(config), name)
        )

    async def set_module_enabled(self, name: str, enabled: bool) -> None:
        await self.execute(
            "UPDATE module_config SET enabled = ? WHERE name = ?", (int(enabled), name)
        )

    # --- réglages du cœur (ex. langue du serveur) ---------------------------------------
    async def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = await self.fetchone("SELECT value FROM core_settings WHERE key = ?", (key,))
        return row["value"] if row else default

    async def set_setting(self, key: str, value: str) -> None:
        await self.execute(
            "INSERT INTO core_settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    async def purge_audit(self, days: int) -> int:
        """Supprime les lignes du journal d'audit plus vieilles que ``days`` jours (0 = tout conserver)."""
        if days <= 0:
            return 0
        return await self.execute_count("DELETE FROM dashboard_audit WHERE ts < datetime('now', ?)", (f"-{int(days)} days",))

    async def audit(self, action: str, details: str = "") -> None:
        await self.execute(
            "INSERT INTO dashboard_audit(action, details) VALUES (?, ?)", (action, details)
        )
