"""Classe du module Vocaux temporaires."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import discord
from discord.ext import commands
from fastapi import APIRouter

from discordiabot.i18n import _, lazy_gettext
from discordiabot.modules.base import Module

from . import logic
from .repo import SCHEMA, TempVoiceRepo

log = logging.getLogger("discordiabot.tempvoice")

RENAME_TIMEOUT = 10  # s : Discord limite les renommages à 2 toutes les 10 minutes


class TempVoiceError(Exception):
    """Erreur affichable telle quelle à l'utilisateur (web)."""


def owner_overwrite() -> discord.PermissionOverwrite:
    return discord.PermissionOverwrite(view_channel=True, connect=True, manage_channels=True, move_members=True)


def humans(channel: Any) -> list[Any]:
    return [m for m in (getattr(channel, "members", None) or []) if not getattr(m, "bot", False)]


def current_game(member: Any) -> str | None:
    """Nom du jeu en cours (nécessite l'intent Presences ; sinon None)."""
    for act in getattr(member, "activities", None) or ():
        if getattr(act, "type", None) == discord.ActivityType.playing and getattr(act, "name", None):
            return act.name
    return None


def log_embed(title: str, description: str, color: discord.Color) -> discord.Embed:
    embed = discord.Embed(title=title, description=description, color=color)
    embed.set_footer(text=_("Vocaux temporaires"))
    return embed


