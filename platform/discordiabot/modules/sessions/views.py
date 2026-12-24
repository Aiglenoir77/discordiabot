"""Embed d'annonce et boutons persistants (DynamicItem) des sessions de jeu."""
from __future__ import annotations

from typing import Any, Mapping

import discord

from discordiabot.i18n import _, lazy_gettext, ngettext

from . import dates, logic

TEMPLATE = r"rbot:ses:(?P<id>\d+):(?P<action>go|maybe|no|cfg)"
ACTIONS = {"go": "going", "maybe": "maybe", "no": "declined"}

COLOR_CANCELLED = 0x95A5A6
COLOR_DONE = 0x2ECC71


def custom_id(sid: int, action: str) -> str:
    return f"rbot:ses:{sid}:{action}"


def _module(interaction: discord.Interaction):
    core = getattr(interaction.client, "core", None)
    return core.modules.get("sessions") if core is not None else None


class SessionButton(discord.ui.DynamicItem[discord.ui.Button], template=TEMPLATE):
    """Bouton d'annonce : l'identifiant encode la session et l'action ; tout le reste est relu en base."""

    STYLES = {
        "go": (lazy_gettext("Je viens"), "✅", discord.ButtonStyle.success),
        "maybe": (lazy_gettext("Peut-être"), "❔", discord.ButtonStyle.secondary),
        "no": (lazy_gettext("Je ne viens pas"), "❌", discord.ButtonStyle.secondary),
        "cfg": (None, "⚙️", discord.ButtonStyle.secondary),
    }

    def __init__(self, sid: int, action: str, *, disabled: bool = False):
        label, emoji, style = self.STYLES[action]
        super().__init__(discord.ui.Button(label=str(label) if label else None, emoji=emoji, style=style, custom_id=custom_id(sid, action),
                                           disabled=disabled))
        self.sid = sid
        self.action = action

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["id"]), match["action"])

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module(interaction)
        if module is None:
            return
        if self.action == "cfg":
            await module.handle_manage(interaction, self.sid)
        else:
            await module.handle_rsvp(interaction, self.sid, ACTIONS[self.action])


def build_view(s: Mapping[str, Any]) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    open_ = s.get("status") in ("planned", "live")
    closed = not open_ or bool(s.get("locked"))
    sid = int(s["id"])
    view.add_item(SessionButton(sid, "go", disabled=closed))
    view.add_item(SessionButton(sid, "maybe", disabled=closed))
    view.add_item(SessionButton(sid, "no", disabled=not open_))
    view.add_item(SessionButton(sid, "cfg", disabled=not open_))
    return view


