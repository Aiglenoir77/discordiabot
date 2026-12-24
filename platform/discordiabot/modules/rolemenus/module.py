"""Module « Rôles en libre-service » : menus de rôles à boutons, menu déroulant ou réactions."""
from __future__ import annotations

import logging
from typing import Any

import discord
from discord.ext import commands

from discordiabot.i18n import _, lazy_gettext
from discordiabot.modules.base import Module
from discordiabot.modules.rolemenus.logic import (
    STYLES,
    clean_id,
    compute_role_changes,
    emoji_key,
    parse_emoji,
    reaction_role_changes,
    summary_message,
    validate_menu,
)
from discordiabot.modules.rolemenus.repo import SCHEMA, RoleMenuRepo
from discordiabot.modules.rolemenus.views import RoleMenuButton, RoleMenuSelect, build_embed, build_view

log = logging.getLogger("discordiabot.rolemenus")

FORBIDDEN_MESSAGE = lazy_gettext(
    "Je n'ai pas la permission de gérer ces rôles : j'ai besoin de « Gérer les rôles » et mon rôle doit être "
    "placé au-dessus d'eux dans la liste des rôles du serveur. Préviens un administrateur."
)


class PublishError(Exception):
    """Erreur de publication, avec un message déjà traduit prêt à afficher."""


class RoleMenusCog(commands.Cog):
    def __init__(self, module: "RoleMenusModule"):
        self.module = module

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        await self.module.handle_reaction(payload, added=True)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent) -> None:
        await self.module.handle_reaction(payload, added=False)

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
        # Message du menu supprimé à la main : le menu redevient « non publié ».
        await self.module.repo.clear_message(payload.message_id)


