"""Accès réseau du module alerts : une session aiohttp réutilisée et le client Twitch (Helix)."""
from __future__ import annotations

import time
from typing import Any

import aiohttp

from discordiabot.i18n import _

from . import logic

TIMEOUT = aiohttp.ClientTimeout(total=15)
MAX_BYTES = 8 * 1024 * 1024
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) DiscordiaBot/1.0 (alertes de flux)"  # i18n: ok
# Sans ces cookies, YouTube renvoie la page de consentement au lieu de la page de la chaîne.
YOUTUBE_COOKIES = {"CONSENT": "YES+cb", "SOCS": "CAI"}

TWITCH_TOKEN_URL = "https://id.twitch.tv/oauth2/token"
TWITCH_STREAMS_URL = "https://api.twitch.tv/helix/streams"


class FetchError(Exception):
    """Échec réseau ou HTTP, message en français prêt à afficher."""


class Http:
    """Session aiohttp créée à la demande (dans la boucle courante) et fermée par close()."""

    def __init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None

    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=TIMEOUT, headers={"User-Agent": USER_AGENT, "Accept-Language": "fr-FR,fr;q=0.9"},
            )
        return self._session

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

    async def get_bytes(self, url: str, *, cookies: dict | None = None) -> bytes:
        try:
            async with self.session().get(url, cookies=cookies, allow_redirects=True) as resp:
                if resp.status >= 400:
                    raise FetchError(_("le serveur a répondu HTTP %(status)s", status=resp.status))
                chunks, size = [], 0
                async for chunk in resp.content.iter_chunked(64 * 1024):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise FetchError(_("réponse trop volumineuse"))
                    chunks.append(chunk)
                return b"".join(chunks)
        except FetchError:
            raise
        except TimeoutError as exc:
            raise FetchError(_("délai dépassé (15 s)")) from exc
        except aiohttp.ClientError as exc:
            raise FetchError(_("erreur réseau : %(err)s", err=exc.__class__.__name__)) from exc

    async def head_status(self, url: str, *, cookies: dict | None = None) -> int:
        """Code HTTP d'une requête HEAD sans suivre les redirections (0 en cas d'échec réseau)."""
        try:
            async with self.session().head(url, cookies=cookies, allow_redirects=False) as resp:
                return resp.status
        except (TimeoutError, aiohttp.ClientError):
            return 0

    async def request_json(self, method: str, url: str, **kwargs: Any) -> tuple[int, Any]:
        try:
            async with self.session().request(method, url, **kwargs) as resp:
                try:
                    payload = await resp.json(content_type=None)
                except ValueError:
                    payload = None
                return resp.status, payload
        except TimeoutError as exc:
            raise FetchError(_("délai dépassé (15 s)")) from exc
        except aiohttp.ClientError as exc:
            raise FetchError(_("erreur réseau : %(err)s", err=exc.__class__.__name__)) from exc


class TwitchClient:
    """Jeton d'application (client_credentials) mis en cache et renouvelé ; requêtes /helix/streams."""

    def __init__(self, http: Http):
        self.http = http
        self._token: str | None = None
        self._expires: float = 0.0
        self._key: tuple[str, str] | None = None

    def invalidate(self) -> None:
        self._token, self._expires = None, 0.0

    async def token(self, client_id: str, client_secret: str) -> str:
        key = (client_id, client_secret)
        if self._token and self._key == key and time.monotonic() < self._expires:
            return self._token
        status, payload = await self.http.request_json(
            "POST", TWITCH_TOKEN_URL,
            params={"client_id": client_id, "client_secret": client_secret, "grant_type": "client_credentials"},
        )
        if status != 200 or not isinstance(payload, dict) or not payload.get("access_token"):
            self.invalidate()
            if status in (400, 401, 403):
                raise FetchError(_("identifiants Twitch refusés (Client ID ou secret incorrect)"))
            raise FetchError(_("obtention du jeton Twitch impossible (HTTP %(status)s)", status=status))
        self._token, self._key = payload["access_token"], key
        self._expires = time.monotonic() + max(int(payload.get("expires_in") or 3600) - 120, 60)
        return self._token

    async def streams(self, client_id: str, client_secret: str, logins: list[str]) -> dict[str, dict[str, Any]]:
        """Lives en cours pour ces comptes : {login: élément}. Les comptes hors ligne sont absents."""
        result: dict[str, dict[str, Any]] = {}
        logins = sorted({l.lower() for l in logins if l})
        for i in range(0, len(logins), 100):
            chunk = logins[i:i + 100]
            params = [("user_login", l) for l in chunk] + [("first", "100")]
            for attempt in range(2):
                tok = await self.token(client_id, client_secret)
                status, payload = await self.http.request_json(
                    "GET", TWITCH_STREAMS_URL, params=params,
                    headers={"Client-Id": client_id, "Authorization": f"Bearer {tok}"},
                )
                if status == 401 and attempt == 0:
                    self.invalidate()  # jeton expiré ou révoqué : on en redemande un
                    continue
                if status != 200:
                    raise FetchError(f"API Twitch : HTTP {status}")
                result.update(logic.parse_twitch_streams(payload))
                break
        return result
