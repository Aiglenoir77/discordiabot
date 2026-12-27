"""Client de l'API Riot (aiohttp) : limiteur à deux fenêtres, file d'attente, 429/Retry-After, cache, Data Dragon.

Clé de développement : 20 requêtes/s et 100 requêtes/2 min. Le limiteur est global (plus strict que les limites
par valeur de routage de Riot) et lit X-App-Rate-Limit pour s'adapter à une clé personnelle/production.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections import deque
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import quote

import aiohttp

from . import logic
from discordiabot.i18n import _

log = logging.getLogger("discordiabot.lol")

TIMEOUT = aiohttp.ClientTimeout(total=10, connect=5)
MAX_BYTES = 8 * 1024 * 1024
USER_AGENT = "DiscordiaBot/1.0 (bot Discord communautaire)"
DEV_LIMITS: list[tuple[int, float]] = [(20, 1.0), (100, 120.0)]

# Transport : (url, en-têtes) -> (statut HTTP, en-têtes de réponse, corps brut)
Transport = Callable[[str, dict[str, str]], Awaitable[tuple[int, dict[str, str], bytes]]]


class RiotError(Exception):
    """Erreur d'appel Riot, message en français prêt à afficher."""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


class KeyMissing(RiotError):
    """Aucune clé API configurée."""


class KeyRejected(RiotError):
    """Clé refusée (401/403) : expirée, révoquée ou mal copiée."""


class PuuidInvalid(RiotError):
    """HTTP 400 « Exception decrypting <puuid> » : puuid chiffré avec une ancienne clé API (clé regénérée)."""

    def __init__(self, puuid: str = "", status: int = 400):
        super().__init__(_("identifiant Riot (puuid) invalide : enregistré avec une ancienne clé API"), status)
        self.puuid = puuid


def decrypt_error_puuid(body: Any) -> str | None:
    """Corps d'un 400 → puuid fautif si c'est l'erreur « Exception decrypting » (chaîne vide si non lisible), sinon None."""
    try:
        data = json.loads(body) if isinstance(body, (bytes, str)) else body
        msg = str(((data or {}).get("status") or {}).get("message") or "")
    except (ValueError, AttributeError, TypeError):
        return None
    if "decrypting" not in msg.lower():
        return None
    return msg[msg.lower().index("decrypting") + 10:].strip()


class RateLimited(RiotError):
    """Limite atteinte : requête de fond abandonnée ou 429 persistant."""


# --- limiteur ------------------------------------------------------------------------------------
class RateLimiter:
    """Fenêtres glissantes (ex. 20/1 s et 100/120 s), file FIFO, pénalité Retry-After.

    Les requêtes de fond (suivi automatique) laissent une réserve dans la grande fenêtre pour que les commandes
    des membres passent toujours, et abandonnent au lieu d'attendre longtemps."""

    def __init__(self, limits: list[tuple[int, float]] | None = None, *, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep, background_reserve: int = 30,
                 background_max_wait: float = 3.0):
        self.limits = list(limits or DEV_LIMITS)
        self.clock = clock
        self.sleep = sleep
        self.background_reserve = background_reserve
        self.background_max_wait = background_max_wait
        self.stamps: deque[float] = deque()
        self.blocked_until = 0.0
        self._lock: asyncio.Lock | None = None
        self.waited = 0.0  # temps total passé à attendre (diagnostic)

    @property
    def lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    def _longest(self) -> float:
        return max(w for _, w in self.limits)

    def _purge(self, now: float) -> None:
        horizon = now - self._longest()
        while self.stamps and self.stamps[0] <= horizon:
            self.stamps.popleft()

    def count(self, window: float, now: float | None = None) -> int:
        now = self.clock() if now is None else now
        return sum(1 for s in self.stamps if s > now - window)

    def wait_time(self, now: float, background: bool = False) -> float:
        """Secondes à attendre avant de pouvoir émettre une requête (0 = tout de suite)."""
        self._purge(now)
        wait = max(0.0, self.blocked_until - now)
        longest = self._longest()
        for limit, window in self.limits:
            cap = limit
            if background and window == longest:
                cap = max(1, limit - min(self.background_reserve, limit - 1))
            recent = [s for s in self.stamps if s > now - window]
            if len(recent) >= cap:
                oldest_to_expire = recent[len(recent) - cap]
                wait = max(wait, oldest_to_expire + window - now)
        return wait

    async def acquire(self, background: bool = False) -> None:
        async with self.lock:  # file d'attente : une requête à la fois décide de son créneau
            while True:
                now = self.clock()
                w = self.wait_time(now, background)
                if w <= 0:
                    self.stamps.append(now)
                    return
                if background and w > self.background_max_wait:
                    raise RateLimited(_("limite de requêtes proche : suivi reporté"), 429)
                self.waited += w
                await self.sleep(w + 0.01)

    def penalize(self, seconds: float) -> None:
        self.blocked_until = max(self.blocked_until, self.clock() + max(0.0, seconds))

    def update_limits(self, header: str | None) -> None:
        """« 20:1,100:120 » → limites de la clé (personnelle ou production)."""
        if not header:
            return
        parsed = []
        for part in header.split(","):
            try:
                n, w = part.strip().split(":")
                parsed.append((int(n), float(w)))
            except ValueError:
                return
        if parsed and parsed != self.limits:
            self.limits = parsed

    def usage(self) -> dict[str, Any]:
        now = self.clock()
        return {"windows": [{"limit": n, "window": int(w), "used": self.count(w, now)} for n, w in self.limits],
                "blocked": max(0.0, round(self.blocked_until - now, 1))}


