"""Écouteurs discord.py du journal. Aucun gestionnaire ne doit planter : tout est capté."""
from __future__ import annotations

import functools
import logging
from typing import TYPE_CHECKING, Any

import discord
from discord.ext import commands

from discordiabot.modules.logs import embeds as E

if TYPE_CHECKING:
    from discordiabot.modules.logs import LogsModule

log = logging.getLogger("discordiabot.logs")


def safe(func):
    """Capte toute exception d'un écouteur (le journal ne doit jamais faire planter le bot)."""
    @functools.wraps(func)
    async def wrapper(self, *args, **kwargs):
        try:
            await func(self, *args, **kwargs)
        except Exception:
            log.exception("Écouteur %s", func.__name__)
    return wrapper


class LogsCog(commands.Cog, name="Journal"):
    def __init__(self, module: "LogsModule"):
        self.module = module

    # --- filtres ---------------------------------------------------------------------
    def _our_guild(self, guild: Any) -> bool:
        return guild is not None and getattr(guild, "id", None) == self.module.core.settings.guild_id

    async def _config_for(self, category: str, guild: Any) -> dict | None:
        """Config si le module est actif, le serveur est le bon et la catégorie cochée ; sinon None."""
        if not self._our_guild(guild):
            return None
        if not await self.module.is_enabled():
            return None
        cfg = await self.module.settings()
        if not cfg["events"].get(category, True):
            return None
        return cfg

    @staticmethod
    def _ignored_channel(cfg: dict, channel: Any) -> bool:
        """Salon de logs lui-même ou salon ignoré (les fils héritent de leur parent)."""
        ids = {str(getattr(channel, "id", "")), str(getattr(channel, "parent_id", "") or "")}
        ids.discard("")
        blocked = set(cfg["ignored_channels"]) | {cfg["channel_id"]}
        return bool(ids & blocked)

    @staticmethod
    def _is_bot(cfg: dict, user: Any) -> bool:
        return bool(cfg.get("ignore_bots", True) and getattr(user, "bot", False))

    async def _send(self, embed, category, event, user=None, channel=None):
        await self.module.dispatch(embed, category, event,
                                   user_id=getattr(user, "id", None), channel_id=getattr(channel, "id", None))

    # --- membres ---------------------------------------------------------------------
    @commands.Cog.listener()
    @safe
    async def on_member_join(self, member: discord.Member):
        if await self._config_for("member_join", member.guild) is None:
            return
        await self._send(E.build_member_join_embed(member, member.guild.member_count),
                         "member_join", "member_join", member)

    @commands.Cog.listener()
    @safe
    async def on_member_remove(self, member: discord.Member):
        if await self._config_for("member_leave", member.guild) is None:
            return
        await self._send(E.build_member_leave_embed(member, member.guild.member_count),
                         "member_leave", "member_leave", member)

    @commands.Cog.listener()
    @safe
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        cfg = await self._config_for("member_update", after.guild)
        if cfg is None or self._is_bot(cfg, after):
            return
        before_roles, after_roles = set(before.roles), set(after.roles)
        added = sorted(after_roles - before_roles, key=lambda r: -r.position)
        removed = sorted(before_roles - after_roles, key=lambda r: -r.position)
        embed = E.build_member_update_embed(after, before.nick, after.nick, added, removed)
        if embed is not None:
            await self._send(embed, "member_update", "member_update", after)

    # --- messages --------------------------------------------------------------------
    @commands.Cog.listener()
    @safe
    async def on_message_delete(self, message: discord.Message):
        cfg = await self._config_for("message_delete", message.guild)
        if cfg is None or self._ignored_channel(cfg, message.channel) or self._is_bot(cfg, message.author):
            return
        await self._send(E.build_message_delete_embed(message), "message_delete", "message_delete",
                         message.author, message.channel)

    @commands.Cog.listener()
    @safe
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent):
        if payload.cached_message is not None:  # déjà traité par on_message_delete
            return
        bot = self.module.core.bot
        guild = bot.get_guild(payload.guild_id) if bot and payload.guild_id else None
        cfg = await self._config_for("message_delete", guild)
        if cfg is None:
            return
        channel = guild.get_channel_or_thread(payload.channel_id) if guild else None
        channel = channel or discord.Object(id=payload.channel_id)
        if self._ignored_channel(cfg, channel):
            return
        await self._send(E.build_raw_message_delete_embed(payload.message_id, channel),
                         "message_delete", "message_delete_uncached", None, channel)

    @commands.Cog.listener()
    @safe
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        cfg = await self._config_for("message_edit", after.guild)
        if cfg is None or self._ignored_channel(cfg, after.channel) or self._is_bot(cfg, after.author):
            return
        embed = E.build_message_edit_embed(before.content, after)  # None si contenu identique
        if embed is not None:
            await self._send(embed, "message_edit", "message_edit", after.author, after.channel)

    # --- vocal -----------------------------------------------------------------------
    @commands.Cog.listener()
    @safe
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState,
                                    after: discord.VoiceState):
        cfg = await self._config_for("voice", member.guild)
        if cfg is None or self._is_bot(cfg, member):
            return
        channels = [c for c in (before.channel, after.channel) if c is not None]
        if channels and all(self._ignored_channel(cfg, c) for c in channels):
            return
        embed = E.build_voice_embed(member, before.channel, after.channel)
        if embed is not None:
            await self._send(embed, "voice", "voice", member, after.channel or before.channel)

    # --- salons, rôles ---------------------------------------------------------------
    @commands.Cog.listener()
    @safe
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel):
        if await self._config_for("channel_changes", channel.guild) is None:
            return
        await self._send(E.build_channel_embed(channel, True), "channel_changes", "channel_create", None, channel)

    @commands.Cog.listener()
    @safe
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        if await self._config_for("channel_changes", channel.guild) is None:
            return
        await self._send(E.build_channel_embed(channel, False), "channel_changes", "channel_delete", None, channel)

    @commands.Cog.listener()
    @safe
    async def on_guild_role_create(self, role: discord.Role):
        if await self._config_for("role_changes", role.guild) is None:
            return
        await self._send(E.build_role_embed(role, True), "role_changes", "role_create")

    @commands.Cog.listener()
    @safe
    async def on_guild_role_delete(self, role: discord.Role):
        if await self._config_for("role_changes", role.guild) is None:
            return
        await self._send(E.build_role_embed(role, False), "role_changes", "role_delete")

    # --- bans, invitations -----------------------------------------------------------
    async def _audit_entry(self, guild: discord.Guild, action: discord.AuditLogAction, target_id: int):
        """Modérateur et raison depuis le journal d'audit (si la permission est accordée)."""
        try:
            async for entry in guild.audit_logs(limit=5, action=action):
                if entry.target and entry.target.id == target_id:
                    return entry.user, entry.reason
        except Exception:
            pass
        return None, None

    @commands.Cog.listener()
    @safe
    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        if await self._config_for("ban", guild) is None:
            return
        moderator, reason = await self._audit_entry(guild, discord.AuditLogAction.ban, user.id)
        await self._send(E.build_ban_embed(user, True, moderator, reason), "ban", "ban", user)

    @commands.Cog.listener()
    @safe
    async def on_member_unban(self, guild: discord.Guild, user: discord.User):
        if await self._config_for("ban", guild) is None:
            return
        moderator, reason = await self._audit_entry(guild, discord.AuditLogAction.unban, user.id)
        await self._send(E.build_ban_embed(user, False, moderator, reason), "ban", "unban", user)

    @commands.Cog.listener()
    @safe
    async def on_invite_create(self, invite: discord.Invite):
        if await self._config_for("invites", invite.guild) is None:
            return
        await self._send(E.build_invite_embed(invite), "invites", "invite_create", invite.inviter, invite.channel)
