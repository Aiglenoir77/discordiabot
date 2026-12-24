"""Rattrapage en arrière-plan : complète au fil de l'eau les parties de la communauté restées en version réduite.

D'abord le détail complet (lol_match_full), puis la chronologie, les plus récentes d'abord, une partie à la fois,
uniquement avec le budget Riot restant : jamais au détriment du suivi en direct ni des commandes (requêtes « fond » du
limiteur, réserve conservée, rien tant que la grande fenêtre est utilisée à plus de ``MAX_USAGE``). Plafonds propres
(backfill_full_per_hour / backfill_timeline_per_hour), indépendants de ceux des pages publiques. Ne lève jamais.

Fonctions pures (sélection, plafonds, marge de budget, backoff) en tête de fichier ; mixin LolModule en bas.
"""
from __future__ import annotations

import asyncio
import logging
from collections import deque
from typing import Any

from . import detail, logic
from discordiabot.i18n import _

log = logging.getLogger("discordiabot.lol")

DEFAULTS: dict[str, Any] = {"backfill_enabled": True, "backfill_full_per_hour": 30, "backfill_timeline_per_hour": 15}
#: la tâche ne tourne que si la grande fenêtre du limiteur (2 min) est utilisée en dessous de cette part
MAX_USAGE = 0.5
#: délai minimal entre deux chargements (s) et délai avant de retenter une même partie (s)
MIN_GAP = 20.0
RETRY_GAP = 6 * 3600.0
BACKOFF_BASE, BACKOFF_MAX = 60.0, 1800.0
MAX_ROWS = 3000


def cap_value(cfg: dict[str, Any], key: str) -> int:
    """Plafond horaire configuré (0 à 200), valeur par défaut si illisible."""
    try:
        return max(0, min(int(cfg.get(key, DEFAULTS[key])), 200))
    except (TypeError, ValueError):
        return int(DEFAULTS[key])


def budget_ok(usage: dict[str, Any] | None, max_usage: float = MAX_USAGE) -> bool:
    """Marge de budget : limiteur non bloqué (Retry-After) et chaque fenêtre longue (≥ 60 s) utilisée à moins de max_usage."""
    if not usage:
        return True
    if float(usage.get("blocked") or 0) > 0:
        return False
    for w in usage.get("windows") or []:
        try:
            if int(w["window"]) >= 60 and int(w["used"]) >= max(1, int(w["limit"])) * max_usage:
                return False
        except (KeyError, TypeError, ValueError):
            return False
    return True


def under_cap(stamps: "deque[float] | list[float]", cap: int, now: float) -> bool:
    """Reste-t-il du plafond horaire ? Purge les horodatages de plus d'une heure."""
    if isinstance(stamps, deque):
        while stamps and stamps[0] < now - 3600:
            stamps.popleft()
        return len(stamps) < cap
    return sum(1 for s in stamps if s >= now - 3600) < cap


def backoff_delay(failures: int) -> float:
    """Pause après des échecs consécutifs (429, réseau) : 60 s, 120 s, 240 s… plafonnée à 30 min."""
    return min(BACKOFF_MAX, BACKOFF_BASE * (2 ** max(0, failures - 1)))


