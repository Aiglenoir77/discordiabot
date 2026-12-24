"""Événements et commandes slash du module Niveaux & XP."""
from __future__ import annotations

import asyncio
import io
import logging
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands, tasks

from discordiabot.i18n import _

from . import logic
from .card import render_rank_card

if TYPE_CHECKING:
    from .module import LevelsModule

log = logging.getLogger("discordiabot.levels")

XP_ACTIONS = [
    app_commands.Choice(name=locale_str("ajouter"), value="ajouter"),
    app_commands.Choice(name=locale_str("retirer"), value="retirer"),
    app_commands.Choice(name=locale_str("définir"), value="definir"),
]
XP_MAX = 10_000_000


class LevelsCog(commands.Cog, name="Niveaux"):  # i18n: ok (nom interne)
    def __init__(self, module: "LevelsModule"):
        self.module = module
        self.core = module.core

    async def cog_load(self) -> None:
        self.voice_loop.start()

    async def cog_unload(self) -> None:
        self.voice_loop.cancel()

    # --- événements ------------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.guild is None or not isinstance(message.author, discord.Member):
            return
        try:
            await self.module.handle_message(message)
        except Exception:
            log.exception("XP du message %s", message.id)

    @tasks.loop(minutes=1)
    async def voice_loop(self) -> None:
        try:
            await self.module.voice_tick(self.core.guild())
        except Exception:
            log.exception("XP vocal")

    @voice_loop.before_loop
    async def _before_voice(self) -> None:
        if self.core.bot is not None:
            await self.core.bot.wait_until_ready()

    # --- utilitaires ---------------------------------------------------------------------------
    async def _guard(self, interaction: discord.Interaction) -> bool:
        with self.module.member_locale(interaction):
            if interaction.guild is None:
                await self._reply(interaction, _("Cette commande s'utilise uniquement sur un serveur."))
                return False
            if not await self.module.is_enabled():
                await self._reply(interaction, _("Le module Niveaux & XP est désactivé."))
                return False
        return True

    @staticmethod
    async def _reply(interaction: discord.Interaction, text: str | None = None, *, ephemeral: bool = True,
                     **kwargs: Any) -> None:
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=ephemeral, **kwargs)
        else:
            await interaction.response.send_message(text, ephemeral=ephemeral, **kwargs)

    @staticmethod
    async def _avatar_bytes(member: Any) -> bytes | None:
        try:
            return await member.display_avatar.with_size(256).with_format("png").read()
        except Exception:
            try:
                return await member.display_avatar.read()
            except Exception:
                return None

    async def build_card(self, member: Any) -> bytes:
        row = await self.module.repo.get(member.id)
        total = int(row["xp"]) if row else 0
        level, cur, req = logic.level_from_total_xp(total)
        rank = await self.module.repo.rank(member.id) if row and total > 0 else None
        cfg = await self.module.get_config()
        theme = logic.normalize_card_theme(cfg.get("card"))
        background = await self.module.fetch_image(theme["image_url"]) if theme["image_url"] else None
        data = {
            "username": getattr(member, "display_name", None) or str(member),
            "level": level, "rank": rank, "xp": cur, "xp_required": req, "total_xp": total,
            "messages": int(row["messages"]) if row else 0,
            "avatar": await self._avatar_bytes(member),
        }
        return await asyncio.to_thread(render_rank_card, data, theme, background)

    # --- commandes ---------------------------------------------------------------------------
    @app_commands.command(name="rank", description=locale_str("Affiche la carte de rang d'un membre."))
    @app_commands.describe(membre=locale_str("Membre à afficher (toi par défaut)"))
    @app_commands.rename(membre=locale_str("membre"))
    @app_commands.guild_only()
    async def rank(self, interaction: discord.Interaction, membre: discord.Member | None = None) -> None:
        if not await self._guard(interaction):
            return
        member = membre or interaction.user
        if getattr(member, "bot", False):
            with self.module.member_locale(interaction):
                await self._reply(interaction, _("Les bots ne gagnent pas d'XP."))
            return
        await interaction.response.defer(thinking=True)
        with self.module.server_locale():  # la carte est publique : langue du serveur
            png = await self.build_card(member)
        await interaction.followup.send(file=discord.File(io.BytesIO(png), filename="rang.png"))

    @app_commands.command(name="leaderboard", description=locale_str("Affiche le top 10 des membres les plus actifs."))
    @app_commands.guild_only()
    async def leaderboard(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        rows = await self.module.repo.top(10)
        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        url = await self.module.public_leaderboard_url()
        with self.module.server_locale():  # message public : langue du serveur
            lines = []
            for i, r in enumerate(rows, start=1):
                lvl = logic.level_from_total_xp(r["xp"])[0]
                rank_label = medals.get(i, f"`#{i}`")
                lines.append(_("%(rank)s <@%(uid)s> — niveau **%(lvl)s** · %(xp)s XP", rank=rank_label,
                               uid=r["user_id"], lvl=lvl, xp=logic.format_xp(r["xp"])))
            embed = discord.Embed(title=_("🏆 Classement du serveur"),
                                  description="\n".join(lines) or _("Personne n'a encore gagné d'XP."),
                                  color=0x5865F2)
            if url:
                embed.add_field(name=_("Classement complet"), value=_("[Voir sur le site](%(url)s)", url=url),
                                inline=False)
                embed.url = url
        await self._reply(interaction, embed=embed, ephemeral=False,
                          allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="xp", description=locale_str("Ajoute, retire ou définit l'XP d'un membre."))
    @app_commands.describe(action=locale_str("Opération à effectuer"), membre=locale_str("Membre concerné"),
                           quantite=locale_str("Quantité d'XP"))
    @app_commands.rename(action=locale_str("action"), membre=locale_str("membre"),
                         quantite=locale_str("quantité"))
    @app_commands.choices(action=XP_ACTIONS)
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def xp(self, interaction: discord.Interaction, action: app_commands.Choice[str],
                 membre: discord.Member, quantite: app_commands.Range[int, 0, XP_MAX]) -> None:
        if not await self._guard(interaction):
            return
        if membre.bot:
            with self.module.member_locale(interaction):
                await self._reply(interaction, _("Les bots ne gagnent pas d'XP."))
            return
        value = action.value if isinstance(action, app_commands.Choice) else str(action)
        if value == "ajouter":
            res = await self.module.grant_xp(membre, quantite, announce=False)
        elif value == "retirer":
            res = await self.module.grant_xp(membre, -quantite, announce=False)
        else:
            res = await self.module.grant_xp(membre, 0, set_to=quantite, announce=False)
        with self.module.server_locale():  # journal du staff : langue du serveur
            if value == "ajouter":
                summary = _("%(user)s a ajouté %(amount)s XP à %(member)s.", user=interaction.user.mention,
                            amount=quantite, member=membre.mention)
            elif value == "retirer":
                summary = _("%(user)s a retiré %(amount)s XP à %(member)s.", user=interaction.user.mention,
                            amount=quantite, member=membre.mention)
            else:
                summary = _("%(user)s a défini l'XP de %(member)s à %(amount)s.", user=interaction.user.mention,
                            amount=quantite, member=membre.mention)
            embed = discord.Embed(
                title=_("🛠️ XP modifiée"),
                description=summary + "\n" + _("Total %(old)s → **%(new)s** XP · niveau %(old_level)s → **%(level)s**.",
                                               old=res["old_xp"], new=res["xp"], old_level=res["old_level"],
                                               level=res["level"]),
                color=0x5865F2,
            )
        if res["level"] <= res["old_level"]:  # la montée de niveau est déjà journalisée par grant_xp
            await self.core.emit_log(embed, "levels")
        with self.module.member_locale(interaction):
            confirmation = _("✅ %(member)s a maintenant **%(xp)s** XP (niveau **%(level)s**).",
                             member=membre.mention, xp=res["xp"], level=res["level"])
        await self._reply(interaction, confirmation, allowed_mentions=discord.AllowedMentions.none())
