"""Cog : écouteur des commandes à préfixe et cycle de vie des commandes slash dynamiques."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord
from discord.ext import commands

if TYPE_CHECKING:
    from .module import CustomCommandsModule

log = logging.getLogger("discordiabot.customcmds")


class CustomCommandsCog(commands.Cog, name="Commandes personnalisées"):  # i18n: ok
    def __init__(self, module: "CustomCommandsModule"):
        self.module = module

    async def cog_load(self) -> None:
        # Appelé pendant setup_hook, juste avant la synchronisation globale du socle :
        # les commandes ajoutées ici partent avec elle, inutile de resynchroniser.
        try:
            await self.module.slash.reconcile()
            self.module.slash.dirty = False
        except Exception:
            log.exception("Enregistrement initial des commandes slash personnalisées")

    async def cog_unload(self) -> None:
        self.module.slash.unregister_all()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        try:
            await self.module.handle_message(message)
        except Exception:
            log.exception("Commande personnalisée (préfixe)")
