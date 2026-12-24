"""Classe du module Commandes personnalisées."""
from __future__ import annotations

import logging
from typing import Any

import discord
from discord.ext import commands
from fastapi import APIRouter

from discordiabot.i18n import _, lazy_gettext
from discordiabot.modules.base import Module

from . import logic, runner
from .repo import SCHEMA, CommandRepo
from .slash import SlashRegistry

log = logging.getLogger("discordiabot.customcmds")

DEFAULT_PERMISSION_MESSAGE = lazy_gettext("⛔ {user}, tu n'as pas la permission d'utiliser cette commande.")


class CustomCommandsModule(Module):
    name = "customcmds"
    group = "Communauté"  # i18n: ok
    nav_order = 6
    title = lazy_gettext("Commandes personnalisées")
    description = lazy_gettext("Commandes à préfixe ou slash créées depuis le web : réponses texte/embed, variables, actions de rôles.")
    icon = "✨"
    glyph = "terminal"
    enabled_by_default = False
    default_config: dict[str, Any] = {
        "prefix": "!",
        "permission_message": DEFAULT_PERMISSION_MESSAGE,
        "silent_cooldown": False,
    }
    schema = SCHEMA

    def __init__(self, core):
        super().__init__(core)
        self._repo = CommandRepo(core.db)
        self.cooldowns = logic.Cooldowns()
        self.slash = SlashRegistry(self)

    # La base peut être remplacée après coup (tests web) : on suit toujours core.db.
    @property
    def repo(self) -> CommandRepo:
        if self._repo.db is not self.core.db:
            self._repo = CommandRepo(self.core.db)
        return self._repo

    # --- points d'extension -----------------------------------------------------------
    def cog(self) -> commands.Cog | None:
        from .cog import CustomCommandsCog

        return CustomCommandsCog(self)

    def router(self) -> APIRouter | None:
        from .web import build_router

        return build_router(self)

    async def on_ready(self) -> None:
        # Les commandes sont normalement enregistrées dans cog_load (avant la synchro de setup_hook).
        # Au premier on_ready (et après une modification faite hors ligne) : réenregistrer, puis
        # resynchroniser une seule fois si l'arbre diffère de ce qui a été envoyé à Discord.
        await self.slash.reconcile()
        if self.slash.dirty:
            kind, msg = await self.slash.sync()
            log.info("Démarrage : %s", msg)

    # --- logique partagée --------------------------------------------------------------
    async def validation_errors(self, data: dict[str, Any], exclude_id: int | None = None) -> list[str]:
        taken = await self.repo.taken_names(exclude_id)
        bot_cmds = self.slash.bot_command_names()
        own_slash = [r for r in await self.repo.slash_commands() if r["id"] != exclude_id]
        return logic.validate_command(
            data, taken_names=taken, bot_commands=bot_cmds,
            slash_count_other=len(bot_cmds) + len(own_slash),
        )

    async def handle_message(self, message: discord.Message) -> bool:
        """Écouteur préfixe. Renvoie True si une commande a été exécutée (ou refusée)."""
        if message.author.bot or message.webhook_id or message.guild is None:
            return False
        if not message.content or not await self.is_enabled():
            return False
        cfg = await self.get_config()
        prefix = cfg.get("prefix") or "!"
        parsed = logic.parse_invocation(message.content, prefix)
        if parsed is None:
            return False
        word, args = parsed
        cmd = await self.repo.find_prefix(word)
        if cmd is None:
            return False
        with self.server_locale():
            await runner.execute(self, cmd, user=message.author, guild=message.guild, channel=message.channel,
                                 args=args, responder=runner.PrefixResponder(message), label=f"{prefix}{word}")
        return True

    async def handle_slash(self, interaction: discord.Interaction, name: str, texte: str) -> None:
        """Callback générique de toutes les commandes slash personnalisées."""
        with self.member_locale(interaction):
            await self._handle_slash(interaction, name, texte)

    async def _handle_slash(self, interaction: discord.Interaction, name: str, texte: str) -> None:
        responder = runner.SlashResponder(interaction)
        try:
            if interaction.guild is None:
                await responder.notice(_("Cette commande s'utilise uniquement sur un serveur."))
                return
            if not await self.is_enabled():
                await responder.notice(_("Le module Commandes personnalisées est désactivé."))
                return
            cmd = await self.repo.get_by_name(name)
            if not cmd or not cmd["enabled"] or cmd["trigger_type"] not in ("slash", "both"):
                await responder.notice(_("Cette commande n'existe plus."))
                return
            await runner.execute(self, cmd, user=interaction.user, guild=interaction.guild,
                                 channel=interaction.channel, args=texte, responder=responder, label=f"/{name}")
        except Exception:
            log.exception("Commande slash /%s", name)
            try:
                await responder.notice(_("Une erreur est survenue pendant l'exécution de la commande."))
            except Exception:
                pass
