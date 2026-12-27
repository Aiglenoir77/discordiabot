"""État des serveurs Riot (/lol/status/v4/platform-data) en cache mémoire, chargé en tâche de fond.

Jamais d'appel Riot synchrone dans une requête web : notices() lit uniquement le cache et planifie si besoin
une actualisation en arrière-plan (background=True)."""
from __future__ import annotations

import asyncio
import hashlib
from typing import TYPE_CHECKING, Any

import discord

from discordiabot.i18n import _, lazy_gettext

from . import logic
from .riot import RiotError

if TYPE_CHECKING:
    from .module import LolModule

MAX_AGE = 600.0
RETRY_AFTER = 300.0
STATUS_URL = "https://status.riotgames.com/lol?region={platform}&locale={locale}"
_SEV_ORDER = {"critical": 0, "warning": 1, "info": 2}
_SEV_LABELS = {
    "critical": lazy_gettext("Incident majeur"),
    "warning": lazy_gettext("Perturbation"),
    "info": lazy_gettext("Maintenance"),
}
_SEV_COLORS = {"critical": 0xFF5D6C, "warning": 0xD9BB7C, "info": 0x0AC8B9}
_SEV_ICONS = {"critical": "🚨", "warning": "⚠️", "info": "ℹ️"}
_PLATFORM_NAMES = {
    "windows": "Windows",
    "macos": "macOS",
    "android": "Android",
    "ios": "iOS",
    "linux": "Linux",
}


def status_url(platform: str = logic.DEFAULT_PLATFORM, lang: str = "fr") -> str:
    """URL officielle Riot Service Status ciblée sur LoL, la région et la langue."""
    plat = logic.normalize_platform(platform)
    loc = "fr_FR" if str(lang).startswith("fr") else "en_US"  # i18n: ok
    return STATUS_URL.format(platform=plat, locale=loc)


def _clip(text: str, limit: int) -> str:
    s = " ".join(str(text or "").split())
    if len(s) <= limit:
        return s
    cut = s[:max(0, limit - 1)]
    sp = cut.rfind(" ")
    if sp > limit * 0.6:
        cut = cut[:sp]
    return cut.rstrip(" ,;:·-") + "…"


def _pick_localized(entries: Any, lang: str, limit: int = 160) -> str:
    if not isinstance(entries, list):
        return ""
    prefs = ("fr_FR", "fr", "en_US", "en_GB", "en") if str(lang).startswith("fr") else ("en_US", "en_GB", "en", "fr_FR")  # i18n: ok
    by_loc = {
        str(t.get("locale") or ""): str(t.get("content") or "").strip()
        for t in entries if isinstance(t, dict) and t.get("content")
    }
    for loc in prefs:
        if by_loc.get(loc):
            return _clip(by_loc[loc], limit)
    for val in by_loc.values():
        if val:
            return _clip(val, limit)
    return ""


def _pick_detail(updates: Any, lang: str, title: str, limit: int = 240) -> str:
    if not isinstance(updates, list):
        return ""
    for upd in updates:
        if not isinstance(upd, dict) or upd.get("publish") is False:
            continue
        text = _pick_localized(upd.get("translations"), lang, limit=limit)
        if text and text.casefold().rstrip(".!") != title.casefold().rstrip(".!"):
            return text
    return ""


def _format_platforms(raw_plats: Any) -> str:
    if not isinstance(raw_plats, list):
        return ""
    out: list[str] = []
    for p in raw_plats:
        k = str(p or "").strip().lower()
        if not k:
            continue
        lbl = _PLATFORM_NAMES.get(k, k)
        if lbl not in out:
            out.append(lbl)
    return ", ".join(out)