# --- cache ---------------------------------------------------------------------------------------
class TTLCache:
    def __init__(self, clock: Callable[[], float] = time.monotonic, max_items: int = 2000):
        self.clock = clock
        self.max_items = max_items
        self.data: dict[Any, tuple[float, Any]] = {}

    def get(self, key: Any) -> tuple[bool, Any]:
        hit = self.data.get(key)
        if hit is None:
            return False, None
        if hit[0] < self.clock():
            self.data.pop(key, None)
            return False, None
        return True, hit[1]

    def set(self, key: Any, value: Any, ttl: float) -> None:
        if len(self.data) >= self.max_items:
            now = self.clock()
            for k in [k for k, (exp, _) in self.data.items() if exp < now]:
                self.data.pop(k, None)
            if len(self.data) >= self.max_items:
                self.data.clear()
        self.data[key] = (self.clock() + ttl, value)

    def drop(self, prefix: str) -> None:
        for k in [k for k in self.data if isinstance(k, tuple) and k and k[0] == prefix]:
            self.data.pop(k, None)

    def clear(self) -> None:
        self.data.clear()

    def drop_value(self, value: str) -> int:
        """Supprime les entrées dont la clé contient cette valeur (ex. un puuid périmé)."""
        keys = [k for k in self.data if isinstance(k, tuple) and value in k]
        for k in keys:
            self.data.pop(k, None)
        return len(keys)


TTL_ACCOUNT = 24 * 3600
TTL_SUMMONER = 3600
TTL_RANK = 600
TTL_MASTERY = 3600
TTL_LIVE = 60
TTL_ROTATION = 3600
TTL_CLASH_TOURNAMENTS = 3 * 3600
TTL_CLASH_PLAYER = 1800
TTL_STATUS = 600
TTL_APEX = 6 * 3600


