"""Module « Bienvenue & départs »."""
from __future__ import annotations

import logging
from typing import Any

import discord
from discord.ext import commands

from discordiabot.instance import instance_id
from discordiabot.i18n import _, lazy_gettext
from discordiabot.modules.base import Module
from discordiabot.modules.welcome.formatting import (
    DEFAULT_COLOR,
    build_join_message,
    member_values,
    render_template,
)

log = logging.getLogger("discordiabot.welcome")

#: les messages ne pingent jamais @everyone ni des rôles, seulement des membres
ALLOWED_MENTIONS = discord.AllowedMentions(everyone=False, roles=False, users=True)


class SendError(Exception):
    """Erreur d'envoi, avec un message traduit prêt à afficher."""


class WelcomeCog(commands.Cog, name="Bienvenue"):
    def __init__(self, module: "WelcomeModule"):
        self.module = module

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        await self.module.handle_join(member)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        await self.module.handle_leave(member)


class WelcomeModule(Module):
    name = "welcome"
    bot_permissions = ("manage_roles",)
    group = "Serveur"  # i18n: ok
    nav_order = 1
    title = lazy_gettext("Bienvenue & départs")
    description = lazy_gettext("Message d'arrivée et de départ, MP de bienvenue et rôles automatiques.")
    icon = "👋"
    glyph = "user-plus"
    default_config = {
        "join_enabled": True,
        "join_channel_id": instance_id("WELCOME_CHANNEL"),
        "join_mode": "embed",
        "join_title": lazy_gettext("👋 Bienvenue sur {server} !"),
        "join_text": lazy_gettext(
            "Salut {user}, bienvenue parmi nous ! Tu es notre **{count}e** membre 🎉\n"
            "Pense à lire et accepter le règlement pour accéder à tout le serveur."
        ),
        "join_color": DEFAULT_COLOR,
        "join_thumbnail": True,
        "leave_enabled": False,
        "leave_channel_id": instance_id("WELCOME_CHANNEL"),
        "leave_text": lazy_gettext("**{username}** a quitté {server}. Nous sommes maintenant {count}."),
        "dm_enabled": False,
        "dm_text": lazy_gettext("Bienvenue sur **{server}**, {username} ! N'oublie pas d'accepter le règlement pour accéder au serveur."),
        "autoroles": [],
        "ignore_bots": True,
    }

    def cog(self) -> commands.Cog | None:
        return WelcomeCog(self)

    def _ours(self, member: Any) -> bool:
        guild = getattr(member, "guild", None)
        return guild is not None and getattr(guild, "id", None) == self.core.settings.guild_id

    # --- événements ----------------------------------------------------------------
    async def handle_join(self, member: discord.Member) -> None:
        if not self._ours(member) or not await self.is_enabled():
            return
        cfg = await self.get_config()
        if cfg.get("ignore_bots") and member.bot:
            return
        await self._give_autoroles(member, cfg)
        if cfg.get("join_enabled"):
            try:
                await self.send_join(member, cfg)
            except SendError as exc:
                log.warning("Message d'arrivée : %s", exc)
        if cfg.get("dm_enabled") and (cfg.get("dm_text") or "").strip():
            text = render_template(cfg["dm_text"], member_values(member))[:2000]
            try:
                await member.send(text, allowed_mentions=ALLOWED_MENTIONS)
            except discord.HTTPException:  # MP fermés : rien de grave
                log.info("MP de bienvenue impossible pour %s", member.id)

    async def handle_leave(self, member: discord.Member) -> None:
        if not self._ours(member) or not await self.is_enabled():
            return
        cfg = await self.get_config()
        if cfg.get("ignore_bots") and member.bot:
            return
        if not cfg.get("leave_enabled") or not (cfg.get("leave_text") or "").strip():
            return
        channel = self.core.channel(cfg.get("leave_channel_id"))
        if channel is None:
            log.warning("Salon de départ introuvable : %s", cfg.get("leave_channel_id"))
            return
        text = render_template(cfg["leave_text"], member_values(member))[:2000]
        try:
            await channel.send(text, allowed_mentions=ALLOWED_MENTIONS)
        except discord.HTTPException:
            log.exception("Envoi du message de départ")

    async def _give_autoroles(self, member: discord.Member, cfg: dict[str, Any]) -> None:
        ids = [int(r) for r in cfg.get("autoroles") or [] if str(r).isdigit()]
        roles = [r for r in (member.guild.get_role(i) for i in ids) if r is not None]
        if not roles:
            return
        try:
            await member.add_roles(*roles, reason=_("Rôles automatiques à l'arrivée"))
        except discord.HTTPException:
            log.exception("Attribution des rôles automatiques à %s", member.id)

    async def send_join(self, member: Any, cfg: dict[str, Any] | None = None) -> None:
        """Poste le message d'arrivée pour ``member``. Lève SendError en cas de problème."""
        cfg = cfg or await self.get_config()
        channel = self.core.channel(cfg.get("join_channel_id"))
        if channel is None or not hasattr(channel, "send"):
            raise SendError(_("Salon de bienvenue introuvable : vérifie le salon choisi."))
        avatar = getattr(getattr(member, "display_avatar", None), "url", None)
        content, embed = build_join_message(cfg, member_values(member), avatar)
        if not content and embed is None:
            raise SendError(_("Le message d'arrivée est vide."))
        try:
            await channel.send(content=content or None, embed=embed, allowed_mentions=ALLOWED_MENTIONS)
        except discord.Forbidden:
            raise SendError(_("Permission refusée : le bot doit pouvoir écrire dans le salon de bienvenue."))
        except discord.HTTPException as exc:
            raise SendError(_("Erreur Discord : %(error)s", error=exc.text or exc))

    async def send_test(self) -> str:
        """Envoie le message d'arrivée en simulant le propriétaire du serveur."""
        if not self.core.connected:
            raise SendError(_("Le bot est hors ligne : impossible d'envoyer le test pour le moment."))
        guild = self.core.guild()
        if guild is None:
            raise SendError(_("Serveur introuvable."))
        owner = guild.owner
        if owner is None:
            try:
                owner = await guild.fetch_member(guild.owner_id)
            except discord.HTTPException:
                raise SendError(_("Impossible de récupérer le propriétaire du serveur."))
        await self.send_join(owner)
        return _("Message de test envoyé (au nom de %(name)s).", name=owner.display_name)

    def router(self):
        from discordiabot.modules.welcome.web import build_router

        return build_router(self)


MODULE = WelcomeModule