class RoleMenusModule(Module):
    name = "rolemenus"
    bot_permissions = ("manage_roles", "add_reactions")
    group = "Communauté"  # i18n: ok
    nav_order = 2
    title = lazy_gettext("Rôles en libre-service")
    description = lazy_gettext(
        "Menus de rôles à boutons, menu déroulant ou réactions : les membres choisissent leurs rôles.")
    icon = "🎭"
    glyph = "tag"
    default_config: dict[str, Any] = {}
    schema = SCHEMA

    def __init__(self, core):
        super().__init__(core)
        self.repo = RoleMenuRepo(core)
        self._items_registered = False

    # --- Discord : enregistrement ------------------------------------------------------------
    def cog(self) -> commands.Cog | None:
        return RoleMenusCog(self)

    def register_dynamic_items(self) -> None:
        if self._items_registered or self.core.bot is None:
            return
        self.core.bot.add_dynamic_items(RoleMenuButton, RoleMenuSelect)
        self._items_registered = True
        log.info("Composants dynamiques des menus de rôles enregistrés")

    async def on_ready(self) -> None:
        self.register_dynamic_items()

    # --- interactions ------------------------------------------------------------------------
    @staticmethod
    async def _reply(interaction: discord.Interaction, message: str) -> None:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    async def _load_for_interaction(self, interaction: discord.Interaction, menu_id: int):
        """Vérifications communes ; renvoie (menu, options, member) ou None après avoir répondu."""
        if not await self.is_enabled():
            await self._reply(interaction, _("Les rôles en libre-service sont momentanément désactivés. Réessaie plus tard."))
            return None
        menu = await self.repo.get_menu(menu_id)
        if menu is None or not menu["enabled"]:
            await self._reply(interaction, _("Ce menu de rôles n'est plus disponible."))
            return None
        member = interaction.user
        if interaction.guild is None or not isinstance(member, discord.Member):
            await self._reply(interaction, _("Ce menu ne fonctionne que sur le serveur."))
            return None
        required = clean_id(menu.get("required_role_id"))
        if required and not any(r.id == int(required) for r in member.roles):
            role = interaction.guild.get_role(int(required))
            name = f"**{role.name}**" if role else _("requis")
            await self._reply(interaction, _("Il te faut le rôle %(name)s pour utiliser ce menu.", name=name))
            return None
        options = await self.repo.options(menu_id)
        return menu, options, member

    async def handle_button(self, interaction: discord.Interaction, menu_id: int, option_id: int) -> None:
        with self.member_locale(interaction):
            await self._handle_button(interaction, menu_id, option_id)

    async def _handle_button(self, interaction: discord.Interaction, menu_id: int, option_id: int) -> None:
        loaded = await self._load_for_interaction(interaction, menu_id)
        if loaded is None:
            return
        menu, options, member = loaded
        option = next((o for o in options if o["id"] == option_id), None)
        if option is None or not clean_id(option["role_id"]):
            await self._reply(interaction, _("Cette option n'existe plus. Préviens un administrateur."))
            return
        await self._apply(interaction, menu, options, member, [int(option["role_id"])], toggle=True)

    async def handle_select(self, interaction: discord.Interaction, menu_id: int, values: list[str]) -> None:
        with self.member_locale(interaction):
            await self._handle_select(interaction, menu_id, values)

    async def _handle_select(self, interaction: discord.Interaction, menu_id: int, values: list[str]) -> None:
        loaded = await self._load_for_interaction(interaction, menu_id)
        if loaded is None:
            return
        menu, options, member = loaded
        by_id = {str(o["id"]): o for o in options}
        selected = [int(by_id[v]["role_id"]) for v in values if v in by_id and clean_id(by_id[v]["role_id"])]
        await self._apply(interaction, menu, options, member, selected, toggle=False)

    async def _apply(self, interaction: discord.Interaction, menu: dict[str, Any], options: list[dict[str, Any]],
                     member: discord.Member, selected: list[int], *, toggle: bool) -> None:
        menu_roles = [int(o["role_id"]) for o in options if clean_id(o["role_id"])]
        to_add, to_remove = compute_role_changes(
            menu["mode"], [r.id for r in member.roles], menu_roles, selected, toggle=toggle
        )
        guild = interaction.guild
        add_roles = [r for r in (guild.get_role(i) for i in to_add) if r is not None]
        remove_roles = [r for r in (guild.get_role(i) for i in to_remove) if r is not None]
        missing = len(to_add) + len(to_remove) - len(add_roles) - len(remove_roles)
        try:
            ok = await self._change_roles(member, add_roles, remove_roles, menu)
        except discord.HTTPException:
            log.exception("Échec du changement de rôles (menu %s)", menu["id"])
            await self._reply(interaction, _("Une erreur est survenue, réessaie dans un instant."))
            return
        if not ok:
            await self._reply(interaction, str(FORBIDDEN_MESSAGE))
            return
        message = summary_message([r.name for r in add_roles], [r.name for r in remove_roles], menu["mode"])
        if missing:
            message += _("\n⚠️ Un rôle de ce menu est introuvable sur le serveur. Préviens un administrateur.")
        await self._reply(interaction, message)
        await self._log(member, menu, add_roles, remove_roles)

    async def _change_roles(self, member: discord.Member, add_roles: list, remove_roles: list,
                            menu: dict[str, Any]) -> bool:
        """Applique les changements ; False si Discord refuse (permission ou hiérarchie des rôles)."""
        with self.server_locale():
            reason = _("Menu de rôles « %(name)s »", name=menu["name"])
        try:
            if remove_roles:
                await member.remove_roles(*remove_roles, reason=reason)
            if add_roles:
                await member.add_roles(*add_roles, reason=reason)
        except discord.Forbidden:
            log.warning("Permission refusée pour gérer les rôles du menu %s", menu["id"])
            return False
        return True

    async def _log(self, member: Any, menu: dict[str, Any], added: list, removed: list) -> None:
        if not added and not removed:
            return
        with self.server_locale():
            embed = discord.Embed(
                title=_("🎭 Rôles en libre-service"),
                description=_("%(member)s (%(name)s) via le menu « %(menu)s »",
                              member=member.mention, name=str(member), menu=menu["name"]),
                colour=discord.Colour.blurple(),
            )
            if added:
                embed.add_field(name=_("Ajoutés"), value=", ".join(r.mention for r in added)[:1024], inline=False)
            if removed:
                embed.add_field(name=_("Retirés"), value=", ".join(r.mention for r in removed)[:1024], inline=False)
            embed.set_footer(text=_("Id membre : %(id)s", id=member.id))
        embed.timestamp = discord.utils.utcnow()
        await self.core.emit_log(embed, "rolemenus")

    # --- réactions ---------------------------------------------------------------------------
    async def handle_reaction(self, payload: discord.RawReactionActionEvent, added: bool) -> None:
        if payload.guild_id is None or self.core.bot is None:
            return
        if self.core.bot.user is not None and payload.user_id == self.core.bot.user.id:
            return
        menu = await self.repo.get_menu_by_message(payload.message_id)
        if menu is None or menu["style"] != "reactions" or not menu["enabled"]:
            return
        if not await self.is_enabled():
            return
        guild = self.core.bot.get_guild(payload.guild_id)
        if guild is None:
            return
        member = payload.member if added else None
        if member is None:
            member = guild.get_member(payload.user_id)
        if member is None:
            try:
                member = await guild.fetch_member(payload.user_id)
            except discord.HTTPException:
                return
        if member.bot:
            return
        options = await self.repo.options(menu["id"])
        key = emoji_key(payload.emoji)
        option = next((o for o in options if o["emoji"] and emoji_key(o["emoji"]) == key), None)
        if option is None or not clean_id(option["role_id"]):
            return
        required = clean_id(menu.get("required_role_id"))
        if required and not any(r.id == int(required) for r in member.roles):
            if added:
                await self._remove_reaction(payload, payload.emoji, member)
            return
        menu_roles = [int(o["role_id"]) for o in options if clean_id(o["role_id"])]
        to_add, to_remove = reaction_role_changes(
            menu["mode"], [r.id for r in member.roles], menu_roles, int(option["role_id"]), added
        )
        add_roles = [r for r in (guild.get_role(i) for i in to_add) if r is not None]
        remove_roles = [r for r in (guild.get_role(i) for i in to_remove) if r is not None]
        try:
            ok = await self._change_roles(member, add_roles, remove_roles, menu)
        except discord.HTTPException:
            log.exception("Échec du changement de rôles par réaction (menu %s)", menu["id"])
            return
        if not ok:
            return
        if added and menu["mode"] == "unique":
            # Retire les autres réactions du membre (nécessite « Gérer les messages » ; sans effet sinon).
            for other in options:
                if other["id"] != option["id"] and int(other["role_id"] or 0) in to_remove and other["emoji"]:
                    await self._remove_reaction(payload, parse_emoji(other["emoji"]), member)
        await self._log(member, menu, add_roles, remove_roles)

    async def _remove_reaction(self, payload: discord.RawReactionActionEvent, emoji: Any, member: Any) -> None:
        if emoji is None:
            return
        channel = self.core.channel(payload.channel_id)
        if channel is None or not hasattr(channel, "get_partial_message"):
            return
        try:
            await channel.get_partial_message(payload.message_id).remove_reaction(emoji, member)
        except discord.HTTPException:
            pass

    # --- publication -------------------------------------------------------------------------
    async def publish(self, menu_id: int) -> str:
        """Publie ou met à jour le message du menu. Renvoie un message de succès, lève PublishError."""
        menu = await self.repo.get_menu(menu_id)
        if menu is None:
            raise PublishError(_("Menu introuvable."))
        if not self.core.connected:
            raise PublishError(_("Le bot est hors ligne : impossible de publier le menu pour le moment."))
        options = await self.repo.options(menu_id)
        errors = validate_menu(menu, options, for_publish=True)
        if errors:
            raise PublishError(_("Publication impossible : %(errors)s", errors=" ".join(errors)))
        channel = self.core.channel(menu["channel_id"])
        if channel is None or not hasattr(channel, "send"):
            raise PublishError(_("Salon de publication introuvable : vérifie le salon choisi."))

        with self.server_locale():
            embed = build_embed(menu, options)
            view = build_view(menu, options)
        try:
            message = None
            if clean_id(menu["message_id"]):
                try:
                    message = await channel.fetch_message(int(menu["message_id"]))
                except discord.NotFound:
                    message = None
            if message is not None:
                await message.edit(content=None, embed=embed, view=view)
                result = _("Menu « %(name)s » mis à jour.", name=menu["name"])
            else:
                message = await channel.send(embed=embed, view=view)
                await self.repo.set_message(menu_id, message.id)
                result = _("Menu « %(name)s » publié.", name=menu["name"])
            await self._sync_reactions(message, menu, options)
        except discord.Forbidden:
            raise PublishError(
                _("Permission refusée : le bot doit pouvoir voir le salon, y écrire, intégrer des liens et ajouter des réactions.")
                if menu["style"] == "reactions"
                else _("Permission refusée : le bot doit pouvoir voir le salon, y écrire, intégrer des liens.")
            )
        except discord.HTTPException as exc:
            raise PublishError(_("Erreur Discord pendant la publication : %(error)s", error=exc.text or exc))
        self.register_dynamic_items()
        await self.core.db.audit("rolemenus_publish", result)
        return result

    async def _sync_reactions(self, message: Any, menu: dict[str, Any], options: list[dict[str, Any]]) -> None:
        """Réactions du bot : ajoute celles qui manquent, retire celles qui ne servent plus."""
        wanted = {}
        if menu["style"] == "reactions":
            for opt in options:
                emoji = parse_emoji(opt["emoji"])
                if emoji is not None:
                    wanted.setdefault(emoji_key(emoji), emoji)
        present = {}
        for reaction in getattr(message, "reactions", None) or []:
            if getattr(reaction, "me", False):
                present[emoji_key(reaction.emoji)] = reaction.emoji
        me = message.guild.me if getattr(message, "guild", None) is not None else None
        for key, emoji in present.items():
            if key not in wanted and me is not None:
                try:
                    await message.remove_reaction(emoji, me)
                except discord.HTTPException:
                    pass
        for key, emoji in wanted.items():
            if key not in present:
                await message.add_reaction(emoji)

    async def delete(self, menu_id: int, delete_message: bool = False) -> list[str]:
        """Supprime le menu (et, si demandé, son message Discord). Renvoie des avertissements éventuels."""
        menu = await self.repo.get_menu(menu_id)
        if menu is None:
            return [_("Menu introuvable.")]
        warnings: list[str] = []
        if delete_message and clean_id(menu["message_id"]):
            if not self.core.connected:
                warnings.append(_("Bot hors ligne : le message Discord n'a pas été supprimé."))
            else:
                channel = self.core.channel(menu["channel_id"])
                if channel is not None and hasattr(channel, "fetch_message"):
                    try:
                        message = await channel.fetch_message(int(menu["message_id"]))
                        await message.delete()
                    except discord.NotFound:
                        pass
                    except discord.HTTPException:
                        warnings.append(_("Le message Discord n'a pas pu être supprimé (permission refusée ?)."))
        await self.repo.delete_menu(menu_id)
        await self.core.db.audit("rolemenus_delete", menu["name"])
        return warnings

    # --- web ---------------------------------------------------------------------------------
    def router(self):
        from discordiabot.modules.rolemenus.web import build_router

        return build_router(self)


__all__ = ["RoleMenusModule", "PublishError", "STYLES"]