def select(rows: list[dict[str, Any]], tried: dict[str, float], now: float, *, allow_full: bool = True,
           allow_timeline: bool = True, retry_gap: float = RETRY_GAP) -> tuple[str, str, str] | None:
    """Prochaine partie à compléter : (« full » | « timeline », match_id, plateforme) ou None.

    rows : {match_id, platform, game_end, has_full, has_tl, fine}, déjà limitées aux membres visibles. Détail complet
    d'abord (plus récentes en premier), puis rechargement unique des détails à l'ancien format (``fine`` faux : sans
    statistiques fines ; même plafond « détail » que le reste), puis chronologie des parties dont le détail est présent,
    enfin rechargement unique des chronologies à l'ancien format (``tl_pos`` faux : sans positions du replay ; même
    plafond « chronologie », même marge de budget ; une chronologie introuvable n'est pas retentée avant RETRY_GAP). Parties déjà tentées
    récemment ignorées (clé « full:ID » / « timeline:ID » de `tried`) ; identifiants invalides ignorés."""
    ordered = sorted(rows, key=lambda r: -float(r.get("game_end") or 0))

    def fresh(kind: str, mid: str) -> bool:
        return now - tried.get(f"{kind}:{mid}", -1e12) >= retry_gap and bool(detail.MATCH_OK.match(mid or ""))

    if allow_full:
        for r in ordered:
            if not r.get("has_full") and fresh("full", r["match_id"]):
                return "full", r["match_id"], str(r.get("platform") or "")
        for r in ordered:
            if r.get("has_full") and not r.get("fine", True) and fresh("full", r["match_id"]):
                return "full", r["match_id"], str(r.get("platform") or "")
    if allow_timeline:
        for r in ordered:
            if r.get("has_full") and not r.get("has_tl") and fresh("timeline", r["match_id"]):
                return "timeline", r["match_id"], str(r.get("platform") or "")
        # chronologies à l'ancien format (sans positions) : rechargées une fois, après tout le reste, même plafond
        for r in ordered:
            if r.get("has_full") and r.get("has_tl") and not r.get("tl_pos", True) and fresh("timeline", r["match_id"]):
                return "timeline", r["match_id"], str(r.get("platform") or "")
    return None


