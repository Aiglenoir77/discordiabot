"""Classe du module Musique & radios : un lecteur par serveur partagé par les radios, les liens libres et la
bibliothèque (file d'attente), métadonnées ICY, départ automatique et mode 24/7."""
from __future__ import annotations

import asyncio
import functools
import logging
import random
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import discord
from discord.ext import commands
from fastapi import APIRouter

from discordiabot.i18n import _, lazy_gettext, ngettext
from discordiabot.modules.base import Module

from . import icy, library, logic, netguard
from .repo import SCHEMA, MusicRepo
from .sources import RadioSource, Source, SourceError, Track, build_sources

log = logging.getLogger("discordiabot.music")

FFMPEG_BEFORE = "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5"
FFMPEG_OPTIONS = "-vn"
MAX_RETRIES = 3
STABLE_AFTER = 60.0      # s de lecture sans coupure avant de remettre le compteur d'essais à zéro
TICK_INTERVAL = 20.0     # s entre deux vérifications du salon vide
CONNECT_TIMEOUT = 20.0
FFMPEG_MISSING = lazy_gettext("ffmpeg n'est pas installé sur la machine : la musique ne peut pas être jouée.")
OPUS_MISSING = lazy_gettext("La bibliothèque audio Opus (libopus) n'est pas installée sur la machine : "
                            "la musique ne peut pas être jouée.")
DISABLED = lazy_gettext("Le module Musique & radios est désactivé.")


class MusicError(Exception):
    """Erreur affichable telle quelle (Discord ou web)."""


@dataclass
class PlayerState:
    track: Track
    channel_id: int
    channel_name: str
    volume: int
    started_at: datetime
    mode: str = "radio"              # radio (flux en direct) | queue (bibliothèque)
    started_by_id: int | None = None
    started_by_name: str = ""        # vide : lancée depuis le tableau de bord
    title: str | None = None
    paused: bool = False
    retries: int = 0
    last_start: float = field(default_factory=time.monotonic)


def humans(channel: Any) -> list[Any]:
    return [m for m in (getattr(channel, "members", None) or []) if not getattr(m, "bot", False)]


def log_embed(title: str, description: str, color: discord.Color) -> discord.Embed:
    embed = discord.Embed(title=title, description=description, color=color)
    embed.set_footer(text=_("Musique & radios"))
    return embed


def check_audio_stack() -> str | None:
    """Message d'erreur si ffmpeg ou libopus manquent, sinon None."""
    if shutil.which("ffmpeg") is None:
        return str(FFMPEG_MISSING)
    if not discord.opus.is_loaded():
        try:
            discord.opus._load_default()
        except Exception:
            pass
        if not discord.opus.is_loaded():
            return str(OPUS_MISSING)
    return None


def default_audio_factory(track: Track, volume: int) -> discord.AudioSource:
    problem = check_audio_stack()
    if problem:
        raise MusicError(problem)
    before = FFMPEG_BEFORE if track.is_live else None
    try:
        raw = discord.FFmpegPCMAudio(track.url_flux, before_options=before, options=FFMPEG_OPTIONS)
    except discord.ClientException as exc:  # exécutable introuvable entre-temps
        raise MusicError(str(FFMPEG_MISSING)) from exc
    return discord.PCMVolumeTransformer(raw, volume=logic.clamp_volume(volume) / 100)


def _member_locale(fn):
    """Exécute la commande dans la langue du membre (réponses éphémères)."""
    @functools.wraps(fn)
    async def wrapper(self, interaction, *args, **kwargs):
        with self.member_locale(interaction):
            return await fn(self, interaction, *args, **kwargs)
    return wrapper


