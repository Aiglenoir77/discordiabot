"""Module « Sessions de jeu » : annonces à inscription, liste d'attente, rappels, vocal et événement natif."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Callable

import discord

from discordiabot.i18n import _, lazy_gettext
from discordiabot.home import HomeEvent
from discordiabot.modules.base import Module

from . import dates, logic
from .repo import SCHEMA, Repo
from .views import ManageView, SessionButton, build_embed, build_view
from discordiabot.instance import instance_id

log = logging.getLogger("discordiabot.sessions")

DEFAULT_CHANNEL = instance_id("SESSIONS_CHANNEL")
DEFAULT_VOICE_CATEGORY = instance_id("SESSIONS_VOICE_CATEGORY")


class SessionError(Exception):
    """Erreur avec un message en français prêt à afficher."""


def _error_text(exc: Exception) -> str:
    if isinstance(exc, discord.Forbidden):
        return _("permissions insuffisantes (voir le salon, envoyer des messages, intégrer des liens)")
    if isinstance(exc, discord.HTTPException):
        return _("erreur Discord %(status)s : %(text)s", status=exc.status, text=exc.text)[:300]
    return str(exc)[:300] or exc.__class__.__name__


def humans(channel: Any) -> list[Any]:
    return [m for m in (getattr(channel, "members", None) or []) if not getattr(m, "bot", False)]


def is_moderator(member: Any) -> bool:
    perms = getattr(member, "guild_permissions", None)
    if perms is None:
        return False
    return bool(getattr(perms, "administrator", False) or getattr(perms, "manage_guild", False)
                or getattr(perms, "manage_events", False) or getattr(perms, "manage_messages", False))


class SessionsModule(Module):
    name = "sessions"
    bot_permissions = ("manage_channels", "create_public_threads")
    member_data = {'sessions_participants': ('user_id',)}
    group = "Vocal & support"  # i18n: ok
    nav_order = 2
    title = lazy_gettext("Sessions de jeu")
    description = lazy_gettext(
        "Planifier des parties : annonce à inscription, liste d'attente, rappels, vocal et événement automatiques.")
    icon = "📅"
    glyph = "calendar"
    home_action = (lazy_gettext("Créer une session"), "/modules/sessions/new")
    enabled_by_default = False
    default_config: dict[str, Any] = {
        "channel_id": DEFAULT_CHANNEL,
        "remind_60": False,
        "remind_15": True,
        "remind_dm": True,
        "remind_channel": True,
        "auto_voice": True,
        "voice_category_id": DEFAULT_VOICE_CATEGORY,
        "native_event": False,
        "auto_thread": True,
        "create_role_id": "",
        "default_duration": logic.DEFAULT_DURATION,
        "default_slots": 5,
        "games_seeded": False,
    }
    schema = SCHEMA

    def __init__(self, core):
        super().__init__(core)
        self._lock: asyncio.Lock | None = None
        self._items_registered = False
        #: horloge injectable (tests)
        self.clock: Callable[[], datetime] = lambda: datetime.now(logic.UTC)

    # --- accès ------------------------------------------------------------------------------------------
    @property
    def repo(self) -> Repo:
        return Repo(self.core.db)

    @property
    def lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    @property
    def tz(self) -> str:
        return self.core.settings.timezone

    def now(self) -> datetime:
        return self.clock()

    def cog(self):
        from .cog import SessionsCog

        return SessionsCog(self)

    # --- accueil du tableau de bord ---------------------------------------------------------------
    async def home_events(self) -> list[HomeEvent]:
        known, out = self.core.guild() is not None, []
        for s in await self.repo.upcoming():
            when = logic.parse_utc(s["starts_at_utc"])
            if when is None:
                continue
            host = self.member_name(s["organizer_id"]) if known and s["organizer_id"] else ""
            out.append(HomeEvent(when, s["game"], _("Session de %(name)s", name=host) if host else _("Session de jeu"),
                                 _("%(going)s / %(slots)s places", going=s["going"], slots=s["slots"]),
                                 f"/modules/sessions/{s['id']}", live=s["status"] == "live"))
        return out

    def router(self):
        from .web import build_router

        return build_router(self)

    async def setup(self) -> None:
        cfg = await self.get_config()
        if not cfg.get("games_seeded"):
            for name, color in logic.DEFAULT_GAMES:
                if not await self.repo.game_by_name(name):
                    await self.repo.upsert_game(name, color, "")
            await self.update_config(games_seeded=True)

    async def on_ready(self) -> None:
        if not self._items_registered and self.core.bot is not None:
            self.core.bot.add_dynamic_items(SessionButton)
            self._items_registered = True

    @staticmethod
    def reminders(cfg: dict[str, Any]) -> list[int]:
        return [m for m in logic.REMINDER_CHOICES if cfg.get(f"remind_{m}")]

    # --- Discord : outils ----------------------------------------------------------------------------
    async def _channel(self, channel_id: Any):
        if not channel_id or not str(channel_id).isdigit():
            return None
        channel = self.core.channel(channel_id)
        if channel is None and self.core.bot is not None:
            try:
                channel = await self.core.bot.fetch_channel(int(channel_id))
            except Exception:
                channel = None
        return channel

    def member_name(self, user_id: Any) -> str:
        guild = self.core.guild()
        member = guild.get_member(int(user_id)) if guild and str(user_id or "").isdigit() else None
        return getattr(member, "display_name", None) or (_("Membre …%(id)s", id=str(user_id)[-4:]) if user_id else _("L'équipe"))

    def jump_url(self, s: dict[str, Any]) -> str:
        if not s.get("message_id"):
            return ""
        return f"https://discord.com/channels/{self.core.settings.guild_id}/{s['channel_id']}/{s['message_id']}"

    async def _dm(self, user_id: Any, text: str) -> bool:
        try:
            guild = self.core.guild()
            user = guild.get_member(int(user_id)) if guild else None
            if user is None and self.core.bot is not None:
                user = self.core.bot.get_user(int(user_id)) or await self.core.bot.fetch_user(int(user_id))
            if user is None:
                return False
            await user.send(text)
            return True
        except Exception:
            log.debug("sessions : MP impossible à %s", user_id, exc_info=True)
            return False

    async def _talk(self, s: dict[str, Any], text: str, users: list[str] | None = None) -> bool:
        """Message dans le fil de la session (sinon dans le salon d'annonce). Ne lève pas."""
        try:
            target = await self._channel(s.get("thread_id")) if s.get("thread_id") else None
            if target is None:
                target = await self._channel(s.get("channel_id"))
            if target is None:
                return False
            await target.send(text[:2000], allowed_mentions=discord.AllowedMentions(
                everyone=False, roles=False, users=[discord.Object(id=int(u)) for u in (users or [])]))
            return True
        except Exception:
            log.warning("sessions : message de la session %s impossible", s.get("id"), exc_info=True)
            return False

    async def _log(self, title: Any, s: dict[str, Any], color: int, extra: dict[Any, Any] | None = None) -> None:
        """Journal staff (langue du serveur) ; ``title`` et le texte de ``extra`` sont des textes paresseux."""
        try:
            with self.server_locale():
                embed = discord.Embed(title=str(title), color=color)
                embed.add_field(name=_("Jeu"), value=(s.get("game") or "?")[:256])
                embed.add_field(name=_("Début"), value=f"<t:{logic.unix(s.get('starts_at_utc'))}:f>")
                embed.add_field(name=_("Session"), value=f"#{s['id']}")
                for k, v in (extra or {}).items():
                    embed.add_field(name=str(k), value=(str(v) or "—")[:1024], inline=False)
            await self.core.emit_log(embed, "sessions")
        except Exception:
            log.debug("sessions : journal", exc_info=True)

    async def embed_for(self, s: dict[str, Any]) -> discord.Embed:
        parts = await self.repo.participants(int(s["id"]))
        game = await self.repo.game_by_name(s.get("game") or "")
        with self.server_locale():
            return build_embed(s, parts, game, self.tz)

    def view_for(self, s: dict[str, Any]):
        """Boutons de l'annonce, dans la langue du serveur (libellés persistants)."""
        with self.server_locale():
            return build_view(s)

    async def refresh(self, sid: int) -> bool:
        """Réédite l'annonce (embed + boutons). Ne lève pas."""
        try:
            s = await self.repo.get(sid)
            if not s or not s.get("message_id"):
                return False
            channel = await self._channel(s["channel_id"])
            if channel is None:
                return False
            await channel.get_partial_message(int(s["message_id"])).edit(embed=await self.embed_for(s),
                                                                        view=self.view_for(s))
            return True
        except Exception:
            log.warning("sessions : mise à jour de l'annonce %s impossible", sid, exc_info=True)
            return False

    # --- événement Discord natif ---------------------------------------------------------------------
    async def _event(self, s: dict[str, Any]):
        guild = self.core.guild()
        if guild is None or not s.get("event_id"):
            return None
        ev = guild.get_scheduled_event(int(s["event_id"]))
        if ev is None:
            try:
                ev = await guild.fetch_scheduled_event(int(s["event_id"]))
            except Exception:
                return None
        return ev

    async def _create_event(self, s: dict[str, Any]) -> None:
        guild = self.core.guild()
        start = logic.parse_utc(s["starts_at_utc"])
        if guild is None or start is None or start <= self.now():
            return
        try:
            with self.server_locale():
                location = _("Discord · vocal créé au début de la session")[:100]
                signup = _("Inscriptions : %(url)s", url=self.jump_url(s))
                reason = _("Session de jeu #%(id)s", id=s["id"])
            ev = await guild.create_scheduled_event(
                name=f"🎮 {s['game']}"[:100], start_time=start,
                end_time=start + timedelta(minutes=int(s["duration_min"])),
                entity_type=discord.EntityType.external, privacy_level=discord.PrivacyLevel.guild_only,
                location=location,
                description=((s.get("description") or "") + "\n\n" + signup).strip()[:1000],
                reason=reason,
            )
            await self.repo.update(int(s["id"]), event_id=str(ev.id))
        except Exception:
            log.warning("sessions : événement Discord de la session %s impossible", s.get("id"), exc_info=True)

    async def _sync_event(self, s: dict[str, Any], action: str) -> None:
        """action : edit | start | end | cancel. Ne lève pas."""
        try:
            ev = await self._event(s)
            if ev is None:
                return
            if action == "edit":
                start = logic.parse_utc(s["starts_at_utc"])
                await ev.edit(start_time=start, end_time=start + timedelta(minutes=int(s["duration_min"])))
            elif action == "start":
                await ev.start()
            elif action == "end":
                if getattr(ev, "status", None) == discord.EventStatus.active:
                    await ev.end()
                else:
                    await ev.delete()
            elif action == "cancel":
                if getattr(ev, "status", None) == discord.EventStatus.active:
                    await ev.end()
                else:
                    await ev.cancel()
        except Exception:
            log.warning("sessions : synchronisation de l'événement (%s) impossible", action, exc_info=True)

    # --- publication -----------------------------------------------------------------------------------
    async def publish(self, sid: int, *, new_thread: bool = True) -> None:
        """Publie l'annonce (et fil / événement selon les réglages). Lève SessionError si l'envoi échoue."""
        s = await self.repo.get(sid)
        if not s:
            raise SessionError(_("Session introuvable."))
        cfg = await self.get_config()
        channel = await self._channel(s["channel_id"])
        if channel is None:
            raise SessionError(_("Salon d'annonce introuvable : vérifie les réglages."))
        role = s.get("role_id") or ""
        with self.server_locale():
            content = _("<@&%(role)s> · nouvelle session **%(game)s**", role=role, game=s["game"]) if role else None
        try:
            msg = await channel.send(content, embed=await self.embed_for(s), view=self.view_for(s),
                                     allowed_mentions=discord.AllowedMentions(
                                         everyone=False, users=False,
                                         roles=[discord.Object(id=int(role))] if role else False))
        except Exception as exc:  # noqa: BLE001
            raise SessionError(_("Publication impossible : %(error)s", error=_error_text(exc))) from exc
        await self.repo.update(sid, message_id=str(msg.id))
        s = await self.repo.get(sid)
        if new_thread and cfg.get("auto_thread") and not s.get("thread_id"):
            try:
                start = logic.parse_utc(s["starts_at_utc"])
                with self.server_locale():
                    start_label = dates.format_local(start, self.tz)
                thread = await msg.create_thread(name=logic.thread_name(s["game"], start_label),
                                                 auto_archive_duration=1440)
                await self.repo.update(sid, thread_id=str(thread.id))
            except Exception:
                log.warning("sessions : fil de la session %s impossible", sid, exc_info=True)
        if cfg.get("native_event") and not s.get("event_id"):
            await self._create_event(s)

    async def create_session(self, data: dict[str, Any], organizer_id: Any = None) -> dict[str, Any]:
        """Crée et publie une session. ``data`` : game, starts_at_utc, slots, duration_min, description, role_id,
        channel_id, recurrence. Lève SessionError."""
        errors = logic.validate_session(data)
        if errors:
            raise SessionError(" ".join(errors))
        if not await self.is_enabled():
            raise SessionError(_("Le module Sessions de jeu est désactivé."))
        if not self.core.connected:
            raise SessionError(_("Le bot est hors ligne : impossible de publier la session."))
        start = logic.parse_utc(data.get("starts_at_utc"))
        if start is None or start <= self.now():
            raise SessionError(_("La date de début doit être à venir."))
        cfg = await self.get_config()
        row = {
            "game": str(data["game"]).strip()[:80], "description": str(data.get("description") or "").strip()[:1000],
            "starts_at_utc": logic.to_iso(start),
            "duration_min": int(data.get("duration_min") or cfg.get("default_duration") or logic.DEFAULT_DURATION),
            "slots": int(data["slots"]), "organizer_id": str(organizer_id) if organizer_id else None,
            "role_id": str(data.get("role_id") or ""), "channel_id": str(data.get("channel_id") or cfg["channel_id"]),
            "recurrence": "weekly" if data.get("recurrence") == "weekly" else "", "parent_id": data.get("parent_id"),
        }
        sid = await self.repo.create(row)
        if organizer_id:
            await self.repo.set_participant(sid, organizer_id, "going", logic.ts_iso(self.now()))
        try:
            await self.publish(sid)
        except SessionError:
            await self.repo.delete(sid)
            raise
        s = await self.repo.get(sid)
        await self._log(lazy_gettext("📅 Session planifiée"), s, 0x6B97FF, {
            lazy_gettext("Organisateur"): f"<@{organizer_id}>" if organizer_id else lazy_gettext("tableau de bord"),
            lazy_gettext("Places"): str(s["slots"]),
            **({lazy_gettext("Récurrence"): lazy_gettext("hebdomadaire")} if s["recurrence"] else {}),
        })
        return s

    async def republish(self, sid: int) -> tuple[bool, str]:
        if not self.core.connected:
            return False, _("Le bot est hors ligne : republication impossible.")
        s = await self.repo.get(sid)
        if not s:
            return False, _("Session introuvable.")
        if s["status"] not in ("planned", "live"):
            return False, _("Seule une session prévue ou en cours peut être republiée.")
        if s.get("message_id"):
            try:
                channel = await self._channel(s["channel_id"])
                if channel is not None:
                    await channel.get_partial_message(int(s["message_id"])).delete()
            except Exception:
                log.debug("sessions : ancienne annonce déjà supprimée", exc_info=True)
        cfg = await self.get_config()
        if cfg.get("channel_id") and cfg["channel_id"] != s["channel_id"]:
            await self.repo.update(sid, channel_id=cfg["channel_id"])
        try:
            await self.publish(sid, new_thread=False)
        except SessionError as exc:
            return False, str(exc)
        return True, _("Annonce de « %(game)s » republiée.", game=s["game"])

    async def ensure_next(self, s: dict[str, Any], now: datetime) -> dict[str, Any] | None:
        """Session hebdomadaire : crée et publie l'occurrence suivante (une seule fois). Ne lève pas."""
        if s.get("recurrence") != "weekly" or s.get("next_generated"):
            return None
        try:
            async with self.lock:
                fresh = await self.repo.get(int(s["id"]))
                if not fresh or fresh.get("next_generated") or fresh.get("recurrence") != "weekly":
                    return None
                await self.repo.update(int(s["id"]), next_generated=1)
            start = dates.next_weekly(logic.parse_utc(fresh["starts_at_utc"]), self.tz, after=now)
            row = {k: fresh[k] for k in ("game", "description", "duration_min", "slots", "organizer_id", "role_id",
                                         "channel_id", "recurrence")}
            row.update(starts_at_utc=logic.to_iso(start), parent_id=fresh.get("parent_id") or fresh["id"])
            sid = await self.repo.create(row)
            if fresh.get("organizer_id"):
                await self.repo.set_participant(sid, fresh["organizer_id"], "going", logic.ts_iso(now))
            try:
                await self.publish(sid)
            except SessionError as exc:
                log.warning("sessions : occurrence suivante %s non publiée : %s", sid, exc)
            new = await self.repo.get(sid)
            await self._log(lazy_gettext("🔁 Occurrence suivante planifiée"), new, 0x6B97FF)
            return new
        except Exception:
            log.exception("sessions : occurrence suivante de %s", s.get("id"))
            return None

    # --- actions ---------------------------------------------------------------------------------------
    async def rsvp(self, sid: int, user_id: Any, choice: str, notify: bool = True) -> logic.RsvpResult:
        async with self.lock:
            s = await self.repo.get(sid)
            if not s:
                return logic.RsvpResult(None, _("Cette session n'existe plus."))
            if s["status"] not in ("planned", "live"):
                return logic.RsvpResult(None, _("Cette session est terminée ou annulée."))
            parts = await self.repo.participants(sid)
            result = logic.apply_rsvp(parts, user_id, choice, int(s["slots"]), self.now(), bool(s["locked"]))
            for uid, (status, ts) in result.changes.items():
                await self.repo.set_participant(sid, uid, status, ts)
        if notify:
            await self.notify_promoted(sid, result.promoted)
        return result

    async def notify_promoted(self, sid: int, promoted: list[str]) -> None:
        """MP aux membres passés de la liste d'attente aux inscrits. Ne lève pas."""
        if not promoted:
            return
        s = await self.repo.get(sid)
        if not s:
            return
        start = logic.unix(s["starts_at_utc"])
        for uid in promoted:
            with self.server_locale():
                dm = _("🎉 Une place s'est libérée : tu es inscrit à la session **%(game)s** "
                       "du <t:%(start)s:F> (<t:%(start)s:R>).", game=s["game"], start=start)
                talk = _("⬆️ <@%(uid)s> passe de la liste d'attente aux inscrits.", uid=uid)
            await self._dm(uid, f"{dm} {self.jump_url(s)}".strip())
            await self._talk(s, talk, [uid])

    async def reschedule(self, sid: int, new_start: datetime, by: Any = None) -> tuple[bool, str]:
        if new_start <= self.now():
            return False, _("La nouvelle date doit être à venir.")
        async with self.lock:
            s = await self.repo.get(sid)
            if not s:
                return False, _("Session introuvable.")
            if s["status"] != "planned":
                return False, _("Seule une session prévue peut changer d'heure.")
            await self.repo.update(sid, starts_at_utc=logic.to_iso(new_start), reminders_sent=[])
            s = await self.repo.get(sid)
        await self.refresh(sid)
        await self._sync_event(s, "edit")
        ts = logic.unix(s["starts_at_utc"])
        going = logic.ordered(await self.repo.participants(sid), "going")
        with self.server_locale():
            talk = _("🕒 Nouvel horaire pour **%(game)s** : <t:%(ts)s:F> (<t:%(ts)s:R>).", game=s["game"], ts=ts)
            dm = _("🕒 La session **%(game)s** change d'heure : <t:%(ts)s:F> (<t:%(ts)s:R>).", game=s["game"], ts=ts)
        await self._talk(s, talk)
        for uid in going:
            if str(uid) != str(by or ""):
                await self._dm(uid, f"{dm} {self.jump_url(s)}".strip())
        await self._log(lazy_gettext("🕒 Session déplacée"), s, 0xF1C40F,
                        {lazy_gettext("Par"): f"<@{by}>" if by else lazy_gettext("tableau de bord")})
        return True, _("« %(game)s » déplacée au %(date)s.", game=s["game"], date=dates.format_local(new_start, self.tz))

    async def set_locked(self, sid: int, locked: bool) -> tuple[bool, str]:
        s = await self.repo.get(sid)
        if not s or s["status"] not in ("planned", "live"):
            return False, _("Session introuvable ou terminée.")
        await self.repo.update(sid, locked=int(bool(locked)))
        await self.refresh(sid)
        return True, _("Inscriptions fermées.") if locked else _("Inscriptions rouvertes.")

    async def cancel(self, sid: int, by: Any = None, stop_series: bool = False) -> tuple[bool, str]:
        now = self.now()
        async with self.lock:
            s = await self.repo.get(sid)
            if not s:
                return False, _("Session introuvable.")
            if s["status"] not in ("planned", "live"):
                return False, _("Cette session est déjà terminée ou annulée.")
            values: dict[str, Any] = {"status": "cancelled", "ended_at_utc": logic.to_iso(now)}
            if stop_series:
                values["recurrence"] = ""
            await self.repo.update(sid, **values)
            s = await self.repo.get(sid)
        await self.refresh(sid)
        await self._sync_event(s, "cancel")
        going = logic.ordered(await self.repo.participants(sid), "going")
        with self.server_locale():
            talk = _("❌ La session **%(game)s** est annulée.", game=s["game"])
            dm = _("❌ La session **%(game)s** du <t:%(start)s:F> est annulée.", game=s["game"],
                   start=logic.unix(s["starts_at_utc"]))
        await self._talk(s, talk)
        for uid in going:
            if str(uid) != str(by or ""):
                await self._dm(uid, dm)
        await self._cleanup_voice(s)
        await self._archive_thread(s)
        await self._log(lazy_gettext("❌ Session annulée"), s, 0x95A5A6,
                        {lazy_gettext("Par"): f"<@{by}>" if by else lazy_gettext("tableau de bord")})
        if not stop_series:
            await self.ensure_next(s, now)
        return True, _("« %(game)s » annulée.", game=s["game"])

    # --- boucle ----------------------------------------------------------------------------------------
    async def _claim(self, sid: int, now: datetime, reminders: list[int]):
        """Sous verrou : choisit l'action et l'inscrit en base avant d'agir (jamais deux fois la même)."""
        async with self.lock:
            s = await self.repo.get(sid)
            if not s:
                return None, None
            action = logic.plan_action(s, now, reminders)
            if action is None:
                return s, None
            if action.kind == "remind":
                sent = sorted({int(x) for x in logic.load_list(s["reminders_sent"])} | set(action.mark))
                await self.repo.update(sid, reminders_sent=sent)
            elif action.kind in ("start", "late_start"):
                await self.repo.update(sid, status="live", started_at_utc=logic.to_iso(now))
            elif action.kind in ("expire", "finish"):
                await self.repo.update(sid, status="done", ended_at_utc=logic.to_iso(now))
            return await self.repo.get(sid), action

    async def remind(self, s: dict[str, Any], minutes: int, cfg: dict[str, Any]) -> None:
        ts = logic.unix(s["starts_at_utc"])
        going = logic.ordered(await self.repo.participants(int(s["id"])), "going")
        with self.server_locale():
            label = _("dans 1 h") if minutes == 60 else _("dans %(n)s min", n=minutes)
            talk = _("⏰ **%(game)s** commence %(label)s (<t:%(ts)s:t>).", game=s["game"], label=label, ts=ts)
            dm = _("⏰ Rappel : ta session **%(game)s** commence <t:%(ts)s:R> (<t:%(ts)s:t>).", game=s["game"], ts=ts)
        if cfg.get("remind_channel"):
            mentions = " ".join(f"<@{u}>" for u in going)
            await self._talk(s, f"{talk} {mentions}".strip(), going)
        if cfg.get("remind_dm"):
            for uid in going:
                await self._dm(uid, f"{dm} {self.jump_url(s)}".strip())

    async def _create_voice(self, s: dict[str, Any], cfg: dict[str, Any]):
        guild = self.core.guild()
        if guild is None:
            return None
        category = None
        if str(cfg.get("voice_category_id") or "").isdigit():
            cat = guild.get_channel(int(cfg["voice_category_id"]))
            if isinstance(cat, discord.CategoryChannel):
                category = cat
        organizer = self.member_name(s["organizer_id"]) if s.get("organizer_id") else None
        with self.server_locale():
            name = logic.voice_name(s["game"], organizer)
            reason = _("Session de jeu #%(id)s", id=s["id"])
        kwargs: dict[str, Any] = {"category": category, "user_limit": min(99, int(s["slots"])), "reason": reason}
        if category is not None:
            kwargs["overwrites"] = dict(category.overwrites)
        try:
            channel = await guild.create_voice_channel(name, **kwargs)
        except Exception:
            log.warning("sessions : création du vocal de la session %s impossible", s["id"], exc_info=True)
            return None
        await self.repo.update(int(s["id"]), voice_channel_id=str(channel.id))
        return channel

    async def start_session(self, s: dict[str, Any], now: datetime, late: bool, cfg: dict[str, Any]) -> None:
        sid = int(s["id"])
        voice = None
        if not late:
            if cfg.get("auto_voice"):
                voice = await self._create_voice(s, cfg)
            going = logic.ordered(await self.repo.participants(sid), "going")
            mentions = " ".join(f"<@{u}>" for u in going)
            with self.server_locale():
                where = ""
                if voice is not None:
                    where = " " + _("Rendez-vous dans %(voice)s.", voice=voice.mention if hasattr(voice, "mention")
                                    else f"<#{voice.id}>")
                talk = _("🎮 C'est l'heure : **%(game)s** commence.", game=s["game"])
            await self._talk(s, f"{talk} {mentions}{where}".strip(), going)
        s = await self.repo.get(sid)
        await self._sync_event(s, "start")
        await self.refresh(sid)
        await self._log(lazy_gettext("🎮 Session commencée"), s, 0x2ECC71, {
            lazy_gettext("Démarrage"): lazy_gettext("en retard (bot hors ligne)") if late else lazy_gettext("à l'heure"),
            **({lazy_gettext("Vocal"): f"<#{voice.id}>"} if voice is not None else {})})
        await self.ensure_next(s, now)

    async def finish(self, s: dict[str, Any], reason: Any) -> None:
        """Session passée à « terminée » (déjà inscrit en base) : annonce, vocal, fil, événement."""
        sid = int(s["id"])
        await self.refresh(sid)
        await self._sync_event(s, "end")
        await self._cleanup_voice(s)
        await self._archive_thread(s)
        await self._log(lazy_gettext("🏁 Session terminée"), s, 0x95A5A6, {lazy_gettext("Raison"): reason})

    async def _archive_thread(self, s: dict[str, Any]) -> None:
        if not s.get("thread_id"):
            return
        try:
            thread = await self._channel(s["thread_id"])
            if thread is not None and hasattr(thread, "edit"):
                await thread.edit(archived=True)
        except Exception:
            log.debug("sessions : archivage du fil %s", s.get("thread_id"), exc_info=True)

    async def _cleanup_voice(self, s: dict[str, Any]) -> bool:
        """Supprime le vocal créé par le module s'il est vide (ou oublie un vocal disparu). True si plus de vocal."""
        vid = s.get("voice_channel_id")
        if not vid:
            return True
        channel = self.core.channel(vid)
        if channel is None:
            await self.repo.update(int(s["id"]), voice_channel_id=None)
            return True
        if humans(channel):
            return False
        try:
            with self.server_locale():
                reason = _("Session de jeu #%(id)s terminée, vocal vide", id=s["id"])
            await channel.delete(reason=reason)
        except discord.NotFound:
            pass
        except Exception:
            log.warning("sessions : suppression du vocal %s impossible", vid, exc_info=True)
            return False
        await self.repo.update(int(s["id"]), voice_channel_id=None)
        return True

    async def tick(self, now: datetime | None = None) -> list[tuple[int, str]]:
        """Un passage de la boucle (30 s). Renvoie les actions faites. Ne lève jamais."""
        done: list[tuple[int, str]] = []
        try:
            if not self.core.connected or not await self.is_enabled():
                return done
            now = now or self.now()
            cfg = await self.get_config()
            reminders = self.reminders(cfg)
            for row in await self.repo.active():
                try:
                    if row["status"] in ("done", "cancelled"):
                        if await self._cleanup_voice(row):
                            done.append((row["id"], "voice_deleted"))
                        continue
                    s, action = await self._claim(int(row["id"]), now, reminders)
                    if s is None:
                        continue
                    if action is None:
                        if s["status"] == "live" and s.get("voice_channel_id"):
                            channel = self.core.channel(s["voice_channel_id"])
                            if channel is not None and logic.voice_finished(
                                    bool(humans(channel)), bool(s["voice_used"]),
                                    logic.parse_utc(s["starts_at_utc"]), now):
                                if await self._end_now(int(s["id"]), now, lazy_gettext("vocal vide")):
                                    done.append((s["id"], "finish_voice"))
                        continue
                    if action.kind == "remind":
                        await self.remind(s, action.minutes, cfg)
                    elif action.kind in ("start", "late_start"):
                        await self.start_session(s, now, action.kind == "late_start", cfg)
                    elif action.kind == "expire":
                        await self.finish(s, lazy_gettext("heure de fin dépassée pendant une coupure du bot"))
                        await self.ensure_next(s, now)
                    elif action.kind == "finish":
                        await self.finish(s, lazy_gettext("durée estimée écoulée"))
                    done.append((s["id"], action.kind if action.kind != "remind" else f"remind:{action.minutes}"))
                except Exception:
                    log.exception("sessions : traitement de la session %s", row.get("id"))
        except Exception:
            log.exception("sessions : tick")
        return done

    async def _end_now(self, sid: int, now: datetime, reason: Any) -> bool:
        async with self.lock:
            s = await self.repo.get(sid)
            if not s or s["status"] != "live":
                return False
            await self.repo.update(sid, status="done", ended_at_utc=logic.to_iso(now))
            s = await self.repo.get(sid)
        await self.finish(s, reason)
        return True

    async def handle_voice_state(self, member: Any, before: Any, after: Any) -> None:
        try:
            if getattr(member, "bot", False):
                return
            b, a = getattr(before, "channel", None), getattr(after, "channel", None)
            if (b.id if b else None) == (a.id if a else None) or not await self.is_enabled():
                return
            if a is not None:
                row = await self.repo.by_voice(a.id)
                if row and not row["voice_used"]:
                    await self.repo.update(int(row["id"]), voice_used=1)
            if b is not None and not humans(b):
                row = await self.repo.by_voice(b.id)
                if row is None:
                    return
                if row["status"] == "live":
                    await self._end_now(int(row["id"]), self.now(), lazy_gettext("vocal vide"))
                elif row["status"] in ("done", "cancelled"):
                    await self._cleanup_voice(row)
        except Exception:
            log.exception("sessions : changement vocal")

    # --- interactions ----------------------------------------------------------------------------------
    @staticmethod
    async def _reply(interaction: discord.Interaction, message: str, view: discord.ui.View | None = None) -> None:
        kwargs: dict[str, Any] = {"ephemeral": True}
        if view is not None:
            kwargs["view"] = view
        if interaction.response.is_done():
            await interaction.followup.send(message, **kwargs)
        else:
            await interaction.response.send_message(message, **kwargs)

    async def can_manage(self, member: Any, s: dict[str, Any]) -> bool:
        return str(getattr(member, "id", "")) == str(s.get("organizer_id") or "-") or is_moderator(member)

    async def can_create(self, member: Any) -> bool:
        cfg = await self.get_config()
        rid = str(cfg.get("create_role_id") or "")
        if not rid or is_moderator(member):
            return True
        return any(str(r.id) == rid for r in getattr(member, "roles", []) or [])

    async def handle_rsvp(self, interaction: discord.Interaction, sid: int, choice: str) -> None:
        try:
            with self.member_locale(interaction):
                if not await self.is_enabled():
                    await self._reply(interaction, _("Les sessions de jeu sont momentanément désactivées."))
                    return
                if getattr(interaction.user, "bot", False):
                    await self._reply(interaction, _("Les bots ne participent pas aux sessions."))
                    return
                result = await self.rsvp(sid, interaction.user.id, choice, notify=False)
                if result.changed:
                    s = await self.repo.get(sid)
                    try:
                        await interaction.response.edit_message(embed=await self.embed_for(s), view=self.view_for(s))
                    except Exception:
                        await self.refresh(sid)
                await self._reply(interaction, result.message)
            await self.notify_promoted(sid, result.promoted)
        except Exception:
            log.exception("sessions : inscription %s", sid)

    async def handle_manage(self, interaction: discord.Interaction, sid: int) -> None:
        with self.member_locale(interaction):
            s = await self.repo.get(sid)
            if not s:
                await self._reply(interaction, _("Cette session n'existe plus."))
                return
            if not await self.can_manage(interaction.user, s):
                await self._reply(interaction, _("⚙️ Réservé à l'organisateur et aux modérateurs."))
                return
            await self._reply(interaction, _("⚙️ Gérer la session **%(game)s** (#%(id)s)", game=s["game"], id=sid),
                              view=ManageView(self, s))

    async def handle_reschedule(self, interaction: discord.Interaction, sid: int, text: str) -> None:
        with self.member_locale(interaction):
            try:
                when = dates.parse_when(text, self.now(), self.tz)
            except dates.DateError as exc:
                await self._reply(interaction, f"❌ {exc}")
                return
            await interaction.response.defer(ephemeral=True, thinking=True)
            ok, msg = await self.reschedule(sid, when.start, by=interaction.user.id)
            await interaction.followup.send(("✅ " if ok else "❌ ") + msg, ephemeral=True)

    async def handle_lock(self, interaction: discord.Interaction, sid: int) -> None:
        with self.member_locale(interaction):
            s = await self.repo.get(sid)
            if not s:
                await self._reply(interaction, _("Session introuvable."))
                return
            ok, msg = await self.set_locked(sid, not s["locked"])
            s = await self.repo.get(sid)
            try:
                await interaction.response.edit_message(content=("🔒 " if s["locked"] else "🔓 ") + msg,
                                                        view=ManageView(self, s))
            except Exception:
                await self._reply(interaction, msg)

    async def handle_cancel(self, interaction: discord.Interaction, sid: int) -> None:
        with self.member_locale(interaction):
            await interaction.response.defer()
            ok, msg = await self.cancel(sid, by=interaction.user.id)
            try:
                await interaction.edit_original_response(content=("✅ " if ok else "❌ ") + msg, view=None)
            except Exception:
                await self._reply(interaction, msg)
