"""Embed « en cours » et commandes persistantes (DynamicItem) : arrêter, volume, changer de station."""
from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any

import discord

from discordiabot.i18n import _, lazy_gettext, ngettext

from . import logic

if TYPE_CHECKING:
    from .module import MusicModule

log = logging.getLogger("discordiabot.music")

BUTTON_RE = re.compile(r"rbot:music:(?P<action>stop|voldown|volup|pause|next|loop|shuffle)")
SELECT_RE = re.compile(r"rbot:music:switch")
ACTIONS = ("stop", "voldown", "volup")
QUEUE_ACTIONS = ("pause", "next", "stop", "loop", "shuffle", "voldown", "volup")


def custom_id(action: str) -> str:
    return f"rbot:music:{action}"


def parse_custom_id(value: str) -> str | None:
    if SELECT_RE.fullmatch(value or ""):
        return "switch"
    m = BUTTON_RE.fullmatch(value or "")
    return m["action"] if m else None


def _module_of(interaction: discord.Interaction) -> "MusicModule | None":
    core = getattr(interaction.client, "core", None)
    return core.modules.get("music") if core is not None else None


BUTTON_LOOK = {
    "stop": (lazy_gettext("⏹️ Arrêter"), discord.ButtonStyle.danger),
    "voldown": (lazy_gettext("🔉 Baisser"), discord.ButtonStyle.secondary),
    "volup": (lazy_gettext("🔊 Monter"), discord.ButtonStyle.secondary),
    "pause": (lazy_gettext("⏯️ Pause / lecture"), discord.ButtonStyle.primary),
    "next": (lazy_gettext("⏭️ Suivant"), discord.ButtonStyle.secondary),
    "loop": (lazy_gettext("🔁 Répétition"), discord.ButtonStyle.secondary),
    "shuffle": (lazy_gettext("🔀 Mélanger"), discord.ButtonStyle.secondary),
}
QUEUE_COMMANDS = {"pause": "pause_toggle", "next": "next", "loop": "loop", "shuffle": "shuffle"}


class ControlButton(discord.ui.DynamicItem[discord.ui.Button], template=BUTTON_RE.pattern):
    """Bouton persistant : l'action est dans le custom_id (survit aux redémarrages)."""

    def __init__(self, action: str):
        label, style = BUTTON_LOOK[action]
        super().__init__(discord.ui.Button(label=str(label), style=style, custom_id=custom_id(action)))
        self.action = action

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button,
                             match: re.Match[str], /) -> "ControlButton":
        return cls(match["action"])

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module_of(interaction)
        if module is None:
            return
        try:
            if self.action == "stop":
                await module.command_stop(interaction)
            elif self.action in QUEUE_COMMANDS:
                await module.command_queue_action(interaction, QUEUE_COMMANDS[self.action])
            else:
                step = logic.VOLUME_STEP if self.action == "volup" else -logic.VOLUME_STEP
                await module.command_volume(interaction, delta=step)
        except Exception:
            log.exception("Bouton radio %s", self.action)
            try:
                with module.member_locale(interaction):
                    text = _("Une erreur est survenue.")
                await module.reply(interaction, text)
            except Exception:
                pass


def station_options(stations: list[dict[str, Any]]) -> list[discord.SelectOption]:
    return [discord.SelectOption(label=str(s["name"])[:100], value=str(s["id"]),
                                 description=str(s.get("category") or "")[:100] or None)
            for s in stations[:25]]


class StationSelect(discord.ui.DynamicItem[discord.ui.Select], template=SELECT_RE.pattern):
    """Menu persistant « Changer de station » ; la valeur choisie est l'id de la station."""

    def __init__(self, stations: list[dict[str, Any]] | None = None):
        options = station_options(stations or []) or [discord.SelectOption(label=_("Aucune station"), value="0")]
        super().__init__(discord.ui.Select(placeholder=_("🔀 Changer de station"), options=options,
                                           min_values=1, max_values=1, custom_id=custom_id("switch")))

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Select,
                             match: re.Match[str], /) -> "StationSelect":
        return cls()

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module_of(interaction)
        if module is None:
            return
        values = (getattr(interaction, "data", None) or {}).get("values") or []
        if not values:
            return
        try:
            await module.command_switch(interaction, values[0])
        except Exception:
            log.exception("Changement de station")
            try:
                with module.member_locale(interaction):
                    text = _("Une erreur est survenue.")
                await module.reply(interaction, text)
            except Exception:
                pass


