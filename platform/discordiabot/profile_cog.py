"""Commande joueur ``/profil`` : carte de niveau, anniversaire et droits RGPD dans un seul menu."""
from __future__ import annotations

import io
import logging
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands

from discordiabot import i18n, privacy
from discordiabot.i18n import _

if TYPE_CHECKING:
    from discordiabot.core import Core

log = logging.getLogger("discordiabot.profile")
NO_PING = discord.AllowedMentions.none()


def _locale_for(core: "Core", interaction: discord.Interaction) -> str | None:
    return i18n.locale_from_discord(str(getattr(interaction, "locale", "") or "")) or core.locale


class BirthdayModal(discord.ui.Modal):
    """Formulaire simple pour enregistrer sa date d'anniversaire."""

    def __init__(self, core: "Core", locale: str | None):
        with i18n.using(locale):
            super().__init__(title=_("🎂 Mon anniversaire"))
            self.jour = discord.ui.TextInput(label=_("Jour (1 à 31)"), placeholder="15", max_length=2)
            self.mois = discord.ui.TextInput(label=_("Mois (1 à 12)"), placeholder="3", max_length=2)
            self.annee = discord.ui.TextInput(label=_("Année de naissance (facultatif)"), placeholder="1998",
                                              required=False, max_length=4)
        self.core = core
        self.locale = locale
        self.add_item(self.jour)
        self.add_item(self.mois)
        self.add_item(self.annee)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        mod = self.core.modules.get("birthdays")
        with i18n.using(self.locale):
            if mod is None or not await mod.is_enabled():
                await interaction.response.send_message(_("Le module Anniversaires est désactivé."), ephemeral=True)
                return
            try:
                day = int(str(self.jour.value).strip())
                month = int(str(self.mois.value).strip())
                raw_year = str(self.annee.value or "").strip()
                year = int(raw_year) if raw_year else None
            except ValueError:
                await interaction.response.send_message(_("❌ Entre des nombres valides pour le jour, le mois et l'année."),
                                                        ephemeral=True)
                return
            errors = await mod.set_birthday(
                interaction.user.id, getattr(interaction.user, "display_name", None) or interaction.user.name,
                day, month, year,
            )
            if errors:
                await interaction.response.send_message("❌ " + " ".join(errors), ephemeral=True)
                return
            from discordiabot.modules.birthdays import logic as b_logic
            await interaction.response.send_message(
                _("🎂 Ton anniversaire est enregistré : **%(when)s**.", when=b_logic.format_date(day, month, year)),
                ephemeral=True,
            )


class BirthdayActionsView(discord.ui.View):
    """Gestion rapide de son anniversaire depuis /profil."""

    def __init__(self, core: "Core", user_id: int, locale: str | None):
        super().__init__(timeout=180)
        self.core = core
        self.user_id = user_id
        self.locale = locale
        with i18n.using(locale):
            self.edit_btn.label = _("✏️ Définir / Modifier")
            self.del_btn.label = _("🗑️ Effacer")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id

    @discord.ui.button(style=discord.ButtonStyle.primary)
    async def edit_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(BirthdayModal(self.core, _locale_for(self.core, interaction)))

    @discord.ui.button(style=discord.ButtonStyle.danger)
    async def del_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        mod = self.core.modules.get("birthdays")
        with i18n.using(_locale_for(self.core, interaction)):
            if mod is None or not await mod.is_enabled():
                await interaction.response.send_message(_("Le module Anniversaires est désactivé."), ephemeral=True)
                return
            deleted = await mod.repo.delete(interaction.user.id)
            text = (_("🗑️ Ta date d'anniversaire a été effacée.") if deleted
                    else _("Tu n'avais pas enregistré d'anniversaire."))
        await interaction.response.send_message(text, ephemeral=True)


class PrivacyActionsView(discord.ui.View):
    """Actions RGPD personnelles depuis /profil."""

    def __init__(self, core: "Core", user_id: int, locale: str | None):
        super().__init__(timeout=180)
        self.core = core
        self.user_id = user_id
        self.locale = locale
        with i18n.using(locale):
            self.export_btn.label = _("📥 Exporter (JSON)")
            self.erase_btn.label = _("🗑️ Effacer mes données")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def export_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await privacy.send_export(self.core, interaction, _locale_for(self.core, interaction))

    @discord.ui.button(style=discord.ButtonStyle.danger)
    async def erase_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await privacy.send_erase_prompt(self.core, interaction, _locale_for(self.core, interaction))


