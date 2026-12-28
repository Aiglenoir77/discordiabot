"""Durcissement web : IP cliente, limitation de débit, blocage de connexion, en-têtes de sécurité, CSRF."""
from __future__ import annotations

import re
import time
from collections import deque
from typing import Callable
from urllib.parse import urlparse

from starlette.responses import JSONResponse, PlainTextResponse

PUBLIC_LIMIT = 120          # requêtes / minute / IP sur /public/*
HEAVY_LIMIT = 20            # requêtes / minute / IP sur les routes lourdes
WINDOW = 60.0
LOGIN_MAX_FAILURES = 5      # échecs de mot de passe…
LOGIN_FAIL_WINDOW = 600.0   # …en 10 minutes
LOGIN_BLOCK = 900.0         # → blocage de 15 minutes
SWEEP_EVERY = 60.0

_HEAVY_PATH = re.compile(r"/(card|carte|image|images|render|og)(/|\.|$)|\.(png|jpe?g|webp|gif)$", re.I)
_SAFE = {"GET", "HEAD", "OPTIONS"}


def _clean_origin(origin: str) -> str:
    val = (origin or "").strip().rstrip("/")
    if not val or any(c.isspace() or c in {'"', "'", '<', '>', ';'} for c in val):
        return ""
    p = urlparse(val)
    return f"{p.scheme}://{p.netloc}" if p.scheme in ("http", "https") and p.netloc else ""


def build_csp(img_hosts: tuple[str, ...] = (), matomo_origin: str = "") -> str:
    """Politique CSP stricte ; les hôtes d'images supplémentaires viennent de ``Module.csp_img_hosts`` (déjà validés)."""
    matomo = _clean_origin(matomo_origin)
    extra = f" {matomo}" if matomo else ""
    hosts = " ".join(("https://cdn.discordapp.com", *img_hosts))
    return (f"default-src 'self'; script-src 'self' 'unsafe-inline'{extra}; style-src 'self' 'unsafe-inline'; "
            f"img-src 'self' data: {hosts}{extra}; font-src 'self' data:; connect-src 'self'{extra}; "
            "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


CSP = build_csp()


def client_ip(scope_or_request, trusted: frozenset[str]) -> str:
    """IP du client. X-Forwarded-For (dernière valeur, ajoutée par notre proxy) n'est lu que si le pair direct
    est dans TRUSTED_PROXY ; sinon l'en-tête est ignoré (donc inutile à usurper)."""
    scope = getattr(scope_or_request, "scope", scope_or_request)
    client = scope.get("client")
    peer = client[0] if client else "?"
    if peer in trusted:
        for k, v in scope.get("headers", []):
            if k == b"x-forwarded-for":
                parts = [p.strip() for p in v.decode("latin-1").split(",") if p.strip()]
                if parts:
                    return parts[-1]
    return peer


def is_https(scope, trusted: frozenset[str], site_host: str = "") -> bool:
    """La requête est-elle arrivée en HTTPS ? Oui si le serveur l'a vue en https (TLS direct, ou en-têtes proxy déjà
    interprétés par uvicorn), ou si le pair direct est un proxy de confiance (TRUSTED_PROXY) qui annonce
    X-Forwarded-Proto: https. Un client quelconque ne peut pas l'usurper : l'en-tête est ignoré hors proxy de confiance."""
    if scope.get("scheme") in ("https", "wss"):
        return True
    client = scope.get("client")
    if not client or client[0] not in trusted:
        return False
    host = ""
    for k, v in scope.get("headers", []):
        if k == b"x-forwarded-proto":
            return v.decode("latin-1").split(",")[-1].strip().lower() == "https"
        if k == b"host":
            host = v.decode("latin-1").strip().lower()
    # Repli : un proxy de confiance qui n'envoie pas X-Forwarded-Proto mais transmet l'hôte public (PUBLIC_SITE_URL en
    # https) : le TLS est terminé par ce proxy pour ce nom de domaine. Hors proxy de confiance, jamais (voir plus haut).
    return bool(site_host) and host == site_host.lower()


class SecureCookieMiddleware:
    """Ajoute l'attribut Secure au cookie de session uniquement quand la requête est arrivée en HTTPS (site public
    derrière le proxy) : l'accès direct en http (LAN) continue de fonctionner."""

    def __init__(self, app, trusted: frozenset[str], cookie: str = "discordiabot_session", site_host: str = ""):
        self.app = app
        self.trusted = trusted
        self.site_host = site_host
        self.prefix = cookie.encode() + b"="

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not is_https(scope, self.trusted, self.site_host):
            return await self.app(scope, receive, send)

        async def send_wrapped(message):
            if message["type"] == "http.response.start":
                headers = []
                for k, v in message.get("headers", []):
                    if k.lower() == b"set-cookie" and v.startswith(self.prefix) and b"; secure" not in v.lower():
                        v += b"; Secure"
                    headers.append((k, v))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_wrapped)


