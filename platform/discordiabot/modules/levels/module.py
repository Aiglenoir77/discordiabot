"""Classe du module Niveaux & XP."""
from __future__ import annotations

import logging
import time
from typing import Any

import discord
from discord.ext import commands
from fastapi import APIRouter

from discordiabot.i18n import _, lazy_gettext
from discordiabot.modules.base import Module

from . import logic
from .repo import SCHEMA, LevelsRepo

log = logging.getLogger("discordiabot.levels")


def _member_name(member: Any) -> str:
    return str(getattr(member, "display_name", None) or getattr(member, "name", None) or member.id)


def _avatar_url(member: Any) -> str | None:
    av = getattr(member, "display_avatar", None)
    url = getattr(av, "url", None)
    return str(url) if url else None


def _role_ids(member: Any) -> list[str]:
    return [str(r.id) for r in getattr(member, "roles", []) or []]


class LevelsModule(Module):
    name = "levels"
    bot_permissions = ("manage_roles",)
    member_data = {'levels_members': ('user_id',), 'levels_events': ('user_id',)}
    group = "Communauté"  # i18n: ok
    nav_order = 0
    title = lazy_gettext("Niveaux & XP")
    description = lazy_gettext("XP par message et en vocal, niveaux, cartes de rang, classement et rôles récompenses.")
    icon = "🏆"
    glyph = "star"
    enabled_by_default = False
    default_config: dict[str, Any] = {
        "xp_min": 15,
        "xp_max": 25,
        "cooldown": 60,
        "voice_enabled": True,
        "voice_xp_per_minute": 10,
        "ignore_bots": True,
        "no_xp_channels": [],
        "no_xp_roles": [],
        "role_multipliers": {},
        "channel_multipliers": {},
        "levelup_enabled": True,
        "levelup_target": "current",
        "levelup_channel": "",
        "levelup_message": logic.DEFAULT_LEVELUP_MESSAGE,
        "levelup_random": False,
        "levelup_variants": [],
        "levelup_embed": False,
        "rewards": [],
        "keep_old_rewards": False,
        "public_url": "",
        "card": dict(logic.DEFAULT_CARD_THEME),
        "boost": {"multiplier": 1.0, "ends_at": 0.0, "started_at": 0.0,
                  "channel": logic.DEFAULT_BOOST_CHANNEL},
    }
    schema = SCHEMA

    def __init__(self, core):
        super().__init__(core)
        self._repo = LevelsRepo(core.db)

    # La base peut être remplacée après coup (ex. tests web) : on suit toujours core.db.
    @property
    def repo(self) -> LevelsRepo:
        if self._repo.db is not self.core.db:
            self._repo = LevelsRepo(self.core.db)
        return self._repo

    # --- points d'extension -----------------------------------------------------------------
    def cog(self) -> commands.Cog | None:
        from .cog import LevelsCog

        return LevelsCog(self)

    def router(self) -> APIRouter | None:
        from .web import build_router

        return build_router(self)

    def public_router(self) -> APIRouter:
        """Classement public sans connexion : À MONTER PAR LE SOCLE sous /public/levels."""
        from .web import build_public_router

        return build_public_router(self)

    # --- XP ---------------------------------------------------------------------------------
    async def handle_message(self, message: Any, *, now: float | None = None, rng=None) -> int:
        """Attribue l'XP d'un message. Renvoie l'XP gagnée (0 si rien)."""
        if message.guild is None or getattr(message, "webhook_id", None):
            return 0
        if not await self.is_enabled():
            return 0
        member = message.author
        cfg = await self.get_config()
        channel = message.channel
        channel_ids = {str(channel.id)}
        parent_id = getattr(channel, "parent_id", None)  # fils : on applique les règles du salon parent
        if parent_id:
            channel_ids.add(str(parent_id))
        roles = _role_ids(member)
        for cid in channel_ids:
            if not logic.can_gain_xp(is_bot=bool(member.bot), channel_id=cid, role_ids=roles, cfg=cfg):
                return 0
        now = time.time() if now is None else now
        row = await self.repo.get(member.id)
        if row and logic.is_on_cooldown(row["last_message_ts"], now, int(cfg.get("cooldown") or 0)):
            return 0
        mult_channel = str(parent_id) if parent_id and str(parent_id) in (cfg.get("channel_multipliers") or {}) \
            else str(channel.id)
        mult = logic.multiplier(roles, mult_channel, cfg.get("role_multipliers"), cfg.get("channel_multipliers"))
        mult *= logic.boost_factor(cfg, now)
        amount = logic.apply_multiplier(logic.roll_xp(cfg.get("xp_min", 15), cfg.get("xp_max", 25), rng), mult)
        await self.grant_xp(member, amount, cfg=cfg, channel=channel, message_ts=now)
        return amount

    async def voice_tick(self, guild: Any, *, now: float | None = None) -> int:
        """Une minute de vocal pour chaque membre éligible. Renvoie le nombre de membres crédités."""
        if guild is None or not await self.is_enabled():
            return 0
        cfg = await self.get_config()
        if not cfg.get("voice_enabled"):
            return 0
        boost = logic.boost_factor(cfg, time.time() if now is None else now)
        per_min = max(0, int(cfg.get("voice_xp_per_minute") or 0))
        afk = getattr(getattr(guild, "afk_channel", None), "id", None)
        credited = 0
        channels = list(getattr(guild, "voice_channels", []) or []) + list(getattr(guild, "stage_channels", []) or [])
        for channel in channels:
            members = list(channel.members)
            humans = [m for m in members if not m.bot]
            for member in members:
                voice = getattr(member, "voice", None)
                if voice is None:
                    continue
                others = len([m for m in humans if m.id != member.id])
                if not logic.voice_eligible(channel_id=channel.id, afk_channel_id=afk,
                                            self_deaf=bool(voice.self_deaf), deaf=bool(voice.deaf),
                                            other_humans=others):
                    continue
                roles = _role_ids(member)
                if not logic.can_gain_xp(is_bot=bool(member.bot), channel_id=channel.id, role_ids=roles, cfg=cfg):
                    continue
                mult = logic.multiplier(roles, channel.id, cfg.get("role_multipliers"),
                                        cfg.get("channel_multipliers")) * boost
                await self.grant_xp(member, logic.apply_multiplier(per_min, mult), cfg=cfg, channel=channel,
                                    voice_minutes=1)
                credited += 1
        return credited

    async def grant_xp(self, member: Any, amount: int, *, cfg: dict[str, Any] | None = None,
                       channel: Any = None, message_ts: float | None = None, voice_minutes: int = 0,
                       announce: bool = True, set_to: int | None = None) -> dict[str, Any]:
        """Ajoute ``amount`` XP (ou fixe le total si ``set_to``), puis gère passage de niveau et rôles."""
        cfg = cfg or await self.get_config()
        kwargs = {"username": _member_name(member), "avatar_url": _avatar_url(member)}
        if set_to is not None:
            old, new = await self.repo.set_xp(member.id, set_to, **kwargs)
        else:
            old, new = await self.repo.add_xp(member.id, amount, message_ts=message_ts,
                                              voice_minutes=voice_minutes, **kwargs)
        old_level = logic.level_from_total_xp(old)[0]
        new_level = logic.level_from_total_xp(new)[0]
        result = {"old_xp": old, "xp": new, "old_level": old_level, "level": new_level}
        if new_level != old_level or set_to is not None or amount < 0:
            await self.sync_rewards(member, new_level, cfg)
        if new_level > old_level:
            try:
                await self.repo.add_event(member.id, kwargs["username"], old_level, new_level, time.time())
            except Exception:
                log.exception("Enregistrement du passage de niveau de %s", member.id)
            if announce:
                await self.announce_levelup(member, new_level, new, cfg, channel)
            with self.server_locale():
                log_embed = self.levelup_embed(member, old_level, new_level, new)
            await self.core.emit_log(log_embed, "levels")
        return result

    # --- rôles récompenses -------------------------------------------------------------------
    async def sync_rewards(self, member: Any, level: int, cfg: dict[str, Any] | None = None) -> tuple[set, set]:
        cfg = cfg or await self.get_config()
        rewards = cfg.get("rewards") or []
        if not rewards:
            return set(), set()
        to_add, to_remove = logic.role_changes(_role_ids(member), rewards, level, bool(cfg.get("keep_old_rewards")))
        guild = getattr(member, "guild", None)
        if guild is None or not (to_add or to_remove):
            return to_add, to_remove

        def resolve(ids: set[str]) -> list:
            return [r for r in (guild.get_role(int(i)) for i in ids) if r is not None]

        with self.server_locale():
            reason = _("Niveaux : niveau %(level)s", level=level)
        try:
            add_roles = resolve(to_add)
            if add_roles:
                await member.add_roles(*add_roles, reason=reason)
            rm_roles = resolve(to_remove)
            if rm_roles:
                await member.remove_roles(*rm_roles, reason=reason)
        except discord.HTTPException:
            log.warning("Impossible de mettre à jour les rôles récompenses de %s", member.id)
        return to_add, to_remove

    # --- annonces -------------------------------------------------------------------------
    async def announce_levelup(self, member: Any, level: int, xp: int, cfg: dict[str, Any], channel: Any = None) -> bool:
        if not cfg.get("levelup_enabled", True):
            return False
        target = cfg.get("levelup_target", "current")
        with self.server_locale():
            text = logic.render_levelup(logic.pick_levelup_message(cfg), user=member.mention,
                                        username=_member_name(member), level=level, xp=xp)
        dest = None
        if target == "current":
            dest = channel if channel is not None and hasattr(channel, "send") else None
        elif target == "channel":
            dest = self.core.channel(cfg.get("levelup_channel"))
        elif target == "dm":
            dest = member
        if dest is None:
            return False
        mentions = discord.AllowedMentions(users=True, roles=False, everyone=False)
        try:
            if cfg.get("levelup_embed"):
                theme = logic.normalize_card_theme(cfg.get("card"))
                r, g, b = logic.hex_to_rgb(theme["accent"])
                embed = discord.Embed(description=text, color=discord.Color.from_rgb(r, g, b))
                url = _avatar_url(member)
                if url:
                    embed.set_thumbnail(url=url)
                await dest.send(member.mention if target != "dm" else None, embed=embed, allowed_mentions=mentions)
            else:
                await dest.send(text, allowed_mentions=mentions)
            return True
        except discord.HTTPException:
            log.info("Annonce de niveau impossible pour %s", member.id)
            return False

    @staticmethod
    def levelup_embed(member: Any, old_level: int, new_level: int, xp: int) -> discord.Embed:
        embed = discord.Embed(
            title=_("🏆 Passage de niveau"),
            description=_("%(mention)s (%(name)s) passe du niveau %(old)s au niveau **%(new)s**.",
                          mention=member.mention, name=_member_name(member), old=old_level, new=new_level),
            color=0x5865F2,
        )
        embed.add_field(name=_("XP total"), value=str(xp))
        url = _avatar_url(member)
        if url:
            embed.set_thumbnail(url=url)
        return embed

    # --- événement XP boostée --------------------------------------------------------------
    async def start_boost(self, multiplier: float, ends_at: float, *, announce: bool = False,
                          now: float | None = None) -> bool:
        """Lance un événement « XP boostée ». Renvoie True si l'annonce a été publiée."""
        now = time.time() if now is None else now
        cfg = await self.get_config()
        boost = dict(cfg.get("boost") or {})
        boost.update(multiplier=float(multiplier), ends_at=float(ends_at), started_at=float(now))
        await self.update_config(boost=boost)
        if not announce:
            return False
        dest = self.core.channel(boost.get("channel") or logic.DEFAULT_BOOST_CHANNEL)
        if dest is None:
            return False
        with self.server_locale():
            text = _("🚀 **XP boostée %(factor)s** jusqu'au %(until)s (%(rel)s) ! Chaque message et chaque minute "
                     "de vocal rapporte davantage.", factor=logic.format_factor(multiplier),
                     until=f"<t:{int(ends_at)}:f>", rel=f"<t:{int(ends_at)}:R>")
        try:
            await dest.send(text, allowed_mentions=discord.AllowedMentions.none())
            return True
        except discord.HTTPException:
            log.warning("Annonce de l'XP boostée impossible")
            return False

    async def stop_boost(self) -> None:
        cfg = await self.get_config()
        boost = dict(cfg.get("boost") or {})
        boost.update(multiplier=1.0, ends_at=0.0)
        await self.update_config(boost=boost)

    # --- réseau (images de fond) -----------------------------------------------------
    _image_cache: dict[str, tuple[float, bytes | None]] = {}

    async def fetch_image(self, url: str, *, max_bytes: int = 4_000_000) -> bytes | None:
        """Télécharge une image https (fond de carte), avec un cache de 10 minutes. None en cas d'échec."""
        if not url or not url.startswith("https://"):
            return None
        hit = self._image_cache.get(url)
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        data = None
        try:
            import aiohttp

            timeout = aiohttp.ClientTimeout(total=6)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url) as resp:
                    if resp.status == 200:
                        data = await resp.content.read(max_bytes + 1)
                        if len(data) > max_bytes:
                            data = None
        except Exception:
            data = None
        if len(self._image_cache) > 20:
            self._image_cache.clear()
        self._image_cache[url] = (time.time(), data)
        return data

    async def public_leaderboard_url(self) -> str | None:
        cfg = await self.get_config()
        base = str(cfg.get("public_url") or "").strip().rstrip("/")
        return f"{base}/public/levels" if base.startswith(("http://", "https://")) else None