# --- HTTP partagé --------------------------------------------------------------------------------
class Http:
    """Session aiohttp réutilisée, créée dans la boucle courante."""

    def __init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None

    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
        return self._session

    async def get(self, url: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        async with self.session().get(url, headers=headers) as resp:
            chunks, size = [], 0
            async for chunk in resp.content.iter_chunked(64 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise RiotError(_("réponse trop volumineuse"))
                chunks.append(chunk)
            return resp.status, {k: v for k, v in resp.headers.items()}, b"".join(chunks)

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None


def _fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:16]


# --- client Riot ---------------------------------------------------------------------------------
class RiotClient:
    def __init__(self, key_provider: Callable[[], Awaitable[str | None]], *, transport: Transport | None = None,
                 limiter: RateLimiter | None = None, cache: TTLCache | None = None,
                 sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep, clock: Callable[[], float] = time.time):
        self.key_provider = key_provider
        self.http = Http()
        self.transport: Transport = transport or self.http.get
        self.limiter = limiter or RateLimiter()
        self.cache = cache or TTLCache()
        self.sleep = sleep
        self.clock = clock
        # état de la clé, affiché dans le web : unknown | ok | missing | invalid
        self.key_state = "unknown"
        self.last_error = ""
        self.last_ok_at: float | None = None
        self.invalid_at: float | None = None
        self._invalid_fp: str | None = None
        self.requests = 0

    async def close(self) -> None:
        await self.http.close()

    async def _key(self) -> str:
        key = (await self.key_provider() or "").strip()
        if not key:
            self.key_state = "missing"
            raise KeyMissing(_("aucune clé API Riot configurée (RIOT_API_KEY)"))
        fp = _fingerprint(key)
        if self._invalid_fp == fp and self.invalid_at and self.clock() - self.invalid_at < 600:
            raise KeyRejected(_("clé API Riot refusée (expirée ou invalide)"), 401)
        if self._invalid_fp and self._invalid_fp != fp:
            self._invalid_fp, self.invalid_at = None, None  # nouvelle clé : on réessaie
            self.key_state = "unknown"
        return key

    def reset_key_state(self) -> None:
        self._invalid_fp, self.invalid_at = None, None
        self.key_state = "unknown"
        self.cache.clear()

    async def get(self, url: str, *, background: bool = False, attempts: int = 3) -> Any:
        """GET JSON. None si 404. Lève KeyMissing / KeyRejected / RateLimited / RiotError."""
        key = await self._key()
        last = ""
        for attempt in range(attempts):
            await self.limiter.acquire(background)
            self.requests += 1
            try:
                status, headers, body = await self.transport(url, {"X-Riot-Token": key, "Accept": "application/json"})
            except asyncio.TimeoutError:
                last = _("délai de réponse dépassé")
                await self.sleep(1)
                continue
            except aiohttp.ClientError as exc:
                last = _("réseau indisponible (%(name)s)", name=exc.__class__.__name__)
                await self.sleep(1)
                continue
            headers = {k.lower(): v for k, v in (headers or {}).items()}
            self.limiter.update_limits(headers.get("x-app-rate-limit"))
            if status == 200:
                self.key_state, self.last_ok_at = "ok", self.clock()
                try:
                    return json.loads(body) if isinstance(body, (bytes, str)) else body
                except ValueError as exc:
                    raise RiotError(_("réponse Riot illisible"), status) from exc
            if status == 404:
                self.key_state, self.last_ok_at = "ok", self.clock()
                return None
            if status in (401, 403):
                self.key_state = "invalid"
                self.invalid_at = self.clock()
                self._invalid_fp = _fingerprint(key)
                self.last_error = _("clé refusée par Riot (HTTP %(status)s) : expirée ou invalide", status=status)
                raise KeyRejected(self.last_error, status)
            if status == 429:
                try:
                    retry = float(headers.get("retry-after") or 0)
                except ValueError:
                    retry = 0
                retry = retry or 2.0
                self.limiter.penalize(retry)
                last = _("limite Riot atteinte (attente %(retry)s s)", retry=format(retry, ".0f"))
                if background or retry > 30:
                    raise RateLimited(last, 429)
                continue  # acquire() attend la fin de la pénalité
            if status >= 500:
                last = _("service Riot indisponible (HTTP %(status)s)", status=status)
                await self.sleep(1 + attempt)
                continue
            if status == 400:
                bad = decrypt_error_puuid(body)
                if bad is not None:
                    raise PuuidInvalid(bad)
            raise RiotError(_("requête refusée par Riot (HTTP %(status)s)", status=status), status)
        self.last_error = last
        if "limite" in last:
            raise RateLimited(last, 429)
        raise RiotError(last or _("échec de la requête Riot"))

    async def _cached(self, key: tuple, ttl: float, url: str, *, background: bool = False, fresh: bool = False):
        if not fresh:
            hit, value = self.cache.get(key)
            if hit:
                return value
        value = await self.get(url, background=background)
        self.cache.set(key, value, ttl)
        return value

    # --- endpoints -----------------------------------------------------------------------------
    async def account_by_riot_id(self, game_name: str, tag_line: str, platform: str, **kw) -> dict | None:
        host = logic.region_host(platform, "account")
        url = f"{host}/riot/account/v1/accounts/by-riot-id/{quote(game_name, safe='')}/{quote(tag_line, safe='')}"
        return await self._cached(("account", game_name.lower(), tag_line.lower(), host), TTL_ACCOUNT, url, **kw)

    async def active_shard(self, puuid: str, platform: str, **kw) -> dict | None:
        host = logic.region_host(platform, "account")
        url = f"{host}/riot/account/v1/active-shards/by-game/lol/by-puuid/{quote(puuid, safe='')}"
        return await self._cached(("shard", puuid, host), TTL_ACCOUNT, url, **kw)

    async def account_by_puuid(self, puuid: str, platform: str, **kw) -> dict | None:
        host = logic.region_host(platform, "account")
        url = f"{host}/riot/account/v1/accounts/by-puuid/{quote(puuid, safe='')}"
        return await self._cached(("account_p", puuid, host), TTL_ACCOUNT, url, **kw)

    async def summoner(self, puuid: str, platform: str, **kw) -> dict | None:
        url = f"{logic.platform_host(platform)}/lol/summoner/v4/summoners/by-puuid/{quote(puuid, safe='')}"
        return await self._cached(("summoner", puuid, platform), TTL_SUMMONER, url, **kw)

    async def league_entries(self, puuid: str, platform: str, **kw) -> list[dict]:
        url = f"{logic.platform_host(platform)}/lol/league/v4/entries/by-puuid/{quote(puuid, safe='')}"
        return await self._cached(("rank", puuid, platform), TTL_RANK, url, **kw) or []

    async def all_masteries(self, puuid: str, platform: str, **kw) -> list[dict]:
        url = (f"{logic.platform_host(platform)}/lol/champion-mastery/v4/champion-masteries/by-puuid/"
               f"{quote(puuid, safe='')}")
        return await self._cached(("mastery_all", puuid, platform), TTL_MASTERY, url, **kw) or []

    async def mastery_score(self, puuid: str, platform: str, **kw) -> int | None:
        url = (f"{logic.platform_host(platform)}/lol/champion-mastery/v4/scores/by-puuid/"
               f"{quote(puuid, safe='')}")
        val = await self._cached(("mastery_score", puuid, platform), TTL_MASTERY, url, **kw)
        return int(val) if isinstance(val, (int, float)) and not isinstance(val, bool) else None

    async def apex_league(self, tier: str, platform: str, queue: str = "RANKED_SOLO_5x5", **kw) -> dict | None:
        ep = {"MASTER": "masterleagues", "GRANDMASTER": "grandmasterleagues",
              "CHALLENGER": "challengerleagues"}.get(str(tier or "").upper())
        if not ep:
            return None
        url = f"{logic.platform_host(platform)}/lol/league/v4/{ep}/by-queue/{quote(queue, safe='')}"
        return await self._cached(("apex", ep, queue, platform), TTL_APEX, url, **kw)

    async def top_mastery(self, puuid: str, platform: str, count: int = 3, **kw) -> list[dict]:
        url = (f"{logic.platform_host(platform)}/lol/champion-mastery/v4/champion-masteries/by-puuid/"
               f"{quote(puuid, safe='')}/top?count={int(count)}")
        return await self._cached(("mastery", puuid, platform, count), TTL_MASTERY, url, **kw) or []

    async def match_ids(self, puuid: str, platform: str, count: int = 5, *, background: bool = False,
                        start: int = 0) -> list[str]:
        url = (f"{logic.region_host(platform, 'match')}/lol/match/v5/matches/by-puuid/{quote(puuid, safe='')}"
               f"/ids?start={int(start)}&count={int(count)}")
        return await self.get(url, background=background) or []

    async def match(self, match_id: str, platform: str, *, background: bool = False) -> dict | None:
        url = f"{logic.region_host(platform, 'match')}/lol/match/v5/matches/{quote(match_id, safe='')}"
        return await self.get(url, background=background)

    async def timeline(self, match_id: str, platform: str, *, background: bool = False) -> dict | None:
        url = f"{logic.region_host(platform, 'match')}/lol/match/v5/matches/{quote(match_id, safe='')}/timeline"
        return await self.get(url, background=background)

    async def active_game(self, puuid: str, platform: str, **kw) -> dict | None:
        url = f"{logic.platform_host(platform)}/lol/spectator/v5/active-games/by-summoner/{quote(puuid, safe='')}"
        return await self._cached(("live", puuid, platform), TTL_LIVE, url, **kw)

    async def champion_rotations(self, platform: str, **kw) -> dict | None:
        url = f"{logic.platform_host(platform)}/lol/platform/v3/champion-rotations"
        return await self._cached(("rotation", platform), TTL_ROTATION, url, **kw)

    async def clash_tournaments(self, platform: str, **kw) -> list[dict]:
        url = f"{logic.platform_host(platform)}/lol/clash/v1/tournaments"
        return await self._cached(("clash_t", platform), TTL_CLASH_TOURNAMENTS, url, **kw) or []

    async def clash_player(self, puuid: str, platform: str, **kw) -> list[dict]:
        url = f"{logic.platform_host(platform)}/lol/clash/v1/players/by-puuid/{quote(puuid, safe='')}"
        return await self._cached(("clash_p", puuid, platform), TTL_CLASH_PLAYER, url, **kw) or []

    async def clash_team(self, team_id: Any, platform: str, **kw) -> dict | None:
        url = f"{logic.platform_host(platform)}/lol/clash/v1/teams/{quote(str(team_id), safe='')}"
        return await self._cached(("clash_team", str(team_id), platform), TTL_CLASH_PLAYER, url, **kw)

    async def platform_status(self, platform: str) -> dict | None:
        return await self.get(f"{logic.platform_host(platform)}/lol/status/v4/platform-data")

    async def platform_status_cached(self, platform: str, **kw) -> dict | None:
        url = f"{logic.platform_host(platform)}/lol/status/v4/platform-data"
        return await self._cached(("status", platform), TTL_STATUS, url, **kw)

    async def challenge_percentiles(self, platform: str, **kw) -> dict[str, Any]:
        url = f"{logic.platform_host(platform)}/lol/challenges/v1/challenges/percentiles"
        return await self._cached(("chal_pct", platform), TTL_ROTATION, url, **kw) or {}

    async def challenge_configs(self, platform: str, **kw) -> list[dict]:
        url = f"{logic.platform_host(platform)}/lol/challenges/v1/challenges/config"
        return await self._cached(("chal_cfg", platform), TTL_ROTATION, url, **kw) or []

    async def player_challenges(self, puuid: str, platform: str, **kw) -> dict | None:
        url = f"{logic.platform_host(platform)}/lol/challenges/v1/player-data/{quote(puuid, safe='')}"
        return await self._cached(("chal_p", puuid, platform), TTL_MASTERY, url, **kw)


# --- Data Dragon -----------------------------------------------------------------------------------
DDRAGON = "https://ddragon.leagueoflegends.com"
DDRAGON_REFRESH = 24 * 3600


class DataDragon:
    """Version courante, champions et sorts en français, mis en cache sur disque (rafraîchi chaque jour)."""

    def __init__(self, directory: Path, http: Http | None = None, *, clock: Callable[[], float] = time.time):
        self.directory = Path(directory)
        self.http = http or Http()
        self.clock = clock
        self.version: str = ""
        self.fetched_at: float = 0.0
        self.champions: dict[str, dict[str, str]] = {}  # clé numérique → {"id", "name"}
        self.spells: dict[str, dict[str, str]] = {}
        self.runes: dict[str, dict[str, str]] = {}  # id de rune ou d'arbre → {"name", "icon" (chemin CDN)}
        self.last_error = ""
        self._loaded = False

    def load_disk(self) -> bool:
        self._loaded = True
        try:
            meta = json.loads((self.directory / "meta.json").read_text("utf-8"))
            self.version = str(meta.get("version") or "")
            self.fetched_at = float(meta.get("fetched_at") or 0)
            self.champions = json.loads((self.directory / "champions_fr.json").read_text("utf-8"))
            spells = self.directory / "spells_fr.json"
            self.spells = json.loads(spells.read_text("utf-8")) if spells.exists() else {}
            runes = self.directory / "runes_fr.json"
            try:
                self.runes = json.loads(runes.read_text("utf-8")) if runes.exists() else {}
            except (OSError, ValueError):
                self.runes = {}
            return bool(self.champions)
        except (OSError, ValueError):
            return False

    def _ensure_loaded(self) -> None:
        if not self._loaded:
            self.load_disk()

    async def _json(self, url: str) -> Any:
        status, _ignore, body = await self.http.get(url, {"Accept": "application/json"})
        if status != 200:
            raise RiotError(_("Data Dragon a répondu HTTP %(status)s", status=status), status)
        return json.loads(body)

    async def refresh(self, force: bool = False) -> bool:
        """Télécharge la version courante si nécessaire. Ne lève jamais ; renvoie True si les données sont prêtes."""
        self._ensure_loaded()
        if not force and self.champions and self.clock() - self.fetched_at < DDRAGON_REFRESH:
            return True
        try:
            versions = await self._json(f"{DDRAGON}/api/versions.json")
            version = str(versions[0])
            if version != self.version or not self.champions:
                champs = await self._json(f"{DDRAGON}/cdn/{version}/data/fr_FR/champion.json")
                self.champions = {str(c["key"]): {"id": c["id"], "name": c["name"]}
                                  for c in (champs.get("data") or {}).values()}
                try:
                    spells = await self._json(f"{DDRAGON}/cdn/{version}/data/fr_FR/summoner.json")
                    self.spells = {str(s["key"]): {"id": s["id"], "name": s["name"]}
                                   for s in (spells.get("data") or {}).values()}
                except (RiotError, ValueError, KeyError):
                    pass
                self.version = version
            self.fetched_at = self.clock()
            self.last_error = ""
            self._save()
            return True
        except Exception as exc:  # noqa: BLE001 — hors ligne : on garde le cache disque
            self.last_error = str(exc)[:200] or exc.__class__.__name__
            log.info("lol : Data Dragon indisponible (%s)", self.last_error)
            return bool(self.champions)

    def _save(self) -> None:
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            (self.directory / "champions_fr.json").write_text(json.dumps(self.champions, ensure_ascii=False), "utf-8")
            (self.directory / "spells_fr.json").write_text(json.dumps(self.spells, ensure_ascii=False), "utf-8")
            (self.directory / "meta.json").write_text(json.dumps({"version": self.version,
                                                                   "fetched_at": self.fetched_at}), "utf-8")
        except OSError:
            log.warning("lol : écriture du cache Data Dragon impossible")

    # --- accès ---------------------------------------------------------------------------------
    def champion_name(self, champion_id: Any, fallback: str = "") -> str:
        self._ensure_loaded()
        c = self.champions.get(str(champion_id))
        return c["name"] if c else (fallback or "?")

    def champion_icon(self, champion_id: Any, fallback_id: str = "") -> str | None:
        self._ensure_loaded()
        c = self.champions.get(str(champion_id))
        cid = c["id"] if c else fallback_id
        if not cid or not self.version:
            return None
        return f"{DDRAGON}/cdn/{self.version}/img/champion/{cid}.png"

    def profile_icon(self, icon_id: Any) -> str | None:
        self._ensure_loaded()
        if icon_id in (None, "") or not self.version:
            return None
        return f"{DDRAGON}/cdn/{self.version}/img/profileicon/{int(icon_id)}.png"

    async def ensure_runes(self) -> bool:
        """Table des runes (id → nom français, chemin d'icône), téléchargée une fois puis gardée sur disque."""
        self._ensure_loaded()
        if self.runes:
            return True
        if not self.version:
            return False
        try:
            data = await self._json(f"{DDRAGON}/cdn/{self.version}/data/fr_FR/runesReforged.json")
            runes: dict[str, dict[str, str]] = {}
            for tree in data:
                runes[str(tree["id"])] = {"name": tree.get("name") or "", "icon": tree.get("icon") or ""}
                for slot in tree.get("slots") or []:
                    for r in slot.get("runes") or []:
                        runes[str(r["id"])] = {"name": r.get("name") or "", "icon": r.get("icon") or ""}
            self.runes = runes
            self.directory.mkdir(parents=True, exist_ok=True)
            (self.directory / "runes_fr.json").write_text(json.dumps(runes, ensure_ascii=False), "utf-8")
            return True
        except Exception as exc:  # noqa: BLE001 — hors ligne : pas d'icônes de runes
            log.info("lol : runes Data Dragon indisponibles (%s)", exc)
            return False

    def rune_name(self, rune_id: Any) -> str:
        self._ensure_loaded()
        return (self.runes.get(str(rune_id)) or {}).get("name", "")

    def spell_icon_id(self, spell_id: Any) -> str:
        self._ensure_loaded()
        return (self.spells.get(str(spell_id)) or {}).get("id", "")

    def spell_name(self, spell_id: Any) -> str:
        self._ensure_loaded()
        s = self.spells.get(str(spell_id))
        return s["name"] if s else ""
