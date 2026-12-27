"""Droits des membres (RGPD) : purge au départ et helpers d'export/effacement pour ``/profil``."""
from __future__ import annotations

import io
import json
import logging
from typing import TYPE_CHECKING

import discord
from discord.ext import commands

from discordiabot import i18n
from discordiabot.i18n import _

if TYPE_CHECKING:
    from discordiabot.core import Core

log = logging.getLogger("discordiabot.privacy")


class ConfirmErase(discord.ui.View):
    """Bouton de confirmation de l'effacement, réservé au membre qui a lancé l'action."""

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


async def send_export(core: "Core", interaction: discord.Interaction, locale: str | None) -> None:
    """Envoie en message éphémère le fichier JSON des données du membre."""
    await interaction.response.defer(ephemeral=True)
    data = await core.export_member(interaction.user.id)
    payload = json.dumps({"user_id": str(interaction.user.id), "modules": data}, ensure_ascii=False, indent=2,
                         default=str)
    with i18n.using(locale):
        text = _("📦 Voici les données que ce serveur conserve sur toi (les parties des autres joueurs n'y figurent pas).")
    await interaction.followup.send(text, ephemeral=True,
                                    file=discord.File(io.BytesIO(payload.encode("utf-8")), filename="mes-donnees.json"))


async def send_erase_prompt(core: "Core", interaction: discord.Interaction, locale: str | None) -> None:
    """Demande confirmation avant d'effacer les données personnelles du membre."""
    with i18n.using(locale):
        text = _("⚠️ Cela efface définitivement tes niveaux, ta monnaie, tes comptes LoL liés, tes anniversaires, "
                 "etc. Les sanctions de modération sont conservées. Confirmer ?")
    await interaction.response.send_message(text, view=ConfirmErase(core, interaction.user.id, locale),
                                            ephemeral=True)


class PrivacyCog(commands.Cog, name="Données personnelles"):
    def __init__(self, core: "Core"):
        self.core = core

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        """Départ du serveur : efface les données du membre si PURGE_ON_LEAVE=1 (désactivé par défaut)."""
        if not self.core.settings.purge_on_leave or member.guild.id != self.core.settings.guild_id:
            return
        report = await self.core.erase_member(member.id)
        log.info("purge au départ : %s lignes effacées", sum(sum(t.values()) for t in report.values()))