def progress(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Avancement : parties totales, détail présent, chronologie présente, parties complètes (les deux)."""
    total = len(rows)
    full = sum(1 for r in rows if r.get("has_full"))
    tl = sum(1 for r in rows if r.get("has_full") and r.get("has_tl"))
    return {"total": total, "full": full, "timeline": tl, "complete": tl}


def pos_progress(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Avancement des positions du replay : parties dont la chronologie est au format courant (ou introuvable) sur le
    total des parties."""
    return {"done": sum(1 for r in rows if r.get("has_full") and r.get("has_tl") and r.get("tl_pos", True)),
            "total": len(rows)}


def fine_progress(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Avancement des statistiques fines : parties au format courant (``fine``) sur le total."""
    return {"done": sum(1 for r in rows if r.get("has_full") and r.get("fine", True)), "total": len(rows)}


class BackfillMixin:
    """Tâche de rattrapage (mélangée à LolModule)."""

    def _backfill_init(self) -> None:
        self._backfill_task: asyncio.Task | None = None
        self.backfill_tried: dict[str, float] = {}
        self.backfill_stamps: dict[str, deque[float]] = {"full": deque(), "timeline": deque()}
        self.backfill_failures = 0
        self.backfill_pause_until = 0.0
        self.backfill_last_at = 0.0
        self.backfill_state: dict[str, Any] = {"status": "inactif", "last": "", "loaded": {"full": 0, "timeline": 0}}

    def backfill_tick(self, now: float) -> bool:
        """Appelé par la boucle : lance un passage en tâche de fond, jamais bloquant, jamais d'erreur."""
        try:
            if self._backfill_task and not self._backfill_task.done():
                return False
            self._backfill_task = asyncio.get_running_loop().create_task(self.backfill_run(now))
            return True
        except Exception:  # noqa: BLE001
            return False

    async def backfill_run(self, now: float | None = None) -> dict[str, Any]:
        """Un passage : au plus une partie. Renvoie {"did": "full"|"timeline"|None, "why": …}. Ne lève jamais."""
        try:
            return await self._backfill_run(now if now is not None else logic.now_ts())
        except Exception as exc:  # noqa: BLE001
            log.warning("lol : rattrapage (%s : %s)", exc.__class__.__name__, exc)
            self.backfill_state["status"] = "erreur"
            return {"did": None, "why": "error"}

    def _bf_skip(self, status: str, why: str) -> dict[str, Any]:
        self.backfill_state["status"] = status
        return {"did": None, "why": why}

    async def _backfill_run(self, now: float) -> dict[str, Any]:
        cfg = await self.get_config()
        if not cfg.get("backfill_enabled", True):
            return self._bf_skip("en pause", "disabled")  # i18n: ok
        if not await self.is_enabled():
            return self._bf_skip("inactif", "module")
        if now < self.backfill_pause_until:
            return self._bf_skip(_("pause (erreur Riot)"), "backoff")
        if now - self.backfill_last_at < MIN_GAP:
            return {"did": None, "why": "gap"}
        if not await self.api_key():
            return self._bf_skip(_("clé absente"), "nokey")
        lim = getattr(self.riot, "limiter", None)
        if lim is not None and not budget_ok(lim.usage()):
            return self._bf_skip(_("attend du budget Riot"), "budget")
        full_ok = under_cap(self.backfill_stamps["full"], cap_value(cfg, "backfill_full_per_hour"), now)
        tl_ok = under_cap(self.backfill_stamps["timeline"], cap_value(cfg, "backfill_timeline_per_hour"), now)
        rows = await self.repo.backfill_rows(MAX_ROWS)  # membres visibles seulement : jamais de compte masqué
        self.backfill_state["progress"] = progress(rows)
        self.backfill_state["pos"] = pos_progress(rows)
        pick = select(rows, self.backfill_tried, now, allow_full=full_ok, allow_timeline=tl_ok)
        if pick is None:
            prog = self.backfill_state["progress"]
            done = prog["total"] and prog["complete"] >= prog["total"]
            return self._bf_skip(_("terminé") if done else "plafond horaire atteint" if not (full_ok and tl_ok)
                                 else _("rien à faire"), "idle")
        kind, mid, platform = pick
        platform = logic.normalize_platform(platform or cfg.get("platform"))
        self.backfill_tried[f"{kind}:{mid}"] = now
        self.backfill_last_at = now
        self.backfill_stamps[kind].append(now)
        ld = detail.loader(self) if kind == "full" else detail.timeline_loader(self)
        status = await ld.load(mid, platform, capped=False, **({} if kind == "full" else {"auto": True}))
        if status == "ok":
            self.backfill_failures = 0
            self.backfill_state["loaded"][kind] += 1
        elif status in ("error", "nokey"):
            self.backfill_failures += 1
            self.backfill_pause_until = now + backoff_delay(self.backfill_failures)
            self.backfill_tried.pop(f"{kind}:{mid}", None)  # retentée après la pause
        self.backfill_state.update(last=f"{kind} {mid} : {status}",
                                   status="en cours" if status in ("ok", "cached", "missing", "busy", "recent") else _("pause (erreur Riot)"))  # i18n: ok
        return {"did": kind if status == "ok" else None, "why": status, "match_id": mid}

    async def backfill_dashboard(self) -> dict[str, Any]:
        """État pour le tableau de bord : activé, statut, avancement x/y, plafonds."""
        cfg = await self.get_config()
        try:
            rows = await self.repo.backfill_rows(MAX_ROWS)
            prog, fine_prog = progress(rows), fine_progress(rows)
            pos_prog = pos_progress(rows)
        except Exception:  # noqa: BLE001
            prog, fine_prog = {"total": 0, "full": 0, "timeline": 0, "complete": 0}, {"done": 0, "total": 0}
            pos_prog = {"done": 0, "total": 0}
        st = self.backfill_state
        return {"enabled": bool(cfg.get("backfill_enabled", True)), "status": st.get("status"), "last": st.get("last"),
                "loaded": dict(st.get("loaded") or {}), "progress": prog, "fine": fine_prog, "positions": pos_prog,
                "caps": {"full": cap_value(cfg, "backfill_full_per_hour"),
                         "timeline": cap_value(cfg, "backfill_timeline_per_hour")}}
