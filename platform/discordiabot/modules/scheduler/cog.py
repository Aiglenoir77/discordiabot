"""Cog Discord : boucle d'envoi des messages programmés (toutes les 30 s)."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from discord.ext import commands, tasks

if TYPE_CHECKING:
    from . import SchedulerModule

log = logging.getLogger("discordiabot.scheduler")


class SchedulerCog(commands.Cog, name="Messages programmés"):  # i18n: ok
    def __init__(self, module: "SchedulerModule"):
        self.module = module

    async def cog_load(self) -> None:
        if not self.loop.is_running():
            self.loop.start()

    async def cog_unload(self) -> None:
        self.loop.cancel()

    @tasks.loop(seconds=30)
    async def loop(self) -> None:
        await self.module.tick()  # ne lève jamais

    @loop.before_loop
    async def _wait_ready(self) -> None:
        await self.module.core.bot.wait_until_ready()

    @loop.error
    async def _on_error(self, error: BaseException) -> None:
        # tick() intercepte tout ; ce filet ne devrait jamais servir
        log.error("scheduler : boucle arrêtée", exc_info=error)
