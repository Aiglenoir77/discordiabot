"""Droits des membres (RGPD) : commande ``/donnees`` pour exporter ou effacer ses données dans tous les modules."""
from __future__ import annotations

import io
import json
import logging
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from discordiabot import i18n
from discordiabot.i18n import _

if TYPE_CHECKING:
    from discordiabot.core import Core

log = logging.getLogger("discordiabot.privacy")


class ConfirmErase(discord.ui.View):
    """Bouton de confirmation de l'effacement, réservé au membre qui a lancé la commande."""

    def __init__(self, core: "Core", user_id: int, locale: str | None):
        super().__init__(timeout=60)
        self.core = core
        self.user_id = user_id
        self.locale = locale
        with i18n.using(locale):
            self.confirm.label = _("Effacer définitivement")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id

    @discord.ui.button(style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.stop()
        report = await self.core.erase_member(self.user_id)
        total = sum(sum(tables.values()) for tables in report.values())
        with i18n.using(self.locale):
            text = i18n.ngettext("✅ %(n)s ligne effacée. Certaines données restent conservées (voir la politique de "
                                 "confidentialité : modération, parties des autres joueurs).",
                                 "✅ %(n)s lignes effacées. Certaines données restent conservées (voir la politique de "
                                 "confidentialité : modération, parties des autres joueurs).", total)
        await interaction.response.edit_message(content=text, view=None)


class PrivacyCog(commands.Cog, name="Données personnelles"):
    group = app_commands.Group(name=app_commands.locale_str("donnees"),
                               description=app_commands.locale_str("Tes données personnelles sur ce serveur"),
                               guild_only=True)

    def __init__(self, core: "Core"):
        self.core = core

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        """Départ du serveur : efface les données du membre si PURGE_ON_LEAVE=1 (désactivé par défaut)."""
        if not self.core.settings.purge_on_leave or member.guild.id != self.core.settings.guild_id:
            return
        report = await self.core.erase_member(member.id)
        log.info("purge au départ : %s lignes effacées", sum(sum(t.values()) for t in report.values()))

    def _locale(self, interaction: discord.Interaction) -> str | None:
        return i18n.locale_from_discord(str(getattr(interaction, "locale", "") or "")) or self.core.locale

    @group.command(name=app_commands.locale_str("exporter"),
                   description=app_commands.locale_str("Recevoir une copie de tes données (fichier JSON)"))
    async def export(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        data = await self.core.export_member(interaction.user.id)
        payload = json.dumps({"user_id": str(interaction.user.id), "modules": data}, ensure_ascii=False, indent=2,
                             default=str)
        with i18n.using(self._locale(interaction)):
            text = _("📦 Voici les données que ce serveur conserve sur toi (les parties des autres joueurs n'y figurent pas).")
        await interaction.followup.send(text, ephemeral=True,
                                        file=discord.File(io.BytesIO(payload.encode("utf-8")), filename="mes-donnees.json"))

    @group.command(name=app_commands.locale_str("effacer"),
                   description=app_commands.locale_str("Effacer tes données personnelles (niveaux, économie, LoL…)"))
    async def erase(self, interaction: discord.Interaction) -> None:
        locale = self._locale(interaction)
        with i18n.using(locale):
            text = _("⚠️ Cela efface définitivement tes niveaux, ta monnaie, tes comptes LoL liés, tes anniversaires, "
                     "etc. Les sanctions de modération sont conservées. Confirmer ?")
        await interaction.response.send_message(text, view=ConfirmErase(self.core, interaction.user.id, locale),
                                                ephemeral=True)
