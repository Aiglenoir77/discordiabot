"""Embeds de journalisation des sanctions."""
from __future__ import annotations

from datetime import datetime, timezone

import discord

from discordiabot.i18n import _

from .logic import ACTION_LABELS, SOURCE_LABELS, format_duration

COLORS = {
    "warn": discord.Color.gold(),
    "timeout": discord.Color.orange(),
    "untimeout": discord.Color.green(),
    "kick": discord.Color.dark_orange(),
    "ban": discord.Color.red(),
    "unban": discord.Color.green(),
    "clear": discord.Color.blurple(),
    "slowmode": discord.Color.blurple(),
    "note": discord.Color.light_grey(),
}


def log_embed(
    *,
    action: str,
    target: str,
    moderator: str,
    reason: str | None = None,
    duration: int | None = None,
    infraction_id: int | None = None,
    source: str = "discord",
    extra: dict[str, str] | None = None,
) -> discord.Embed:
    title = f"🛡️ {ACTION_LABELS.get(action, action)}"
    if source == "auto":
        title += " " + _("(automatique)")
    embed = discord.Embed(title=title, color=COLORS.get(action, discord.Color.default()),
                          timestamp=datetime.now(timezone.utc))
    embed.add_field(name=_("Cible"), value=target[:1024] or "—", inline=True)
    embed.add_field(name=_("Modérateur"), value=moderator[:1024] or "—", inline=True)
    if duration:
        embed.add_field(name=_("Durée"), value=format_duration(duration), inline=True)
    if reason:
        embed.add_field(name=_("Raison"), value=reason[:1024], inline=False)
    for k, v in (extra or {}).items():
        embed.add_field(name=str(k), value=str(v)[:1024], inline=True)
    footer = _("Source : %(source)s", source=SOURCE_LABELS.get(source, source))
    if infraction_id:
        footer += " · " + _("n° %(id)s", id=infraction_id)
    embed.set_footer(text=footer)
    return embed
