"""Module « Statistiques du serveur » : collecte agrégée (messages, vocal, membres), tableau de bord SVG,
salons compteurs et commande /stats. Aucun contenu de message n'est conservé."""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

import discord

from discordiabot import i18n
from discordiabot.i18n import _, lazy_gettext
from discordiabot.instance import instance_ids
from discordiabot.home import HomePanel
from discordiabot.modules.base import Module

from . import logic
from .repo import SCHEMA, Repo

log = logging.getLogger("discordiabot.stats")

#: salons alimentés par d'autres outils (webhooks) : jamais utilisés comme compteurs ni renommés, leur catégorie non plus
PROTECTED_CHANNEL_IDS = frozenset(instance_ids("STATS_PROTECTED_CHANNELS"))


class StatsModule(Module):
    name = "stats"
    member_data = {'stats_messages_daily': ('user_id',), 'stats_voice_daily': ('user_id',)}
    group = "Analyse"  # i18n: ok
    nav_order = 0
    title = lazy_gettext("Statistiques du serveur")
    description = lazy_gettext("Messages, vocal, arrivées et départs : tableau de bord graphique, export CSV et salons compteurs.")
    icon = "📈"
    glyph = "chart"
    enabled_by_default = False
    default_config = {
        "retention_days": 365,
        "counter_interval_minutes": logic.MIN_COUNTER_INTERVAL,
        "counter_category_id": "",
    }
    schema = SCHEMA

    def __init__(self, core):
        super().__init__(core)
        # tampon des messages : (jour, salon, membre) -> n et (jour, heure) -> n ; vidé en base toutes les 60 s
        self._msg_daily: dict[tuple[str, str, str], int] = defaultdict(int)
        self._msg_hourly: dict[tuple[str, int], int] = defaultdict(int)
        self._online: int | None = None
        self._last_purge: str | None = None

    # --- accès ----------------------------------------------------------------------------------
    @property
    def repo(self) -> Repo:
        return Repo(self.core.db)

    @property
    def tz(self):
        return logic.as_tz(self.core.settings.timezone)

    @staticmethod
    def now() -> datetime:
        return datetime.now(logic.UTC)

    def today(self) -> date:
        return logic.local_dt(self.now(), self.tz).date()

    def cog(self):
        from .cog import StatsCog

        return StatsCog(self)

    # --- accueil du tableau de bord ---------------------------------------------------------------
    async def home_panel(self) -> HomePanel | None:
        """Les sept derniers jours complets, comparés aux sept précédents."""
        end = self.today() - timedelta(days=1)
        start = end - timedelta(days=13)
        s, e, repo = start.isoformat(), end.isoformat(), self.repo
        messages = [int(n or 0) for _day, n in logic.series_by_day(await repo.messages_by_day(s, e), start, end)]
        voice = [int(n or 0) for _day, n in logic.series_by_day(await repo.voice_by_day(s, e), start, end)]
        week = (end - timedelta(days=6)).isoformat()
        moves = [r for r in await repo.members_daily(s, e) if r["date"] >= week]
        joins, leaves = (sum(int(r[k] or 0) for r in moves) for k in ("joins", "leaves"))
        if not (any(messages) or any(voice) or joins or leaves):
            return None
        top = max(messages) or 1
        days = [{"label": logic.weekday_short((start + timedelta(days=7 + i)).weekday()), "count": messages[7 + i],
                 "h": round(100 * messages[7 + i] / top), "before_h": round(100 * messages[i] / top)} for i in range(7)]
        m_trend, m_way = logic.week_trend(sum(messages[7:]), sum(messages[:7]))
        v_trend, v_way = logic.week_trend(sum(voice[7:]), sum(voice[:7]))
        return HomePanel(_("Messages des sept derniers jours"), "stats/home.html", {
            "days": days, "messages": sum(messages[7:]), "messages_trend": m_trend, "messages_way": m_way,
            "voice": logic.format_minutes(sum(voice[7:])), "voice_trend": v_trend, "voice_way": v_way,
            "joins": joins, "leaves": leaves}, "/modules/stats", _("Voir les statistiques"))

    async def home_facts(self) -> list[str]:
        snap = await self.repo.latest_snapshot()
        if not self.core.connected or not snap or snap["date"] != self.today().isoformat() or snap["online"] is None:
            return []
        return [_("%(n)s en ligne", n=i18n.format_number(snap["online"]))]

    def router(self):
        from .web import build_router

        return build_router(self)

    # --- collecte : messages -----------------------------------------------------------------------
    def record_message(self, channel_id: int | str, user_id: int | str, when: datetime | None = None) -> None:
        local = logic.local_dt(when, self.tz)
        day = local.date().isoformat()
        self._msg_daily[(day, str(channel_id), str(user_id))] += 1
        self._msg_hourly[(day, local.hour)] += 1

    @property
    def pending_messages(self) -> int:
        return sum(self._msg_daily.values())

    async def handle_message(self, message: Any) -> bool:
        """Compte un message (bots, webhooks, MP et autres serveurs ignorés). Renvoie True s'il est compté."""
        guild = getattr(message, "guild", None)
        author = getattr(message, "author", None)
        if guild is None or author is None or getattr(author, "bot", False) or getattr(message, "webhook_id", None):
            return False
        if guild.id != self.core.settings.guild_id or not await self.is_enabled():
            return False
        channel = message.channel
        # fils : comptés dans leur salon parent
        channel_id = getattr(channel, "parent_id", None) or channel.id
        self.record_message(channel_id, author.id, getattr(message, "created_at", None))
        return True

    async def flush(self) -> int:
        """Écrit le tampon en base. Renvoie le nombre de messages écrits. En cas d'erreur, le tampon est conservé."""
        if not self._msg_daily and not self._msg_hourly:
            return 0
        daily, hourly = dict(self._msg_daily), dict(self._msg_hourly)
        self._msg_daily, self._msg_hourly = defaultdict(int), defaultdict(int)
        try:
            await self.repo.add_messages(daily, hourly)
        except Exception:
            for k, v in daily.items():
                self._msg_daily[k] += v
            for k, v in hourly.items():
                self._msg_hourly[k] += v
            raise
        return sum(daily.values())

    # --- collecte : membres ---------------------------------------------------------------------------
    async def member_event(self, member: Any, kind: str, when: datetime | None = None) -> bool:
        guild = getattr(member, "guild", None)
        if guild is None or guild.id != self.core.settings.guild_id or getattr(member, "bot", False):
            return False
        if not await self.is_enabled():
            return False
        await self.repo.member_event(logic.local_day(when, self.tz), kind, getattr(guild, "member_count", None))
        return True

    # --- collecte : vocal -------------------------------------------------------------------------------
    async def voice_tick(self, guild: Any, now: datetime | None = None) -> int:
        """Une minute de vocal pour chaque membre humain connecté (salon AFK exclu). Renvoie le nombre compté."""
        if guild is None or not await self.is_enabled():
            return 0
        day = logic.local_day(now, self.tz)
        afk = getattr(guild, "afk_channel", None)
        afk_id = afk.id if afk is not None else None
        rows = []
        for ch in list(getattr(guild, "voice_channels", [])) + list(getattr(guild, "stage_channels", [])):
            if ch.id == afk_id:
                continue
            for m in ch.members:
                if not getattr(m, "bot", False):
                    rows.append((day, str(ch.id), str(m.id)))
        await self.repo.add_voice(rows)
        return len(rows)

    # --- instantanés -----------------------------------------------------------------------------------
    def guild_counts(self, guild: Any) -> dict[str, Any]:
        members = list(getattr(guild, "members", []) or [])
        bots = sum(1 for m in members if getattr(m, "bot", False))
        total = getattr(guild, "member_count", None) or len(members)
        channels = [c for c in getattr(guild, "channels", []) if not isinstance(c, discord.CategoryChannel)]
        roles = [r for r in getattr(guild, "roles", []) if not (getattr(r, "is_default", lambda: False)())]
        online = self._online
        # Membres humains en vocal (salons vocaux et de stage), hors salon AFK.
        afk = getattr(guild, "afk_channel", None)
        afk_id = afk.id if afk is not None else None
        voice = 0
        for ch in list(getattr(guild, "voice_channels", []) or []) + list(getattr(guild, "stage_channels", []) or []):
            if ch.id == afk_id:
                continue
            voice += sum(1 for m in getattr(ch, "members", []) if not getattr(m, "bot", False))
        return {
            "members": total, "humans": max(total - bots, 0) if members else None, "bots": bots if members else None,
            "online": online, "boosts": getattr(guild, "premium_subscription_count", 0) or 0, "voice": voice,
            "channels": len(channels), "roles": len(roles),
        }

    async def refresh_online(self) -> int | None:
        """Nombre approximatif de membres en ligne (sans intent presences) : fetch_guild(with_counts=True)."""
        bot = self.core.bot
        if bot is None:
            return self._online
        try:
            g = await bot.fetch_guild(self.core.settings.guild_id, with_counts=True)
            self._online = getattr(g, "approximate_presence_count", None)
        except Exception:  # noqa: BLE001
            log.warning("stats : nombre de membres en ligne indisponible", exc_info=True)
        return self._online

    async def snapshot(self, guild: Any, now: datetime | None = None) -> dict[str, Any] | None:
        if guild is None:
            return None
        now = now or self.now()
        counts = self.guild_counts(guild)
        day = logic.local_day(now, self.tz)
        await self.repo.snapshot(day, counts, logic.to_iso(now))
        if counts.get("members") is not None:
            await self.repo.set_total(day, int(counts["members"]))
        return counts

    async def purge(self, today: date | None = None) -> int:
        cfg = await self.get_config()
        try:
            days = int(cfg.get("retention_days") or 365)
        except (TypeError, ValueError):
            days = 365
        days = min(max(days, logic.RETENTION_MIN), logic.RETENTION_MAX)
        return await self.repo.purge(logic.retention_cutoff(today or self.today(), days))

    async def hourly_tick(self, guild: Any, now: datetime | None = None, fetch_online: bool = True) -> None:
        """Toutes les heures : membres en ligne, instantané du jour ; purge une fois par jour."""
        if not await self.is_enabled():
            return
        now = now or self.now()
        if fetch_online:
            await self.refresh_online()
        await self.snapshot(guild, now)
        today = logic.local_dt(now, self.tz).date()
        if self._last_purge != today.isoformat():
            n = await self.purge(today)
            self._last_purge = today.isoformat()
            if n:
                log.info("stats : %d lignes purgées", n)

    # --- salons compteurs ----------------------------------------------------------------------------------
    @staticmethod
    def channel_protected(channel: Any) -> bool:
        if channel is None:
            return True
        return str(channel.id) in PROTECTED_CHANNEL_IDS or StatsModule.category_protected(getattr(channel, "category", None))

    @staticmethod
    def category_protected(category: Any) -> bool:
        """Une catégorie est protégée dès qu'elle contient un salon protégé."""
        return any(str(c.id) in PROTECTED_CHANNEL_IDS for c in getattr(category, "channels", None) or ())

    def voice_choices(self) -> list[dict[str, Any]]:
        """Salons vocaux existants proposés comme compteurs (hors salons protégés)."""
        g = self.core.guild()
        if g is None:
            return []
        return [c for c in self.core.all_channels()
                if c["type"] in ("voice", "stage_voice") and not self.channel_protected(g.get_channel(int(c["id"])))]

    def category_choices(self) -> list[dict[str, str]]:
        g = self.core.guild()
        if g is None:
            return []
        return [{"id": str(c.id), "name": c.name} for c in sorted(g.categories, key=lambda c: c.position)
                if not self.category_protected(c)]

    async def counter_interval(self) -> int:
        cfg = await self.get_config()
        try:
            return max(int(cfg.get("counter_interval_minutes") or 0), logic.MIN_COUNTER_INTERVAL)
        except (TypeError, ValueError):
            return logic.MIN_COUNTER_INTERVAL

    async def counters_tick(self, guild: Any, now: datetime | None = None) -> int:
        """Renomme les salons compteurs dont la valeur a changé (au plus une fois par intervalle). Ne lève pas."""
        try:
            if guild is None or not await self.is_enabled():
                return 0
            counters = await self.repo.counters()
            if not counters:
                return 0
            now = now or self.now()
            interval = await self.counter_interval()
            values = self.guild_counts(guild)
            renamed = 0
            for c in counters:
                try:
                    channel = guild.get_channel(int(c["channel_id"]))
                    if channel is None:
                        await self.repo.counter_error(c["id"], _("salon introuvable"))
                        continue
                    if self.channel_protected(channel):
                        await self.repo.counter_error(c["id"], _("salon protégé : ignoré"))
                        continue
                    new_name = logic.render_counter_name(c["template"], values)
                    if not logic.counter_should_rename(channel.name, new_name, logic.parse_utc(c["last_rename"]),
                                                       now, interval):
                        continue
                    await channel.edit(name=new_name, reason=_("Salon compteur (statistiques)"))
                    await self.repo.counter_renamed(c["id"], new_name, logic.to_iso(now))
                    renamed += 1
                except discord.Forbidden as exc:
                    log.warning("stats : compteur %s refusé par Discord (%s)", c.get("id"), exc)
                    await self.repo.counter_error(c["id"], _("permission « Gérer les salons » manquante"))
                except Exception as exc:  # noqa: BLE001
                    log.exception("stats : compteur %s", c.get("id"))
                    await self.repo.counter_error(c["id"], str(exc) or exc.__class__.__name__)
            return renamed
        except Exception:
            log.exception("stats : compteurs")
            return 0

    async def create_counter_channel(self, category_id: str, template: str) -> tuple[bool, str]:
        """Crée (sur clic uniquement) un salon vocal verrouillé dans la catégorie choisie."""
        guild = self.core.guild()
        if guild is None or not self.core.connected:
            return False, _("Le bot est hors ligne : création impossible.")
        category = guild.get_channel(int(category_id)) if str(category_id or "").isdigit() else None
        if category_id and not isinstance(category, discord.CategoryChannel):
            return False, _("Catégorie introuvable.")
        if self.category_protected(category):
            return False, _("Cette catégorie contient un salon protégé : choisissez-en une autre.")
        name = logic.render_counter_name(template, self.guild_counts(guild))
        overwrites = {guild.default_role: discord.PermissionOverwrite(connect=False)}
        # Sans règle propre au bot, Discord refuse (403 Missing Access) de renommer un salon qui a ses propres permissions.
        me = getattr(guild, "me", None)
        if me is not None:
            overwrites[me] = discord.PermissionOverwrite(view_channel=True, connect=True, manage_channels=True)
        with self.server_locale():  # raison visible dans le journal d'audit Discord
            reason = _("Salon compteur créé depuis le tableau de bord")
        try:
            channel = await guild.create_voice_channel(name, category=category, overwrites=overwrites, reason=reason)
        except discord.Forbidden:
            return False, _("Permission « Gérer les salons » manquante.")
        except discord.HTTPException as exc:
            return False, _("Erreur Discord : %(err)s", err=exc.text or exc.status)
        cid = await self.repo.add_counter(str(channel.id), template, created=True)
        await self.repo.counter_renamed(cid, name, logic.to_iso(self.now()))
        return True, _("Salon compteur « %(name)s » créé.", name=name)

    async def delete_counter_channel(self, counter_id: int) -> tuple[bool, str]:
        """Supprime le salon Discord d'un compteur créé par le module (jamais un salon existant choisi)."""
        c = await self.repo.counter(counter_id)
        if not c:
            return False, _("Compteur introuvable.")
        if not c["created"]:
            return False, _("Ce salon n'a pas été créé par le module : il ne sera pas supprimé.")
        guild = self.core.guild()
        if guild is None or not self.core.connected:
            return False, _("Le bot est hors ligne : suppression impossible.")
        channel = guild.get_channel(int(c["channel_id"]))
        if channel is not None:
            if self.channel_protected(channel):
                return False, _("Salon protégé : suppression refusée.")
            with self.server_locale():
                reason = _("Salon compteur supprimé depuis le tableau de bord")
            try:
                await channel.delete(reason=reason)
            except discord.Forbidden:
                return False, _("Permission « Gérer les salons » manquante.")
            except discord.HTTPException as exc:
                return False, _("Erreur Discord : %(err)s", err=exc.text or exc.status)
        await self.repo.delete_counter(counter_id)
        return True, _("Salon compteur supprimé.")

    # --- lecture : tableau de bord, export, /stats -----------------------------------------------------------
    async def period_data(self, days: int, today: date | None = None) -> dict[str, Any]:
        today = today or self.today()
        start, end = logic.period_range(days, today)
        s, e = start.isoformat(), end.isoformat()
        repo = self.repo
        messages = logic.series_by_day(await repo.messages_by_day(s, e), start, end)
        voice = logic.series_by_day(await repo.voice_by_day(s, e), start, end)
        active = logic.series_by_day(await repo.active_by_day(s, e), start, end)
        members = logic.series_by_day(await repo.totals_until(e), start, end, fill="previous")
        mdaily = {r["date"]: r for r in await repo.members_daily(s, e)}
        snaps = await repo.snapshots(s, e)
        joins = sum(int(r["joins"] or 0) for r in mdaily.values())
        leaves = sum(int(r["leaves"] or 0) for r in mdaily.values())
        known = [v for _, v in members if v is not None]
        rows = []
        for i, (d, _) in enumerate(messages):
            md = mdaily.get(d) or {}
            rows.append({
                "date": d, "membres": members[i][1], "arrivees": md.get("joins", 0) or 0,
                "departs": md.get("leaves", 0) or 0, "messages": messages[i][1], "minutes_vocal": voice[i][1],
                "membres_actifs": active[i][1], "en_ligne": (snaps.get(d) or {}).get("online"),
            })
        return {
            "start": start, "end": end, "days": days,
            "messages": messages, "voice": voice, "active": active, "members": members, "rows": rows,
            "total_messages": sum(v for _, v in messages), "total_voice": sum(v for _, v in voice),
            "active_members": await repo.active_members(s, e),
            "joins": joins, "leaves": leaves,
            "members_now": known[-1] if known else None,
            "members_delta": (known[-1] - known[0]) if len(known) >= 2 else (joins - leaves),
            "heatmap": logic.heatmap(await repo.hourly(s, e)),
            "top_channels": await repo.top_channels(s, e),
            "top_members": await repo.top_members(s, e),
            "top_voice": await repo.top_voice_members(s, e),
        }

    def channel_label(self, channel_id: str) -> str:
        ch = self.core.channel(channel_id) if self.core.bot else None
        return f"#{ch.name}" if ch is not None and getattr(ch, "name", None) else f"#{channel_id}"

    def member_info(self, user_id: str) -> dict[str, Any]:
        g = self.core.guild()
        m = g.get_member(int(user_id)) if g is not None and str(user_id).isdigit() else None
        if m is None:
            return {"label": str(user_id), "image": None}
        try:
            image = str(m.display_avatar.with_size(64).url)
        except Exception:  # noqa: BLE001
            image = None
        return {"label": m.display_name, "image": image}

    async def summary(self, days: int = 7) -> dict[str, Any]:
        """Résumé pour /stats (le tampon est vidé d'abord pour inclure les derniers messages)."""
        try:
            await self.flush()
        except Exception:
            log.exception("stats : vidage du tampon")
        data = await self.period_data(days)
        top = data["top_channels"][0] if data["top_channels"] else None
        return {
            "days": days, "messages": data["total_messages"], "active": data["active_members"],
            "voice": data["total_voice"], "joins": data["joins"], "leaves": data["leaves"],
            "top_channel": top[0] if top else None, "top_channel_count": top[1] if top else 0,
            "members_now": data["members_now"],
        }

    def summary_embed(self, s: dict[str, Any]) -> discord.Embed:
        embed = discord.Embed(title=_("📈 Statistiques des %(days)s derniers jours", days=s["days"]), color=0x5865F2)
        embed.add_field(name=_("💬 Messages"), value=logic.format_int(s["messages"]))
        embed.add_field(name=_("🙋 Membres actifs"), value=logic.format_int(s["active"]))
        embed.add_field(name=_("🔊 Vocal"), value=logic.format_minutes(s["voice"]))
        embed.add_field(name=_("📥 Arrivées"), value=logic.format_int(s["joins"]))
        embed.add_field(name=_("📤 Départs"), value=logic.format_int(s["leaves"]))
        top = (_("<#%(channel)s> (%(n)s messages)", channel=s["top_channel"], n=logic.format_int(s["top_channel_count"]))
               if s["top_channel"] else "—")
        embed.add_field(name=_("🏆 Salon le plus actif"), value=top)
        if s.get("members_now") is not None:
            embed.set_footer(text=_("%(n)s membres sur le serveur", n=logic.format_int(s["members_now"])))
        return embed


MODULE = StatsModule
