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
    ticket = app_commands.Group(name="ticket", description=locale_str("Gérer le ticket de support de ce salon"),
                                  guild_only=True)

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

    @ticket.command(name=locale_str("fermer"),
                    description=locale_str("Fermer ce ticket (transcription puis suppression du salon)"))
    @app_commands.describe(raison=locale_str("Raison de la fermeture (facultatif)"))
    @app_commands.rename(raison=locale_str("raison"))
    async def fermer(self, interaction: discord.Interaction, raison: app_commands.Range[str, 0, 500] | None = None
                     ) -> None:
        ticket = await self.module.ticket_for_interaction(interaction)
        if ticket is not None:
            await self.module.close_from_interaction(interaction, ticket["id"], (raison or "").strip())

    @ticket.command(name=locale_str("ajouter"), description=locale_str("Ajouter un membre à ce ticket (staff)"))
    @app_commands.describe(membre=locale_str("Membre à ajouter"))
    @app_commands.rename(membre=locale_str("membre"))
    async def ajouter(self, interaction: discord.Interaction, membre: discord.Member) -> None:
        ticket = await self.module.ticket_for_interaction(interaction)
        if ticket is not None:
            await self.module.member_action(interaction, ticket["id"], "add", membre)

    @ticket.command(name=locale_str("retirer"), description=locale_str("Retirer un membre de ce ticket (staff)"))
    @app_commands.describe(membre=locale_str("Membre à retirer"))
    @app_commands.rename(membre=locale_str("membre"))
    async def retirer(self, interaction: discord.Interaction, membre: discord.Member) -> None:
        ticket = await self.module.ticket_for_interaction(interaction)
        if ticket is not None:
            await self.module.member_action(interaction, ticket["id"], "remove", membre)

    @ticket.command(name=locale_str("renommer"), description=locale_str("Renommer le salon de ce ticket (staff)"))
    @app_commands.describe(nom=locale_str("Nouveau nom du salon"))
    @app_commands.rename(nom=locale_str("nom"))
    async def renommer(self, interaction: discord.Interaction, nom: app_commands.Range[str, 1, 100]) -> None:
        ticket = await self.module.ticket_for_interaction(interaction)
        if ticket is not None:
            await self.module.rename_from_interaction(interaction, ticket["id"], nom)