class Limiter:
    """Fenêtre glissante en mémoire + blocages temporaires de connexion."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.hits: dict[tuple[str, str], deque[float]] = {}
        self.fails: dict[str, deque[float]] = {}
        self.blocked: dict[str, float] = {}
        self._swept = clock()

    def hit(self, ip: str, bucket: str, limit: int, window: float = WINDOW) -> float:
        """Enregistre une requête ; renvoie 0 si autorisée, sinon le nombre de secondes à attendre."""
        now = self.clock()
        self.sweep(now)
        q = self.hits.setdefault((ip, bucket), deque())
        while q and q[0] <= now - window:
            q.popleft()
        if len(q) >= limit:
            return max(1.0, q[0] + window - now)
        q.append(now)
        return 0.0

    # --- connexion ---
    def login_blocked(self, ip: str) -> float:
        until = self.blocked.get(ip, 0.0)
        now = self.clock()
        if until > now:
            return until - now
        self.blocked.pop(ip, None)
        return 0.0

    def login_failed(self, ip: str) -> None:
        now = self.clock()
        q = self.fails.setdefault(ip, deque())
        while q and q[0] <= now - LOGIN_FAIL_WINDOW:
            q.popleft()
        q.append(now)
        if len(q) >= LOGIN_MAX_FAILURES:
            self.blocked[ip] = now + LOGIN_BLOCK
            q.clear()

    def login_ok(self, ip: str) -> None:
        self.fails.pop(ip, None)

    def sweep(self, now: float | None = None) -> None:
        now = self.clock() if now is None else now
        if now - self._swept < SWEEP_EVERY:
            return
        self._swept = now
        for key in [k for k, q in self.hits.items() if not q or q[-1] <= now - WINDOW]:
            del self.hits[key]
        for ip in [i for i, q in self.fails.items() if not q or q[-1] <= now - LOGIN_FAIL_WINDOW]:
            del self.fails[ip]
        for ip in [i for i, t in self.blocked.items() if t <= now]:
            del self.blocked[ip]


ASSET_LIMIT = 1500          # requêtes / minute / IP sur les images et polices locales (une page en charge ~100)
_ASSET_PATH = re.compile(r"^/public/[a-z0-9_-]+/(icone|static)/")


def is_asset(method: str, path: str) -> bool:
    """Images et polices servies depuis le disque : peu coûteuses, comptées à part (limite large)."""
    return method in _SAFE and bool(_ASSET_PATH.match(path))


def is_heavy(method: str, path: str) -> bool:
    return method not in _SAFE or bool(_HEAVY_PATH.search(path))


def _origin_ok(headers: dict[bytes, bytes], allowed_hosts: set[str]) -> bool:
    """Contrôle d'origine d'un POST : Origin (ou à défaut Referer) doit viser l'hôte servi.
    Les clients sans ces en-têtes (pas un navigateur) ne sont pas exposés au CSRF."""
    origin = headers.get(b"origin")
    if origin is None:
        ref = headers.get(b"referer")
        if ref is None:
            return True
        origin = ref
    host = urlparse(origin.decode("latin-1")).netloc.lower()
    return bool(host) and host in allowed_hosts


class SecurityMiddleware:
    """ASGI pur : limitation de débit sur /public, CSRF (Origin) hors /public, en-têtes de sécurité partout."""

    def __init__(self, app, limiter: Limiter, trusted: frozenset[str], public_url: str = "",
                 public_only: bool = False, site_url: str = "", site_hsts_subdomains: bool = False,
                 img_hosts: tuple[str, ...] = (), matomo_origin: str = ""):
        self.app = app
        self.csp = build_csp(img_hosts, matomo_origin=matomo_origin).encode()
        self.limiter = limiter
        self.trusted = trusted
        self.public_only = public_only
        # Site public avec PUBLIC_SITE_URL : HSTS seulement si cette URL est https ET que la requête est réellement
        # arrivée en HTTPS (is_https). Sinon (tableau de bord, ou site public sans PUBLIC_SITE_URL) : règle historique
        # fondée sur public_url.
        self.site_mode = bool(public_only and site_url)
        if self.site_mode:
            self.hsts = site_url.startswith("https://")
            self.hsts_value = b"max-age=31536000" + (b"; includeSubDomains" if site_hsts_subdomains else b"")
            self.extra_hosts = {urlparse(site_url).netloc.lower()} - {""}
            self.site_host = urlparse(site_url).netloc.lower() if site_url.startswith("https://") else ""
        else:
            self.site_host = ""
            self.hsts = public_url.startswith("https://")
            self.hsts_value = b"max-age=31536000; includeSubDomains"
            self.extra_hosts = {urlparse(public_url).netloc.lower()} - {""}

    def _headers(self, scope=None) -> list[tuple[bytes, bytes]]:
        h = [
            (b"content-security-policy", self.csp),
            (b"x-content-type-options", b"nosniff"),
            (b"referrer-policy", b"strict-origin-when-cross-origin"),
            (b"x-frame-options", b"DENY"),
            (b"permissions-policy", b"geolocation=(), microphone=(), camera=(), payment=(), usb=(), "
                                    b"interest-cohort=()"),
            (b"cross-origin-opener-policy", b"same-origin"),
        ]
        if self.hsts and (not self.site_mode or is_https(scope, self.trusted, self.site_host)):
            h.append((b"strict-transport-security", self.hsts_value))
        return h

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        method, path = scope["method"], scope["path"]
        headers = dict(scope.get("headers", []))
        deny = None
        if path == "/public" or path.startswith("/public/"):
            ip = client_ip(scope, self.trusted)
            if is_asset(method, path):
                wait = self.limiter.hit(ip, "assets", ASSET_LIMIT)
            else:
                wait = self.limiter.hit(ip, "public", PUBLIC_LIMIT)
                if not wait and is_heavy(method, path):
                    wait = self.limiter.hit(ip, "heavy", HEAVY_LIMIT)
            if wait:
                deny = PlainTextResponse("Trop de requêtes : réessayez dans un instant.", status_code=429,
                                         headers={"Retry-After": str(int(wait) + 1)})
        elif method not in _SAFE:
            allowed = {headers.get(b"host", b"").decode("latin-1").lower()} | self.extra_hosts
            if not _origin_ok(headers, allowed):
                deny = PlainTextResponse("Requête refusée (origine inattendue).", status_code=403)

        extra = self._headers(scope)

        async def send_wrapped(message):
            if message["type"] == "http.response.start":
                have = {k.lower() for k, _ in message.get("headers", [])}
                message = {**message, "headers": list(message.get("headers", [])) +
                           [(k, v) for k, v in extra if k not in have]}
            await send(message)

        if deny is not None:
            return await deny(scope, receive, send_wrapped)
        await self.app(scope, receive, send_wrapped)


__all__ = ["Limiter", "SecurityMiddleware", "SecureCookieMiddleware", "is_https", "client_ip", "is_heavy", "JSONResponse"]
