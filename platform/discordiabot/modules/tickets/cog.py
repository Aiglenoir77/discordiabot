"""Commandes /ticket et événements du module tickets."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands

if TYPE_CHECKING:
    from .module import TicketsModule

log = logging.getLogger("discordiabot.tickets")


class TicketsCog(commands.Cog, name="Tickets"):

    def __init__(self, module: "TicketsModule"):
        self.module = module

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        try:
            await self.module.channel_deleted(channel.id)
        except Exception:
            log.exception("on_guild_channel_delete")

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
        try:
            await self.module.repo.clear_message(payload.message_id)
        except Exception:
            log.exception("on_raw_message_delete")

    async def fermer(self, interaction: discord.Interaction, raison: app_commands.Range[str, 0, 500] | None = None
                     ) -> None:
        ticket = await self.module.ticket_for_interaction(interaction)
        if ticket is not None:
            await self.module.close_from_interaction(interaction, ticket["id"], (raison or "").strip())

    async def ajouter(self, interaction: discord.Interaction, membre: discord.Member) -> None:
        ticket = await self.module.ticket_for_interaction(interaction)
        if ticket is not None:
            await self.module.member_action(interaction, ticket["id"], "add", membre)

    async def retirer(self, interaction: discord.Interaction, membre: discord.Member) -> None:
        ticket = await self.module.ticket_for_interaction(interaction)
        if ticket is not None:
            await self.module.member_action(interaction, ticket["id"], "remove", membre)

    async def renommer(self, interaction: discord.Interaction, nom: app_commands.Range[str, 1, 100]) -> None:
        ticket = await self.module.ticket_for_interaction(interaction)
        if ticket is not None:
            await self.module.rename_from_interaction(interaction, ticket["id"], nom)
