"""Écouteurs discord.py de l'AutoMod. Aucune exception ne remonte (tout est capté dans handle_message)."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord
from discord.ext import commands

if TYPE_CHECKING:
    from .module import AutomodModule

log = logging.getLogger("discordiabot.automod")


class AutomodCog(commands.Cog, name="AutoMod"):
    def __init__(self, module: "AutomodModule"):
        self.module = module

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        try:
            await self.module.handle_message(message)
        except Exception:
            log.exception("AutoMod on_message")

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        try:
            if (before.content or "") == (after.content or ""):
                return  # intégration d'aperçu, épinglage… : contenu inchangé
            await self.module.handle_message(after, edited=True)
        except Exception:
            log.exception("AutoMod on_message_edit")
