"""Liens de flux libres : protection anti-SSRF, redirections bornées, extraction des listes m3u/pls.

Chaque saut (adresse donnée, redirection, entrée de liste de lecture) est vérifié : http/https uniquement,
nom résolu par DNS et TOUTES les adresses obtenues doivent être publiques (refus de 127.0.0.0/8, 10/8,
172.16/12, 192.168/16, 169.254/16, ::1, fe80::/10, fc00::/7, adresses réservées, multicast…).
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
from dataclasses import dataclass
from typing import Any, Awaitable, Callable
from urllib.parse import urljoin, urlparse

import aiohttp

from discordiabot.i18n import _

from . import icy, logic

MAX_REDIRECTS = 5
MAX_PLAYLIST_DEPTH = 2
MAX_PLAYLIST_BYTES = 64 * 1024
PLAYLIST_TYPES = ("audio/x-mpegurl", "audio/mpegurl", "application/x-mpegurl", "application/vnd.apple.mpegurl",
                  "audio/x-scpls", "application/pls+xml", "audio/scpls")
PLAYLIST_EXTENSIONS = (".m3u", ".m3u8", ".pls")
BLOCKED_PORTS = {0, 22, 23, 25, 110, 143, 3306, 5432, 6379, 11211}

Resolver = Callable[[str, int], Awaitable[list[str]]]


class UnsafeUrl(Exception):
    """Lien refusé (message affichable)."""


@dataclass
class ResolvedStream:
    url: str
    content_type: str
    name: str | None = None
    hls: bool = False


async def system_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


def is_public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_loopback
                                 or ip.is_link_local or ip.is_private or ip.is_unspecified)


async def check_url(url: str, resolver: Resolver = system_resolver) -> str:
    """Vérifie le lien et la résolution DNS ; renvoie le lien nettoyé ou lève UnsafeUrl."""
    url = str(url or "").strip()
    if not url or len(url) > logic.URL_MAX or not logic.is_http_url(url):
        raise UnsafeUrl(_("Le lien doit commencer par http:// ou https://."))
    p = urlparse(url)
    if p.username or p.password:
        raise UnsafeUrl(_("Les liens avec identifiants ne sont pas acceptés."))
    host = (p.hostname or "").strip(".").lower()
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan")):
        raise UnsafeUrl(_("Les adresses locales ou privées sont refusées."))
    try:
        port = p.port or (443 if p.scheme == "https" else 80)
    except ValueError:
        raise UnsafeUrl(_("Port invalide.")) from None
    if port in BLOCKED_PORTS:
        raise UnsafeUrl(_("Port refusé."))
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        literal = None
    if literal is not None:
        addrs = [str(literal)]
    else:
        try:
            addrs = await asyncio.wait_for(resolver(host, port), 5)
        except (OSError, asyncio.TimeoutError, TimeoutError):
            raise UnsafeUrl(_("Nom de domaine introuvable.")) from None
    if not addrs:
        raise UnsafeUrl(_("Nom de domaine introuvable."))
    if not all(is_public_ip(a) for a in addrs):
        raise UnsafeUrl(_("Les adresses locales ou privées sont refusées."))
    return url


def parse_playlist(text: str, base_url: str = "") -> list[str]:
    """Adresses http(s) d'une liste m3u/m3u8/pls, dans l'ordre."""
    urls: list[str] = []
    for line in text.splitlines():
        line = line.strip().lstrip("﻿")
        if not line or line.startswith(("#", ";", "[")):
            continue
        if "=" in line and line.lower().startswith("file"):
            line = line.split("=", 1)[1].strip()
        elif "=" in line and not line.lower().startswith(("http://", "https://")):
            continue  # NumberOfEntries=1, Title1=…
        candidate = urljoin(base_url, line) if base_url else line
        if logic.is_http_url(candidate):
            urls.append(candidate)
    return urls


def is_hls(text: str) -> bool:
    return "#EXT-X-" in text


def looks_like_playlist(url: str, content_type: str) -> bool:
    ct = (content_type or "").split(";")[0].strip().lower()
    path = urlparse(url).path.lower()
    return ct in PLAYLIST_TYPES or (path.endswith(PLAYLIST_EXTENSIONS)
                                    and ct in ("", "text/plain", "application/octet-stream"))


async def resolve_stream(url: str, *, session: aiohttp.ClientSession | None = None,
                         resolver: Resolver = system_resolver, depth: int = 0) -> ResolvedStream:
    """Suit les redirections (vérifiées) et les listes de lecture jusqu'à un flux audio. Lève UnsafeUrl."""
    own = session is None
    sess = session or aiohttp.ClientSession(timeout=icy.TIMEOUT, headers={"User-Agent": icy.USER_AGENT})
    try:
        current = url
        for _hop in range(MAX_REDIRECTS + 1):
            current = await check_url(current, resolver)
            try:
                async with asyncio.timeout(12):
                    async with sess.get(current, allow_redirects=False, headers={"Icy-MetaData": "1"}) as resp:
                        if resp.status in (301, 302, 303, 307, 308):
                            loc = resp.headers.get("Location")
                            if not loc:
                                raise UnsafeUrl(_("Redirection invalide."))
                            current = urljoin(current, loc)
                            continue
                        if resp.status != 200:
                            raise UnsafeUrl(_("Le serveur a répondu HTTP %(status)s.", status=resp.status))
                        ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                        name = (resp.headers.get("icy-name") or "").strip() or None
                        if looks_like_playlist(current, ctype):
                            body = await resp.content.read(MAX_PLAYLIST_BYTES)
                            text = body.decode("utf-8", "replace")
                            if is_hls(text):
                                return ResolvedStream(current, ctype or "application/vnd.apple.mpegurl", name, hls=True)
                            if depth >= MAX_PLAYLIST_DEPTH:
                                raise UnsafeUrl(_("Listes de lecture imbriquées trop profondément."))
                            entries = parse_playlist(text, current)
                            if not entries:
                                raise UnsafeUrl(_("La liste de lecture ne contient aucun flux."))
                            inner = await resolve_stream(entries[0], session=sess, resolver=resolver, depth=depth + 1)
                            inner.name = inner.name or name
                            return inner
                        if not logic.is_stream_content_type(ctype):
                            raise UnsafeUrl(_("Ce lien n'est pas un flux audio (%(type)s).", type=ctype or _("type inconnu")))
                        return ResolvedStream(current, ctype, name)
            except (TimeoutError, asyncio.TimeoutError):
                raise UnsafeUrl(_("Délai dépassé en contactant le flux.")) from None
            except aiohttp.ClientError as exc:
                raise UnsafeUrl(_("Flux injoignable (%(err)s).", err=exc.__class__.__name__)) from None
        raise UnsafeUrl(_("Trop de redirections."))
    finally:
        if own:
            await sess.close()


def describe(stream: ResolvedStream | Any) -> str:
    host = urlparse(getattr(stream, "url", "") or "").hostname or "flux"
    return (getattr(stream, "name", None) or host)[:80]