class ProfileView(discord.ui.View):
    """Boutons interactifs attachés à la fiche /profil."""

    def __init__(self, core: "Core", *, owner_id: int, own: bool, levels_on: bool, birthdays_on: bool,
                 locale: str | None):
        super().__init__(timeout=300)
        self.core = core
        self.owner_id = owner_id
        self.own = own
        self.locale = locale
        with i18n.using(locale):
            if levels_on:
                btn_lb = discord.ui.Button(label=_("🏆 Classement"), style=discord.ButtonStyle.secondary,
                                           custom_id="profil:lb")
                btn_lb.callback = self._on_leaderboard
                self.add_item(btn_lb)
            if birthdays_on:
                btn_bd = discord.ui.Button(label=_("🎂 Anniversaires"), style=discord.ButtonStyle.secondary,
                                           custom_id="profil:bdays")
                btn_bd.callback = self._on_birthdays
                self.add_item(btn_bd)
            if own:
                btn_data = discord.ui.Button(label=_("📦 Mes données"), style=discord.ButtonStyle.secondary,
                                             custom_id="profil:data")
                btn_data.callback = self._on_data
                self.add_item(btn_data)

    async def _on_leaderboard(self, interaction: discord.Interaction) -> None:
        mod = self.core.modules.get("levels")
        loc = _locale_for(self.core, interaction)
        if mod is None or not await mod.is_enabled():
            with i18n.using(loc):
                await interaction.response.send_message(_("Le module Niveaux & XP est désactivé."), ephemeral=True)
            return
        from discordiabot.modules.levels import logic as lv_logic
        rows = await mod.repo.top(10)
        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        url = await mod.public_leaderboard_url()
        with i18n.using(loc):
            lines = []
            for i, r in enumerate(rows, start=1):
                lvl = lv_logic.level_from_total_xp(r["xp"])[0]
                lines.append(_("%(rank)s <@%(uid)s> — niveau **%(lvl)s** · %(xp)s XP", rank=medals.get(i, f"`#{i}`"),
                               uid=r["user_id"], lvl=lvl, xp=lv_logic.format_xp(r["xp"])))
            embed = discord.Embed(title=_("🏆 Classement du serveur"),
                                  description="\n".join(lines) or _("Personne n'a encore gagné d'XP."),
                                  color=0x5865F2)
            if url:
                embed.add_field(name=_("Classement complet"), value=_("[Voir sur le site](%(url)s)", url=url),
                                inline=False)
                embed.url = url
        await interaction.response.send_message(embed=embed, ephemeral=True, allowed_mentions=NO_PING)

    async def _on_birthdays(self, interaction: discord.Interaction) -> None:
        mod = self.core.modules.get("birthdays")
        loc = _locale_for(self.core, interaction)
        if mod is None or not await mod.is_enabled():
            with i18n.using(loc):
                await interaction.response.send_message(_("Le module Anniversaires est désactivé."), ephemeral=True)
            return
        from discordiabot.modules.birthdays import logic as b_logic
        guild = interaction.guild
        rows = await mod.repo.list()
        if guild is not None and hasattr(guild, "get_member"):
            rows = [r for r in rows if guild.get_member(int(r["user_id"])) is not None]
        items = b_logic.upcoming(rows, mod.today(), 10)
        cfg = await mod.get_config()
        with i18n.using(loc):
            lines = []
            for r in items:
                line = f"**{b_logic.format_date(r['day'], r['month'])}** — <@{r['user_id']}>"
                if r["age_next"] is not None and cfg.get("show_age", True):
                    line += _(" (%(age)s ans)", age=r["age_next"])
                lines.append(f"{line} · {b_logic.days_text(r['days_until'])}")
            embed = discord.Embed(title=_("🎂 Prochains anniversaires"),
                                  description="\n".join(lines) or _("Aucun anniversaire enregistré pour l'instant."),
                                  color=b_logic.parse_color(cfg.get("embed_color")))
        kw: dict[str, Any] = {"embed": embed, "ephemeral": True, "allowed_mentions": NO_PING}
        if interaction.user.id == self.owner_id and self.own:
            kw["view"] = BirthdayActionsView(self.core, interaction.user.id, loc)
        await interaction.response.send_message(**kw)

    async def _on_data(self, interaction: discord.Interaction) -> None:
        loc = _locale_for(self.core, interaction)
        if interaction.user.id != self.owner_id:
            with i18n.using(loc):
                await interaction.response.send_message(_("Action réservée à ton propre profil."), ephemeral=True)
            return
        with i18n.using(loc):
            text = _("Choisis une action sur tes données personnelles enregistrées sur ce serveur :")
        await interaction.response.send_message(text, view=PrivacyActionsView(self.core, interaction.user.id, loc),
                                                ephemeral=True)