class MusicModule(Module):
    name = "music"
    bot_permissions = ("connect", "speak")
    group = "Vocal & support"  # i18n: ok (nom de groupe interne)
    nav_order = 1
    title = lazy_gettext("Musique & radios")
    description = lazy_gettext(
        "Radios, liens de flux et bibliothèque musicale dans un salon vocal, avec file d'attente et mode 24/7.")
    icon = "🎵"
    glyph = "music"
    enabled_by_default = False
    default_config: dict[str, Any] = {
        "dj_role_id": "",            # rôle DJ (optionnel) : peut toujours arrêter/changer
        "dj_only": False,            # seuls le rôle DJ et les modérateurs peuvent lancer la lecture
        "free_urls": "dj",           # liens libres : all | dj (DJ + modérateurs) | mods
        "leave_after": 2,            # minutes de salon vide avant de partir
        "default_volume": 20,        # % (les radios sont masterisées fort : 20 % est confortable)
        "always_on": False,          # mode 24/7
        "always_on_channel_id": "",
        "always_on_station_id": "",
        "announce_channel_id": "",   # salon d'annonce des changements (optionnel)
        "icy_enabled": True,         # lire le titre en cours (métadonnées ICY)
        "icy_interval": 30,          # s entre deux lectures du titre
        "max_upload_mb": 50,         # taille maximale d'un fichier envoyé
    }
    schema = SCHEMA

    def __init__(self, core):
        super().__init__(core)
        self.state: PlayerState | None = None
        self.vc: Any = None
        self.queue = logic.Queue()
        self.rng = random.Random()
        self.tracker = logic.EmptyTracker()
        self.audio_factory: Callable[[Track, int], Any] = default_audio_factory
        self.title_fetcher = icy.fetch_title
        self.url_resolver = netguard.resolve_stream
        self._gen = 0
        self._lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._icy_task: asyncio.Task | None = None
        self._tick_task: asyncio.Task | None = None
        self._items_registered = False

    # Toujours suivre core.db (la base peut être remplacée, ex. tests web).
    @property
    def repo(self) -> MusicRepo:
        return MusicRepo(self.core.db)

    @property
    def music_dir(self) -> Path:
        return Path(self.core.settings.db_path).parent / "music"

    @property
    def cover_dir(self) -> Path:
        return self.music_dir / "covers"

    @property
    def sources(self) -> dict[str, Source]:
        return build_sources(self.repo.find, self.repo.find_track, self.music_dir,
                             lambda url: self.url_resolver(url))

    # --- points d'extension ------------------------------------------------------------------
    def cog(self) -> commands.Cog | None:
        from .cog import MusicCog

        return MusicCog(self)

    def router(self) -> APIRouter | None:
        from .web import build_router

        return build_router(self)

    async def setup(self) -> None:
        try:
            self.music_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            log.warning("Dossier %s non créé", self.music_dir)
        row = await self.core.db.get_module_row(self.name)
        stored = (row or {}).get("config") or {}
        if not stored.get("stations_seeded"):
            if await self.repo.count() == 0:
                await self.repo.seed_defaults()
            await self.set_config({**await self.get_config(), "stations_seeded": True})

    async def on_ready(self) -> None:
        bot = self.core.bot
        if bot is not None and not self._items_registered:
            from .views import ControlButton, StationSelect

            bot.add_dynamic_items(ControlButton, StationSelect)
            self._items_registered = True
        if self._tick_task is None or self._tick_task.done():
            self._tick_task = asyncio.create_task(self._tick_loop())
        try:
            if await self.is_enabled():
                await self.start_always_on()
        except Exception:
            log.exception("Démarrage du mode 24/7")

    # --- état -----------------------------------------------------------------------------------
    def _channel(self) -> Any:
        vc = self.vc
        return getattr(vc, "channel", None) if vc is not None else None

    def listeners(self) -> list[Any]:
        return humans(self._channel())

    def is_connected(self) -> bool:
        vc = self.vc
        try:
            return vc is not None and bool(vc.is_connected())
        except Exception:
            return False

    @staticmethod
    def _track_dict(t: Track) -> dict[str, Any]:
        return {"title": t.title, "artist": t.artist or "", "album": t.album or "", "track_id": t.track_id,
                "duration": library.format_length(t.duration) if t.duration else "", "label": t.label}

    def state_dict(self) -> dict[str, Any]:
        st = self.state
        q = self.queue
        queue = {"items": [dict(self._track_dict(t), pos=i, current=(i == q.index)) for i, t in enumerate(q.items)],
                 "index": q.index, "loop": q.loop, "loop_label": str(logic.LOOP_LABELS[q.loop])}
        if st is None:
            return {"playing": False, "queue": queue}
        ch = self._channel()
        return {
            "playing": True, "mode": st.mode, "paused": st.paused, "station": st.track.label,
            "station_id": st.track.station_id, "track": self._track_dict(st.track),
            "category": st.track.category or "", "source": st.track.source, "title": st.title or "",
            "artwork": st.track.artwork or "",
            "channel_id": str(st.channel_id), "channel": getattr(ch, "name", st.channel_name),
            "listeners": [getattr(m, "display_name", str(m)) for m in humans(ch)],
            "volume": st.volume, "since": st.started_at.isoformat(),
            "since_text": logic.format_duration((datetime.now(timezone.utc) - st.started_at).total_seconds()),
            "started_by": st.started_by_name or _("tableau de bord"), "retries": st.retries, "queue": queue,
            "voice": self._voice_debug(),
        }

    def _voice_debug(self) -> dict[str, Any]:
        """État vocal réel du bot (diagnostic : muet serveur, casque coupé, lecture, chiffrement DAVE)."""
        out: dict[str, Any] = {}
        try:
            vc = self.vc
            guild = getattr(vc, "guild", None)
            vs = getattr(getattr(guild, "me", None), "voice", None)
            if vs is not None:
                out.update(self_mute=vs.self_mute, self_deaf=vs.self_deaf, mute=vs.mute, deaf=vs.deaf,
                           suppress=vs.suppress)
            if vc is not None:
                out["is_playing"] = bool(vc.is_playing())
                conn = getattr(vc, "_connection", None)
                if conn is not None:
                    out["dave_protocol_version"] = getattr(conn, "dave_protocol_version", None)
                    out["dave_ready"] = bool(getattr(conn, "can_encrypt", False)) if hasattr(conn, "can_encrypt") else None
                    out["mode"] = getattr(conn, "mode", None)
                    ds = getattr(conn, "dave_session", None)
                    if ds is not None:
                        out["dave_status"] = str(ds.status)
                        out["dave_session_ready"] = bool(ds.ready)
                        out["dave_epoch"] = ds.epoch
                        try:
                            out["dave_users"] = [str(u) for u in ds.get_user_ids()]
                        except Exception as exc:
                            out["dave_users"] = repr(exc)
                        try:
                            out["dave_encryption"] = str(ds.get_encryption_stats())
                        except Exception as exc:
                            out["dave_encryption"] = repr(exc)
                    out["dave_pending"] = dict(getattr(conn, "dave_pending_transitions", {}) or {})
        except Exception as exc:  # diagnostic uniquement
            out["error"] = repr(exc)
        return out

    # --- permissions ----------------------------------------------------------------------------
    @staticmethod
    def _role_ids(member: Any) -> list[int]:
        return [r.id for r in (getattr(member, "roles", None) or [])]

    async def check_start(self, member: Any) -> str | None:
        cfg = await self.get_config()
        if not logic.can_start(self._role_ids(member), getattr(member, "guild_permissions", None), cfg):
            return _("Seuls le rôle DJ et les modérateurs peuvent lancer la musique.")
        return None

    async def check_url(self, member: Any) -> str | None:
        cfg = await self.get_config()
        if not logic.can_use_url(self._role_ids(member), getattr(member, "guild_permissions", None), cfg):
            who = str(logic.FREE_URL_MODES.get(cfg.get("free_urls") or "dj", "")).lower()
            return _("Les liens de flux libres sont réservés (%(who)s).", who=who)
        return None

    async def check_control(self, member: Any) -> str | None:
        """None si le membre peut arrêter / changer / régler la session en cours."""
        cfg = await self.get_config()
        st = self.state
        others = [m for m in self.listeners() if m.id != getattr(member, "id", None)]
        ok = logic.can_control(getattr(member, "id", None), self._role_ids(member),
                               getattr(member, "guild_permissions", None), cfg,
                               st.started_by_id if st else None, len(others))
        if ok:
            return None
        if not logic.can_start(self._role_ids(member), getattr(member, "guild_permissions", None), cfg):
            return _("Seuls le rôle DJ et les modérateurs peuvent piloter la musique.")
        return _("D'autres membres écoutent : seuls la personne qui a lancé la lecture, le rôle DJ "
                 "et les modérateurs peuvent la modifier.")

    # --- résolution -----------------------------------------------------------------------------
    async def resolve(self, query: str, source: str = "radio") -> Track:
        src = self.sources.get(source)
        if src is None:
            raise MusicError(_("Source inconnue : %(source)s", source=source))
        try:
            return await src.resolve(query)
        except SourceError as exc:
            raise MusicError(str(exc)) from None

    async def resolve_library(self, query: str) -> tuple[list[Track], str]:
        """« t:id », « p:id » ou un titre : renvoie (pistes, libellé)."""
        ref = logic.parse_library_ref(query)
        src = self.sources["file"]
        if ref and ref[0] == "playlist":
            pl = await self.repo.get_playlist(ref[1])
            if pl is None:
                raise MusicError(_("Liste de lecture introuvable."))
            tracks = []
            for row in await self.repo.playlist_tracks(pl["id"]):
                try:
                    tracks.append(src.track_from_row(row))
                except SourceError:
                    log.warning("Titre %s ignoré (fichier manquant)", row.get("id"))
            if not tracks:
                raise MusicError(_("La liste « %(name)s » est vide.", name=pl["name"]))
            return tracks, _("la liste « %(name)s »", name=pl["name"])
        track = await self.resolve(query, "file")
        return [track], f"**{track.label}**"

    # --- lecture --------------------------------------------------------------------------------
    async def _connect(self, channel: Any) -> Any:
        guild = getattr(channel, "guild", None)
        vc = self.vc if self.is_connected() else getattr(guild, "voice_client", None)
        try:
            if vc is not None and vc.is_connected():
                if getattr(vc.channel, "id", None) != channel.id:
                    await vc.move_to(channel)
                return vc
            return await channel.connect(timeout=CONNECT_TIMEOUT, self_deaf=True)
        except discord.Forbidden:
            raise MusicError(_("Permission refusée : le bot doit pouvoir rejoindre et parler dans ce salon.")) from None
        except (asyncio.TimeoutError, TimeoutError):
            raise MusicError(_("Connexion au salon vocal impossible (délai dépassé).")) from None
        except discord.ClientException as exc:
            raise MusicError(_("Connexion au salon vocal impossible : %(err)s", err=exc)) from None

    def _start_audio(self, vc: Any, track: Track, volume: int) -> None:
        audio = self.audio_factory(track, volume)
        self._gen += 1
        gen = self._gen
        if vc.is_playing() or getattr(vc, "is_paused", lambda: False)():
            vc.stop()  # l'ancien rappel « after » porte un ancien numéro : ignoré
        vc.play(audio, after=lambda err, g=gen: self._after(g, err))

    def _after(self, gen: int, error: Exception | None) -> None:
        """Rappel de fin de lecture (fil de discord.py) : on revient dans la boucle asyncio."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self._on_audio_end(gen, error)))
        except RuntimeError:
            pass

    async def _on_audio_end(self, gen: int, error: Exception | None) -> None:
        if gen != self._gen or self.state is None:
            return  # arrêt volontaire, changement de piste
        st = self.state
        if error:
            log.warning("Lecture de %s interrompue : %s", st.track.title, error)
        if st.mode == "queue":
            await self._next_in_queue(error)
            return
        if time.monotonic() - st.last_start >= STABLE_AFTER:
            st.retries = 0
        if st.retries >= MAX_RETRIES or not self.is_connected():
            await self.stop(reason=lazy_gettext("flux interrompu (3 essais de reconnexion)") if self.is_connected()
                            else lazy_gettext("déconnecté du salon vocal"))
            with self.server_locale():
                text = _("⚠️ Le flux **%(title)s** s'est interrompu : lecture arrêtée.", title=st.track.title)
            await self.announce(text)
            return
        st.retries += 1
        await asyncio.sleep(min(2 * st.retries, 6))
        if gen != self._gen or self.state is not st:
            return
        try:
            st.last_start = time.monotonic()
            self._start_audio(self.vc, st.track, st.volume)
            log.info("Flux %s relancé (essai %d/%d)", st.track.title, st.retries, MAX_RETRIES)
        except Exception:
            log.exception("Relance du flux")
            await self.stop(reason=lazy_gettext("relance du flux impossible"))

    async def _next_in_queue(self, error: Exception | None = None, *, manual: bool = False) -> Track | None:
        st = self.state
        if st is None:
            return None
        quick_fail = error is not None and time.monotonic() - st.last_start < 2
        st.retries = st.retries + 1 if quick_fail else 0
        if st.retries > MAX_RETRIES:
            await self.stop(reason=lazy_gettext("plusieurs titres illisibles"))
            return None
        nxt = self.queue.advance(manual=manual or error is not None)
        if nxt is None or not self.is_connected():
            await self.stop(reason=lazy_gettext("fin de la file d'attente") if nxt is None
                            else lazy_gettext("déconnecté du salon vocal"))
            return None
        try:
            self._start_audio(self.vc, nxt, st.volume)
        except MusicError as exc:
            await self.stop(reason=str(exc))
            return None
        st.track, st.title, st.paused, st.last_start = nxt, None, False, time.monotonic()
        return nxt

    async def _begin(self, channel: Any, track: Track, by: Any, mode: str, volume: int | None) -> bool:
        """Rejoint le salon et lance la piste ; renvoie True s'il y avait déjà une session."""
        if not await self.is_enabled():
            raise MusicError(str(DISABLED))
        if channel is None or not hasattr(channel, "connect"):
            raise MusicError(_("Salon vocal introuvable."))
        cfg = await self.get_config()
        problem = check_audio_stack() if self.audio_factory is default_audio_factory else None
        if problem:
            raise MusicError(problem)
        async with self._lock:
            self._loop = asyncio.get_running_loop()
            vol = logic.clamp_volume(volume if volume is not None
                                     else (self.state.volume if self.state else cfg.get("default_volume", 50)))
            previous = self.state
            vc = await self._connect(channel)
            self.vc = vc
            try:
                self._start_audio(vc, track, vol)
            except MusicError:
                if previous is None:
                    await self._disconnect()
                raise
            except Exception as exc:
                log.exception("Lancement de la lecture")
                if previous is None:
                    await self._disconnect()
                raise MusicError(_("Lecture impossible : %(err)s", err=exc.__class__.__name__)) from None
            self.state = PlayerState(
                track=track, channel_id=channel.id, channel_name=getattr(channel, "name", str(channel.id)),
                volume=vol, started_at=datetime.now(timezone.utc), mode=mode,
                started_by_id=getattr(by, "id", None),
                started_by_name=getattr(by, "display_name", None) or "",
            )
            self.tracker.reset()
            self._restart_icy()
        return previous is not None

    async def play(self, channel: Any, track: Track, by: Any = None, *, volume: int | None = None) -> PlayerState:
        """Flux en direct (radio ou lien) : vide la file d'attente et remplace la lecture en cours."""
        replaced = await self._begin(channel, track, by, "radio", volume)
        self.queue.clear()
        where = getattr(channel, "mention", channel.name)
        with self.server_locale():
            who = getattr(by, "mention", None) or _("le tableau de bord")
            embed = log_embed(
                _("🎵 Radio changée") if replaced else _("🎵 Radio lancée"),
                _("**%(title)s** dans %(where)s par %(who)s.", title=track.title, where=where, who=who),
                discord.Color.green())
            text = (_("🎵 Radio changée pour **%(title)s** dans %(where)s (par %(who)s).", title=track.title,
                      where=where, who=who) if replaced else
                    _("🎵 Radio lancée : **%(title)s** dans %(where)s (par %(who)s).", title=track.title,
                      where=where, who=who))
        await self.core.emit_log(embed, "music")
        await self.announce(text)
        return self.state

    async def play_queue(self, channel: Any, tracks: list[Track], by: Any = None, *,
                         replace: bool = False) -> tuple[str, int]:
        """Bibliothèque : ajoute à la file en cours, ou démarre une nouvelle file. Renvoie (action, nombre)."""
        if not tracks:
            raise MusicError(_("Aucun titre à jouer."))
        if not await self.is_enabled():
            raise MusicError(str(DISABLED))
        if self.state is not None and self.state.mode == "queue" and not replace:
            n = self.queue.add(tracks)
            if n == 0:
                raise MusicError(_("La file d'attente est pleine (%(max)s titres).", max=logic.QUEUE_MAX))
            return "added", n
        old_items, old_index = list(self.queue.items), self.queue.index
        first = self.queue.reset(tracks)
        try:
            await self._begin(channel, first, by, "queue", None)
        except MusicError:
            self.queue.items, self.queue.index = old_items, old_index
            raise
        where = getattr(channel, "mention", channel.name)
        with self.server_locale():
            who = getattr(by, "mention", None) or _("le tableau de bord")
            count = ngettext("%(n)s titre en file", "%(n)s titres en file", len(self.queue))
            embed = log_embed(
                _("🎵 Lecture lancée"),
                _("**%(label)s** (%(count)s) dans %(where)s par %(who)s.", label=first.label, count=count,
                  where=where, who=who), discord.Color.green())
            text = _("🎵 Lecture de la bibliothèque dans %(where)s : **%(label)s** (par %(who)s).",
                     where=where, label=first.label, who=who)
        await self.core.emit_log(embed, "music")
        await self.announce(text)
        return "started", len(self.queue)

    async def _disconnect(self) -> None:
        vc, self.vc = self.vc, None
        if vc is None:
            return
        try:
            if vc.is_playing() or getattr(vc, "is_paused", lambda: False)():
                vc.stop()
        except Exception:
            pass
        try:
            await vc.disconnect(force=True)
        except Exception:
            log.debug("Déconnexion vocale", exc_info=True)

    async def stop(self, by: Any = None, reason: str = "") -> bool:
        """Arrête la lecture, vide la file et quitte le salon. False si rien ne jouait."""
        self._gen += 1
        st, self.state = self.state, None
        self.queue.clear()
        self.tracker.reset()
        if self._icy_task is not None:
            self._icy_task.cancel()
            self._icy_task = None
        had_vc = self.vc is not None
        await self._disconnect()
        if st is None:
            return had_vc
        who = getattr(by, "mention", None)
        label = st.track.label
        with self.server_locale():
            if who:
                desc = _("**%(label)s** arrêtée par %(who)s.", label=label, who=who)
                text = _("⏹️ Lecture de **%(label)s** arrêtée par %(who)s.", label=label, who=who)
            elif reason:
                desc = _("**%(label)s** arrêtée (%(reason)s).", label=label, reason=str(reason))
                text = _("⏹️ Lecture de **%(label)s** arrêtée (%(reason)s).", label=label, reason=str(reason))
            else:
                desc = _("**%(label)s** arrêtée.", label=label)
                text = _("⏹️ Lecture de **%(label)s** arrêtée.", label=label)
            embed = log_embed(_("⏹️ Lecture arrêtée"), desc, discord.Color.orange())
        await self.core.emit_log(embed, "music")
        if by is not None or reason:
            await self.announce(text)
        return True

    def _require_state(self) -> PlayerState:
        if self.state is None:
            raise MusicError(_("Aucune lecture en cours."))
        return self.state

    def _require_queue(self) -> PlayerState:
        st = self._require_state()
        if st.mode != "queue":
            raise MusicError(_("La file d'attente ne concerne que la bibliothèque (une radio est en cours)."))
        return st

    async def set_volume(self, volume: Any) -> int:
        st = self._require_state()
        vol = logic.clamp_volume(volume, st.volume)
        st.volume = vol
        source = getattr(self.vc, "source", None)
        if source is not None and hasattr(source, "volume"):
            source.volume = vol / 100
        return vol

    async def skip(self) -> Track | None:
        self._require_queue()
        self._gen += 1  # le rappel de fin de l'ancien titre est ignoré
        return await self._next_in_queue(manual=True)

    async def set_paused(self, paused: bool | None = None) -> bool:
        st = self._require_state()
        paused = (not st.paused) if paused is None else bool(paused)
        if paused and st.mode != "queue":
            raise MusicError(_("Une radio en direct ne se met pas en pause : utilise Arrêter."))
        vc = self.vc
        if vc is not None:
            if paused and vc.is_playing():
                vc.pause()
            elif not paused and getattr(vc, "is_paused", lambda: False)():
                vc.resume()
        st.paused = paused
        return paused

    async def set_loop(self, mode: str | None = None) -> str:
        self._require_queue()
        if mode is None:
            return self.queue.cycle_loop()
        if mode not in logic.LOOP_MODES:
            raise MusicError(_("Mode de répétition inconnu."))
        self.queue.loop = mode
        return mode

    async def shuffle(self) -> int:
        self._require_queue()
        self.queue.shuffle(self.rng)
        return len(self.queue.upcoming)

    async def remove_from_queue(self, pos: int) -> Track:
        self._require_queue()
        item = self.queue.remove(int(pos))
        if item is None:
            raise MusicError(_("Impossible de retirer ce titre (titre en cours ou position invalide)."))
        return item

    async def move_in_queue(self, pos: int, direction: str) -> bool:
        self._require_queue()
        pos = int(pos)
        return self.queue.move(pos, pos - 1 if direction == "up" else pos + 1)

    async def clear_upcoming(self) -> int:
        self._require_queue()
        n = len(self.queue.upcoming)
        del self.queue.items[self.queue.index + 1:]
        return n

    async def announce(self, text: str) -> None:
        try:
            cfg = await self.get_config()
            channel = self.core.channel(cfg.get("announce_channel_id"))
            if channel is not None:
                await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            log.debug("Annonce impossible", exc_info=True)

    # --- titre en cours (ICY) -----------------------------------------------------------------------
    def _restart_icy(self) -> None:
        if self._icy_task is not None:
            self._icy_task.cancel()
        self._icy_task = asyncio.create_task(self._icy_loop())

    async def _icy_loop(self) -> None:
        try:
            while self.state is not None:
                st = self.state
                cfg = await self.get_config()
                if cfg.get("icy_enabled", True) and st.track.icy and st.track.is_live:
                    try:
                        title = await self.title_fetcher(st.track.url_flux)
                    except Exception:
                        title = None
                    if self.state is st:
                        st.title = title
                elif self.state is st:
                    st.title = None
                await asyncio.sleep(logic.parse_int(cfg.get("icy_interval"), 30, 10, 600))
        except asyncio.CancelledError:
            pass
        except Exception:
            log.exception("Lecture des métadonnées ICY")

    # --- départ automatique et 24/7 ------------------------------------------------------------------
    async def tick(self) -> bool:
        """Vérifie le salon : renvoie True si le bot est parti (salon vide depuis trop longtemps)."""
        if self.state is None:
            return False
        if not self.is_connected():
            await self.stop(reason=lazy_gettext("déconnecté du salon vocal"))
            return True
        cfg = await self.get_config()
        ch = self._channel()
        if cfg.get("always_on") and str(getattr(ch, "id", "")) == str(cfg.get("always_on_channel_id") or ""):
            self.tracker.reset()
            return False
        delay = logic.parse_int(cfg.get("leave_after"), 2, 0, 120)
        if self.tracker.update(len(humans(ch)), delay):
            await self.stop(reason=lazy_gettext("salon vide depuis %(n)s min", n=delay))
            return True
        return False

    async def _tick_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(TICK_INTERVAL)
                if self.state is not None:
                    await self.tick()
            except asyncio.CancelledError:
                return
            except Exception:
                log.exception("Vérification du salon vocal")

    async def handle_voice_state(self, member: Any, before: Any, after: Any) -> None:
        me = getattr(getattr(self.core, "bot", None), "user", None)
        if me is not None and getattr(member, "id", None) == me.id:
            if getattr(after, "channel", None) is None and self.state is not None:
                # Bot déconnecté par quelqu'un : on oublie la session sans rappeler disconnect.
                self._gen += 1
                st, self.state, self.vc = self.state, None, None
                self.queue.clear()
                if self._icy_task:
                    self._icy_task.cancel()
                with self.server_locale():
                    embed = log_embed(_("⏹️ Lecture arrêtée"),
                                      _("**%(label)s** : bot retiré du salon vocal.", label=st.track.label),
                                      discord.Color.orange())
                await self.core.emit_log(embed, "music")
            return
        if self.state is not None:
            await self.tick()

    async def start_always_on(self) -> str | None:
        """Mode 24/7 : rejoint le salon configuré et lance la station choisie. Renvoie une erreur éventuelle."""
        cfg = await self.get_config()
        if not cfg.get("always_on") or not str(cfg.get("always_on_channel_id") or "").strip():
            return None
        if self.state is not None:
            return None
        channel = self.core.channel(cfg["always_on_channel_id"])
        if channel is None or not hasattr(channel, "connect"):
            return _("Salon 24/7 introuvable.")
        station = await self.repo.get(cfg.get("always_on_station_id")) if cfg.get("always_on_station_id") else None
        if station is None or not station["enabled"]:
            enabled = await self.repo.list(enabled_only=True)
            station = enabled[0] if enabled else None
        if station is None:
            return _("Aucune station active pour le mode 24/7.")
        try:
            await self.play(channel, RadioSource.from_station(station))
        except MusicError as exc:
            log.warning("Mode 24/7 : %s", exc)
            return str(exc)
        return None

    # --- commandes Discord / boutons ------------------------------------------------------------------
    @staticmethod
    async def reply(interaction: discord.Interaction, text: str | None = None, **kwargs: Any) -> None:
        kwargs.setdefault("ephemeral", True)
        if interaction.response.is_done():
            await interaction.followup.send(text, **kwargs)
        else:
            await interaction.response.send_message(text, **kwargs)

    async def _defer(self, interaction: discord.Interaction) -> None:
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True, thinking=True)

    async def _start_guard(self, interaction: discord.Interaction) -> Any:
        """Vérifications communes au lancement : renvoie le salon vocal du membre, ou None (déjà répondu)."""
        member = interaction.user
        if not await self.is_enabled():
            await self.reply(interaction, str(DISABLED))
            return None
        channel = getattr(getattr(member, "voice", None), "channel", None)
        if channel is None:
            await self.reply(interaction, _("Rejoins d'abord un salon vocal."))
            return None
        err = await self.check_start(member)
        if err is None and self.state is not None:
            err = await self.check_control(member)
        if err:
            await self.reply(interaction, err)
            return None
        return channel

    @_member_locale
    async def command_play(self, interaction: discord.Interaction, query: str) -> None:
        channel = await self._start_guard(interaction)
        if channel is None:
            return
        try:
            track = await self.resolve(query)
            await self._defer(interaction)
            await self.play(channel, track, interaction.user)
        except MusicError as exc:
            await self.reply(interaction, str(exc))
            return
        await self.reply(interaction, _("🎵 **%(title)s** en lecture dans %(where)s.", title=track.title,
                                          where=channel.mention))

    @_member_locale
    async def command_url(self, interaction: discord.Interaction, link: str) -> None:
        channel = await self._start_guard(interaction)
        if channel is None:
            return
        err = await self.check_url(interaction.user)
        if err:
            await self.reply(interaction, err)
            return
        try:
            await self._defer(interaction)
            track = await self.resolve(link, "url")
            await self.play(channel, track, interaction.user)
        except MusicError as exc:
            await self.reply(interaction, str(exc))
            return
        await self.repo.add_history(track.url_flux, track.title, getattr(interaction.user, "display_name", ""))
        await self.reply(interaction, _("🔗 **%(title)s** en lecture dans %(where)s.", title=track.title,
                                          where=channel.mention))

    @_member_locale
    async def command_library(self, interaction: discord.Interaction, query: str) -> None:
        channel = await self._start_guard(interaction)
        if channel is None:
            return
        try:
            tracks, label = await self.resolve_library(query)
            await self._defer(interaction)
            if self.state is not None and self.state.mode == "queue" and self._channel() is not None:
                channel = self._channel()
            action, n = await self.play_queue(channel, tracks, interaction.user)
        except MusicError as exc:
            await self.reply(interaction, str(exc))
            return
        if action == "added":
            count = ngettext("%(n)s titre", "%(n)s titres", n)
            await self.reply(interaction, _("➕ Ajouté à la file : %(label)s (%(count)s).", label=label, count=count))
        else:
            await self.reply(interaction, _("🎵 Lecture de %(label)s dans %(where)s.", label=label,
                                            where=channel.mention))

    async def _control(self, interaction: discord.Interaction) -> bool:
        if not await self.is_enabled():
            await self.reply(interaction, str(DISABLED))
            return False
        if self.state is None:
            await self.reply(interaction, _("Aucune lecture en cours."))
            return False
        err = await self.check_control(interaction.user)
        if err:
            await self.reply(interaction, err)
            return False
        return True

    @_member_locale
    async def command_stop(self, interaction: discord.Interaction) -> None:
        if not await self._control(interaction):
            return
        await self.stop(by=interaction.user)
        await self.reply(interaction, _("⏹️ Lecture arrêtée."))

    @_member_locale
    async def command_volume(self, interaction: discord.Interaction, level: int | None = None,
                             delta: int = 0) -> None:
        if not await self._control(interaction):
            return
        target = level if level is not None else self.state.volume + delta
        vol = await self.set_volume(target)
        icon = "🔇" if vol == 0 else ("🔉" if vol < 70 else "🔊")
        await self.reply(interaction, _("%(icon)s Volume : %(vol)s %%.", icon=icon, vol=vol))

    @_member_locale
    async def command_switch(self, interaction: discord.Interaction, station_id: Any) -> None:
        if not await self._control(interaction):
            return
        try:
            track = await self.resolve(str(station_id))
            await self._defer(interaction)
            await self.play(self._channel(), track, interaction.user)
        except MusicError as exc:
            await self.reply(interaction, str(exc))
            return
        await self.reply(interaction, _("🔀 Station changée : **%(title)s**.", title=track.title))

    @_member_locale
    async def command_queue_action(self, interaction: discord.Interaction, action: str, value: Any = None) -> None:
        """suivant, pause, reprendre, pause_toggle, boucle, melanger."""
        if not await self._control(interaction):
            return
        try:
            if action == "next":
                nxt = await self.skip()
                text = (_("⏭️ Titre suivant : **%(label)s**.", label=nxt.label) if nxt
                        else _("⏹️ Fin de la file d'attente."))
            elif action in ("pause", "resume", "pause_toggle"):
                paused = await self.set_paused(None if action == "pause_toggle" else action == "pause")
                text = _("⏸️ Lecture en pause.") if paused else _("▶️ Lecture reprise.")
            elif action == "loop":
                mode = await self.set_loop(value)
                text = f"🔁 {logic.LOOP_LABELS[mode]}."
            elif action == "shuffle":
                n = await self.shuffle()
                text = ngettext("🔀 %(n)s titre à venir mélangé.", "🔀 %(n)s titres à venir mélangés.", n)
            else:
                text = _("Action inconnue.")
        except MusicError as exc:
            text = str(exc)
        await self.reply(interaction, text)

    async def info_payload(self) -> dict[str, Any]:
        from .views import build_controls_view, now_playing_embed

        stations = await self.repo.list(enabled_only=True)
        with self.server_locale():  # message public
            state = self.state_dict()
            view = None
            if self.state is not None:
                view = build_controls_view(stations if self.state.mode == "radio" else [], mode=self.state.mode)
            return {"embed": now_playing_embed(state), "view": view}

    # --- tableau de bord ---------------------------------------------------------------------------
    def _web_channel(self, channel_id: Any) -> Any:
        if not self.core.connected:
            raise MusicError(_("Le bot est hors ligne : impossible de lancer la lecture pour le moment."))
        channel = self.core.channel(channel_id) if str(channel_id or "").strip().isdigit() else None
        if channel is None or not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
            raise MusicError(_("Salon vocal introuvable."))
        return channel

    async def web_play(self, channel_id: Any, station_id: Any) -> Track:
        channel = self._web_channel(channel_id)
        track = await self.resolve(str(station_id or ""))
        await self.play(channel, track, None)
        return track

    async def web_play_url(self, channel_id: Any, url: Any) -> Track:
        channel = self._web_channel(channel_id)
        track = await self.resolve(str(url or ""), "url")
        await self.play(channel, track, None)
        await self.repo.add_history(track.url_flux, track.title, "tableau de bord")  # i18n: ok (valeur enregistrée)
        return track

    async def web_play_library(self, channel_id: Any, ref: str, *, replace: bool) -> tuple[str, int]:
        if self.state is not None and self.state.mode == "queue" and not replace:
            tracks, _label = await self.resolve_library(ref)
            return await self.play_queue(self._channel(), tracks, None)
        channel = self._web_channel(channel_id)
        tracks, _label = await self.resolve_library(ref)
        return await self.play_queue(channel, tracks, None, replace=True)

    # --- bibliothèque : envoi et suppression -----------------------------------------------------------
    async def import_upload(self, filename: Any, fileobj: Any, added_by: str = "tableau de bord") -> dict[str, Any]:  # i18n: ok (valeur enregistrée)
        """Enregistre un fichier envoyé (type, taille, tags) ; renvoie la ligne créée. Lève LibraryError."""
        cfg = await self.get_config()
        max_bytes = logic.parse_int(cfg.get("max_upload_mb"), 50, 1, 2048) * 1024 * 1024
        display = library.safe_display_name(filename)
        ext = library.extension_of(display)
        name, size = await asyncio.to_thread(library.save_stream, fileobj, self.music_dir, ext, max_bytes)
        path = self.music_dir / name
        try:
            tags = await asyncio.to_thread(library.read_tags, path)
        except Exception:
            path.unlink(missing_ok=True)
            raise
        title = tags["title"] or display.rsplit(".", 1)[0]
        tid = await self.repo.add_track(filename=name, original_name=display, title=title[:200],
                                        artist=(tags["artist"] or "")[:200], album=(tags["album"] or "")[:200],
                                        duration=tags["duration"], size=size, added_by=added_by)
        if tags["cover"]:
            data, mime = tags["cover"]
            cover_name = name.rsplit(".", 1)[0] + library.COVER_TYPES[mime]
            try:
                self.cover_dir.mkdir(parents=True, exist_ok=True)
                await asyncio.to_thread((self.cover_dir / cover_name).write_bytes, data)
                await self.repo.set_cover(tid, cover_name)
            except OSError:
                log.warning("Pochette non enregistrée pour %s", display)
        return await self.repo.get_track(tid)

    def cover_path(self, row: dict[str, Any]) -> Path | None:
        name = row.get("cover") or ""
        if not name:
            return None
        try:
            path = library.resolve_in(self.cover_dir, name)
        except library.LibraryError:
            return None
        return path if path.is_file() else None

    async def delete_track(self, track_id: int) -> dict[str, Any] | None:
        row = await self.repo.get_track(track_id)
        if row is None:
            return None
        await self.repo.delete_track(track_id)
        for path in (self._safe_path(self.music_dir, row["filename"]), self.cover_path(row)):
            if path is not None:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    log.warning("Suppression de %s impossible", path)
        # Retire les occurrences à venir de la file (le titre en cours continue).
        q = self.queue
        for pos in range(len(q.items) - 1, q.index, -1):
            if q.items[pos].track_id == int(track_id):
                q.remove(pos)
        return row

    @staticmethod
    def _safe_path(folder: Path, name: str) -> Path | None:
        try:
            return library.resolve_in(folder, name)
        except library.LibraryError:
            return None
