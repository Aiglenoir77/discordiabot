"""Métadonnées ICY (SHOUTcast/Icecast) et test d'un flux : connexion HTTP courte, robuste, bornée."""
from __future__ import annotations

import asyncio
import re
from typing import Any

import aiohttp

from discordiabot.i18n import _

from . import logic

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) DiscordiaBot/1.0 (radio)"
TIMEOUT = aiohttp.ClientTimeout(total=12, sock_connect=6, sock_read=8)
MAX_METAINT = 256 * 1024  # au-delà, on ne lit pas : flux mal configuré
_FIELD_RE = re.compile(r"(\w+)='(.*?)';", re.S)
_PLACEHOLDERS = {"", "-", " - ", "unknown", "now playing info goes here"}


def decode_meta(raw: bytes) -> str:
    raw = raw.rstrip(b"\x00")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", "replace")


def parse_metadata(block: bytes | str) -> dict[str, str]:
    """« StreamTitle='Artiste - Titre';StreamUrl='';» -> {"StreamTitle": "Artiste - Titre", "StreamUrl": ""}."""
    text = decode_meta(block) if isinstance(block, (bytes, bytearray)) else str(block)
    return {k: v for k, v in _FIELD_RE.findall(text)}


def clean_title(title: str | None) -> str | None:
    t = " ".join(str(title or "").split())
    if t.lower() in _PLACEHOLDERS:
        return None
    # Certains serveurs renvoient « nrjaudio_418859 - nrjaudio_418859 » : identifiant technique, pas un titre.
    if re.fullmatch(r"[a-z]+_\d+( - [a-z]+_\d+)?", t):
        return None
    return t[:200]


class IcyParser:
    """Découpe un flux ICY : `metaint` octets audio, 1 octet de longueur (×16), puis le bloc de métadonnées."""

    def __init__(self, metaint: int):
        if metaint <= 0:
            raise ValueError("metaint doit être positif")  # i18n: ok (erreur technique)
        self.metaint = metaint
        self._buf = bytearray()
        self._audio_left = metaint
        self._meta_len: int | None = None

    def feed(self, data: bytes) -> list[dict[str, str]]:
        """Ajoute des octets ; renvoie les blocs de métadonnées complets (non vides) trouvés."""
        self._buf.extend(data)
        found: list[dict[str, str]] = []
        while True:
            if self._audio_left > 0:
                skip = min(self._audio_left, len(self._buf))
                del self._buf[:skip]
                self._audio_left -= skip
                if self._audio_left > 0:
                    return found
            if self._meta_len is None:
                if not self._buf:
                    return found
                self._meta_len = self._buf[0] * 16
                del self._buf[:1]
            if len(self._buf) < self._meta_len:
                return found
            block = bytes(self._buf[:self._meta_len])
            del self._buf[:self._meta_len]
            if block:
                found.append(parse_metadata(block))
            self._meta_len = None
            self._audio_left = self.metaint


async def probe_stream(url: str, *, session: aiohttp.ClientSession | None = None,
                       want_title: bool = True, timeout: float = 10.0) -> dict[str, Any]:
    """Connexion courte au flux : statut, type, nom ICY et titre en cours si disponible. Ne lève jamais."""
    result: dict[str, Any] = {"ok": False, "status": 0, "content_type": "", "name": None, "title": None,
                              "error": None, "url": url}
    if not logic.is_http_url(url or ""):
        result["error"] = _("adresse invalide")
        return result
    own = session is None
    sess = session or aiohttp.ClientSession(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
    try:
        async with asyncio.timeout(timeout):
            async with sess.get(url, headers={"Icy-MetaData": "1"}, allow_redirects=True) as resp:
                result["status"] = resp.status
                result["content_type"] = (resp.headers.get("Content-Type") or "").split(";")[0].strip()
                result["name"] = (resp.headers.get("icy-name") or "").strip() or None
                if resp.status != 200:
                    result["error"] = _("le serveur a répondu HTTP %(status)s", status=resp.status)
                    return result
                if not logic.is_stream_content_type(result["content_type"]):
                    result["error"] = _("type inattendu (%(type)s)", type=result["content_type"] or _("inconnu"))
                    return result
                result["ok"] = True
                try:
                    metaint = int(resp.headers.get("icy-metaint") or 0)
                except ValueError:
                    metaint = 0
                if want_title and 0 < metaint <= MAX_METAINT:
                    parser = IcyParser(metaint)
                    read = 0
                    async for chunk in resp.content.iter_chunked(16 * 1024):
                        read += len(chunk)
                        for meta in parser.feed(chunk):
                            title = clean_title(meta.get("StreamTitle"))
                            if title:
                                result["title"] = title
                                return result
                            return result  # bloc présent mais vide : pas de titre publié
                        if read > metaint + 4096 + 16 * 256:
                            break
    except TimeoutError:
        if not result["status"]:
            result["error"] = _("délai dépassé")
    except aiohttp.ClientError as exc:
        result["error"] = _("erreur réseau : %(err)s", err=exc.__class__.__name__)
    except Exception as exc:  # flux exotique : on ne plante jamais
        result["error"] = _("erreur : %(err)s", err=exc.__class__.__name__)
    finally:
        if own:
            await sess.close()
    return result


async def fetch_title(url: str, *, session: aiohttp.ClientSession | None = None) -> str | None:
    res = await probe_stream(url, session=session, want_title=True)
    return res.get("title")
