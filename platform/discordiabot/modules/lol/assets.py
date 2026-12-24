"""Images Data Dragon en cache disque (data/ddragon/img/<type>/<nom>.<ext>) pour le site public.

Types en liste blanche, noms validés, chemins confinés au dossier. Les téléchargements se font en tâche de fond,
en parallèle limité, et ne bloquent jamais une page : une image absente est simplement remplacée par un repli.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Iterable
from discordiabot.i18n import _

log = logging.getLogger(__name__)

#: type → extension du fichier (et du CDN)
KINDS: dict[str, str] = {"champion": "png", "profileicon": "png", "item": "png", "splash": "jpg", "loading": "jpg",
                        "rune": "png", "spell": "png", "map": "png",
                        #: compétences de champion (même dossier CDN que les sorts d'invocateur), passifs, apparences par numéro
                        "passive": "png", "skin": "jpg", "skinload": "jpg"}
NAME = re.compile(r"^[A-Za-z0-9_]{1,40}$")
CONCURRENCY = 6
TIMEOUT = 15.0
MEDIA = {"png": "image/png", "jpg": "image/jpeg"}
MIN_BYTES = 200
#: préchargement massif : débit séparé (et bien plus doux) que celui des images demandées par les pages
BULK_CONCURRENCY = 2
BULK_DELAY = 0.2
BULK_MARKER = "preload.json"
MAGIC = {"png": b"\x89PNG\r\n\x1a\n", "jpg": b"\xff\xd8\xff"}


def valid_image(data: bytes, ext: str) -> bool:
    """Image plausible : au moins MIN_BYTES octets et en-tête PNG/JPEG correspondant à l'extension."""
    return len(data) >= MIN_BYTES and data.startswith(MAGIC.get(ext, b"\0\0\0"))


def _intact(path: Path) -> bool:
    """Fichier en cache sain ; sinon il est supprimé (il sera retéléchargé à la demande)."""
    try:
        if path.stat().st_size >= MIN_BYTES:
            with path.open("rb") as f:
                if f.read(8).startswith(MAGIC.get(path.suffix.lstrip("."), b"\0\0\0")):
                    return True
        path.unlink(missing_ok=True)
    except OSError:
        pass
    return False


def asset_file(directory: Any, kind: str, name: str, *, must_exist: bool = True) -> Path | None:
    """Chemin d'une image en cache, ou None (type/nom refusé, hors du dossier, absente si must_exist)."""
    if directory is None or kind not in KINDS or not NAME.match(name or ""):
        return None
    root = (Path(directory) / "img").resolve()
    path = (root / kind / f"{name}.{KINDS[kind]}").resolve()
    if root not in path.parents:
        return None
    if must_exist and not (path.is_file() and _intact(path)):
        return None
    return path


def cdn_url(version: str, kind: str, name: str) -> str:
    from .riot import DDRAGON
    if kind == "splash":
        return f"{DDRAGON}/cdn/img/champion/splash/{name}_0.jpg"
    if kind == "loading":
        return f"{DDRAGON}/cdn/img/champion/loading/{name}_0.jpg"
    if kind in ("skin", "skinload"):  # « Aatrox_1 » : champion + numéro d'apparence
        return f"{DDRAGON}/cdn/img/champion/{'splash' if kind == 'skin' else 'loading'}/{name}.jpg"
    return f"{DDRAGON}/cdn/{version}/img/{kind}/{name}.png"


