"""Module « Constructeur d'embeds » : éditeur web de messages riches, modèles, publication et mise à jour."""
from __future__ import annotations

import logging
from typing import Any

import discord

from discordiabot.i18n import _, lazy_gettext
from discordiabot.modules.base import Module

from . import logic
from .repo import SCHEMA, Repo

log = logging.getLogger("discordiabot.embeds")


class PublishError(Exception):
    """Échec de publication (message en français, affiché tel quel)."""


class EmbedsModule(Module):
    name = "embeds"
    group = "Contenu"
    nav_order = 1
    title = lazy_gettext("Constructeur d'embeds")
    description = lazy_gettext("Composez des messages riches (embeds, champs, boutons-liens) avec aperçu en direct, puis publiez-les ou mettez-les à jour.")
    icon = "🎨"
    glyph = "layout"
    enabled_by_default = False
    default_config: dict[str, Any] = {}
    schema = SCHEMA

    @property
    def repo(self) -> Repo:
        return Repo(self.core.db)

    def router(self):
        from .web import build_router

        return build_router(self)

    # --- Discord -----------------------------------------------------------------------------
    async def _check_ready(self) -> None:
        if not self.core.connected:
            raise PublishError(_("Le bot est hors ligne : publication impossible pour le moment."))
        if not await self.is_enabled():
            raise PublishError(_("Le module est désactivé : activez-le pour publier des messages."))

    async def _channel(self, channel_id: int | str):
        channel = self.core.channel(channel_id)
        if channel is None and self.core.bot is not None:
            try:
                channel = await self.core.bot.fetch_channel(int(channel_id))
            except (discord.HTTPException, ValueError):
                channel = None
        if channel is None or not hasattr(channel, "send"):
            raise PublishError(_("Salon introuvable ou non textuel."))
        guild = getattr(channel, "guild", None)
        if guild is not None and getattr(guild, "id", None) != self.core.settings.guild_id:
            raise PublishError(_("Ce salon n'appartient pas au serveur géré par le bot."))
        return channel

    async def _fetch_own_message(self, channel_id: int | str, message_id: int | str):
        channel = await self._channel(channel_id)
        try:
            message = await channel.fetch_message(int(message_id))
        except discord.NotFound:
            raise PublishError(_("Message introuvable : il a peut-être été supprimé."))
        except discord.Forbidden:
            raise PublishError(_("Permission refusée : le bot ne peut pas lire l'historique de ce salon."))
        bot_user = getattr(self.core.bot, "user", None)
        if bot_user is None or message.author.id != bot_user.id:
            raise PublishError(_("Ce message n'a pas été envoyé par le bot : Discord ne permet pas de le modifier."))
        return message

    @staticmethod
    def _prepare(payload: dict) -> tuple[str | None, list[discord.Embed], discord.ui.View | None]:
        errors = logic.validate_payload(payload)
        if errors:
            raise PublishError(_("Message invalide : %(errors)s", errors=" ".join(errors)))
        return logic.payload_to_discord(payload)

    async def publish(self, template: dict, channel_id: int | str, mentions: discord.AllowedMentions | None = None) -> str:
        """Envoie le modèle dans un salon et mémorise la publication. Lève PublishError."""
        await self._check_ready()
        content, embeds, view = self._prepare(template["payload"])
        channel = await self._channel(channel_id)
        kwargs: dict[str, Any] = {"content": content, "embeds": embeds,
                                  "allowed_mentions": mentions or discord.AllowedMentions.none()}
        if view is not None:
            kwargs["view"] = view
        try:
            message = await channel.send(**kwargs)
        except discord.Forbidden:
            raise PublishError(_("Permission refusée : le bot doit pouvoir voir le salon, y écrire et intégrer des liens."))
        except discord.HTTPException as exc:
            raise PublishError(_("Erreur Discord pendant l'envoi : %(err)s", err=exc.text or exc))
        await self.repo.add_post(template.get("id"), channel.id, message.id)
        await self.core.db.audit("embeds_publish", f"{template.get('id')} -> {channel.id}/{message.id}")
        await self._log("posted", template, channel.id, message.id)
        return _("« %(name)s » publié dans #%(channel)s.", name=template["name"], channel=getattr(channel, "name", channel.id))

    async def update_message(self, template: dict, channel_id: int | str, message_id: int | str,
                             mentions: discord.AllowedMentions | None = None) -> str:
        """Remplace le contenu d'un message existant du bot par le modèle. Lève PublishError."""
        await self._check_ready()
        content, embeds, view = self._prepare(template["payload"])
        message = await self._fetch_own_message(channel_id, message_id)
        try:
            await message.edit(content=content, embeds=embeds, view=view,
                               allowed_mentions=mentions or discord.AllowedMentions.none())
        except discord.Forbidden:
            raise PublishError(_("Permission refusée pendant la modification du message."))
        except discord.HTTPException as exc:
            raise PublishError(_("Erreur Discord pendant la modification : %(err)s", err=exc.text or exc))
        post = await self.repo.find_post(channel_id, message_id)
        if post:
            await self.repo.touch_post(post["id"], template.get("id"))
        else:
            await self.repo.add_post(template.get("id"), channel_id, message_id)
        await self.core.db.audit("embeds_update", f"{template.get('id')} -> {channel_id}/{message_id}")
        await self._log("updated", template, channel_id, message_id)
        return _("Message mis à jour avec « %(name)s ».", name=template["name"])

    async def import_message(self, channel_id: int | str, message_id: int | str) -> dict:
        """Lit un message existant du bot et le convertit au format de l'éditeur. Lève PublishError."""
        if not self.core.connected:
            raise PublishError(_("Le bot est hors ligne : impossible de lire le message."))
        message = await self._fetch_own_message(channel_id, message_id)
        return logic.message_to_payload(message)

    async def _log(self, action: str, template: dict, channel_id: int | str, message_id: int | str) -> None:
        with self.server_locale():  # log du staff : langue du serveur
            title = _("🎨 Embed publié") if action == "posted" else _("🎨 Embed mis à jour")
            embed = discord.Embed(title=title, color=discord.Color.blurple())
            embed.add_field(name=_("Modèle"), value=str(template.get("name") or "—")[:1024])
            embed.add_field(name=_("Salon"), value=f"<#{channel_id}>")
            link = logic.message_link(self.core.settings.guild_id, channel_id, message_id)
            embed.add_field(name=_("Message"), value=_("[Ouvrir](%(link)s)", link=link))
        await self.core.emit_log(embed, "embeds")


MODULE = EmbedsModule
