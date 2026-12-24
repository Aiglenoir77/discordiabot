"""Événements vocaux et commandes /voice du module Vocaux temporaires."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands

from discordiabot.i18n import _

if TYPE_CHECKING:
    from .module import TempVoiceModule

log = logging.getLogger("discordiabot.tempvoice")


class TempVoiceCog(commands.Cog, name="Vocaux temporaires"):  # i18n: ok
    voice = app_commands.Group(name="voice", description=locale_str("Gérer ton salon vocal temporaire"),
                               guild_only=True)

    def __init__(self, module: "TempVoiceModule"):
        self.module = module
        self.core = module.core

    def _our_guild(self, guild: discord.Guild | None) -> bool:
        return guild is not None and guild.id == self.core.settings.guild_id

    # --- événements ---------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState,
                                    after: discord.VoiceState) -> None:
        if not self._our_guild(member.guild):
            return
        try:
            await self.module.handle_voice_state(member, before, after)
        except Exception:
            log.exception("on_voice_state_update")

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        try:
            if await self.module.repo.get_channel(channel.id):
                await self.module.forget(channel.id)
        except Exception:
            log.exception("on_guild_channel_delete")

    # --- commandes /voice -------------------------------------------------------------------
    async def _run(self, interaction: discord.Interaction, action: str, value=None) -> None:
        state = getattr(interaction.user, "voice", None)
        channel = getattr(state, "channel", None)
        if channel is None:
            with self.module.member_locale(interaction):
                text = _("Rejoins d'abord ton salon vocal temporaire.")
            await interaction.response.send_message(text, ephemeral=True)
            return
        await self.module.run_action(interaction, action, channel.id, value=value)

    @voice.command(name="rename", description=locale_str("Renommer ton salon vocal temporaire"))
    @app_commands.rename(nom=locale_str("nom"))
    @app_commands.describe(nom=locale_str("Nouveau nom du salon"))
    async def rename(self, interaction: discord.Interaction, nom: app_commands.Range[str, 1, 100]) -> None:
        await self._run(interaction, "rename", nom)

    @voice.command(name="limit", description=locale_str("Limiter le nombre de places (0 = illimité)"))
    @app_commands.rename(places=locale_str("places"))
    @app_commands.describe(places=locale_str("Nombre de places, de 0 (illimité) à 99"))
    async def limit(self, interaction: discord.Interaction, places: app_commands.Range[int, 0, 99]) -> None:
        await self._run(interaction, "limit", places)

    @voice.command(name="lock", description=locale_str("Verrouiller ton salon (plus personne ne peut entrer)"))
    async def lock(self, interaction: discord.Interaction) -> None:
        await self._run(interaction, "lock", True)

    @voice.command(name="unlock", description=locale_str("Déverrouiller ton salon"))
    async def unlock(self, interaction: discord.Interaction) -> None:
        await self._run(interaction, "lock", False)

    @voice.command(name="kick", description=locale_str("Expulser un membre de ton salon"))
    @app_commands.rename(membre=locale_str("membre"))
    @app_commands.describe(membre=locale_str("Membre à expulser"))
    async def kick(self, interaction: discord.Interaction, membre: discord.Member) -> None:
        await self._run(interaction, "kick", membre.id)

    @voice.command(name="transfer", description=locale_str("Transférer la propriété de ton salon"))
    @app_commands.rename(membre=locale_str("membre"))
    @app_commands.describe(membre=locale_str("Nouveau propriétaire (présent dans le salon)"))
    async def transfer(self, interaction: discord.Interaction, membre: discord.Member) -> None:
        await self._run(interaction, "transfer", membre.id)

    @voice.command(name="claim", description=locale_str("Réclamer le salon si son propriétaire est parti"))
    async def claim(self, interaction: discord.Interaction) -> None:
        await self._run(interaction, "claim")
