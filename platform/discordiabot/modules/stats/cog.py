"""Cog Discord du module stats : événements, boucles de collecte et commande /stats."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands, tasks

from discordiabot.i18n import _

if TYPE_CHECKING:
    from . import StatsModule

log = logging.getLogger("discordiabot.stats")


class StatsCog(commands.Cog, name="Statistiques"):  # i18n: ok (nom interne)
    def __init__(self, module: "StatsModule"):
        self.module = module
        self.core = module.core

    async def cog_load(self) -> None:
        for loop in (self.flush_loop, self.voice_loop, self.hourly_loop, self.counters_loop):
            if not loop.is_running():
                loop.start()

    async def cog_unload(self) -> None:
        for loop in (self.flush_loop, self.voice_loop, self.hourly_loop, self.counters_loop):
            loop.cancel()
        try:
            await self.module.flush()
        except Exception:
            log.exception("stats : vidage final du tampon")

    # --- événements ----------------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        try:
            await self.module.handle_message(message)
        except Exception:
            log.exception("stats : message %s", getattr(message, "id", "?"))

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        try:
            await self.module.member_event(member, "join")
        except Exception:
            log.exception("stats : arrivée")

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        try:
            await self.module.member_event(member, "leave")
        except Exception:
            log.exception("stats : départ")

    # --- boucles (aucune ne lève : une erreur ne doit jamais arrêter la collecte) ------------------------
    @tasks.loop(seconds=60)
    async def flush_loop(self) -> None:
        try:
            await self.module.flush()
        except Exception:
            log.exception("stats : écriture des messages")

    @tasks.loop(minutes=1)
    async def voice_loop(self) -> None:
        try:
            await self.module.voice_tick(self.core.guild())
        except Exception:
            log.exception("stats : vocal")

    @tasks.loop(hours=1)
    async def hourly_loop(self) -> None:
        try:
            await self.module.hourly_tick(self.core.guild())
        except Exception:
            log.exception("stats : instantané horaire")

    @tasks.loop(minutes=1)
    async def counters_loop(self) -> None:
        # le rythme réel (≥ 10 min par salon, seulement si la valeur change) est géré par counters_tick
        await self.module.counters_tick(self.core.guild())

    @flush_loop.before_loop
    @voice_loop.before_loop
    @hourly_loop.before_loop
    @counters_loop.before_loop
    async def _wait_ready(self) -> None:
        if self.core.bot is not None:
            await self.core.bot.wait_until_ready()

    # --- commande -----------------------------------------------------------------------------------
    @app_commands.command(name="stats", description=locale_str("Résumé de l'activité du serveur sur les 7 derniers jours."))
    @app_commands.guild_only()
    async def stats(self, interaction: discord.Interaction) -> None:
        with self.module.member_locale(interaction):
            if interaction.guild is None:
                await interaction.response.send_message(_("Cette commande s'utilise uniquement sur un serveur."),
                                                        ephemeral=True)
                return
            if not await self.module.is_enabled():
                await interaction.response.send_message(_("Le module Statistiques est désactivé."), ephemeral=True)
                return
            summary = await self.module.summary(7)
            await interaction.response.send_message(embed=self.module.summary_embed(summary),
                                                    allowed_mentions=discord.AllowedMentions.none())
