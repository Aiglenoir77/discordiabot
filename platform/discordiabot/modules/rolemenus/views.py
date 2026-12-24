"""Embed et composants persistants (DynamicItem) des menus de rôles."""
from __future__ import annotations

from typing import Any

import discord

from discordiabot.i18n import _
from discordiabot.modules.rolemenus.logic import (
    MAX_DESCRIPTION,
    MAX_EMBED_DESCRIPTION,
    MAX_LABEL,
    MAX_OPTIONS,
    MAX_TITLE,
    options_lines,
    parse_color,
    parse_emoji,
)

BUTTON_TEMPLATE = r"rbot:rm:(?P<menu>\d+):(?P<opt>\d+)"
SELECT_TEMPLATE = r"rbot:rmsel:(?P<menu>\d+)"

_BUTTON_STYLES = {
    "primary": discord.ButtonStyle.primary,
    "secondary": discord.ButtonStyle.secondary,
    "success": discord.ButtonStyle.success,
    "danger": discord.ButtonStyle.danger,
}


def button_custom_id(menu_id: int, option_id: int) -> str:
    return f"rbot:rm:{menu_id}:{option_id}"


def select_custom_id(menu_id: int) -> str:
    return f"rbot:rmsel:{menu_id}"


def _module(interaction: discord.Interaction):
    core = getattr(interaction.client, "core", None)
    return core.modules.get("rolemenus") if core is not None else None


class RoleMenuButton(discord.ui.DynamicItem[discord.ui.Button], template=BUTTON_TEMPLATE):
    """Bouton d'un menu : l'identifiant encode le menu et l'option, le reste est relu en base au clic."""

    def __init__(self, menu_id: int, option_id: int, *, label: str | None = None,
                 emoji: discord.PartialEmoji | None = None, style: str = "secondary", row: int | None = None):
        super().__init__(
            discord.ui.Button(
                label=label or None,
                emoji=emoji,
                style=_BUTTON_STYLES.get(style, discord.ButtonStyle.secondary),
                custom_id=button_custom_id(menu_id, option_id),
            ),
            row=row,
        )
        self.menu_id = menu_id
        self.option_id = option_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["menu"]), int(match["opt"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module(interaction)
        if module is not None:
            await module.handle_button(interaction, self.menu_id, self.option_id)


class RoleMenuSelect(discord.ui.DynamicItem[discord.ui.Select], template=SELECT_TEMPLATE):
    """Menu déroulant : les valeurs sont les identifiants des options cochées."""

    def __init__(self, menu_id: int, *, options: list[discord.SelectOption] | None = None,
                 max_values: int = 1, placeholder: str | None = None):
        opts = options or [discord.SelectOption(label="-", value="0")]
        super().__init__(
            discord.ui.Select(
                custom_id=select_custom_id(menu_id),
                placeholder=placeholder or _("Choisis tes rôles…"),
                min_values=0,
                max_values=max(1, min(max_values, len(opts))),
                options=opts,
            ),
            row=0,
        )
        self.menu_id = menu_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Select, match):
        return cls(int(match["menu"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module(interaction)
        if module is None:
            return
        values = list(getattr(self.item, "values", None) or (interaction.data or {}).get("values", []))
        await module.handle_select(interaction, self.menu_id, values)


# --- construction ----------------------------------------------------------------------------
def build_embed(menu: dict[str, Any], options: list[dict[str, Any]]) -> discord.Embed:
    """Embed du menu ; la liste des rôles est ajoutée pour les réactions (ou si la description est vide)."""
    description = (menu.get("description") or "").strip()
    if menu.get("style") == "reactions" or not description:
        listing = options_lines(options)
        description = f"{description}\n\n{listing}".strip() if listing else description
    return discord.Embed(
        title=(menu.get("title") or "").strip()[:MAX_TITLE] or None,
        description=description[:MAX_EMBED_DESCRIPTION] or None,
        colour=parse_color(menu.get("color")),
    )


def select_max_values(menu: dict[str, Any], n_options: int) -> int:
    if menu.get("mode") == "unique":
        return 1
    max_roles = int(menu.get("max_roles") or 0)
    if max_roles <= 0:
        return max(1, n_options)
    return max(1, min(max_roles, n_options))


def build_view(menu: dict[str, Any], options: list[dict[str, Any]]) -> discord.ui.View | None:
    """Vue persistante pour les styles boutons et menu déroulant ; None pour les réactions."""
    style = menu.get("style")
    if style == "reactions" or not options:
        return None
    view = discord.ui.View(timeout=None)
    menu_id = int(menu["id"])
    options = options[:MAX_OPTIONS]
    if style == "select":
        select_options = [
            discord.SelectOption(
                label=((opt.get("label") or "").strip() or _("Rôle %(i)s", i=i))[:MAX_LABEL],
                value=str(opt["id"]),
                description=((opt.get("description") or "").strip()[:MAX_DESCRIPTION]) or None,
                emoji=parse_emoji(opt.get("emoji")),
            )
            for i, opt in enumerate(options, start=1)
        ]
        view.add_item(RoleMenuSelect(menu_id, options=select_options,
                                     max_values=select_max_values(menu, len(select_options))))
        return view
    for i, opt in enumerate(options):
        view.add_item(RoleMenuButton(
            menu_id, int(opt["id"]),
            label=(opt.get("label") or "").strip()[:MAX_LABEL] or None,
            emoji=parse_emoji(opt.get("emoji")),
            style=opt.get("button_style") or "secondary",
            row=i // 5,
        ))
    return view
