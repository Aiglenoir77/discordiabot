"""Panneau de contrôle du salon temporaire : boutons persistants (DynamicItem), fenêtres et menus."""
from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any

import discord

from discordiabot.i18n import _

from . import logic

if TYPE_CHECKING:
    from .module import TempVoiceModule

log = logging.getLogger("discordiabot.tempvoice")

ACTIONS = ("lock", "hide", "rename", "limit", "kick", "transfer", "claim")
CUSTOM_ID_RE = re.compile(r"rbot:tv:(?P<action>lock|hide|rename|limit|kick|transfer|claim):(?P<cid>[0-9]{1,20})")


def custom_id(action: str, channel_id: int) -> str:
    return f"rbot:tv:{action}:{int(channel_id)}"


def parse_custom_id(value: str) -> tuple[str, int] | None:
    m = CUSTOM_ID_RE.fullmatch(value or "")
    return (m["action"], int(m["cid"])) if m else None


def _module_of(interaction: discord.Interaction) -> "TempVoiceModule | None":
    core = getattr(interaction.client, "core", None)
    return core.modules.get("tempvoice") if core is not None else None


def button_look(action: str, *, locked: bool = False, hidden: bool = False) -> tuple[str, discord.ButtonStyle]:
    if action == "lock":
        return (_("🔓 Déverrouiller"), discord.ButtonStyle.success) if locked \
            else (_("🔒 Verrouiller"), discord.ButtonStyle.secondary)
    if action == "hide":
        return (_("👁️ Afficher"), discord.ButtonStyle.success) if hidden \
            else (_("👁️ Masquer"), discord.ButtonStyle.secondary)
    return {
        "rename": (_("✏️ Renommer"), discord.ButtonStyle.secondary),
        "limit": (_("👥 Limite"), discord.ButtonStyle.secondary),
        "kick": (_("👢 Expulser"), discord.ButtonStyle.danger),
        "transfer": (_("👑 Transférer"), discord.ButtonStyle.primary),
        "claim": (_("🎙️ Réclamer"), discord.ButtonStyle.primary),
    }[action]


class PanelButton(discord.ui.DynamicItem[discord.ui.Button], template=CUSTOM_ID_RE.pattern):
    """Bouton persistant : l'action et l'id du salon sont dans le custom_id."""

    def __init__(self, action: str, channel_id: int, *, locked: bool = False, hidden: bool = False):
        label, style = button_look(action, locked=locked, hidden=hidden)
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=custom_id(action, channel_id)))
        self.action = action
        self.channel_id = int(channel_id)

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button,
                             match: re.Match[str], /) -> "PanelButton":
        return cls(match["action"], int(match["cid"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module_of(interaction)
        if module is None:
            return
        await module.handle_button(interaction, self.action, self.channel_id)


def build_panel_view(channel_id: int, *, locked: bool = False, hidden: bool = False) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for action in ACTIONS:
        view.add_item(PanelButton(action, channel_id, locked=locked, hidden=hidden))
    return view


def panel_embed(owner_mention: str) -> discord.Embed:
    embed = discord.Embed(
        title=_("🎛️ Panneau de contrôle du salon"),
        description=_(
            "Propriétaire : %(owner)s\n\n"
            "🔒 verrouiller · 👁️ masquer · ✏️ renommer · 👥 limite de places\n"
            "👢 expulser · 👑 transférer la propriété · 🎙️ réclamer (si le propriétaire est parti)\n\n"
            "Commandes équivalentes : `/voice rename|limit|lock|unlock|kick|transfer|claim`.\n"
            "Le salon est supprimé automatiquement dès qu'il est vide.", owner=owner_mention),
        color=discord.Color.blurple(),
    )
    return embed


# --- fenêtres modales ----------------------------------------------------------------------
class RenameModal(discord.ui.Modal):
    def __init__(self, module: "TempVoiceModule", channel_id: int, current: str = ""):
        super().__init__(title=_("Renommer le salon"), timeout=300)
        self.module = module
        self.channel_id = channel_id
        self.name_input = discord.ui.TextInput(label=_("Nouveau nom"), default=current[:100] or None,
                                               min_length=1, max_length=100)
        self.add_item(self.name_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.module.run_action(interaction, "rename", self.channel_id, value=str(self.name_input.value))


class LimitModal(discord.ui.Modal):
    def __init__(self, module: "TempVoiceModule", channel_id: int, current: int = 0):
        super().__init__(title=_("Limite de places"), timeout=300)
        self.module = module
        self.channel_id = channel_id
        self.limit_input = discord.ui.TextInput(label=_("Nombre de places (0 = illimité, max 99)"),
                                                default=str(current), min_length=1, max_length=2)
        self.add_item(self.limit_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        raw = str(self.limit_input.value).strip()
        if not raw.isdigit():
            with self.module.member_locale(interaction):
                text = _("Indique un nombre entre 0 et 99.")
            await interaction.response.send_message(text, ephemeral=True)
            return
        await self.module.run_action(interaction, "limit", self.channel_id, value=logic.clamp_user_limit(raw))


# --- menus de sélection éphémères -------------------------------------------------------------
class MemberPickView(discord.ui.View):
    """Liste des membres présents (hors soi-même) pour expulser ou transférer."""

    def __init__(self, module: "TempVoiceModule", channel_id: int, action: str, members: list[Any]):
        super().__init__(timeout=120)
        self.module = module
        self.channel_id = channel_id
        self.action = action
        placeholder = _("Membre à expulser") if action == "kick" else _("Nouveau propriétaire")
        options = [discord.SelectOption(label=str(getattr(m, "display_name", m))[:100], value=str(m.id))
                   for m in members[:25]]
        select = discord.ui.Select(placeholder=placeholder, options=options, min_values=1, max_values=1)
        select.callback = self._picked
        self.select = select
        self.add_item(select)

    async def _picked(self, interaction: discord.Interaction) -> None:
        await self.module.run_action(interaction, self.action, self.channel_id, value=int(self.select.values[0]))
