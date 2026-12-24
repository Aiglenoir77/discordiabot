"""Classe du module Modération."""
from __future__ import annotations

import logging
from typing import Any

import discord
from discord.ext import commands
from fastapi import APIRouter

from discordiabot.i18n import lazy_gettext
from discordiabot.modules.base import Module

from . import logic
from .repo import SCHEMA, InfractionRepo

log = logging.getLogger("discordiabot.moderation")


class ModerationModule(Module):
    name = "moderation"
    bot_permissions = ("manage_messages", "moderate_members", "kick_members", "ban_members")
    member_data = {'moderation_infractions': ('user_id',)}
    member_keep = ('moderation_infractions',)
    group = "Serveur"  # i18n: ok
    nav_order = 2
    title = lazy_gettext("Modération")
    description = lazy_gettext("Avertissements, exclusions, expulsions, bannissements, historique et sanctions automatiques.")
    icon = "🛡️"
    glyph = "shield"
    enabled_by_default = False
    default_config: dict[str, Any] = {
        "dm_enabled": True,
        "dm_template": logic.DEFAULT_DM_TEMPLATE,
        "escalation": [dict(s) for s in logic.DEFAULT_ESCALATION],
        "exempt_roles": [],
    }
    schema = SCHEMA

    def __init__(self, core):
        super().__init__(core)
        self.repo = InfractionRepo(core.db)

    # La base peut être remplacée après coup (ex. tests web) : on suit toujours core.db.
    @property
    def repo(self) -> InfractionRepo:
        if self._repo.db is not self.core.db:
            self._repo = InfractionRepo(self.core.db)
        return self._repo

    @repo.setter
    def repo(self, value: InfractionRepo) -> None:
        self._repo = value

    # --- points d'extension -----------------------------------------------------------
    def cog(self) -> commands.Cog | None:
        from .cog import ModerationCog

        return ModerationCog(self)

    def router(self) -> APIRouter | None:
        from .web import build_router

        return build_router(self)

    # --- logique partagée bot / web -------------------------------------------------------
    async def steps(self) -> list[dict[str, Any]]:
        cfg = await self.get_config()
        return logic.safe_steps(cfg.get("escalation"))

    async def escalation_for(self, guild_id: int | str, user_id: int | str) -> tuple[int, dict[str, Any] | None]:
        """(nombre d'avertissements actifs, palier atteint exactement ou None)."""
        count = await self.repo.count_active_warns(guild_id, user_id)
        return count, logic.next_escalation(count, await self.steps())

    async def dm_text(self, *, server: str, action: str, reason: str | None,
                      duration: int | None = None) -> str | None:
        """Texte du MP à envoyer, ou None si les MP sont désactivés."""
        cfg = await self.get_config()
        if not cfg.get("dm_enabled", True):
            return None
        with self.server_locale():
            return logic.render_dm(cfg.get("dm_template"), server=server, action=action,
                                   reason=reason, duration=duration)

    async def send_dm(self, user: discord.abc.User, *, server: str, action: str, reason: str | None,
                      duration: int | None = None, force: bool = False) -> bool:
        """Envoie le MP de sanction. ``force`` ignore le réglage (case cochée sur le web)."""
        if force:
            cfg = await self.get_config()
            with self.server_locale():
                text = logic.render_dm(cfg.get("dm_template"), server=server, action=action,
                                       reason=reason, duration=duration)
        else:
            text = await self.dm_text(server=server, action=action, reason=reason, duration=duration)
        if not text:
            return False
        try:
            await user.send(text)
            return True
        except (discord.Forbidden, discord.HTTPException):
            return False
        except Exception:
            log.exception("MP de sanction")
            return False