class ProfileCog(commands.Cog, name="Profil"):
    """Commande unique ``/profil`` regroupant niveaux, anniversaire et droits RGPD."""

    def __init__(self, core: "Core"):
        self.core = core

    @app_commands.command(name=app_commands.locale_str("profil"),
                          description=app_commands.locale_str("Ton profil sur le serveur (niveau, anniversaire, données)"))
    @app_commands.describe(membre=app_commands.locale_str("Membre à afficher (toi par défaut)"))
    @app_commands.rename(membre=app_commands.locale_str("membre"))
    @app_commands.guild_only()
    async def profil(self, interaction: discord.Interaction, membre: discord.Member | None = None) -> None:
        loc = _locale_for(self.core, interaction)
        if interaction.guild is None:
            with i18n.using(loc):
                await interaction.response.send_message(_("Cette commande s'utilise uniquement sur un serveur."),
                                                        ephemeral=True)
            return
        target = membre or interaction.user
        own = target.id == interaction.user.id
        levels_mod = self.core.modules.get("levels")
        levels_on = levels_mod is not None and await levels_mod.is_enabled() and not getattr(target, "bot", False)
        bday_mod = self.core.modules.get("birthdays")
        bdays_on = bday_mod is not None and await bday_mod.is_enabled()

        await interaction.response.defer(thinking=True)
        files: list[discord.File] = []
        embed: discord.Embed | None = None

        if levels_on:
            from discordiabot.modules.levels.cog import LevelsCog
            lcog = LevelsCog(levels_mod)
            with levels_mod.server_locale():
                png = await lcog.build_card(target)
            files.append(discord.File(io.BytesIO(png), filename="rang.png"))

        bday_text = None
        if bdays_on:
            bday = await bday_mod.repo.get(target.id)
            if bday:
                from discordiabot.modules.birthdays import logic as b_logic
                cfg = await bday_mod.get_config()
                today = bday_mod.today()
                nxt = b_logic.upcoming([bday], today, 1)[0]
                age = b_logic.compute_age(bday["day"], bday["month"], bday.get("year"), today)
                with i18n.using(loc):
                    bday_text = f"**{b_logic.format_date(bday['day'], bday['month'])}**"
                    if age is not None and cfg.get("show_age", True):
                        bday_text += _(" (%(age)s ans)", age=age)
                    bday_text += f" · {b_logic.days_text(nxt['days_until'])}"

        with i18n.using(loc):
            name = getattr(target, "display_name", None) or str(target)
            if not levels_on or bday_text:
                embed = discord.Embed(title=name, color=0x5865F2)
                if bday_text:
                    embed.add_field(name=_("🎂 Anniversaire"), value=bday_text, inline=False)
                if not levels_on and not bday_text:
                    embed.description = (_("Utilise les boutons ci-dessous pour gérer ton anniversaire ou tes données.")
                                         if own else _("Profil de %(name)s.", name=name))
                if levels_on:
                    embed.set_image(url="attachment://rang.png")

        view = ProfileView(self.core, owner_id=target.id, own=own, levels_on=levels_on, birthdays_on=bdays_on,
                           locale=loc)
        kwargs: dict[str, Any] = {"allowed_mentions": NO_PING}
        if files:
            kwargs["files"] = files
        if embed is not None:
            kwargs["embed"] = embed
        if view.children:
            kwargs["view"] = view
        await interaction.followup.send(**kwargs)
