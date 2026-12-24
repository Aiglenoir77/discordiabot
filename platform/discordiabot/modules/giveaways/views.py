"""Embed et boutons persistants (DynamicItem) des giveaways."""
from __future__ import annotations

from typing import Any

import discord

from discordiabot.i18n import _, ngettext

from . import logic

JOIN_TEMPLATE = r"rbot:gw:(?P<id>\d+)"
LEAVE_TEMPLATE = r"rbot:gwleave:(?P<id>\d+)"

COLOR_RUNNING = 0xE91E63
COLOR_ENDED = 0x2ECC71
COLOR_CANCELLED = 0x95A5A6


def join_custom_id(gid: int) -> str:
    return f"rbot:gw:{gid}"


def leave_custom_id(gid: int) -> str:
    return f"rbot:gwleave:{gid}"


def _module(interaction: discord.Interaction):
    core = getattr(interaction.client, "core", None)
    return core.modules.get("giveaways") if core is not None else None


class GiveawayJoinButton(discord.ui.DynamicItem[discord.ui.Button], template=JOIN_TEMPLATE):
    """Bouton « 🎉 Participer » : l'identifiant encode le giveaway, tout le reste est relu en base."""

    def __init__(self, gid: int, *, disabled: bool = False, label: str | None = None):
        super().__init__(discord.ui.Button(
            label=label or _("Participer"), emoji="🎉", style=discord.ButtonStyle.success,
            custom_id=join_custom_id(gid), disabled=disabled,
        ))
        self.gid = gid

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module(interaction)
        if module is not None:
            await module.handle_join(interaction, self.gid)


class GiveawayLeaveButton(discord.ui.DynamicItem[discord.ui.Button], template=LEAVE_TEMPLATE):
    """Bouton « Se retirer » proposé en réponse éphémère quand on reclique sur Participer."""

    def __init__(self, gid: int):
        super().__init__(discord.ui.Button(
            label=_("Se retirer"), emoji="🚪", style=discord.ButtonStyle.danger, custom_id=leave_custom_id(gid),
        ))
        self.gid = gid

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module(interaction)
        if module is not None:
            await module.handle_leave(interaction, self.gid)


def build_view(gw: dict[str, Any]) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    running = gw.get("status") == "running"
    view.add_item(GiveawayJoinButton(int(gw["id"]), disabled=not running,
                                     label=_("Participer") if running else _("Terminé")))
    return view


def leave_view(gid: int) -> discord.ui.View:
    view = discord.ui.View(timeout=180)
    view.add_item(GiveawayLeaveButton(gid))
    return view


def build_embed(gw: dict[str, Any], entries: int, levels_available: bool = True) -> discord.Embed:
    status = gw.get("status") or "running"
    ts = logic.unix(gw.get("ends_at_utc"))
    prize = (gw.get("prize") or _("Giveaway"))[:200]
    desc = (gw.get("description") or "").strip()
    if status == "running":
        embed = discord.Embed(title=f"🎁 {prize}", color=COLOR_RUNNING,
                              description=(desc + "\n\n" if desc else "")
                              + _("Clique sur **🎉 Participer** pour tenter ta chance !"))
        embed.add_field(name=_("Fin"), value=f"<t:{ts}:R> (<t:{ts}:f>)", inline=False)
    elif status == "cancelled":
        embed = discord.Embed(title=_("🎁 %(prize)s — annulé", prize=prize), color=COLOR_CANCELLED,
                              description=(desc + "\n\n" if desc else "") + _("❌ Ce giveaway a été annulé."))
    else:
        ended = logic.unix(gw.get("ended_at_utc")) or ts
        embed = discord.Embed(title=_("🎁 %(prize)s — terminé", prize=prize), color=COLOR_ENDED, description=desc or None)
        winners = logic.load_ids(gw.get("winners"))
        embed.add_field(name=ngettext("🏆 Gagnant", "🏆 Gagnants", len(winners)),
                        value=logic.winners_text(winners) if winners else _("Aucun participant 😕"), inline=False)
        embed.add_field(name=_("Terminé"), value=f"<t:{ended}:R>", inline=False)
    embed.add_field(name=_("Gagnants"), value=str(gw.get("winners_count") or 1))
    embed.add_field(name=_("Participants"), value=str(entries))
    embed.add_field(name=_("Organisé par"),
                    value=f"<@{gw['host_id']}>" if gw.get("host_id") else _("L'équipe du serveur"))
    cond = logic.conditions_lines(gw, levels_available)
    if cond:
        embed.add_field(name=_("Conditions"), value="\n".join(cond)[:1024], inline=False)
    embed.set_footer(text=_("Giveaway #%(id)s", id=gw["id"]))
    return embed