class TempVoiceModule(Module):
    name = "tempvoice"
    bot_permissions = ("manage_channels", "manage_roles", "move_members")
    group = "Vocal & support"
    nav_order = 0
    title = lazy_gettext("Vocaux temporaires")
    description = lazy_gettext("Salons « ➕ Créer une Squad » : un vocal temporaire par membre, supprimé quand il est vide.")
    icon = "🔊"
    glyph = "speaker"
    enabled_by_default = False
    default_config: dict[str, Any] = {
        "delete_delay": 0,        # secondes avant suppression d'un salon vide
        "auto_transfer": True,    # transfert automatique de propriété si le propriétaire part
        "create_cooldown": 30,    # secondes entre deux créations par membre
        "max_owned": 1,           # salons temporaires possédés par membre (0 = illimité)
        "max_channels": 15,       # salons temporaires au total (0 = illimité)
        "send_panel": True,       # publier le panneau de contrôle dans le chat du salon
    }
    schema = SCHEMA

    def __init__(self, core):
        super().__init__(core)
        self.cooldowns = logic.Cooldowns()
        self.join_order: dict[int, list[int]] = {}
        self._delete_tasks: dict[int, asyncio.Task] = {}
        self._creating: set[int] = set()
        self._items_registered = False

    # Toujours suivre core.db (la base peut être remplacée, ex. tests web).
    @property
    def repo(self) -> TempVoiceRepo:
        return TempVoiceRepo(self.core.db)

    # --- points d'extension -------------------------------------------------------------
    def cog(self) -> commands.Cog | None:
        from .cog import TempVoiceCog

        return TempVoiceCog(self)

    def router(self) -> APIRouter | None:
        from .web import build_router

        return build_router(self)

    async def on_ready(self) -> None:
        bot = self.core.bot
        if bot is not None and not self._items_registered:
            from .views import PanelButton

            bot.add_dynamic_items(PanelButton)
            self._items_registered = True
        if await self.is_enabled():
            await self.cleanup()

    # --- état -----------------------------------------------------------------------------
    def _get_channel(self, channel_id: int | str) -> Any:
        return self.core.channel(channel_id)

    def _ordered_present(self, channel: Any) -> list[int]:
        present = [m.id for m in humans(channel)]
        order = [i for i in self.join_order.get(channel.id, []) if i in present]
        return order + [i for i in present if i not in order]

    def _note_join(self, channel_id: int, member_id: int) -> None:
        order = self.join_order.setdefault(channel_id, [])
        if member_id not in order:
            order.append(member_id)

    def _note_leave(self, channel_id: int, member_id: int) -> None:
        order = self.join_order.get(channel_id)
        if order and member_id in order:
            order.remove(member_id)

    async def cleanup(self) -> dict[str, int]:
        """Au démarrage : oublie les salons disparus, supprime les vides, répare les propriétaires absents."""
        stats = {"forgotten": 0, "deleted": 0, "kept": 0}
        cfg = await self.get_config()
        for row in await self.repo.list_channels():
            try:
                channel = self._get_channel(row["channel_id"])
                if channel is None:
                    await self.repo.remove_channel(row["channel_id"])
                    stats["forgotten"] += 1
                    continue
                if not humans(channel):
                    await self.delete_temp(channel, lazy_gettext("salon vide au démarrage du bot"))
                    stats["deleted"] += 1
                    continue
                self.join_order[channel.id] = [m.id for m in humans(channel)]
                stats["kept"] += 1
                if cfg.get("auto_transfer", True) and int(row["owner_id"]) not in self.join_order[channel.id]:
                    new_id = logic.choose_new_owner(self.join_order[channel.id], int(row["owner_id"]))
                    new_member = channel.guild.get_member(new_id) if new_id else None
                    if new_member is not None:
                        await self.transfer_owner(channel, row, new_member, auto=True)
            except Exception:
                log.exception("Nettoyage du salon temporaire %s", row.get("channel_id"))
        return stats

    # --- événements vocaux ------------------------------------------------------------------
    async def handle_voice_state(self, member: Any, before: Any, after: Any) -> None:
        if getattr(member, "bot", False):
            return
        b, a = getattr(before, "channel", None), getattr(after, "channel", None)
        if (b.id if b else None) == (a.id if a else None):
            return  # micro coupé, caméra… : pas de changement de salon
        if not await self.is_enabled():
            return
        if b is not None and await self.repo.get_channel(b.id):
            await self._on_leave(member, b)
        if a is not None:
            if await self.repo.get_channel(a.id):
                self._note_join(a.id, member.id)
                task = self._delete_tasks.pop(a.id, None)
                if task:
                    task.cancel()
            hub = await self.repo.hub_by_channel(a.id)
            if hub:
                await self._on_hub_join(member, a, hub)

    async def _on_leave(self, member: Any, channel: Any) -> None:
        self._note_leave(channel.id, member.id)
        cfg = await self.get_config()
        if not humans(channel):
            self.schedule_delete(channel, int(cfg.get("delete_delay") or 0))
            return
        row = await self.repo.get_channel(channel.id)
        if row and int(row["owner_id"]) == member.id and cfg.get("auto_transfer", True):
            new_id = logic.choose_new_owner(self._ordered_present(channel), member.id)
            new_member = channel.guild.get_member(new_id) if new_id else None
            if new_member is None:
                new_member = next((m for m in humans(channel) if m.id == new_id), None)
            if new_member is not None:
                await self.transfer_owner(channel, row, new_member, auto=True)

    def schedule_delete(self, channel: Any, delay: int) -> None:
        old = self._delete_tasks.pop(channel.id, None)
        if old:
            old.cancel()
        self._delete_tasks[channel.id] = asyncio.create_task(self._delete_later(channel, max(0, delay)))

    async def _delete_later(self, channel: Any, delay: int) -> None:
        try:
            if delay:
                await asyncio.sleep(delay)
            fresh = self._get_channel(channel.id) or channel
            if not humans(fresh):
                await self.delete_temp(fresh, lazy_gettext("salon vide"))
        except asyncio.CancelledError:
            pass
        except Exception:
            log.exception("Suppression différée du salon %s", getattr(channel, "id", "?"))
        finally:
            if self._delete_tasks.get(channel.id) is asyncio.current_task():
                self._delete_tasks.pop(channel.id, None)

    async def _refuse(self, member: Any, reason: str) -> None:
        """Création refusée : renvoie le membre dans son salon s'il en a un, sinon le déconnecte."""
        target = None
        for row in await self.repo.owned_by(member.id):
            target = self._get_channel(row["channel_id"])
            if target is not None:
                break
        try:
            await member.move_to(target, reason=_("Vocaux temporaires : %(reason)s", reason=reason))
        except Exception:
            log.debug("Déplacement après refus impossible", exc_info=True)
        try:
            await member.send(f"🔊 {reason}")
        except Exception:
            pass

    async def _on_hub_join(self, member: Any, hub_channel: Any, hub: dict[str, Any]) -> None:
        if member.id in self._creating:
            return
        cfg = await self.get_config()
        reason = logic.check_creation(
            cooldown_remaining=self.cooldowns.remaining(member.id, float(cfg.get("create_cooldown") or 0)),
            owned=len(await self.repo.owned_by(member.id)),
            max_owned=int(cfg.get("max_owned") or 0),
            total=await self.repo.count_channels(),
            max_total=int(cfg.get("max_channels") or 0),
        )
        if reason:
            await self._refuse(member, reason)
            return
        self._creating.add(member.id)
        try:
            await self._create_for(member, hub_channel, hub, cfg)
        finally:
            self._creating.discard(member.id)

    async def _create_for(self, member: Any, hub_channel: Any, hub: dict[str, Any], cfg: dict[str, Any]) -> Any:
        guild = member.guild
        category = None
        if hub.get("category_id"):
            cat = guild.get_channel(int(hub["category_id"]))
            if isinstance(cat, discord.CategoryChannel):
                category = cat
        if category is None:
            category = getattr(hub_channel, "category", None)
        number = logic.next_number(await self.repo.numbers_for_hub(hub["id"]))
        name = logic.render_channel_name(hub.get("name_template"), username=member.display_name,
                                         count=number, game=current_game(member))
        overwrites = dict(category.overwrites) if category is not None else {}
        overwrites[member] = owner_overwrite()
        kwargs: dict[str, Any] = {"category": category, "overwrites": overwrites,
                                  "user_limit": logic.clamp_user_limit(hub.get("user_limit")),
                                  "reason": _("Vocal temporaire de %(member)s", member=member)}
        kbps = logic.clamp_bitrate_kbps(hub.get("bitrate"))
        if kbps:
            limit = int(getattr(guild, "bitrate_limit", 96000) or 96000)
            kwargs["bitrate"] = min(kbps * 1000, limit)
        self.cooldowns.hit(member.id)
        channel = await guild.create_voice_channel(name, **kwargs)
        await self.repo.add_channel(channel.id, hub_id=hub["id"], owner_id=member.id, number=number)
        self.join_order[channel.id] = []
        try:
            await member.move_to(channel, reason=_("Vocal temporaire"))
        except Exception:
            # Le membre a quitté le hub entre-temps : on ne laisse pas un salon vide.
            log.debug("Déplacement du créateur impossible", exc_info=True)
            await self.delete_temp(channel, lazy_gettext("créateur introuvable"))
            return None
        self._note_join(channel.id, member.id)
        if cfg.get("send_panel", True):
            await self.send_panel(channel, member)
        with self.server_locale():
            embed = log_embed(
                _("🔊 Vocal temporaire créé"),
                _("%(channel)s (`%(name)s`) créé par %(member)s.",
                  channel=getattr(channel, "mention", name), name=name, member=member.mention),
                discord.Color.green())
        await self.core.emit_log(embed, "tempvoice")
        return channel

    async def send_panel(self, channel: Any, owner: Any) -> None:
        from .views import build_panel_view, panel_embed

        try:
            await channel.send(embed=panel_embed(owner.mention), view=build_panel_view(channel.id))
        except Exception:
            log.debug("Publication du panneau impossible", exc_info=True)

    async def delete_temp(self, channel: Any, reason: str) -> bool:
        """Supprime UNIQUEMENT un salon enregistré comme temporaire."""
        row = await self.repo.get_channel(channel.id)
        if not row:
            return False
        with self.server_locale():
            why = str(reason)
            audit = _("Vocal temporaire : %(reason)s", reason=why)
        try:
            await channel.delete(reason=audit)
        except discord.NotFound:
            pass
        await self.repo.remove_channel(channel.id)
        self.join_order.pop(channel.id, None)
        with self.server_locale():
            embed = log_embed(
                _("🗑️ Vocal temporaire supprimé"),
                _("`%(name)s` supprimé (%(reason)s).", name=getattr(channel, "name", channel.id), reason=why),
                discord.Color.orange())
        await self.core.emit_log(embed, "tempvoice")
        return True

    async def forget(self, channel_id: int) -> None:
        await self.repo.remove_channel(channel_id)
        self.join_order.pop(int(channel_id), None)

    async def transfer_owner(self, channel: Any, row: dict[str, Any], new_member: Any, *, auto: bool = False) -> None:
        old = channel.guild.get_member(int(row["owner_id"]))
        with self.server_locale():
            why_transfer = _("Vocal temporaire : transfert")
            why_owner = _("Vocal temporaire : propriétaire")
            notice = _("👑 %(member)s est maintenant propriétaire du salon.", member=new_member.mention)
        if old is not None and old.id != new_member.id:
            try:
                await channel.set_permissions(old, overwrite=None, reason=why_transfer)
            except discord.NotFound:
                pass
        await channel.set_permissions(new_member, overwrite=owner_overwrite(), reason=why_owner)
        await self.repo.set_owner(channel.id, new_member.id)
        if auto:
            try:
                await channel.send(notice)
            except Exception:
                pass

    # --- verrouillage / masquage ---------------------------------------------------------------
    def target_roles(self, channel: Any) -> list[Any]:
        guild = channel.guild
        source = getattr(channel, "category", None) or channel
        entries, by_id = [], {}
        for target, ow in source.overwrites.items():
            if not isinstance(target, discord.Role):
                continue
            p = target.permissions
            by_id[target.id] = target
            entries.append({"id": target.id, "is_default": target.is_default(),
                            "allows": ow.view_channel is True or ow.connect is True,
                            "staff": p.administrator or p.manage_channels or p.move_members})
        default = guild.default_role
        if default.id not in by_id:
            by_id[default.id] = default
            entries.append({"id": default.id, "is_default": True})
        return [by_id[i] for i in logic.lock_targets(entries)]

    def _state(self, channel: Any, perm: str) -> bool:
        return any(getattr(channel.overwrites_for(r), perm) is False for r in self.target_roles(channel))

    def is_locked(self, channel: Any) -> bool:
        return self._state(channel, "connect")

    def is_hidden(self, channel: Any) -> bool:
        return self._state(channel, "view_channel")

    async def _set_state(self, channel: Any, perm: str, deny: bool) -> None:
        source = getattr(channel, "category", None)
        for role in self.target_roles(channel):
            ow = channel.overwrites_for(role)
            value = False if deny else (getattr(source.overwrites_for(role), perm) if source else None)
            setattr(ow, perm, value)
            with self.server_locale():
                why = _("Vocal temporaire : panneau de contrôle")
            await channel.set_permissions(role, overwrite=None if ow.is_empty() else ow, reason=why)

    # --- actions du panneau / des commandes ---------------------------------------------------------
    @staticmethod
    async def _reply(interaction: discord.Interaction, text: str, **kwargs: Any) -> None:
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True, **kwargs)
        else:
            await interaction.response.send_message(text, ephemeral=True, **kwargs)

    async def _resolve(self, interaction: discord.Interaction, channel_id: int,
                       *, claim: bool = False) -> tuple[Any, dict[str, Any]] | str:
        if interaction.guild is None:
            return _("Action possible uniquement sur le serveur.")
        if not await self.is_enabled():
            return _("Le module Vocaux temporaires est désactivé.")
        row = await self.repo.get_channel(channel_id)
        if not row:
            return _("Ce salon n'est pas (ou plus) un salon vocal temporaire.")
        channel = interaction.guild.get_channel(int(channel_id))
        if channel is None:
            await self.forget(channel_id)
            return _("Ce salon n'existe plus.")
        user = interaction.user
        if claim:
            if user not in channel.members and user.id not in [m.id for m in channel.members]:
                return _("Rejoins le salon pour le réclamer.")
            if int(row["owner_id"]) == user.id:
                return _("Tu es déjà propriétaire de ce salon.")
            if int(row["owner_id"]) in [m.id for m in channel.members]:
                return _("Le propriétaire est toujours présent : impossible de réclamer le salon.")
            return channel, row
        if not logic.can_control(user.id, int(row["owner_id"]), getattr(user, "guild_permissions", None)):
            return _("Seul le propriétaire du salon (ou un modérateur) peut faire cela.")
        return channel, row

    async def handle_button(self, interaction: discord.Interaction, action: str, channel_id: int) -> None:
        with self.member_locale(interaction):
            await self._handle_button(interaction, action, channel_id)

    async def _handle_button(self, interaction: discord.Interaction, action: str, channel_id: int) -> None:
        from .views import LimitModal, MemberPickView, RenameModal, build_panel_view

        try:
            if action in ("rename", "limit", "kick", "transfer"):
                res = await self._resolve(interaction, channel_id)
                if isinstance(res, str):
                    await self._reply(interaction, res)
                    return
                channel, row = res
                if action == "rename":
                    await interaction.response.send_modal(RenameModal(self, channel.id, channel.name))
                elif action == "limit":
                    await interaction.response.send_modal(LimitModal(self, channel.id, channel.user_limit or 0))
                else:
                    others = [m for m in channel.members if m.id != interaction.user.id
                              and (action == "kick" or not m.bot)]
                    if action == "transfer":
                        others = [m for m in others if m.id != int(row["owner_id"])]
                    if not others:
                        await self._reply(interaction, _("Personne d'autre n'est dans le salon."))
                        return
                    text = _("Qui expulser ?") if action == "kick" else _("À qui transférer la propriété ?")
                    await self._reply(interaction, text, view=MemberPickView(self, channel.id, action, others))
                return
            await self.run_action(interaction, action, channel_id)
            if action in ("lock", "hide") and interaction.message is not None:
                channel = interaction.guild.get_channel(channel_id) if interaction.guild else None
                if channel is not None:
                    try:
                        with self.server_locale():
                            panel = build_panel_view(
                                channel_id, locked=self.is_locked(channel), hidden=self.is_hidden(channel))
                        await interaction.message.edit(view=panel)
                    except Exception:
                        log.debug("Mise à jour du panneau impossible", exc_info=True)
        except Exception:
            log.exception("Bouton %s du salon %s", action, channel_id)
            try:
                await self._reply(interaction, _("Une erreur est survenue."))
            except Exception:
                pass

    async def run_action(self, interaction: discord.Interaction, action: str, channel_id: int,
                         value: Any = None) -> None:
        """Exécute une action (bouton, fenêtre, menu ou commande slash) et répond en éphémère."""
        with self.member_locale(interaction):
            await self._run_action(interaction, action, channel_id, value)

    async def _run_action(self, interaction: discord.Interaction, action: str, channel_id: int,
                          value: Any = None) -> None:
        try:
            res = await self._resolve(interaction, channel_id, claim=(action == "claim"))
            if isinstance(res, str):
                await self._reply(interaction, res)
                return
            channel, row = res
            if not interaction.response.is_done():
                await interaction.response.defer(ephemeral=True, thinking=True)
            msg = await self.perform(action, channel, row, interaction.user, value)
            await self._reply(interaction, msg)
        except discord.Forbidden:
            await self._reply(interaction, _("Permission refusée : le bot doit pouvoir gérer ce salon et déplacer les membres."))
        except discord.HTTPException:
            await self._reply(interaction, _("Discord a refusé l'action, réessaie plus tard."))
        except Exception:
            log.exception("Action %s du salon %s", action, channel_id)
            try:
                await self._reply(interaction, _("Une erreur est survenue."))
            except Exception:
                pass

    async def perform(self, action: str, channel: Any, row: dict[str, Any], user: Any, value: Any = None) -> str:
        """Applique l'action sur Discord ; renvoie le message de confirmation (droits déjà vérifiés)."""
        cfg = await self.get_config()
        guild = channel.guild
        if action == "lock":
            lock = (not self.is_locked(channel)) if value is None else bool(value)
            await self._set_state(channel, "connect", lock)
            return _("🔒 Salon verrouillé.") if lock else _("🔓 Salon déverrouillé.")
        if action == "hide":
            hide = (not self.is_hidden(channel)) if value is None else bool(value)
            await self._set_state(channel, "view_channel", hide)
            return _("🙈 Salon masqué.") if hide else _("👁️ Salon visible.")
        if action == "rename":
            name = logic.clean_text(value, logic.NAME_MAX)
            if not name:
                return _("Nom invalide.")
            with self.server_locale():
                why = _("Renommé par %(user)s", user=user)
            try:
                await asyncio.wait_for(channel.edit(name=name, reason=why), RENAME_TIMEOUT)
            except asyncio.TimeoutError:
                return _("Discord limite les renommages (2 toutes les 10 minutes) : réessaie plus tard.")
            return _("✏️ Salon renommé en **%(name)s**.", name=name)
        if action == "limit":
            n = logic.clamp_user_limit(value)
            with self.server_locale():
                why = _("Limite modifiée par %(user)s", user=user)
            await channel.edit(user_limit=n, reason=why)
            return _("👥 Places illimitées.") if n == 0 else _("👥 Limite fixée à %(n)s place(s).", n=n)
        if action in ("kick", "transfer"):
            target_id = int(getattr(value, "id", value) or 0)
            target = next((m for m in channel.members if m.id == target_id), None)
            if target is None:
                return _("Ce membre n'est pas dans le salon.")
            if target.id == user.id:
                return _("Tu ne peux pas te cibler toi-même.")
            if action == "kick":
                if target.id == int(row["owner_id"]):
                    return _("Impossible d'expulser le propriétaire du salon.")
                with self.server_locale():
                    why = _("Expulsé par %(user)s", user=user)
                    why_move = _("Expulsé du vocal temporaire par %(user)s", user=user)
                await channel.set_permissions(target, connect=False, reason=why)
                await target.move_to(None, reason=why_move)
                return _("👢 %(name)s a été expulsé du salon.", name=target.display_name)
            if target.bot:
                return _("Impossible de transférer la propriété à un bot.")
            if target.id == int(row["owner_id"]):
                return _("Ce membre est déjà propriétaire.")
            max_owned = int(cfg.get("max_owned") or 0)
            if max_owned and len(await self.repo.owned_by(target.id)) >= max_owned:
                return _("%(name)s possède déjà un salon temporaire.", name=target.display_name)
            await self.transfer_owner(channel, row, target)
            return _("👑 %(name)s est maintenant propriétaire du salon.", name=target.display_name)
        if action == "claim":
            max_owned = int(cfg.get("max_owned") or 0)
            if max_owned and len(await self.repo.owned_by(user.id)) >= max_owned:
                return _("Tu possèdes déjà un salon temporaire.")
            member = guild.get_member(user.id) or user
            await self.transfer_owner(channel, row, member)
            return _("🎙️ Tu es maintenant propriétaire du salon.")
        return _("Action inconnue.")

    # --- actions du tableau de bord ------------------------------------------------------------------
    def _require_guild(self) -> Any:
        guild = self.core.guild()
        if not self.core.connected or guild is None:
            raise TempVoiceError(_("Le bot est hors ligne : action impossible pour le moment."))
        return guild

    async def create_hub(self, category_id: Any, name: str) -> int:
        """Crée le salon vocal « hub » (uniquement sur demande de l'administrateur)."""
        guild = self._require_guild()
        category = None
        if str(category_id or "").isdigit():
            category = guild.get_channel(int(category_id))
            if not isinstance(category, discord.CategoryChannel):
                raise TempVoiceError(_("Catégorie introuvable."))
        name = logic.clean_text(name, logic.NAME_MAX) or logic.DEFAULT_HUB_NAME
        try:
            with self.server_locale():
                why = _("Hub de vocaux temporaires (tableau de bord)")
            channel = await guild.create_voice_channel(name, category=category, reason=why)
        except discord.Forbidden:
            raise TempVoiceError(_("Permission refusée : le bot doit pouvoir gérer les salons.")) from None
        except discord.HTTPException as e:
            raise TempVoiceError(_("Discord a refusé la création du salon (%(status)s).", status=e.status)) from None
        return await self.repo.add_hub(channel.id)

    async def link_hub(self, channel_id: Any) -> int:
        cid = str(channel_id or "").strip()
        if not cid.isdigit():
            raise TempVoiceError(_("Identifiant de salon invalide."))
        if await self.repo.hub_by_channel(cid):
            raise TempVoiceError(_("Ce salon est déjà un hub."))
        if await self.repo.get_channel(cid):
            raise TempVoiceError(_("Ce salon est un salon temporaire."))
        if self.core.connected:
            ch = self._get_channel(cid)
            if not isinstance(ch, discord.VoiceChannel):
                raise TempVoiceError(_("Salon vocal introuvable."))
        return await self.repo.add_hub(cid)

    async def delete_hub(self, hub_id: int, delete_channel: bool = False) -> None:
        hub = await self.repo.get_hub(hub_id)
        if not hub:
            raise TempVoiceError(_("Hub introuvable."))
        if delete_channel:
            self._require_guild()
            channel = self._get_channel(hub["hub_channel_id"])
            if channel is not None:
                with self.server_locale():
                    why = _("Hub de vocaux temporaires supprimé (tableau de bord)")
                try:
                    await channel.delete(reason=why)
                except discord.NotFound:
                    pass
                except discord.Forbidden:
                    raise TempVoiceError(_("Permission refusée : impossible de supprimer le salon.")) from None
        await self.repo.delete_hub(hub_id)

    async def close_channel(self, channel_id: Any) -> None:
        if not await self.repo.get_channel(channel_id):
            raise TempVoiceError(_("Salon temporaire inconnu."))
        self._require_guild()
        channel = self._get_channel(channel_id)
        if channel is None:
            await self.forget(int(channel_id))
            return
        try:
            await self.delete_temp(channel, lazy_gettext("fermé depuis le tableau de bord"))
        except discord.Forbidden:
            raise TempVoiceError(_("Permission refusée : impossible de supprimer le salon.")) from None
