"""Cog Discord : boucle de contrôle des flux (réveil chaque minute, contrôle selon l'intervalle réglé)."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from discord.ext import commands, tasks

if TYPE_CHECKING:
    from . import AlertsModule

log = logging.getLogger("discordiabot.alerts")


class AlertsCog(commands.Cog, name="Alertes"):
    def __init__(self, module: "AlertsModule"):
        self.module = module

    async def cog_load(self) -> None:
        if not self.loop.is_running():
            self.loop.start()

    async def cog_unload(self) -> None:
        self.loop.cancel()
        await self.module.close()  # ferme la session aiohttp

    @tasks.loop(minutes=1)
    async def loop(self) -> None:
        await self.module.tick()  # ne lève jamais ; l'intervalle réel est géré par tick()

    @loop.before_loop
    async def _wait_ready(self) -> None:
        await self.module.core.bot.wait_until_ready()

    @loop.error
    async def _on_error(self, error: BaseException) -> None:
        log.error("alerts : boucle arrêtée", exc_info=error)
