"""Accès aux tables rolemenus_menus et rolemenus_options (toujours via core.db, jamais mémorisé)."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from discordiabot.core import Core

SCHEMA = """
CREATE TABLE IF NOT EXISTS rolemenus_menus (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT NOT NULL,
    channel_id       TEXT NOT NULL DEFAULT '',
    message_id       TEXT NOT NULL DEFAULT '',
    title            TEXT NOT NULL DEFAULT '',
    description      TEXT NOT NULL DEFAULT '',
    color            TEXT NOT NULL DEFAULT '#5865F2',
    style            TEXT NOT NULL DEFAULT 'buttons',
    mode             TEXT NOT NULL DEFAULT 'normal',
    max_roles        INTEGER NOT NULL DEFAULT 0,
    required_role_id TEXT NOT NULL DEFAULT '',
    enabled          INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS rolemenus_menus_message ON rolemenus_menus(message_id);
CREATE TABLE IF NOT EXISTS rolemenus_options (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    menu_id      INTEGER NOT NULL REFERENCES rolemenus_menus(id) ON DELETE CASCADE,
    role_id      TEXT NOT NULL,
    label        TEXT NOT NULL DEFAULT '',
    emoji        TEXT NOT NULL DEFAULT '',
    description  TEXT NOT NULL DEFAULT '',
    button_style TEXT NOT NULL DEFAULT 'secondary',
    position     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS rolemenus_options_menu ON rolemenus_options(menu_id, position);
"""

MENU_FIELDS = ("name", "channel_id", "title", "description", "color", "style", "mode", "max_roles",
               "required_role_id", "enabled")
OPTION_FIELDS = ("role_id", "label", "emoji", "description", "button_style")


class RoleMenuRepo:
    def __init__(self, core: "Core"):
        self.core = core

    @property
    def db(self):
        return self.core.db

    # --- menus -----------------------------------------------------------------------------
    async def list_menus(self) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT m.*, (SELECT COUNT(*) FROM rolemenus_options o WHERE o.menu_id = m.id) AS option_count"
            " FROM rolemenus_menus m ORDER BY m.id"
        )

    async def get_menu(self, menu_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM rolemenus_menus WHERE id = ?", (int(menu_id),))

    async def get_menu_by_message(self, message_id: int | str) -> dict[str, Any] | None:
        return await self.db.fetchone(
            "SELECT * FROM rolemenus_menus WHERE message_id = ? ORDER BY id LIMIT 1", (str(message_id),)
        )

    async def create_menu(self, data: dict[str, Any]) -> int:
        values = {k: data.get(k) for k in MENU_FIELDS if k in data}
        values.setdefault("name", "Menu")
        cols = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        return await self.db.execute(
            f"INSERT INTO rolemenus_menus({cols}) VALUES ({marks})", tuple(values.values())
        )

    async def update_menu(self, menu_id: int, data: dict[str, Any]) -> None:
        values = {k: data[k] for k in MENU_FIELDS if k in data}
        if not values:
            return
        sets = ", ".join(f"{k} = ?" for k in values)
        await self.db.execute(
            f"UPDATE rolemenus_menus SET {sets} WHERE id = ?", (*values.values(), int(menu_id))
        )

    async def set_message(self, menu_id: int, message_id: int | str | None) -> None:
        await self.db.execute(
            "UPDATE rolemenus_menus SET message_id = ? WHERE id = ?", (str(message_id or ""), int(menu_id))
        )

    async def clear_message(self, message_id: int | str) -> None:
        await self.db.execute(
            "UPDATE rolemenus_menus SET message_id = '' WHERE message_id = ?", (str(message_id),)
        )

    async def delete_menu(self, menu_id: int) -> None:
        await self.db.execute("DELETE FROM rolemenus_options WHERE menu_id = ?", (int(menu_id),))
        await self.db.execute("DELETE FROM rolemenus_menus WHERE id = ?", (int(menu_id),))

    async def duplicate_menu(self, menu_id: int) -> int | None:
        menu = await self.get_menu(menu_id)
        if menu is None:
            return None
        data = {k: menu[k] for k in MENU_FIELDS}
        data["name"] = f"{menu['name']} (copie)"[:100]
        new_id = await self.create_menu(data)
        await self.save_options(new_id, [{k: o[k] for k in OPTION_FIELDS} for o in await self.options(menu_id)])
        return new_id

    # --- options ---------------------------------------------------------------------------
    async def options(self, menu_id: int) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM rolemenus_options WHERE menu_id = ? ORDER BY position, id", (int(menu_id),)
        )

    async def save_options(self, menu_id: int, options: list[dict[str, Any]]) -> list[int]:
        """Remplace les options du menu en conservant les ids existants (les boutons déjà publiés
        restent valides). Une option avec un « id » appartenant au menu est mise à jour, sinon créée ;
        les options absentes sont supprimées. Renvoie les ids dans l'ordre."""
        existing = {o["id"] for o in await self.options(menu_id)}
        kept: list[int] = []
        for position, opt in enumerate(options):
            values = tuple(str(opt.get(k) or ("secondary" if k == "button_style" else "")) for k in OPTION_FIELDS)
            opt_id = opt.get("id")
            try:
                opt_id = int(opt_id) if opt_id not in (None, "") else None
            except (TypeError, ValueError):
                opt_id = None
            if opt_id in existing and opt_id not in kept:
                await self.db.execute(
                    "UPDATE rolemenus_options SET role_id = ?, label = ?, emoji = ?, description = ?,"
                    " button_style = ?, position = ? WHERE id = ?",
                    (*values, position, opt_id),
                )
            else:
                opt_id = await self.db.execute(
                    "INSERT INTO rolemenus_options(menu_id, role_id, label, emoji, description, button_style,"
                    " position) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (int(menu_id), *values, position),
                )
            kept.append(opt_id)
        for stale in existing - set(kept):
            await self.db.execute("DELETE FROM rolemenus_options WHERE id = ?", (stale,))
        return kept
