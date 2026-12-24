"""Composants Discord du module tickets : panneau (DynamicItem), contrôles du ticket, fenêtres modales."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

import discord

from discordiabot.i18n import _, lazy_gettext

from .logic import (
    ANSWER_MAX_LONG,
    ANSWER_MAX_SHORT,
    MAX_CATEGORIES,
    MAX_LABEL,
    MAX_OPTION_DESCRIPTION,
    MAX_QUESTION_LABEL,
    MAX_QUESTIONS,
    MAX_TITLE,
    parse_color,
)

if TYPE_CHECKING:
    from .module import TicketsModule

OPEN_BUTTON_TEMPLATE = r"rbot:tk:(?P<panel>\d{1,20}):(?P<cat>\d{1,20})"
OPEN_SELECT_TEMPLATE = r"rbot:tksel:(?P<panel>\d{1,20})"
CONTROL_ACTIONS = ("close", "claim", "add", "transcript", "delete")
CONTROL_TEMPLATE = r"rbot:tkc:(?P<action>close|claim|add|transcript|delete):(?P<ticket>\d{1,20})"
SELECT_PLACEHOLDER = lazy_gettext("Choisis le type de demande…")

_CUSTOM_EMOJI_RE = re.compile(r"<(a?):([A-Za-z0-9_]{2,32}):(\d{15,25})>")


def open_button_id(panel_id: int, category_id: int) -> str:
    return f"rbot:tk:{int(panel_id)}:{int(category_id)}"


def open_select_id(panel_id: int) -> str:
    return f"rbot:tksel:{int(panel_id)}"


def control_id(action: str, ticket_id: int) -> str:
    return f"rbot:tkc:{action}:{int(ticket_id)}"


def parse_emoji(value: Any) -> discord.PartialEmoji | None:
    text = str(value or "").strip()
    if not text:
        return None
    m = _CUSTOM_EMOJI_RE.fullmatch(text)
    if m:
        return discord.PartialEmoji(name=m[2], id=int(m[3]), animated=bool(m[1]))
    if len(text) > 8 or any(c.isalnum() and c.isascii() for c in text):
        return None  # pas un emoji unicode plausible : ignoré plutôt que refusé par Discord
    return discord.PartialEmoji(name=text)


def _module(interaction: discord.Interaction) -> "TicketsModule | None":
    core = getattr(interaction.client, "core", None)
    return core.modules.get("tickets") if core is not None else None


# --- panneau ---------------------------------------------------------------------------------
class TicketOpenButton(discord.ui.DynamicItem[discord.ui.Button], template=OPEN_BUTTON_TEMPLATE):
    def __init__(self, panel_id: int, category_id: int, *, label: str | None = None,
                 emoji: discord.PartialEmoji | None = None, row: int | None = None):
        super().__init__(
            discord.ui.Button(label=label or None, emoji=emoji, style=discord.ButtonStyle.primary,
                              custom_id=open_button_id(panel_id, category_id)),
            row=row,
        )
        self.panel_id = panel_id
        self.category_id = category_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["panel"]), int(match["cat"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module(interaction)
        if module is not None:
            await module.handle_open(interaction, self.panel_id, self.category_id)


class TicketOpenSelect(discord.ui.DynamicItem[discord.ui.Select], template=OPEN_SELECT_TEMPLATE):
    def __init__(self, panel_id: int, *, options: list[discord.SelectOption] | None = None):
        super().__init__(
            discord.ui.Select(custom_id=open_select_id(panel_id), placeholder=str(SELECT_PLACEHOLDER),
                              min_values=1, max_values=1,
                              options=options or [discord.SelectOption(label="-", value="0")]),
            row=0,
        )
        self.panel_id = panel_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Select, match):
        return cls(int(match["panel"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module(interaction)
        if module is None:
            return
        values = list(getattr(self.item, "values", None) or (interaction.data or {}).get("values", []))
        if not values or not str(values[0]).isdigit():
            return
        await module.handle_open(interaction, self.panel_id, int(values[0]), reset_select=True)


def build_panel_embed(panel: dict[str, Any]) -> discord.Embed:
    return discord.Embed(
        title=(panel.get("title") or "").strip()[:MAX_TITLE] or None,
        description=(panel.get("description") or "").strip()[:4000] or None,
        colour=parse_color(panel.get("color")),
    )


def build_panel_view(panel: dict[str, Any], categories: list[dict[str, Any]]) -> discord.ui.View | None:
    if not categories:
        return None
    view = discord.ui.View(timeout=None)
    panel_id = int(panel["id"])
    categories = categories[:MAX_CATEGORIES]
    if panel.get("style") == "select":
        options = [
            discord.SelectOption(
                label=(c.get("label") or _("Catégorie %(i)s", i=i))[:MAX_LABEL], value=str(c["id"]),
                description=(c.get("description") or "").strip()[:MAX_OPTION_DESCRIPTION] or None,
                emoji=parse_emoji(c.get("emoji")),
            )
            for i, c in enumerate(categories, start=1)
        ]
        view.add_item(TicketOpenSelect(panel_id, options=options))
        return view
    for i, c in enumerate(categories):
        view.add_item(TicketOpenButton(panel_id, int(c["id"]), label=(c.get("label") or "")[:MAX_LABEL] or None,
                                       emoji=parse_emoji(c.get("emoji")), row=i // 5))
    return view


# --- contrôles dans le salon du ticket ------------------------------------------------------
_CONTROL_LOOK = {
    "close": (lazy_gettext("Fermer"), "🔒", discord.ButtonStyle.danger),
    "claim": (lazy_gettext("Prendre en charge"), "🙋", discord.ButtonStyle.success),
    "add": (lazy_gettext("Ajouter un membre"), "➕", discord.ButtonStyle.secondary),
    "transcript": (lazy_gettext("Transcription"), "📄", discord.ButtonStyle.secondary),
    "delete": (lazy_gettext("Supprimer le salon"), "🗑️", discord.ButtonStyle.danger),
}


class TicketControlButton(discord.ui.DynamicItem[discord.ui.Button], template=CONTROL_TEMPLATE):
    def __init__(self, action: str, ticket_id: int):
        label, emoji, style = _CONTROL_LOOK[action]
        super().__init__(discord.ui.Button(label=str(label), emoji=emoji, style=style,
                                           custom_id=control_id(action, ticket_id)))
        self.action = action
        self.ticket_id = ticket_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(match["action"], int(match["ticket"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module(interaction)
        if module is not None:
            await module.handle_control(interaction, self.action, self.ticket_id)


def build_controls_view(ticket_id: int, actions: tuple[str, ...] = ("close", "claim", "add", "transcript")
                        ) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for action in actions:
        view.add_item(TicketControlButton(action, ticket_id))
    return view


# --- fenêtres modales et vues éphémères -----------------------------------------------------
class QuestionsModal(discord.ui.Modal):
    """Questions posées à l'ouverture du ticket (0 à 5)."""

    def __init__(self, module: "TicketsModule", panel_id: int, category: dict[str, Any]):
        label = category.get("label") or _("support")
        super().__init__(title=_("Ticket : %(label)s", label=label)[:45], timeout=600)
        self.module = module
        self.panel_id = panel_id
        self.category_id = int(category["id"])
        self.inputs: list[tuple[str, discord.ui.TextInput]] = []
        for q in (category.get("questions") or [])[:MAX_QUESTIONS]:
            field = discord.ui.TextInput(
                label=q["label"][:MAX_QUESTION_LABEL],
                placeholder=(q.get("placeholder") or None),
                required=bool(q.get("required", True)),
                style=discord.TextStyle.paragraph if q.get("long") else discord.TextStyle.short,
                max_length=ANSWER_MAX_LONG if q.get("long") else ANSWER_MAX_SHORT,
            )
            self.inputs.append((q["label"], field))
            self.add_item(field)

    def answers(self) -> list[dict[str, str]]:
        return [{"question": label, "answer": str(field.value or "").strip()} for label, field in self.inputs]

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.module.open_from_interaction(interaction, self.panel_id, self.category_id, self.answers())