def extract_notices(
    raw: Any,
    lang: str = "fr",
    platform: str = logic.DEFAULT_PLATFORM,
    *,
    limit: int | None = 3,
) -> list[dict[str, str]]:
    """Extrait les incidents/maintenances actifs depuis platform-data (triés par gravité)."""
    if not isinstance(raw, dict):
        return []
    url = status_url(platform, lang)
    out: list[dict[str, str]] = []
    for kind, key in (("incident", "incidents"), ("maintenance", "maintenances")):
        for item in raw.get(key) or []:
            if not isinstance(item, dict):
                continue
            title = _pick_localized(item.get("titles"), lang, limit=160)
            if not title:
                continue
            sev_raw = str(item.get("incident_severity") or item.get("maintenance_status") or "info").lower()
            if sev_raw in ("critical", "high"):
                sev = "critical"
            elif sev_raw in ("warning", "in_progress", "scheduled") and kind == "incident":
                sev = "warning"
            elif kind == "maintenance" and sev_raw == "in_progress":
                sev = "warning"
            else:
                sev = "info"
            nid = str(item.get("id") or "").strip()
            ident = nid or hashlib.sha1(f"{kind}:{sev}:{title}".encode("utf-8")).hexdigest()[:12]
            out.append({
                "key": f"status:{kind}:{ident}",
                "id": nid,
                "kind": kind,
                "severity": sev,
                "label": str(_SEV_LABELS.get(sev, _SEV_LABELS["info"])),
                "title": title,
                "platforms": _format_platforms(item.get("platforms")),
                "detail": _pick_detail(item.get("updates"), lang, title),
                "url": url,
            })
    out.sort(key=lambda x: (_SEV_ORDER.get(x["severity"], 9), x["kind"]))
    return out[:limit] if limit is not None else out


def status_embed(notice: dict[str, str], platform: str = logic.DEFAULT_PLATFORM, lang: str = "fr") -> discord.Embed:
    """Embed Discord prêt à publier pour un incident ou une maintenance Riot."""
    sev = notice.get("severity") or "info"
    icon = _SEV_ICONS.get(sev, "ℹ️")
    url = notice.get("url") or status_url(platform, lang)
    title = _clip(f"{icon} {notice.get('label') or ''} · {notice.get('title') or ''}", 256)
    detail = notice.get("detail") or ""
    link_line = _("[Voir l'annonce officielle Riot](%(url)s)", url=url)
    desc = f"{detail}\n\n{link_line}" if detail else link_line
    embed = discord.Embed(
        title=title,
        color=_SEV_COLORS.get(sev, 0x0AC8B9),
        url=url,
        description=desc[:4096],
    )
    plat_key = logic.normalize_platform(platform)
    embed.add_field(name=_("Serveur"), value=str(logic.PLATFORMS.get(plat_key, plat_key.upper())), inline=True)
    if notice.get("platforms"):
        embed.add_field(name=_("Plateformes"), value=notice["platforms"][:1024], inline=True)
    embed.set_footer(text="League of Legends · DiscordiaBot")
    return embed


class StatusLoader:
    def __init__(self, module: "LolModule"):
        self.module = module
        self.cache: dict[str, tuple[float, dict[str, Any] | None]] = {}
        self.tried: dict[str, float] = {}
        self.locks: dict[str, asyncio.Lock] = {}
        self.tasks: set[asyncio.Task] = set()

    def can_try(self, platform: str, now: float) -> bool:
        return now - self.tried.get(platform, -1e12) >= RETRY_AFTER

    def is_stale(self, platform: str, now: float) -> bool:
        hit = self.cache.get(platform)
        return hit is None or now - hit[0] >= MAX_AGE

    def notices(self, platform: str, lang: str = "fr", *, spawn: bool = True) -> list[dict[str, str]]:
        plat = logic.normalize_platform(platform)
        now = logic.now_ts()
        if spawn and self.is_stale(plat, now) and self.can_try(plat, now):
            self.spawn(plat)
        hit = self.cache.get(plat)
        return extract_notices(hit[1], lang, plat) if hit else []

    async def load(self, platform: str) -> str:
        plat = logic.normalize_platform(platform)
        now = logic.now_ts()
        if not self.is_stale(plat, now):
            return "cached"
        lock = self.locks.setdefault(plat, asyncio.Lock())
        if lock.locked():
            return "busy"
        async with lock:
            if not self.can_try(plat, now):
                return "recent"
            self.tried[plat] = now
            try:
                raw = await self.module.riot.platform_status_cached(plat, background=True, fresh=True)
            except RiotError as exc:
                return "nokey" if exc.__class__.__name__ in ("KeyMissing", "KeyRejected") else "error"
            except Exception:
                return "error"
            self.cache[plat] = (logic.now_ts(), raw if isinstance(raw, dict) else None)
            return "ok"

    def spawn(self, platform: str) -> None:
        async def run():
            try:
                await self.load(platform)
            except Exception:
                pass
        try:
            task = asyncio.get_running_loop().create_task(run())
        except RuntimeError:
            return
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)


def loader(module: "LolModule") -> StatusLoader:
    ld = getattr(module, "_status_loader", None)
    if ld is None:
        ld = module._status_loader = StatusLoader(module)
    return ld
