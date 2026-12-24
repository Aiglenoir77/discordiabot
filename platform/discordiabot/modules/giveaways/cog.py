"""Commandes /giveaway et boucle de fin automatique (toutes les 30 s)."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands, tasks

from discordiabot.i18n import _, ngettext

from . import logic
from .module import GiveawayError

if TYPE_CHECKING:
    from .module import GiveawaysModule

log = logging.getLogger("discordiabot.giveaways")


class GiveawaysCog(commands.Cog, name="Giveaways"):
    giveaway = app_commands.Group(
        name=app_commands.locale_str("giveaway"), description=app_commands.locale_str("Gérer les giveaways"),
        guild_only=True,
        default_permissions=discord.Permissions(manage_guild=True),
    )

    def __init__(self, module: "GiveawaysModule"):
        self.module = module

    # --- boucle -------------------------------------------------------------------------------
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
        log.error("giveaways : boucle arrêtée", exc_info=error)

    # --- commandes ----------------------------------------------------------------------------
    async def _guard(self, interaction: discord.Interaction) -> bool:
        if not await self.module.is_enabled():
            await interaction.response.send_message(_("Le module Giveaways est désactivé."), ephemeral=True)
            return False
        return True

    @giveaway.command(name=app_commands.locale_str("start"), description=app_commands.locale_str("Lancer un giveaway"))
    @app_commands.describe(prix=app_commands.locale_str("Ce qui est à gagner"), duree=app_commands.locale_str("Durée, ex. 1h30m, 2d, 1w"),
                           gagnants=app_commands.locale_str("Nombre de gagnants"), salon=app_commands.locale_str("Salon de publication (par défaut : ici)"),
                           role_requis=app_commands.locale_str("Rôle nécessaire pour participer"))
    @app_commands.rename(prix=app_commands.locale_str("prix"), duree=app_commands.locale_str("durée"), gagnants=app_commands.locale_str("gagnants"), salon=app_commands.locale_str("salon"),
                         role_requis=app_commands.locale_str("rôle_requis"))
    async def start(self, interaction: discord.Interaction, prix: app_commands.Range[str, 1, 200], duree: str,
                    gagnants: app_commands.Range[int, 1, logic.MAX_WINNERS] = 1,
                    salon: discord.TextChannel | None = None, role_requis: discord.Role | None = None) -> None:
        with self.module.member_locale(interaction):
            await self._start(interaction, prix, duree, gagnants, salon, role_requis)

    async def _start(self, interaction, prix, duree, gagnants, salon, role_requis) -> None:
        if not await self._guard(interaction):
            return
        now = self.module.now()
        try:
            ends = logic.parse_end(duree, None, now, self.module.core.settings.timezone)
        except logic.DurationError as exc:
            await interaction.response.send_message(f"❌ {exc}", ephemeral=True)
            return
        channel = salon or interaction.channel
        await interaction.response.defer(ephemeral=True, thinking=True)
        data = {
            "prize": prix.strip(), "description": "", "winners_count": gagnants, "channel_id": str(channel.id),
            "required_role_id": str(role_requis.id) if role_requis else "", "min_level": 0,
            "min_account_age_days": 0, "bonus_role_ids": [],
        }
        try:
            gw = await self.module.start(data, ends, host_id=interaction.user.id)
        except GiveawayError as exc:
            await interaction.followup.send(f"❌ {exc}", ephemeral=True)
            return
        await interaction.followup.send(
            _("✅ Giveaway **#%(id)s** lancé dans <#%(channel)s> (fin <t:%(ts)s:R>). "
              "Conditions avancées (niveau, âge du compte, rôles bonus) : depuis le tableau de bord.",
              id=gw["id"], channel=gw["channel_id"], ts=logic.unix(gw["ends_at_utc"])), ephemeral=True)

    @giveaway.command(name=app_commands.locale_str("end"), description=app_commands.locale_str("Terminer un giveaway maintenant et tirer les gagnants"))
    @app_commands.describe(id=app_commands.locale_str("Numéro du giveaway (voir /giveaway list)"))
    @app_commands.rename(id=app_commands.locale_str("id"))
    async def end(self, interaction: discord.Interaction, id: int) -> None:
        with self.module.member_locale(interaction):
            if not await self._guard(interaction):
                return
            await interaction.response.defer(ephemeral=True)
            ok, text = await self.module.end(id)
            await interaction.followup.send(("✅ " if ok else "❌ ") + text, ephemeral=True)

    @giveaway.command(name=app_commands.locale_str("reroll"), description=app_commands.locale_str("Tirer de nouveaux gagnants pour un giveaway terminé"))
    @app_commands.describe(id=app_commands.locale_str("Numéro du giveaway"), nombre=app_commands.locale_str("Nombre de nouveaux gagnants"))
    @app_commands.rename(id=app_commands.locale_str("id"), nombre=app_commands.locale_str("nombre"))
    async def reroll(self, interaction: discord.Interaction, id: int,
                     nombre: app_commands.Range[int, 1, logic.MAX_WINNERS] = 1) -> None:
        with self.module.member_locale(interaction):
            if not await self._guard(interaction):
                return
            await interaction.response.defer(ephemeral=True)
            ok, text, _new = await self.module.reroll(id, nombre)
            await interaction.followup.send(("✅ " if ok else "❌ ") + text, ephemeral=True,
                                            allowed_mentions=discord.AllowedMentions.none())

    @giveaway.command(name=app_commands.locale_str("cancel"), description=app_commands.locale_str("Annuler un giveaway en cours (sans tirage)"))
    @app_commands.describe(id=app_commands.locale_str("Numéro du giveaway"))
    @app_commands.rename(id=app_commands.locale_str("id"))
    async def cancel(self, interaction: discord.Interaction, id: int) -> None:
        with self.module.member_locale(interaction):
            if not await self._guard(interaction):
                return
            await interaction.response.defer(ephemeral=True)
            ok, text = await self.module.cancel(id)
            await interaction.followup.send(("✅ " if ok else "❌ ") + text, ephemeral=True)

    @giveaway.command(name=app_commands.locale_str("list"), description=app_commands.locale_str("Lister les giveaways en cours"))
    async def list_(self, interaction: discord.Interaction) -> None:
        with self.module.member_locale(interaction):
            await self._list(interaction)

    async def _list(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        rows = await self.module.repo.list("running")
        if not rows:
            await interaction.response.send_message(_("Aucun giveaway en cours."), ephemeral=True)
            return
        guild_id = interaction.guild_id
        lines = []
        for g in rows[:20]:
            url = f"https://discord.com/channels/{guild_id}/{g['channel_id']}/{g['message_id']}"
            link = " · " + _("[message](%(url)s)", url=url) if g.get("message_id") else ""
            lines.append(_("**#%(id)s** %(prize)s — fin <t:%(ts)s:R> · %(entries)s · <#%(channel)s>",
                           id=g["id"], prize=g["prize"], ts=logic.unix(g["ends_at_utc"]),
                           entries=ngettext("%(n)s participant", "%(n)s participants", int(g["entries"] or 0)),
                           channel=g["channel_id"]) + link)
        embed = discord.Embed(title=_("🎁 Giveaways en cours"), description="\n".join(lines)[:4000], color=0xE91E63)
        await interaction.response.send_message(embed=embed, ephemeral=True)
