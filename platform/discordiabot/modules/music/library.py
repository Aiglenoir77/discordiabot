"""Bibliothèque musicale : stockage des fichiers envoyés et lecture des tags (mutagen)."""
from __future__ import annotations

import base64
import os
import re
import unicodedata
import uuid
from pathlib import Path
from typing import Any, BinaryIO

from discordiabot.i18n import _

ALLOWED_EXTENSIONS = (".mp3", ".ogg", ".opus", ".flac", ".m4a", ".wav")
COVER_TYPES = {"image/jpeg": ".jpg", "image/jpg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
MAX_COVER_BYTES = 5 * 1024 * 1024
CHUNK = 256 * 1024


class LibraryError(Exception):
    """Envoi ou lecture refusés (message affichable)."""


def safe_display_name(filename: Any, limit: int = 120) -> str:
    """Nom d'origine nettoyé pour l'affichage : sans chemin, sans caractères de contrôle."""
    raw = str(filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    raw = unicodedata.normalize("NFC", raw)
    raw = "".join(c for c in raw if unicodedata.category(c)[0] != "C")
    raw = re.sub(r"\s+", " ", raw).strip(" .")
    return raw[:limit] or "fichier"


def extension_of(filename: Any) -> str:
    name = safe_display_name(filename)
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise LibraryError(_("Type de fichier refusé (%(ext)s) : mp3, ogg, opus, flac, m4a ou wav uniquement.",
                             ext=ext or _("sans extension")))
    return ext


def stored_name(ext: str) -> str:
    """Nom sur disque dérivé d'un identifiant aléatoire : aucun élément fourni par l'utilisateur."""
    if ext not in ALLOWED_EXTENSIONS:
        raise LibraryError(_("Extension invalide."))
    return f"{uuid.uuid4().hex}{ext}"


def resolve_in(folder: Path, name: str) -> Path:
    """Chemin d'un fichier stocké, garanti à l'intérieur du dossier."""
    if not re.fullmatch(r"[0-9a-f]{32}\.[a-z0-9]{2,5}", name or ""):
        raise LibraryError(_("Nom de fichier stocké invalide."))
    path = (folder / name).resolve()
    if path.parent != folder.resolve():
        raise LibraryError(_("Nom de fichier stocké invalide."))
    return path


def save_stream(src: BinaryIO, folder: Path, ext: str, max_bytes: int) -> tuple[str, int]:
    """Copie le fichier envoyé par morceaux, en refusant au-delà de max_bytes. Renvoie (nom stocké, taille)."""
    folder.mkdir(parents=True, exist_ok=True)
    name = stored_name(ext)
    dest = folder / name
    tmp = folder / f".upload-{uuid.uuid4().hex}"
    size = 0
    try:
        with open(tmp, "wb") as out:
            while True:
                chunk = src.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise LibraryError(_("Fichier trop volumineux (maximum %(mb)s Mo).", mb=max_bytes // (1024 * 1024)))
                out.write(chunk)
        if size == 0:
            raise LibraryError(_("Fichier vide."))
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            tmp.unlink()
    return name, size


def _first(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
        if value is None:
            return None
    text = getattr(value, "text", None)
    if text is not None:
        return _first(text)
    s = " ".join(str(value).split())
    return s[:200] or None


_KEYS = {
    "title": ("TIT2", "title", "TITLE", "\xa9nam", "Title"),
    "artist": ("TPE1", "artist", "ARTIST", "\xa9ART", "aART", "Author"),
    "album": ("TALB", "album", "ALBUM", "\xa9alb", "WM/AlbumTitle"),
}


def _tag(tags: Any, field: str) -> str | None:
    if not tags:
        return None
    for key in _KEYS[field]:
        try:
            if key in tags:
                v = _first(tags[key])
                if v:
                    return v
        except (KeyError, ValueError, TypeError):
            continue
    return None


def _cover(audio: Any) -> tuple[bytes, str] | None:
    tags = getattr(audio, "tags", None)
    pics: list[tuple[bytes, str]] = []
    try:
        if tags is not None and hasattr(tags, "getall"):  # ID3 (mp3, wav)
            pics += [(f.data, f.mime) for f in tags.getall("APIC")]
        for pic in getattr(audio, "pictures", None) or []:  # FLAC
            pics.append((pic.data, pic.mime))
        if tags is not None and "covr" in tags:  # MP4 / m4a
            for c in tags["covr"]:
                fmt = getattr(c, "imageformat", 13)
                pics.append((bytes(c), "image/png" if fmt == 14 else "image/jpeg"))
        if tags is not None and "metadata_block_picture" in tags:  # Ogg Vorbis / Opus
            from mutagen.flac import Picture

            for b64 in tags["metadata_block_picture"]:
                pic = Picture(base64.b64decode(b64))
                pics.append((pic.data, pic.mime))
    except Exception:
        return None
    for data, mime in pics:
        mime = (mime or "image/jpeg").lower()
        if mime == "image/jpg":
            mime = "image/jpeg"
        if data and len(data) <= MAX_COVER_BYTES and mime in COVER_TYPES:
            return bytes(data), mime
    return None


def read_tags(path: Path | str) -> dict[str, Any]:
    """Titre, artiste, album, durée (s) et pochette d'un fichier. Lève LibraryError si illisible."""
    import mutagen

    try:
        audio = mutagen.File(str(path))
    except Exception:
        audio = None
    if audio is None:
        raise LibraryError(_("Fichier audio illisible ou format non reconnu."))
    tags = getattr(audio, "tags", None)
    info = getattr(audio, "info", None)
    length = float(getattr(info, "length", 0) or 0)
    return {
        "title": _tag(tags, "title"), "artist": _tag(tags, "artist"), "album": _tag(tags, "album"),
        "duration": round(length, 2) if length > 0 else None, "cover": _cover(audio),
    }


def format_length(seconds: Any) -> str:
    try:
        s = int(round(float(seconds)))
    except (TypeError, ValueError):
        return "—"
    if s <= 0:
        return "—"
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"