def build_controls_view(stations: list[dict[str, Any]], mode: str = "radio") -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for action in (QUEUE_ACTIONS if mode == "queue" else ACTIONS):
        view.add_item(ControlButton(action))
    if stations and mode != "queue":
        view.add_item(StationSelect(stations))
    return view


def now_playing_embed(state: dict[str, Any]) -> discord.Embed:
    if not state.get("playing"):
        return discord.Embed(title=_("🎵 Radio"),
                             description=_("Aucune radio en cours. Choisis une station ci-dessous ou depuis le tableau de bord."),
                             color=discord.Color.dark_grey())
    embed = discord.Embed(title=f"🎵 {state['station']}", color=discord.Color.from_rgb(0x6B, 0x97, 0xFF))
    if state.get("title"):
        embed.description = _("En cours : **%(title)s**", title=state["title"])
    if state.get("mode") == "queue":
        track = state.get("track") or {}
        bits = [b for b in (track.get("album"), track.get("duration")) if b]
        if bits:
            embed.description = " · ".join(bits)
        if state.get("paused"):
            embed.title = f"⏸️ {state['station']}"
    embed.add_field(name=_("Salon"), value=f"<#{state['channel_id']}>", inline=True)
    embed.add_field(name=_("Volume"), value=f"{state['volume']} %", inline=True)
    embed.add_field(name=_("Auditeurs"), value=str(len(state.get("listeners") or [])), inline=True)
    embed.add_field(name=_("Depuis"), value=state.get("since_text") or "—", inline=True)
    embed.add_field(name=_("Lancée par"), value=state.get("started_by") or "—", inline=True)
    queue = state.get("queue") or {}
    if state.get("mode") == "queue":
        upcoming = [i for i in queue.get("items", []) if i["pos"] > queue.get("index", -1)]
        embed.add_field(name=_("Répétition"), value=queue.get("loop_label", "—"), inline=True)
        lines = [f"{n + 1}. {i['label']}" for n, i in enumerate(upcoming[:5])]
        if len(upcoming) > 5:
            lines.append(ngettext("… et %(n)s autre", "… et %(n)s autres", len(upcoming) - 5))
        embed.add_field(name=_("À suivre (%(n)s)", n=len(upcoming)), value="\n".join(lines)[:1024] or _("Rien"),
                        inline=False)
    elif state.get("category"):
        embed.set_footer(text=state["category"])
    return embed


def queue_embed(state: dict[str, Any]) -> discord.Embed:
    queue = state.get("queue") or {}
    items = queue.get("items") or []
    embed = discord.Embed(title=_("📜 File d'attente"), color=discord.Color.from_rgb(0x6B, 0x97, 0xFF))
    if not items:
        embed.description = _("La file d'attente est vide. Ajoute des titres depuis le tableau de bord.")
        return embed
    lines = []
    for i in items[:20]:
        mark = "▶️" if i["current"] else f"{i['pos'] + 1}."
        dur = f" ({i['duration']})" if i["duration"] else ""
        lines.append(f"{mark} {i['label']}{dur}")
    if len(items) > 20:
        lines.append(ngettext("… et %(n)s autre", "… et %(n)s autres", len(items) - 20))
    embed.description = "\n".join(lines)[:4000]
    embed.set_footer(text=queue.get("loop_label", ""))
    return embed


def stations_embed(stations: list[dict[str, Any]]) -> discord.Embed:
    embed = discord.Embed(title=_("📻 Stations disponibles"), color=discord.Color.from_rgb(0x6B, 0x97, 0xFF))
    active = [s for s in stations if s.get("enabled", 1)]
    if not active:
        embed.description = _("Aucune station active.")
        return embed
    for cat, items in logic.group_by_category(active)[:25]:
        embed.add_field(name=cat, value="\n".join(f"• {s['name']}" for s in items)[:1024], inline=True)
    embed.set_footer(text=_("/radio jouer station: pour lancer une radio"))
    return embed
