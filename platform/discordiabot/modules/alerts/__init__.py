"""Module « Alertes Twitch / YouTube / RSS » : annonce les nouvelles vidéos, lives et articles."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

import discord

from discordiabot import i18n
from discordiabot.i18n import _, lazy_gettext, ngettext
from discordiabot.home import HomeTask
from discordiabot.modules.base import Module

from . import logic
from .fetch import YOUTUBE_COOKIES, FetchError, Http, TwitchClient
from .repo import SCHEMA, Repo

log = logging.getLogger("discordiabot.alerts")

STATUS_POSTED = logic.STATUS_POSTED
STATUS_TEST = logic.STATUS_TEST
STATUS_ERROR = logic.STATUS_ERROR
STATUS_ENDED = logic.STATUS_ENDED
#: nombre d'échecs consécutifs avant de signaler l'erreur dans les logs
ERROR_THRESHOLD = 3


class AlertsModule(Module):
    name = "alerts"
    group = "Contenu"
    nav_order = 2
    title = lazy_gettext("Alertes Twitch / YouTube / RSS")
    description = lazy_gettext("Annonce automatiquement les nouvelles vidéos YouTube, les lives Twitch et les articles de flux RSS.")
    icon = "📡"
    glyph = "bell"
    enabled_by_default = False
    default_config = {
        "interval_minutes": logic.DEFAULT_INTERVAL,
        "twitch_client_id": "",
        "twitch_client_secret": "",
    }
    schema = SCHEMA

    def __init__(self, core):
        super().__init__(core)
        self._lock: asyncio.Lock | None = None
        self.http = Http()
        self.twitch = TwitchClient(self.http)
        self._last_pass: datetime | None = None

    # --- accès ----------------------------------------------------------------------------
    @property
    def repo(self) -> Repo:
        return Repo(self.core.db)

    @property
    def lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    @staticmethod
    def now() -> datetime:
        return logic.now_utc()

    def cog(self):
        from .cog import AlertsCog

        return AlertsCog(self)

    # --- accueil du tableau de bord ---------------------------------------------------------------
    async def home_tasks(self) -> list[HomeTask]:
        out = []
        for feed in await self.repo.list_enabled():
            errors, name = int(feed["error_count"] or 0), feed["name"] or feed["source"]
            if errors >= ERROR_THRESHOLD:
                title = _("Le flux « %(name)s » ne répond plus", name=name)
                detail = ngettext("%(n)s échec de suite.", "%(n)s échecs de suite.", errors)
                if feed["last_check"]:
                    detail += " " + _("Dernier essai %(ago)s.", ago=i18n.format_ago(feed["last_check"]))
            elif feed["last_error"] and not errors:  # réglage manquant, sans essai réseau
                title, detail = _("Le flux « %(name)s » n'est pas suivi", name=name), feed["last_error"]
            else:
                continue
            out.append(HomeTask(title, detail, f"/modules/alerts/{feed['id']}/edit", _("Vérifier le flux"), "warn"))
        return out

    def router(self):
        from .web import build_router

        return build_router(self)

    async def close(self) -> None:
        await self.http.close()

    async def twitch_credentials(self) -> tuple[str, str] | None:
        cfg = await self.get_config()
        cid, secret = (cfg.get("twitch_client_id") or "").strip(), (cfg.get("twitch_client_secret") or "").strip()
        return (cid, secret) if cid and secret else None

    # --- récupération des flux --------------------------------------------------------------
    async def resolve_youtube(self, value: str, kind: str) -> str:
        """@nom ou URL /c/… → identifiant UC… (lit la page de la chaîne). Lève FetchError."""
        if kind == "id":
            return value
        url = logic.handle_url(value) if kind == "handle" else value
        page = await self.http.get_bytes(url, cookies=YOUTUBE_COOKIES)
        channel_id = logic.resolve_youtube_handle(page.decode("utf-8", "replace"))
        if not channel_id:
            raise FetchError(_("identifiant de chaîne introuvable dans la page YouTube"))
        return channel_id

    async def fetch_items(self, feed: dict[str, Any]) -> list[dict[str, Any]]:
        """Éléments actuels d'un flux YouTube ou RSS (du plus récent au plus ancien). Lève FetchError."""
        if feed["type"] == "youtube":
            data = await self.http.get_bytes(logic.youtube_feed_url(feed["source"]))
            parse = logic.parse_youtube_feed
        else:
            data = await self.http.get_bytes(feed["source"])
            parse = logic.parse_rss
        try:
            return parse(data)
        except ValueError as exc:
            raise FetchError(str(exc)) from exc

    async def fetch_twitch(self, logins: list[str]) -> dict[str, dict[str, Any]]:
        creds = await self.twitch_credentials()
        if not creds:
            raise FetchError(_("identifiants Twitch manquants (voir les réglages)"))
        return await self.twitch.streams(creds[0], creds[1], logins)

    async def is_short(self, item: dict[str, Any]) -> bool:
        """Vrai si la vidéo est un Short : lien /shorts/ ou youtube.com/shorts/<id> qui répond 200."""
        if item.get("is_short"):
            return True
        status = await self.http.head_status(logic.shorts_url(item["id"]), cookies=YOUTUBE_COOKIES)
        return status == 200

    async def fetch_preview(self, feed: dict[str, Any], limit: int = 3) -> list[dict[str, Any]]:
        """Bouton « Tester » : derniers éléments trouvés (rien n'est publié ni marqué vu)."""
        if feed["type"] == "twitch":
            stream = (await self.fetch_twitch([feed["source"]])).get(feed["source"].lower())
            return [stream] if stream else []
        items = await self.fetch_items(feed)
        items.sort(key=lambda it: it.get("published") or datetime.min.replace(tzinfo=logic.UTC), reverse=True)
        return items[:limit]

    # --- publication -------------------------------------------------------------------------
    async def _channel(self, channel_id: str):
        channel = self.core.channel(channel_id)
        if channel is None and self.core.bot is not None:
            try:
                channel = await self.core.bot.fetch_channel(int(channel_id))
            except (discord.HTTPException, ValueError):
                channel = None
        if channel is None:
            raise RuntimeError(_("salon introuvable"))
        return channel

    async def post(self, feed: dict[str, Any], item: dict[str, Any], status: str = STATUS_POSTED):
        """Publie l'élément, l'inscrit à l'historique et dans les logs. Renvoie le message ou None (échec)."""
        ts = logic.to_iso(self.now())
        try:
            channel = await self._channel(feed["channel_id"])
            with self.server_locale():  # message publié : langue du serveur
                content, embed, allowed = logic.render_alert(feed, item)
            msg = await channel.send(content=content, embed=embed, allowed_mentions=allowed)
        except Exception as exc:  # noqa: BLE001
            error = _error_text(exc)
            await self.repo.record_post(feed, ts, item, STATUS_ERROR, error)
            await self._log_post(feed, item, STATUS_ERROR, error)
            return None
        await self.repo.record_post(feed, ts, item, status)
        await self._log_post(feed, item, status)
        return msg

    async def _log_post(self, feed: dict[str, Any], item: dict[str, Any], status: str, error: str = "") -> None:
        ok = status != STATUS_ERROR
        with self.server_locale():
            embed = discord.Embed(
                title=_("📡 Alerte %(type)s : %(status)s", type=logic.TYPES.get(feed["type"], ""),
                        status=logic.status_label(status)),
                color=logic.COLORS.get(feed["type"], 0x5865F2) if ok else discord.Color.red(),
            )
            embed.add_field(name=_("Abonnement"), value=(feed.get("name") or feed.get("source") or "?")[:1024])
            embed.add_field(name=_("Salon"), value=f"<#{feed['channel_id']}>")
            title = item.get("title") or "?"
            embed.add_field(name=_("Élément"), value=(f"[{title}]({item['url']})" if item.get("url") else title)[:1024],
                            inline=False)
            if error:
                embed.add_field(name=_("Détail"), value=error[:1024], inline=False)
        await self.core.emit_log(embed, "alerts")

    async def _fail(self, feed: dict[str, Any], ts: str, error: str) -> None:
        count = await self.repo.mark_error(feed["id"], ts, error)
        if count == ERROR_THRESHOLD:
            with self.server_locale():
                embed = discord.Embed(title=_("📡 Alerte en échec"), color=discord.Color.red(),
                                      description=_("%(n)s contrôles consécutifs ont échoué.", n=ERROR_THRESHOLD))
                embed.add_field(name=_("Abonnement"), value=f"{feed.get('name') or feed['source']} ({logic.TYPES.get(feed['type'], '')})"[:1024])
                embed.add_field(name=_("Erreur"), value=error[:1024], inline=False)
            await self.core.emit_log(embed, "alerts")

    async def publish_latest(self, feed_id: int) -> tuple[bool, str]:
        """Bouton « Publier le dernier élément » (test d'affichage sur Discord)."""
        if not self.core.connected:
            return False, _("Le bot est hors ligne : publication impossible.")
        if not await self.is_enabled():
            return False, _("Le module est désactivé : activez-le pour publier.")
        feed = await self.repo.get(feed_id)
        if not feed:
            return False, _("Abonnement introuvable.")
        try:
            items = await self.fetch_preview(feed, limit=1)
        except FetchError as exc:
            return False, _("Récupération impossible : %(err)s", err=exc)
        if not items:
            if feed["type"] == "twitch":
                return False, _("La chaîne n'est pas en live : rien à publier.")
            return False, _("Le flux ne contient aucun élément.")
        item = items[0]
        msg = await self.post(feed, item, STATUS_TEST)
        if msg is None:
            return False, _("Échec de la publication (voir l'historique).")
        await self.repo.mark_seen(feed["id"], [item["id"]], logic.to_iso(self.now()))
        if feed["type"] == "twitch":
            await self.repo.set_fields(feed["id"], live_stream_id=item["id"], live_title=item["title"],
                                       live_message_id=str(getattr(msg, "id", "") or "") or None,
                                       live_channel_id=feed["channel_id"])
        return True, _("« %(title)s » publié.", title=item["title"])

    # --- boucle ------------------------------------------------------------------------------
    async def tick(self, now: datetime | None = None, force: bool = False) -> int:
        """Passage de la boucle (appelée chaque minute) : contrôle tous les flux si l'intervalle est écoulé.

        Renvoie le nombre de publications. Ne lève jamais d'exception."""
        try:
            if not self.core.connected or not await self.is_enabled():
                return 0
            now = now or self.now()
            cfg = await self.get_config()
            interval, _err = logic.validate_interval(cfg.get("interval_minutes"))
            interval = interval or logic.DEFAULT_INTERVAL
            if not force and self._last_pass and now - self._last_pass < timedelta(minutes=interval) - timedelta(seconds=5):
                return 0
            self._last_pass = now
            async with self.lock:
                return await self.check_all(now)
        except Exception:
            log.exception("alerts : tick")
            return 0

    async def check_all(self, now: datetime) -> int:
        feeds = await self.repo.list_enabled()
        posted = 0
        twitch = [f for f in feeds if f["type"] == "twitch"]
        if twitch:
            posted += await self._check_twitch(twitch, now)
        for feed in feeds:
            if feed["type"] == "twitch":
                continue
            try:
                posted += await self.check_feed(feed, now)
            except Exception as exc:  # noqa: BLE001
                log.exception("alerts : flux %s", feed.get("id"))
                await self._fail(feed, logic.to_iso(now), _error_text(exc))
        return posted

    async def check_feed(self, feed: dict[str, Any], now: datetime) -> int:
        """Contrôle un flux YouTube ou RSS ; publie les éléments non vus. Renvoie le nombre de publications."""
        ts = logic.to_iso(now)
        try:
            items = await self.fetch_items(feed)
        except FetchError as exc:
            await self._fail(feed, ts, str(exc))
            return 0
        ids = [it["id"] for it in items]
        if not feed["initialized"]:
            # premier contrôle : tout l'existant est marqué vu, rien n'est publié (pas de rafale)
            await self.repo.mark_seen(feed["id"], ids, ts)
            newest = logic.latest_item(items)
            await self.repo.set_fields(feed["id"], initialized=1,
                                       last_item_id=newest["id"] if newest else feed["last_item_id"])
            await self.repo.mark_ok(feed["id"], ts)
            return 0
        seen = await self.repo.seen_ids(feed["id"], ids)
        max_age = logic.YOUTUBE_MAX_AGE if feed["type"] == "youtube" else None
        new = logic.select_new_items(items, seen, now, max_age=max_age, limit=logic.MAX_PER_PASS)
        posted = 0
        for item in new:
            if feed["type"] == "youtube" and feed["ignore_shorts"] and await self.is_short(item):
                continue
            # marqué vu avant l'envoi : un élément n'est jamais republié, même après un échec
            await self.repo.mark_seen(feed["id"], [item["id"]], ts)
            if await self.post(feed, item):
                posted += 1
        await self.repo.mark_seen(feed["id"], [i for i in ids if i not in seen], ts)
        if new:
            await self.repo.set_fields(feed["id"], last_item_id=new[-1]["id"], last_seen=ts)
        await self.repo.mark_ok(feed["id"], ts)
        return posted

    async def _check_twitch(self, feeds: list[dict[str, Any]], now: datetime) -> int:
        ts = logic.to_iso(now)
        if not await self.twitch_credentials():
            for f in feeds:
                await self.repo.set_fields(f["id"], last_check=ts,
                                       last_error=_("identifiants Twitch manquants (voir les réglages)"))
            return 0
        try:
            streams = await self.fetch_twitch([f["source"] for f in feeds])
        except FetchError as exc:
            for f in feeds:
                await self._fail(f, ts, str(exc))
            return 0
        posted = 0
        for f in feeds:
            try:
                posted += await self.check_twitch_feed(f, streams.get(f["source"].lower()), now)
            except Exception as exc:  # noqa: BLE001
                log.exception("alerts : twitch %s", f.get("id"))
                await self._fail(f, ts, _error_text(exc))
        return posted

    async def check_twitch_feed(self, feed: dict[str, Any], stream: dict[str, Any] | None, now: datetime) -> int:
        """Passage hors ligne → en ligne : un seul message par live (id du stream). Fin du live : message modifié."""
        ts = logic.to_iso(now)
        posted = 0
        if stream:
            sid = stream["id"]
            if feed["live_stream_id"] != sid:
                already = sid in await self.repo.seen_ids(feed["id"], [sid])
                fields: dict[str, Any] = {"live_stream_id": sid, "live_title": stream["title"],
                                          "last_item_id": sid, "last_seen": ts}
                if not already and feed["initialized"]:
                    await self.repo.mark_seen(feed["id"], [sid], ts)
                    msg = await self.post(feed, stream)
                    if msg is not None:
                        posted = 1
                        fields.update(live_message_id=str(getattr(msg, "id", "") or "") or None,
                                      live_channel_id=feed["channel_id"])
                else:
                    await self.repo.mark_seen(feed["id"], [sid], ts)
                await self.repo.set_fields(feed["id"], **fields)
        elif feed["live_stream_id"]:
            if feed["edit_on_end"] and feed["live_message_id"]:
                await self._edit_ended(feed)
            await self.repo.set_fields(feed["id"], live_stream_id=None, live_message_id=None,
                                       live_channel_id=None, live_title=None)
        if not feed["initialized"]:
            await self.repo.set_fields(feed["id"], initialized=1)
        await self.repo.mark_ok(feed["id"], ts)
        return posted

    async def _edit_ended(self, feed: dict[str, Any]) -> None:
        try:
            channel = await self._channel(feed["live_channel_id"] or feed["channel_id"])
            with self.server_locale():
                content, embed = logic.render_live_ended(feed, feed.get("live_title"))
            message = channel.get_partial_message(int(feed["live_message_id"]))
            await message.edit(content=content, embed=embed, allowed_mentions=discord.AllowedMentions.none())
            await self.repo.record_post(feed, logic.to_iso(self.now()),
                                        {"id": feed["live_stream_id"], "title": feed.get("live_title") or ""},
                                        STATUS_ENDED)
        except Exception as exc:  # noqa: BLE001 — message supprimé, droits… : sans conséquence
            log.info("alerts : modification du message de fin de live impossible : %s", exc)


def _error_text(exc: BaseException) -> str:
    if isinstance(exc, discord.Forbidden):
        return _("permissions insuffisantes dans le salon")
    if isinstance(exc, discord.HTTPException):
        return _("erreur Discord %(status)s : %(text)s", status=exc.status, text=exc.text)[:300]
    return str(exc)[:300] or exc.__class__.__name__


MODULE = AlertsModule
