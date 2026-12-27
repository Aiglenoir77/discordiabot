"""Maîtrise des champions d'un compte : chargement en TÂCHE DE FOND, plafonné, avec cache long en base.

La lecture d'une page ne fait JAMAIS d'appel Riot : elle lit lol_mastery et, si la ligne manque ou a plus de
MAX_AGE secondes, programme un chargement en fond (riot.all_masteries avec background=True : il passe par
le limiteur de débit, réserve comprise). Plafond horaire mastery_loads_per_hour (défaut 12), un essai par compte au
plus toutes les RETRY_AFTER secondes, jamais pour un compte ou un membre masqué.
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
FULL_COUNT = 20


def compact(rows: Any, limit: int = COUNT) -> list[dict[str, Any]]:
    """Réduit la réponse Riot aux champs utiles (champion, niveau, points, dernière partie, progression)."""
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
            item: dict[str, Any] = {"cid": cid, "lvl": lvl, "pts": pts, "last": last}
            nxt = r.get("championPointsUntilNextLevel")
            if isinstance(nxt, (int, float)) and not isinstance(nxt, bool) and int(nxt) > 0:
                item["next"] = int(nxt)
            tok = r.get("tokensEarned")
            if isinstance(tok, (int, float)) and not isinstance(tok, bool) and int(tok) > 0:
                item["tok"] = int(tok)
            out.append(item)
    out.sort(key=lambda x: -x["pts"])
    return out[:max(1, int(limit))]


def summarize(rows: Any) -> dict[str, int]:
    """Score total de maîtrise, points cumulés et nombre de champions joués depuis la liste complète."""
    score = total_pts = champs = m7 = 0
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        try:
            cid = int(r["championId"])
            lvl = int(r.get("championLevel") or 0)
            pts = int(r.get("championPoints") or 0)
        except (KeyError, TypeError, ValueError):
            continue
        if cid <= 0:
            continue
        champs += 1
        score += max(0, lvl)
        total_pts += max(0, pts)
        if lvl >= 7:
            m7 += 1
    return {"score": score, "total_pts": total_pts, "total_champs": champs, "master_plus": m7}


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
                rows = await m.riot.all_masteries(puuid, logic.normalize_platform(acc.get("platform") or ""),
                                                  background=True, fresh=True)
            except RiotError as exc:
                return "nokey" if exc.__class__.__name__ in ("KeyMissing", "KeyRejected") else "error"
            except Exception:  # réseau, etc. : la page reste sans maîtrise
                return "error"
            await repo.save_mastery(puuid, compact(rows, limit=FULL_COUNT), logic.now_ts(), meta=summarize(rows))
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
