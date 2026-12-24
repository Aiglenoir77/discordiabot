"""Rangs des adversaires d'une partie publique : league-v4 par puuid, en tâche de fond, avec cache long.

Garde-fous : requêtes « fond » (réserve du limiteur), au plus 10 appels par partie, une seule tentative par partie
toutes les 30 minutes, un verrou par partie, un plafond global par heure (rank_loads_per_hour) et aucune erreur
visible si la clé est absente, refusée ou le quota bas. Jamais d'appel Riot dans le chemin de la requête.
Les puuid ne sortent jamais dans le HTML : ``display`` ne renvoie que des libellés.
"""
from __future__ import annotations

import asyncio
from collections import deque
from typing import TYPE_CHECKING, Any

from discordiabot.i18n import _

from . import logic
from .riot import KeyMissing, KeyRejected, RiotError

if TYPE_CHECKING:
    from .module import LolModule

TTL = 6 * 3600.0          # un rang en cache est jugé frais pendant 6 h
RETRY_AFTER = 1800.0      # une tentative par partie et par 30 min
MAX_PER_MATCH = 10
DEFAULT_CAP = 60
#: sigle de palier (anglais, sigle court) ; les paliers apex n'ont pas de division
ABBR = {"IRON": "I", "BRONZE": "B", "SILVER": "S", "GOLD": "G", "PLATINUM": "P", "EMERALD": "E", "DIAMOND": "D",
        "MASTER": "M", "GRANDMASTER": "GM", "CHALLENGER": "C"}
DIV_NUM = {"I": "1", "II": "2", "III": "3", "IV": "4"}
TIER_CLASS = {"IRON": "iron", "BRONZE": "bronze", "SILVER": "silver", "GOLD": "gold", "PLATINUM": "plat",
              "EMERALD": "emerald", "DIAMOND": "diamond", "MASTER": "master", "GRANDMASTER": "gm",
              "CHALLENGER": "chall"}


def abbreviate(tier: str | None, division: str | None) -> str:
    t = (tier or "").upper()
    if t not in ABBR:
        return ""
    return ABBR[t] if t in logic.APEX else ABBR[t] + DIV_NUM.get((division or "").upper(), "")


def display(tier: str | None, division: str | None = None, lp: int | None = None, *, known: bool = True) -> dict[str, str]:
    """Affichage d'un rang : sigle court (« B2 »), libellé complet pour l'infobulle, classe de couleur.
    known=False : rang pas encore chargé (« ? »)."""
    if not known:
        return {"abbr": "?", "label": _("Rang inconnu pour le moment"), "cls": "unk"}
    t = (tier or "").upper()
    if t not in logic.TIERS:
        return {"abbr": "–", "label": _("Non classé"), "cls": "none"}
    return {"abbr": abbreviate(t, division), "label": logic.format_rank(t, division, lp), "cls": TIER_CLASS.get(t, "")}


def stale_or_missing(cache: dict[str, dict[str, Any]], puuids: list[str], now: float) -> list[str]:
    return [p for p in puuids if p not in cache or now - float(cache[p].get("fetched_at") or 0) >= TTL]


class RankLoader:
    def __init__(self, module: "LolModule"):
        self.module = module
        self.locks: dict[str, asyncio.Lock] = {}
        self.tried: dict[str, float] = {}
        self.attempts: deque[float] = deque()
        self.tasks: set[asyncio.Task] = set()

    async def cap(self) -> int:
        try:
            return max(0, int((await self.module.get_config()).get("rank_loads_per_hour", DEFAULT_CAP)))
        except (TypeError, ValueError):
            return DEFAULT_CAP

    def claim(self, match_id: str, now: float) -> bool:
        """Réserve l'unique tentative de la fenêtre de 30 minutes pour cette partie."""
        if now - self.tried.get(match_id, -1e12) < RETRY_AFTER:
            return False
        self.tried[match_id] = now
        if len(self.tried) > 2000:  # le dictionnaire ne grossit pas indéfiniment
            for k in sorted(self.tried, key=self.tried.get)[:500]:
                self.tried.pop(k, None)
        return True

    async def load(self, match_id: str, platform: str, puuids: list[str]) -> str:
        """ok | busy | cap | nokey | error | none (rien à charger) ; jamais d'exception."""
        m = self.module
        lock = self.locks.setdefault(match_id, asyncio.Lock())
        if lock.locked():
            return "busy"
        async with lock:
            now = logic.now_ts()
            cache = await m.repo.get_ranks(puuids)
            todo = stale_or_missing(cache, list(dict.fromkeys(puuids)), now)[:MAX_PER_MATCH]
            if not todo:
                return "none"
            cap = await self.cap()
            status = "ok"
            plat = logic.normalize_platform(platform)
            for puuid in todo:
                while self.attempts and self.attempts[0] < now - 3600:
                    self.attempts.popleft()
                if len(self.attempts) >= cap:
                    return "cap"
                self.attempts.append(now)
                try:
                    entries = await m.riot.league_entries(puuid, plat, background=True)
                except (KeyMissing, KeyRejected):
                    return "nokey"
                except RiotError as exc:
                    if exc.__class__.__name__ == "RateLimited":  # quota bas : on s'arrête, sans erreur
                        return "error"
                    status = "error"
                    continue
                except Exception:  # réseau, etc.
                    return "error"
                e = logic.entry_for(entries, logic.QUEUE_SOLO) or {}
                await m.repo.save_rank(puuid, (e.get("tier") or "").upper(), (e.get("rank") or "").upper(),
                                       e.get("leaguePoints") or 0, e.get("wins") or 0, e.get("losses") or 0,
                                       logic.now_ts())
            return status

    def spawn(self, match_id: str, platform: str, puuids: list[str]) -> bool:
        """Tâche de fond (non bloquante) ; renvoie False si la tentative de la fenêtre a déjà été prise."""
        if not puuids or not self.claim(match_id, logic.now_ts()):
            return False

        async def run():
            try:
                await self.load(match_id, platform, puuids)
            except Exception:
                pass
        task = asyncio.get_running_loop().create_task(run())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return True


def loader(module: "LolModule") -> RankLoader:
    ld = getattr(module, "_rank_loader", None)
    if ld is None:
        ld = module._rank_loader = RankLoader(module)
    return ld
