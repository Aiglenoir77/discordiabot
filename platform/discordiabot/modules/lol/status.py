"""État des serveurs Riot (/lol/status/v4/platform-data) en cache mémoire, chargé en tâche de fond.

Jamais d'appel Riot synchrone dans une requête web : notices() lit uniquement le cache et planifie si besoin
une actualisation en arrière-plan (background=True)."""
from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from discordiabot.i18n import lazy_gettext

from . import logic
from .riot import RiotError

if TYPE_CHECKING:
    from .module import LolModule

MAX_AGE = 600.0
RETRY_AFTER = 300.0
_SEV_ORDER = {"critical": 0, "warning": 1, "info": 2}
_SEV_LABELS = {
    "critical": lazy_gettext("Incident majeur"),
    "warning": lazy_gettext("Perturbation"),
    "info": lazy_gettext("Maintenance"),
}


def _pick_title(titles: Any, lang: str) -> str:
    if not isinstance(titles, list):
        return ""
    prefs = ("fr_FR", "fr", "en_US", "en_GB", "en") if str(lang).startswith("fr") else ("en_US", "en_GB", "en", "fr_FR")  # i18n: ok
    by_loc = {str(t.get("locale") or ""): str(t.get("content") or "").strip()
              for t in titles if isinstance(t, dict) and t.get("content")}
    for loc in prefs:
        if by_loc.get(loc):
            return by_loc[loc][:160]
    for val in by_loc.values():
        if val:
            return val[:160]
    return ""


def extract_notices(raw: Any, lang: str = "fr") -> list[dict[str, str]]:
    """Extrait au plus 3 incidents/maintenances actifs depuis platform-data."""
    if not isinstance(raw, dict):
        return []
    out: list[dict[str, str]] = []
    for kind, key in (("incident", "incidents"), ("maintenance", "maintenances")):
        for item in raw.get(key) or []:
            if not isinstance(item, dict):
                continue
            title = _pick_title(item.get("titles"), lang)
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
            out.append({
                "kind": kind,
                "severity": sev,
                "label": str(_SEV_LABELS.get(sev, _SEV_LABELS["info"])),
                "title": title,
            })
    out.sort(key=lambda x: (_SEV_ORDER.get(x["severity"], 9), x["kind"]))
    return out[:3]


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
        return extract_notices(hit[1], lang) if hit else []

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
