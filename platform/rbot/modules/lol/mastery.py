"""Maîtrise des champions d'un compte : chargement en TÂCHE DE FOND, plafonné, avec cache long en base.

La lecture d'une page ne fait JAMAIS d'appel Riot : elle lit ``lol_mastery`` et, si la ligne manque ou a plus de
``MAX_AGE`` secondes, programme un chargement en fond (``riot.top_mastery`` avec ``background=True`` : il passe par le
limiteur de débit, réserve comprise). Plafond horaire ``mastery_loads_per_hour`` (défaut 12), un essai par compte au plus
toutes les ``RETRY_AFTER`` secondes, jamais pour un compte ou un membre masqué.
"""
from __future__ import annotations

import asyncio
from collections import deque
from typing import TYPE_CHECKING, Any

from . import logic
from .riot import RiotError

if TYPE_CHECKING:
    from .module import LolModule

MAX_AGE = 6 * 3600.0
RETRY_AFTER = 900.0
COUNT = 5


def compact(rows: Any) -> list[dict[str, Any]]:
    """Réduit la réponse Riot aux champs utiles (identifiant de champion, niveau, points, dernière partie en secondes)."""
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        try:
            cid, lvl, pts = int(r["championId"]), int(r.get("championLevel") or 0), int(r.get("championPoints") or 0)
            last = int(r.get("lastPlayTime") or 0) // 1000
        except (KeyError, TypeError, ValueError):
            continue
        if cid > 0:
            out.append({"cid": cid, "lvl": lvl, "pts": pts, "last": last})
    out.sort(key=lambda x: -x["pts"])
    return out[:COUNT]


def is_stale(fetched_at: float | None, now: float) -> bool:
    return fetched_at is None or now - fetched_at >= MAX_AGE


class MasteryLoader:
    def __init__(self, module: "LolModule"):
        self.module = module
        self.locks: dict[str, asyncio.Lock] = {}
        self.tried: dict[str, float] = {}
        self.attempts: deque[float] = deque()
        self.tasks: set[asyncio.Task] = set()

    async def cap(self) -> int:
        try:
            return max(0, int((await self.module.get_config()).get("mastery_loads_per_hour", 12)))
        except (TypeError, ValueError):
            return 12

    def can_try(self, puuid: str, now: float) -> bool:
        return now - self.tried.get(puuid, -1e12) >= RETRY_AFTER

    async def load(self, puuid: str) -> str:
        """ok | cached | busy | recent | cap | hidden | nokey | error | missing."""
        m = self.module
        repo = m.repo
        acc = await repo.by_puuid(puuid)
        if not acc:
            return "missing"
        if puuid in await repo.hidden_puuids() or acc["user_id"] in await repo.hidden_ids():
            return "hidden"
        row = await repo.mastery_row(puuid)
        now = logic.now_ts()
        if row and not is_stale(row["fetched_at"], now):
            return "cached"
        lock = self.locks.setdefault(puuid, asyncio.Lock())
        if lock.locked():
            return "busy"
        async with lock:
            if not self.can_try(puuid, now):
                return "recent"
            while self.attempts and self.attempts[0] < now - 3600:
                self.attempts.popleft()
            if len(self.attempts) >= await self.cap():
                return "cap"
            self.tried[puuid] = now
            self.attempts.append(now)
            try:
                rows = await m.riot.top_mastery(puuid, logic.normalize_platform(acc.get("platform") or ""), COUNT,
                                                background=True, fresh=True)
            except RiotError as exc:
                return "nokey" if exc.__class__.__name__ in ("KeyMissing", "KeyRejected") else "error"
            except Exception:  # réseau, etc. : la page reste sans maîtrise
                return "error"
            await repo.save_mastery(puuid, compact(rows), logic.now_ts())
            return "ok"

    def spawn(self, puuid: str) -> None:
        async def run():
            try:
                await self.load(puuid)
            except Exception:
                pass
        task = asyncio.get_running_loop().create_task(run())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)


def loader(module: "LolModule") -> MasteryLoader:
    ld = getattr(module, "_mastery_loader", None)
    if ld is None:
        ld = module._mastery_loader = MasteryLoader(module)
    return ld