def build_embed(s: Mapping[str, Any], parts: list[Mapping[str, Any]], game: Mapping[str, Any] | None,
                tz: str = "Europe/Paris") -> discord.Embed:
    status = s.get("status") or "planned"
    name = (s.get("game") or _("Session"))[:200]
    ts = logic.unix(s.get("starts_at_utc"))
    going = logic.ordered(parts, "going")
    maybe = logic.ordered(parts, "maybe")
    wait = logic.ordered(parts, "waitlist")
    declined = logic.ordered(parts, "declined")
    slots = int(s.get("slots") or 0)
    color = logic.color_int(game.get("color") if game else None)
    title = f"🎮 {name}"
    if status == "cancelled":
        title += " · " + _("annulée")
        color = COLOR_CANCELLED
    elif status == "done":
        title += " · " + _("terminée")
        color = COLOR_DONE
    elif status == "live":
        title += " · " + _("en cours")
    elif s.get("locked"):
        title += " · " + _("inscriptions fermées")
    desc = (s.get("description") or "").strip()
    if status == "planned" and not s.get("locked"):
        desc = (desc + "\n\n" if desc else "") + _("Inscris-toi avec les boutons ci-dessous.")
    embed = discord.Embed(title=title, description=desc[:4000] or None, color=color)
    embed.add_field(name=_("Quand"), value=f"<t:{ts}:F>\n<t:{ts}:R>", inline=True)
    embed.add_field(name=_("Organisateur"),
                    value=f"<@{s['organizer_id']}>" if s.get("organizer_id") else _("L'équipe du serveur"), inline=True)
    embed.add_field(name=_("Places"), value=logic.places_text(len(going), slots), inline=True)
    embed.add_field(name=_("✅ Inscrits (%(n)s)", n=len(going)),
                    value=logic.mention_list(going) or _("Personne pour l'instant"), inline=False)
    if maybe:
        embed.add_field(name=_("❔ Peut-être (%(n)s)", n=len(maybe)), value=logic.mention_list(maybe), inline=True)
    if wait:
        embed.add_field(name=_("⏳ Liste d'attente (%(n)s)", n=len(wait)), value=logic.mention_list(wait), inline=True)
    if s.get("voice_channel_id") and status == "live":
        embed.add_field(name=_("Vocal"), value=f"<#{s['voice_channel_id']}>", inline=False)
    if game and game.get("image_url"):
        embed.set_thumbnail(url=game["image_url"])
    footer = _("Session #%(id)s · durée estimée %(duration)s", id=s["id"],
               duration=dates.format_minutes(s.get("duration_min") or 0))
    if s.get("recurrence") == "weekly":
        start = logic.parse_utc(s.get("starts_at_utc"))
        if start:
            footer += f" · {dates.describe_recurrence(start, tz)}"
    if declined:
        footer += " · " + ngettext("%(n)s absent", "%(n)s absents", len(declined))
    embed.set_footer(text=footer)
    return embed


# --- panneau de gestion (éphémère) -------------------------------------------------------------------
class RescheduleModal(discord.ui.Modal):
    def __init__(self, module, sid: int):
        super().__init__(title=_("Modifier l'heure"))
        self.when = discord.ui.TextInput(label=_("Nouvelle date"),
                                         placeholder=_("samedi 21h, demain 20:30, dans 2h…"), max_length=60)
        self.add_item(self.when)
        self.module, self.sid = module, sid

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.module.handle_reschedule(interaction, self.sid, str(self.when.value))


class ManageView(discord.ui.View):
    def __init__(self, module, s: Mapping[str, Any]):
        super().__init__(timeout=300)
        self.module, self.sid = module, int(s["id"])
        self.reschedule.label = _("Modifier l'heure")
        self.cancel.label = _("Annuler la session")
        self.toggle_lock.label = _("Rouvrir les inscriptions") if s.get("locked") else _("Verrouiller les inscriptions")
        self.toggle_lock.emoji = "🔓" if s.get("locked") else "🔒"
        if s.get("status") != "planned":
            self.reschedule.disabled = True

    @discord.ui.button(emoji="🕒", style=discord.ButtonStyle.primary)
    async def reschedule(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        with self.module.member_locale(interaction):
            modal = RescheduleModal(self.module, self.sid)
        await interaction.response.send_modal(modal)

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def toggle_lock(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.module.handle_lock(interaction, self.sid)

    @discord.ui.button(emoji="🗑️", style=discord.ButtonStyle.danger)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        with self.module.member_locale(interaction):
            content = _("Annuler cette session ? Les inscrits seront prévenus en MP.")
            view = ConfirmCancelView(self.module, self.sid)
        await interaction.response.edit_message(content=content, view=view)


class ConfirmCancelView(discord.ui.View):
    def __init__(self, module, sid: int):
        super().__init__(timeout=120)
        self.module, self.sid = module, sid
        self.confirm.label = _("Oui, annuler la session")
        self.keep.label = _("Garder la session")

    @discord.ui.button(style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.module.handle_cancel(interaction, self.sid)

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def keep(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        with self.module.member_locale(interaction):
            content = _("Session conservée.")
        await interaction.response.edit_message(content=content, view=None)
