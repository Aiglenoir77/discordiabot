"""Commandes /sondage et boucle de fin automatique (toutes les 30 s)."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands, tasks

from discordiabot.i18n import _

from . import logic
from .module import PollError

if TYPE_CHECKING:
    from .module import PollsModule

log = logging.getLogger("discordiabot.polls")


def can_create(member: discord.abc.User, allow_everyone: bool) -> bool:
    if allow_everyone:
        return True
    perms = getattr(member, "guild_permissions", None)
    return bool(perms and (perms.manage_messages or perms.administrator))


class PollsCog(commands.Cog, name="Sondages"):
    sondage = app_commands.Group(name=app_commands.locale_str("sondage"),
                                 description=app_commands.locale_str("Créer et gérer des sondages"), guild_only=True)

    def __init__(self, module: "PollsModule"):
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
        log.error("polls : boucle arrêtée", exc_info=error)

    @sondage.command(name=app_commands.locale_str("créer"),
                     description=app_commands.locale_str("Créer un sondage à boutons dans ce salon"))
    @app_commands.describe(
        question=app_commands.locale_str("La question posée"),
        options=app_commands.locale_str(
            "Options séparées par « | », emoji en tête facultatif (ex. 🍕 Pizza | 🍔 Burger)"),
        duree=app_commands.locale_str("Durée avant clôture automatique (ex. 1h, 2d) ; vide = sans fin"),
        multiple=app_commands.locale_str("Autoriser plusieurs choix"),
        anonyme=app_commands.locale_str("Masquer qui a voté (sur le tableau de bord)"),
        resultats_direct=app_commands.locale_str("Afficher les résultats pendant le vote (sinon seulement à la fin)"),
        role_requis=app_commands.locale_str("Rôle nécessaire pour voter"),
    )
    @app_commands.rename(question=app_commands.locale_str("question"), options=app_commands.locale_str("options"),
                         duree=app_commands.locale_str("durée"), multiple=app_commands.locale_str("multiple"),
                         anonyme=app_commands.locale_str("anonyme"),
                         resultats_direct=app_commands.locale_str("résultats_en_direct"),
                         role_requis=app_commands.locale_str("rôle_requis"))
    async def creer(self, interaction: discord.Interaction, question: app_commands.Range[str, 1, 256], options: str,
                    duree: str | None = None, multiple: bool = False, anonyme: bool = True,
                    resultats_direct: bool = True, role_requis: discord.Role | None = None) -> None:
        with self.module.member_locale(interaction):
            await self._creer(interaction, question, options, duree, multiple, anonyme, resultats_direct, role_requis)

    async def _creer(self, interaction, question, options, duree, multiple, anonyme, resultats_direct,
                     role_requis) -> None:
        if not await self.module.is_enabled():
            await interaction.response.send_message(_("Le module Sondages est désactivé."), ephemeral=True)
            return
        cfg = await self.module.get_config()
        if not can_create(interaction.user, bool(cfg.get("allow_everyone"))):
            await interaction.response.send_message(
                _("🔒 Il faut la permission « Gérer les messages » pour créer un sondage."), ephemeral=True)
            return
        opts = logic.parse_options_text(options, "|")
        errors = logic.validate_poll(question, opts)
        ends = None
        if duree and duree.strip():
            try:
                ends = self.module.now() + timedelta(
                    seconds=logic.parse_duration(duree, logic.MAX_DURATION_SECONDS))
            except logic.DurationError as exc:
                errors.append(str(exc))
        if errors:
            await interaction.response.send_message("❌ " + "\n".join(errors), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            poll = await self.module.create(
                channel_id=interaction.channel_id, question=question, options=opts, multiple=multiple,
                anonymous=anonyme, live_results=resultats_direct, ends_at=ends,
                required_role_id=str(role_requis.id) if role_requis else "", created_by=interaction.user.id)
        except PollError as exc:
            await interaction.followup.send(_("❌ %(error)s", error=exc), ephemeral=True)
            return
        await interaction.followup.send(_("✅ Sondage **#%(id)s** publié.", id=poll["id"]), ephemeral=True)

    @sondage.command(name=app_commands.locale_str("terminer"),
                     description=app_commands.locale_str("Clôturer un sondage maintenant"))
    @app_commands.describe(id=app_commands.locale_str("Numéro du sondage (en bas du message)"))
    @app_commands.rename(id=app_commands.locale_str("id"))
    async def terminer(self, interaction: discord.Interaction, id: int) -> None:
        with self.module.member_locale(interaction):
            await self._terminer(interaction, id)

    async def _terminer(self, interaction: discord.Interaction, id: int) -> None:
        if not await self.module.is_enabled():
            await interaction.response.send_message(_("Le module Sondages est désactivé."), ephemeral=True)
            return
        poll = await self.module.repo.get(id)
        if not poll:
            await interaction.response.send_message(_("❌ Sondage introuvable."), ephemeral=True)
            return
        is_author = str(poll.get("created_by") or "") == str(interaction.user.id)
        if not is_author and not can_create(interaction.user, False):
            await interaction.response.send_message(
                _("🔒 Seul l'auteur du sondage ou un membre pouvant gérer les messages peut le clôturer."), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        ok, text = await self.module.end(id)
        await interaction.followup.send(("✅ " if ok else "❌ ") + text, ephemeral=True)
