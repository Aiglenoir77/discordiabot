"""Cog Discord du module Anniversaires : commandes /anniversaire et boucle d'annonce (toutes les minutes)."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands, tasks

from discordiabot.i18n import _

from . import logic

if TYPE_CHECKING:
    from . import BirthdaysModule

log = logging.getLogger("discordiabot.birthdays")

MONTH_CHOICES = [app_commands.Choice(name=app_commands.locale_str(name.message), value=i)
                 for i, name in enumerate(logic.MONTHS, start=1)]
NO_PING = discord.AllowedMentions.none()


def _value(choice: Any) -> int:
    """Accepte un app_commands.Choice ou un entier."""
    return int(getattr(choice, "value", choice))


class BirthdaysCog(commands.Cog, name="Anniversaires"):
    group = app_commands.Group(name=app_commands.locale_str("anniversaire"),
                               description=app_commands.locale_str("Anniversaires des membres"), guild_only=True)

    def __init__(self, module: "BirthdaysModule"):
        self.module = module
        self.core = module.core

    async def cog_load(self) -> None:
        if not self.loop.is_running():
            self.loop.start()

    async def cog_unload(self) -> None:
        self.loop.cancel()

    # --- boucle ------------------------------------------------------------------------------
    @tasks.loop(minutes=1)
    async def loop(self) -> None:
        await self.module.tick()  # ne lève jamais

    @loop.before_loop
    async def _wait_ready(self) -> None:
        await self.core.bot.wait_until_ready()

    @loop.error
    async def _on_error(self, error: BaseException) -> None:
        log.error("birthdays : boucle arrêtée", exc_info=error)

    # --- outils ------------------------------------------------------------------------------
    async def _guard(self, interaction: discord.Interaction) -> bool:
        if not await self.module.is_enabled():
            with self.module.member_locale(interaction):
                text = _("Le module Anniversaires est désactivé.")
            await interaction.response.send_message(text, ephemeral=True)
            return False
        return True

    async def _save(self, interaction: discord.Interaction, member: Any, jour: int, mois: Any,
                    annee: int | None, own: bool) -> None:
        month = _value(mois)
        with self.module.member_locale(interaction):
            errors = await self.module.set_birthday(
                member.id, getattr(member, "display_name", None) or member.name, jour, month, annee
            )
            if errors:
                await interaction.response.send_message("❌ " + " ".join(errors), ephemeral=True)
                return
            when = logic.format_date(jour, month, annee)
            if own:
                text = _("🎂 Ton anniversaire est enregistré : **%(when)s**.", when=when)
            else:
                text = _("🎂 L'anniversaire de %(member)s est enregistré : **%(when)s**.", member=member.mention, when=when)
            await interaction.response.send_message(text, ephemeral=True, allowed_mentions=NO_PING)
        if not own:
            with self.module.server_locale():
                embed = discord.Embed(title=_("🎂 Anniversaire défini par un modérateur"), color=discord.Color.blurple())
                embed.add_field(name=_("Membre"), value=f"{member.mention} (`{member.id}`)")
                embed.add_field(name=_("Date"), value=logic.format_date(jour, month, annee))
                embed.add_field(name=_("Par"), value=interaction.user.mention)
            await self.core.emit_log(embed, "birthdays")

    # --- commandes -----------------------------------------------------------------------------
    @group.command(name=app_commands.locale_str("définir"),
                   description=app_commands.locale_str("Enregistrer ta date d'anniversaire"))
    @app_commands.describe(jour=app_commands.locale_str("Jour (1 à 31)"), mois=app_commands.locale_str("Mois"),
                           annee=app_commands.locale_str("Année de naissance (facultatif)"))
    @app_commands.rename(jour=app_commands.locale_str("jour"), mois=app_commands.locale_str("mois"),
                         annee=app_commands.locale_str("année"))
    @app_commands.choices(mois=MONTH_CHOICES)
    async def definir(self, interaction: discord.Interaction, jour: app_commands.Range[int, 1, 31],
                      mois: app_commands.Choice[int], annee: app_commands.Range[int, 1900, 2100] | None = None) -> None:
        if not await self._guard(interaction):
            return
        await self._save(interaction, interaction.user, jour, mois, annee, own=True)

    @group.command(name=app_commands.locale_str("supprimer"),
                   description=app_commands.locale_str("Effacer ta date d'anniversaire"))
    async def supprimer(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        deleted = await self.module.repo.delete(interaction.user.id)
        with self.module.member_locale(interaction):
            text = (_("🗑️ Ta date d'anniversaire a été effacée.") if deleted
                    else _("Tu n'avais pas enregistré d'anniversaire."))
        await interaction.response.send_message(text, ephemeral=True)

    @group.command(name=app_commands.locale_str("voir"),
                   description=app_commands.locale_str("Voir la date d'anniversaire d'un membre"))
    @app_commands.describe(membre=app_commands.locale_str("Membre (toi par défaut)"))
    @app_commands.rename(membre=app_commands.locale_str("membre"))
    async def voir(self, interaction: discord.Interaction, membre: discord.Member | None = None) -> None:
        if not await self._guard(interaction):
            return
        target = membre or interaction.user
        own = target.id == interaction.user.id
        bday = await self.module.repo.get(target.id)
        if not bday:
            with self.module.member_locale(interaction):
                text = (_("Tu n'as pas encore enregistré ton anniversaire : utilise `/anniversaire définir`.") if own
                        else _("%(member)s n'a pas enregistré son anniversaire.", member=target.mention))
            await interaction.response.send_message(text, ephemeral=True, allowed_mentions=NO_PING)
            return
        cfg = await self.module.get_config()
        today = self.module.today()
        nxt = logic.upcoming([bday], today, 1)[0]
        age = logic.compute_age(bday["day"], bday["month"], bday.get("year"), today)
        with self.module.member_locale(interaction):
            text = _("🎂 Anniversaire de %(member)s : **%(date)s**", member=target.mention,
                     date=logic.format_date(bday["day"], bday["month"]))
            if age is not None and cfg.get("show_age", True):
                text += _(" (%(age)s ans)", age=age)
            text += _(" — %(when)s.", when=logic.days_text(nxt["days_until"]))
        await interaction.response.send_message(text, allowed_mentions=NO_PING)

    @group.command(name=app_commands.locale_str("prochains"),
                   description=app_commands.locale_str("Les 10 prochains anniversaires du serveur"))
    async def prochains(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        guild = interaction.guild
        rows = await self.module.repo.list()
        if guild is not None and hasattr(guild, "get_member"):
            rows = [r for r in rows if guild.get_member(int(r["user_id"])) is not None]
        items = logic.upcoming(rows, self.module.today(), 10)
        if not items:
            with self.module.member_locale(interaction):
                text = _("Aucun anniversaire enregistré pour l'instant : `/anniversaire définir` pour ajouter le tien !")
            await interaction.response.send_message(text)
            return
        cfg = await self.module.get_config()
        with self.module.member_locale(interaction):
            lines = []
            for r in items:
                line = f"**{logic.format_date(r['day'], r['month'])}** — <@{r['user_id']}>"
                if r["age_next"] is not None and cfg.get("show_age", True):
                    line += _(" (%(age)s ans)", age=r["age_next"])
                lines.append(f"{line} · {logic.days_text(r['days_until'])}")
            embed = discord.Embed(title=_("🎂 Prochains anniversaires"), description="\n".join(lines),
                                  color=logic.parse_color(cfg.get("embed_color")))
        await interaction.response.send_message(embed=embed, allowed_mentions=NO_PING)

    @group.command(name=app_commands.locale_str("admin-définir"),
                   description=app_commands.locale_str("(Modération) Enregistrer l'anniversaire d'un membre"))
    @app_commands.describe(membre=app_commands.locale_str("Membre concerné"),
                           jour=app_commands.locale_str("Jour (1 à 31)"), mois=app_commands.locale_str("Mois"),
                           annee=app_commands.locale_str("Année de naissance (facultatif)"))
    @app_commands.rename(membre=app_commands.locale_str("membre"), jour=app_commands.locale_str("jour"),
                         mois=app_commands.locale_str("mois"), annee=app_commands.locale_str("année"))
    @app_commands.choices(mois=MONTH_CHOICES)
    async def admin_definir(self, interaction: discord.Interaction, membre: discord.Member,
                            jour: app_commands.Range[int, 1, 31], mois: app_commands.Choice[int],
                            annee: app_commands.Range[int, 1900, 2100] | None = None) -> None:
        if not await self._guard(interaction):
            return
        perms = getattr(interaction.user, "guild_permissions", None)
        if not getattr(perms, "manage_guild", False):
            with self.module.member_locale(interaction):
                text = _("Cette commande est réservée aux membres ayant la permission « Gérer le serveur ».")
            await interaction.response.send_message(text, ephemeral=True)
            return
        await self._save(interaction, membre, jour, mois, annee, own=False)