class CloseReasonModal(discord.ui.Modal):
    def __init__(self, module: "TicketsModule", ticket_id: int):
        super().__init__(title=_("Fermer le ticket"), timeout=300)
        self.module = module
        self.ticket_id = ticket_id
        self.reason = discord.ui.TextInput(label=_("Raison de la fermeture"), style=discord.TextStyle.paragraph,
                                           required=False, max_length=500)
        self.add_item(self.reason)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.module.close_from_interaction(interaction, self.ticket_id, str(self.reason.value or "").strip())


class ConfirmCloseView(discord.ui.View):
    def __init__(self, module: "TicketsModule", ticket_id: int):
        super().__init__(timeout=60)
        self.module = module
        self.ticket_id = ticket_id
        self.confirm.label = _("Confirmer la fermeture")
        self.with_reason.label = _("Avec une raison")

    @discord.ui.button(emoji="🔒", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.module.close_from_interaction(interaction, self.ticket_id, "")

    @discord.ui.button(emoji="✏️", style=discord.ButtonStyle.secondary)
    async def with_reason(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(CloseReasonModal(self.module, self.ticket_id))


class AddMemberView(discord.ui.View):
    def __init__(self, module: "TicketsModule", ticket_id: int):
        super().__init__(timeout=120)
        self.module = module
        self.ticket_id = ticket_id
        select = discord.ui.UserSelect(placeholder=_("Membre à ajouter au ticket"), min_values=1, max_values=1)
        select.callback = self._picked
        self.select = select
        self.add_item(select)

    async def _picked(self, interaction: discord.Interaction) -> None:
        users = list(self.select.values)
        if users:
            await self.module.member_action(interaction, self.ticket_id, "add", users[0])
