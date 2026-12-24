"""Module « Messages programmés » : annonces texte/embed envoyées une fois ou en récurrence."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

import discord

from discordiabot.i18n import _, lazy_gettext
from discordiabot.home import HomeEvent, HomeTask
from discordiabot.modules.base import Module

from . import logic
from .repo import SCHEMA, Repo
from discordiabot.instance import instance_id

log = logging.getLogger("discordiabot.scheduler")

# Valeurs stockées en base (affichées via status_label)
STATUS_SENT = "envoyé"  # i18n: ok
STATUS_MANUAL = "envoyé (manuel)"  # i18n: ok
STATUS_ERROR = "erreur"  # i18n: ok
STATUS_MISSED = "manqué"  # i18n: ok

#: tolérance minimale de retard (la boucle tourne toutes les 30 s)
MIN_GRACE = timedelta(minutes=2)


class SchedulerModule(Module):
    name = "scheduler"
    group = "Contenu"
    nav_order = 0
    title = lazy_gettext("Messages programmés")
    description = lazy_gettext(
        "Annonces texte ou embed envoyées à date fixe ou en récurrence, rédigées depuis le web.")
    icon = "⏰"
    glyph = "clock"
    home_action = (lazy_gettext("Programmer un message"), "/modules/scheduler/new")
    enabled_by_default = False
    default_config = {"catch_up_minutes": 60, "default_channel_id": instance_id("SCHEDULER_CHANNEL")}
    schema = SCHEMA

    def __init__(self, core):
        super().__init__(core)
        self._lock: asyncio.Lock | None = None

    # --- accès ----------------------------------------------------------------------------
    @property
    def repo(self) -> Repo:
        return Repo(self.core.db)

    @property
    def tz(self):
        return logic.as_tz(self.core.settings.timezone)

    @property
    def lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    @staticmethod
    def now() -> datetime:
        return datetime.now(logic.UTC)

    def next_run_iso(self, msg: dict[str, Any], after: datetime | None = None) -> str | None:
        if not msg.get("enabled"):
            return None
        return logic.to_iso(logic.compute_next_run(msg, after or self.now(), self.tz))

    # --- points d'extension ---------------------------------------------------------------
    def cog(self):
        from .cog import SchedulerCog

        return SchedulerCog(self)

    # --- accueil du tableau de bord ---------------------------------------------------------------
    async def home_tasks(self) -> list[HomeTask]:
        runs = {r["message_id"]: r["ts"] for r in await self.core.db.fetchall(
            "SELECT message_id, MAX(ts) AS ts FROM scheduler_runs GROUP BY message_id")}
        out = []
        for m in await self.repo.list():
            status, _sep, error = str(m["last_status"] or "").partition(" : ")
            if status not in (STATUS_ERROR, STATUS_MISSED):
                continue
            ran = logic.parse_utc(runs.get(m["id"]))
            # Un envoi unique est coupé après son échec : il reste signalé une semaine. Un envoi récurrent coupé est voulu.
            if not m["enabled"] and (m["schedule_type"] != "once" or ran is None or self.now() - ran > timedelta(days=7)):
                continue
            title = (_("Un message programmé n'est pas parti") if status == STATUS_ERROR
                     else _("Un message programmé a manqué son heure"))
            out.append(HomeTask(title, _("« %(name)s » : %(error)s", name=m["title"] or _("Sans titre"),
                                         error=error or status_label(status)),
                                href=f"/modules/scheduler/{m['id']}/edit", action=_("Corriger l'envoi"), level="bad"))
        return out

    async def home_events(self) -> list[HomeEvent]:
        out = []
        for m in await self.repo.list():
            when = logic.parse_utc(m["next_run_utc"])
            if m["enabled"] and when is not None:
                channel = self.core.channel(m["channel_id"])
                out.append(HomeEvent(when, m["title"] or _("Sans titre"), _("Message programmé"),
                                     f"#{channel.name}" if channel is not None else "",
                                     f"/modules/scheduler/{m['id']}/edit"))
        return out

    def router(self):
        from .web import build_router

        return build_router(self)

    # --- envoi -------------------------------------------------------------------------------
    async def deliver(self, msg: dict[str, Any]) -> None:
        """Envoie le message dans son salon ; lève une exception en cas d'échec."""
        channel = self.core.channel(msg["channel_id"])
        if channel is None and self.core.bot is not None:
            try:
                channel = await self.core.bot.fetch_channel(int(msg["channel_id"]))
            except discord.HTTPException:
                channel = None
        if channel is None:
            with self.server_locale():
                raise RuntimeError(_("salon introuvable"))
        content, embed, allowed = logic.build_payload(msg)
        await channel.send(content=content, embed=embed, allowed_mentions=allowed)

    async def _log(self, msg: dict[str, Any], status: str, error: str = "") -> None:
        color = discord.Color.green() if status.startswith(STATUS_SENT) else (
            discord.Color.orange() if status == STATUS_MISSED else discord.Color.red()
        )
        with self.server_locale():
            embed = discord.Embed(title=_("⏰ Message programmé : %(status)s", status=status_label(status)), color=color)
            embed.add_field(name=_("Message"), value=(msg.get("title") or f"#{msg['id']}")[:1024])
            embed.add_field(name=_("Salon"), value=f"<#{msg['channel_id']}>")
            if error:
                embed.add_field(name=_("Détail"), value=error[:1024], inline=False)
        await self.core.emit_log(embed, "scheduler")

    async def send_now(self, message_id: int) -> tuple[bool, str]:
        """Envoi immédiat depuis le web (le calendrier n'est pas modifié). Renvoie (succès, message)."""
        if not self.core.connected:
            return False, _("Le bot est hors ligne : envoi impossible.")
        if not await self.is_enabled():
            return False, _("Le module est désactivé : activez-le pour envoyer des messages.")
        msg = await self.repo.get(message_id)
        if not msg:
            return False, _("Message introuvable.")
        ts = logic.to_iso(self.now())
        async with self.lock:
            try:
                await self.deliver(msg)
            except Exception as exc:  # noqa: BLE001
                with self.server_locale():
                    error = _error_text(exc)
                await self.repo.set_last(message_id, ts, f"{STATUS_ERROR} : {error}")
                await self.repo.record_run(message_id, ts, STATUS_ERROR, error)
                await self._log(msg, STATUS_ERROR, error)
                return False, _("Échec de l'envoi : %(error)s", error=error)
            await self.repo.set_last(message_id, ts, STATUS_MANUAL)
            await self.repo.record_run(message_id, ts, STATUS_MANUAL)
            await self._log(msg, STATUS_MANUAL)
        return True, _("« %(title)s » envoyé.", title=msg["title"])

    async def tick(self, now: datetime | None = None) -> int:
        """Un passage de la boucle : traite les messages dus. Renvoie le nombre de messages traités.

        Ne lève jamais d'exception. Hors ligne ou module inactif : rien ne bouge (rattrapage au retour,
        dans la limite de catch_up_minutes ; au-delà, l'échéance est marquée « manqué » et on passe à la suivante).
        """
        try:
            if not self.core.connected or not await self.is_enabled():
                return 0
            now = now or self.now()
            cfg = await self.get_config()
            try:
                grace = max(timedelta(minutes=int(cfg.get("catch_up_minutes") or 0)), MIN_GRACE)
            except (TypeError, ValueError):
                grace = timedelta(minutes=60)
            async with self.lock:
                due = await self.repo.due(logic.to_iso(now))
                for msg in due:
                    try:
                        await self._process(msg, now, grace)
                    except Exception:
                        log.exception("scheduler : message %s", msg.get("id"))
                return len(due)
        except Exception:
            log.exception("scheduler : tick")
            return 0

    async def _process(self, msg: dict[str, Any], now: datetime, grace: timedelta) -> None:
        scheduled = logic.parse_utc(msg["next_run_utc"])
        ts = logic.to_iso(now)
        last_run = None
        if scheduled is not None and now - scheduled > grace:
            with self.server_locale():
                status, error = STATUS_MISSED, _("échéance du %(date)s dépassée", date=logic.format_local(scheduled, self.tz))
        else:
            try:
                await self.deliver(msg)
                status, error, last_run = STATUS_SENT, "", ts
            except Exception as exc:  # noqa: BLE001
                with self.server_locale():
                    status, error, last_run = STATUS_ERROR, _error_text(exc), ts
        # Échéance suivante calculée à partir de maintenant : jamais de rafale de rattrapage
        nxt = logic.compute_next_run(msg, now, self.tz)
        enabled = msg["schedule_type"] != "once" and nxt is not None
        await self.repo.after_run(
            msg["id"], next_run_utc=logic.to_iso(nxt) if enabled else None, enabled=enabled,
            last_run_utc=last_run, last_status=f"{status} : {error}" if error else status,
        )
        await self.repo.record_run(msg["id"], ts, status, error)
        await self._log(msg, status, error)


_STATUS_LABELS = {
    STATUS_SENT: lazy_gettext("envoyé"),
    STATUS_MANUAL: lazy_gettext("envoyé (manuel)"),
    STATUS_ERROR: lazy_gettext("erreur"),
    STATUS_MISSED: lazy_gettext("manqué"),
}


def status_label(status: str | None) -> str:
    """Statut enregistré (``envoyé``, ``erreur : détail``… valeurs stockées en base) dans la langue courante."""
    head, sep, tail = (status or "").partition(" : ")
    label = _STATUS_LABELS.get(head)
    return (str(label) if label is not None else head) + sep + tail


def _error_text(exc: Exception) -> str:
    if isinstance(exc, discord.Forbidden):
        return _("permissions insuffisantes dans le salon")
    if isinstance(exc, discord.HTTPException):
        return _("erreur Discord %(status)s : %(text)s", status=exc.status, text=exc.text)[:300]
    return str(exc)[:300] or exc.__class__.__name__


MODULE = SchedulerModule