class ImageCache:
    """Préchargement en tâche de fond, dédupliqué ; état lisible pour le tableau de bord."""

    def __init__(self, dd: Any):
        self.dd = dd
        self.pending: set[tuple[str, str]] = set()
        self.failed: set[tuple[str, str]] = set()
        self.done = 0
        self.errors = 0
        self._tasks: set[asyncio.Task] = set()
        self._sem: asyncio.Semaphore | None = None
        self._bulk_sem: asyncio.Semaphore | None = None
        self.bulk_delay = BULK_DELAY
        self.bulk_task: asyncio.Task | None = None
        self.bulk_total = 0
        self.bulk_done = 0

    @property
    def running(self) -> bool:
        return bool(self.pending) or bool(self.bulk_task and not self.bulk_task.done())

    # --- préchargement massif (une fois par version) -----------------------------------------------
    @property
    def _marker(self) -> Path | None:
        d = getattr(self.dd, "directory", None)
        return Path(d) / "img" / BULK_MARKER if d is not None else None

    def bulk_done_for(self, version: str) -> bool:
        try:
            return json.loads(self._marker.read_text("utf-8")).get("v") == version  # type: ignore[union-attr]
        except (OSError, ValueError, AttributeError):
            return False

    def _write_marker(self, version: str) -> None:
        m = self._marker
        if m is None:
            return
        try:
            m.parent.mkdir(parents=True, exist_ok=True)
            tmp = m.with_suffix(".tmp")
            tmp.write_text(json.dumps({"v": version}), "utf-8")
            os.replace(tmp, m)
        except OSError:
            log.info("lol : marqueur de préchargement non écrit")

    def schedule_bulk(self, keys: Iterable[tuple[str, str]]) -> bool:
        """Précharge ``keys`` en fond, au plus une fois par version Data Dragon, sans jamais bloquer. True si lancé."""
        version = str(getattr(self.dd, "version", "") or "")
        if not version or getattr(self.dd, "http", None) is None or (self.bulk_task and not self.bulk_task.done()):
            return False
        if self.bulk_done_for(version):
            return False
        keys = list(dict.fromkeys(keys))
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False
        if not keys:
            return False
        self.bulk_total, self.bulk_done = len(keys), 0
        self.bulk_task = loop.create_task(self._bulk(keys, version))
        return True

    async def _bulk(self, keys: list[tuple[str, str]], version: str) -> None:
        if self._bulk_sem is None:
            self._bulk_sem = asyncio.Semaphore(BULK_CONCURRENCY)
        try:
            failed_before = len(self.failed)
            for kind, name in keys:
                self.bulk_done += 1
                if (kind, name) in self.pending or not self.missing([(kind, name)]):
                    continue
                await self._one(kind, name, self._bulk_sem)
                if self.bulk_delay:
                    await asyncio.sleep(self.bulk_delay)
            if len(self.failed) == failed_before:  # tout est présent : inutile de recommencer avant la prochaine version
                self._write_marker(version)
        except Exception:  # noqa: BLE001 — jamais bloquant
            log.exception("lol : préchargement des images")

    def missing(self, keys: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
        out = []
        directory = getattr(self.dd, "directory", None)
        for kind, name in dict.fromkeys(keys):
            path = asset_file(directory, kind, name, must_exist=False)
            if path is None or (path.is_file() and _intact(path)) or (kind, name) in self.pending or (kind, name) in self.failed:
                continue
            out.append((kind, name))
        return out

    def schedule(self, keys: Iterable[tuple[str, str]]) -> int:
        """Lance en fond le téléchargement des images absentes ; renvoie le nombre mis en file. Jamais bloquant."""
        if not getattr(self.dd, "version", "") or getattr(self.dd, "http", None) is None:
            return 0
        todo = self.missing(keys)
        if not todo:
            return 0
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return 0
        if self._sem is None:
            self._sem = asyncio.Semaphore(CONCURRENCY)
        for key in todo:
            self.pending.add(key)
            task = loop.create_task(self._one(*key))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        return len(todo)

    def schedule_capped(self, keys: Iterable[tuple[str, str]], cap: int = 24) -> int:
        """Comme ``schedule`` mais au plus ``cap`` images manquantes : préchargement à la demande d'UN champion."""
        return self.schedule(self.missing(keys)[:max(0, cap)])

    async def wait(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def _one(self, kind: str, name: str, sem: asyncio.Semaphore | None = None) -> None:
        sem = sem or self._sem
        assert sem is not None
        self.pending.add((kind, name))
        try:
            async with sem:
                path = asset_file(self.dd.directory, kind, name, must_exist=False)
                if path is None or (path.is_file() and _intact(path)):
                    return
                if kind == "rune":
                    ensure = getattr(self.dd, "ensure_runes", None)
                    if ensure is None or not await ensure():
                        raise ValueError(_("table des runes indisponible"))
                    icon = (getattr(self.dd, "runes", {}).get(name) or {}).get("icon")
                    if not icon or ".." in icon or not re.match(r"^[A-Za-z0-9_/.-]+$", icon):
                        raise ValueError("rune inconnue")  # i18n: ok
                    from .riot import DDRAGON
                    url = f"{DDRAGON}/cdn/img/{icon}"
                else:
                    url = cdn_url(self.dd.version, kind, name)
                status, hdrs, body = await asyncio.wait_for(self.dd.http.get(url, {"Accept": "image/*"}), TIMEOUT)
                if status != 200 or not body:
                    raise ValueError(f"HTTP {status}")
                ctype = next((v for k, v in (hdrs or {}).items() if k.lower() == "content-type"), "")
                if ctype and not ctype.lower().startswith("image/"):
                    raise ValueError(f"type {ctype[:40]}")
                if not valid_image(body, KINDS[kind]):
                    raise ValueError("image invalide ou trop petite")  # i18n: ok
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(path.suffix + ".part")
                tmp.write_bytes(body)
                os.replace(tmp, path)
                self.done += 1
        except Exception as exc:  # noqa: BLE001 — jamais bloquant : image de repli
            self.failed.add((kind, name))
            self.errors += 1
            log.info("lol : image %s/%s indisponible (%s)", kind, name, exc)
        finally:
            self.pending.discard((kind, name))

    def status(self) -> dict[str, Any]:
        directory = getattr(self.dd, "directory", None)
        counts = {}
        for kind in KINDS:
            d = Path(directory) / "img" / kind if directory else None
            counts[kind] = len(list(d.glob(f"*.{KINDS[kind]}"))) if d and d.is_dir() else 0
        return {"running": self.running, "pending": len(self.pending), "errors": self.errors, "counts": counts,
                "bulk": {"total": self.bulk_total, "done": self.bulk_done}}


def champion_keys(dd: Any) -> list[tuple[str, str]]:
    """Icônes carrées de tous les champions connus."""
    return [("champion", c["id"]) for c in (getattr(dd, "champions", None) or {}).values() if c.get("id")]


def champion_art_keys(dd: Any) -> list[tuple[str, str]]:
    """Icône carrée + splash (bannière d'accueil) + illustration « loading » (page des champions) de chaque champion."""
    ids = [c["id"] for c in (getattr(dd, "champions", None) or {}).values() if c.get("id")]
    return [(k, i) for k in ("champion", "splash", "loading") for i in ids]
