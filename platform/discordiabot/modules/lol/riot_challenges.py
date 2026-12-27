"""Défis Riot par joueur (``lol-challenges-v1``) pour la page Collection : fonctions pures + chargeur en fond.

La lecture de la page Collection ne fait JAMAIS d'appel Riot synchrone : elle lit ``lol_riot_challenges`` et
``lol_riot_challenge_configs`` et, si les données manquent ou datent de plus de ``MAX_AGE`` secondes, programme un
chargement en tâche de fond (``background=True`` dans le limiteur Riot). Jamais pour un compte ou membre masqué.
"""
from __future__ import annotations

import asyncio
from collections import deque
from typing import TYPE_CHECKING, Any

from discordiabot.i18n import _, lazy_gettext
from . import logic
from .riot import RiotError

if TYPE_CHECKING:
    from .module import LolModule

MAX_AGE = 6 * 3600.0
CONFIG_MAX_AGE = 7 * 86400.0
RETRY_AFTER = 900.0
ITEMS_CAP = 160

TIERS = ("NONE", "IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND", "MASTER", "GRANDMASTER", "CHALLENGER")
TIER_RANK = {t: i for i, t in enumerate(TIERS)}
TIER_LABELS = {
    "NONE": lazy_gettext("Non classé"),
    "IRON": lazy_gettext("Fer"),
    "BRONZE": "Bronze",
    "SILVER": lazy_gettext("Argent"),
    "GOLD": lazy_gettext("Or"),
    "PLATINUM": lazy_gettext("Platine"),
    "EMERALD": lazy_gettext("Émeraude"),
    "DIAMOND": lazy_gettext("Diamant"),
    "MASTER": lazy_gettext("Maître"),
    "GRANDMASTER": lazy_gettext("Grand Maître"),
    "CHALLENGER": "Challenger",
}
TIER_CLS = {
    "NONE": "none", "IRON": "iron", "BRONZE": "bronze", "SILVER": "silver", "GOLD": "gold",
    "PLATINUM": "platinum", "EMERALD": "emerald", "DIAMOND": "diamond",
    "MASTER": "master", "GRANDMASTER": "grandmaster", "CHALLENGER": "challenger",
}
CATS = ("EXPERTISE", "TEAMWORK", "IMAGINATION", "VETERANCY", "COLLECTION", "LEGACY")
CAT_LABELS = {
    "EXPERTISE": lazy_gettext("Maîtrise"),
    "TEAMWORK": lazy_gettext("Esprit d'équipe"),
    "IMAGINATION": lazy_gettext("Imagination"),
    "VETERANCY": lazy_gettext("Vétérance"),
    "COLLECTION": lazy_gettext("Collection"),
    "LEGACY": lazy_gettext("Héritage"),
}
_CAT_PREFIX = {"1": "EXPERTISE", "2": "TEAMWORK", "3": "IMAGINATION", "4": "VETERANCY", "5": "COLLECTION", "6": "LEGACY"}


def category_of(cid: int, cfg: dict[str, Any] | None = None) -> str:
    if cfg and str(cfg.get("cat") or "").upper() in CAT_LABELS:
        return str(cfg["cat"]).upper()
    s = str(int(cid))
    if len(s) >= 6 and s[0] in _CAT_PREFIX:
        return _CAT_PREFIX[s[0]]
    return "COLLECTION"


def _num(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _pct_top(v: Any) -> float | None:
    if v is None:
        return None
    f = _num(v, -1.0)
    if f < 0:
        return None
    # Riot renvoie parfois 0.0..1.0, parfois 0..100
    pct = f * 100.0 if f <= 1.0 else f
    return round(min(max(pct, 0.1), 100.0), 1)


def compact_configs(raw: Any) -> dict[str, Any]:
    """Réduit ``/lol/challenges/v1/challenges/config`` aux champs d'affichage utiles."""
    out: dict[str, Any] = {}
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        if str(item.get("state") or "ENABLED").upper() == "DISABLED":
            continue
        try:
            cid = int(item["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if cid <= 10:
            continue
        loc = item.get("localizedNames") or {}
        fr = loc.get("fr_FR") or loc.get("en_US") or {}  # i18n: ok
        en = loc.get("en_US") or loc.get("fr_FR") or {}  # i18n: ok
        tr_raw = item.get("thresholds") or {}
        tr = {t: _num(tr_raw[t]) for t in TIERS[1:] if t in tr_raw and _num(tr_raw[t], -1.0) >= 0}
        out[str(cid)] = {
            "fr": [str(fr.get("name") or f"#{cid}")[:80], str(fr.get("shortDescription") or fr.get("description") or "")[:180]],
            "en": [str(en.get("name") or f"#{cid}")[:80], str(en.get("shortDescription") or en.get("description") or "")[:180]],
            "cat": category_of(cid, {"cat": item.get("category")}),
            "tr": tr,
            "lb": bool(item.get("leaderboard")),
        }
    return out


def compact_percentiles(raw: Any) -> dict[str, dict[str, float]]:
    """Réduit /lol/challenges/v1/challenges/percentiles en {cid: {TIER: pct}}."""
    out: dict[str, dict[str, float]] = {}
    if not isinstance(raw, dict):
        return out
    for cid, tiers in raw.items():
        if not isinstance(tiers, dict) or not str(cid).isdigit():
            continue
        row: dict[str, float] = {}
        for t in TIERS[1:]:
            if t in tiers:
                p = _pct_top(tiers[t])
                if p is not None:
                    row[t] = p
        if row:
            out[str(cid)] = row
    return out


def compact_player(raw: Any) -> dict[str, Any]:
    """Réduit ``/lol/challenges/v1/player-data/{puuid}`` (jamais de ``puuid`` conservé)."""
    if not isinstance(raw, dict):
        return {}
    tp = raw.get("totalPoints") or {}
    total = {
        "cur": int(_num(tp.get("current"))),
        "max": int(_num(tp.get("max"))),
        "lv": str(tp.get("level") or "NONE").upper(),
        "pct": _pct_top(tp.get("percentile")),
    }
    cats: dict[str, dict[str, Any]] = {}
    for k, v in (raw.get("categoryPoints") or {}).items():
        ck = str(k).upper()
        if ck not in CAT_LABELS or not isinstance(v, dict):
            continue
        cats[ck] = {
            "cur": int(_num(v.get("current"))),
            "max": int(_num(v.get("max"))),
            "lv": str(v.get("level") or "NONE").upper(),
            "pct": _pct_top(v.get("percentile")),
        }
    prefs_raw = raw.get("preferences") or {}
    raw_ids = prefs_raw.get("challengeIds") or prefs_raw.get("challengesIds") or []
    pref_ids = []
    for x in raw_ids if isinstance(raw_ids, list) else []:
        try:
            xi = int(x)
        except (TypeError, ValueError):
            continue
        if xi > 10 and xi not in pref_ids:
            pref_ids.append(xi)
        if len(pref_ids) >= 3:
            break

    ch_raw = raw.get("challenges")
    entries = list(ch_raw.values()) if isinstance(ch_raw, dict) else (list(ch_raw) if isinstance(ch_raw, list) else [])
    items: list[dict[str, Any]] = []
    for c in entries:
        if not isinstance(c, dict):
            continue
        try:
            cid = int(c.get("challengeId") if c.get("challengeId") is not None else c["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if cid <= 10:
            continue
        lv = str(c.get("level") or "NONE").upper()
        if lv not in TIER_RANK:
            lv = "NONE"
        val = _num(c.get("value"))
        if lv == "NONE" and val <= 0:
            continue
        ts_raw = c.get("achievedTime") or c.get("achievedTimestamp") or 0
        ts = int(_num(ts_raw) // 1000) if _num(ts_raw) > 1e11 else int(_num(ts_raw))
        pos = int(_num(c.get("position"))) if c.get("position") else None
        items.append({
            "id": cid,
            "lv": lv,
            "val": int(val) if val == int(val) else round(val, 1),
            "pct": _pct_top(c.get("percentile")),
            "ts": ts,
            "pos": pos,
        })
    items.sort(key=lambda x: (-TIER_RANK.get(x["lv"], 0), x["pct"] if x["pct"] is not None else 999.0, -x["val"], x["id"]))
    return {"total": total, "cats": cats, "prefs": pref_ids, "items": items[:ITEMS_CAP]}


def _next_tier(lv: str, val: float, thresholds: dict[str, float]) -> tuple[str | None, float | None, int]:
    idx = TIER_RANK.get(lv, 0)
    nxt = None
    for t in TIERS[idx + 1:]:
        if t in thresholds:
            nxt = t
            break
    if nxt is None:
        return None, None, 100
    target = float(thresholds[nxt])
    if target <= 0:
        return nxt, target, 100
    prev_val = float(thresholds.get(lv, 0.0)) if lv in thresholds else 0.0
    span = max(target - prev_val, 1e-9)
    pct = int(round(min(max((val - prev_val) / span * 100.0, 0.0), 100.0)))
    return nxt, int(target) if target == int(target) else round(target, 1), pct


def _fmt_val(v: Any) -> str:
    if isinstance(v, float) and v != int(v):
        return f"{v:.1f}".replace(".", ",")
    return logic.fmt_num(int(v)).replace(",", " ")


def view_model(cached_player: dict[str, Any] | None, cached_configs: dict[str, Any] | None, *,
               lang: str = "fr", cat: str = "", tier: str = "", q: str = "", now: float = 0.0) -> dict[str, Any]:
    """Construit le modèle d'affichage complet pour la page Collection (fonction pure)."""
    if not cached_player or not cached_player.get("data"):
        return {"loaded": False, "total": None, "categories": [], "featured": [], "list": [],
                "counts": {"total": 0, "shown": 0, "master_plus": 0}, "cat": "", "tier": "", "q": ""}
    d = cached_player["data"]
    cfgs = (cached_configs or {}).get("configs") or {}
    loc_key = "en" if str(lang or "fr").startswith("en") else "fr"

    tp = d.get("total") or {}
    t_lv = str(tp.get("lv") or "NONE").upper()
    t_cur, t_max = int(tp.get("cur") or 0), int(tp.get("max") or 0)
    total = {
        "cur": t_cur, "cur_txt": _fmt_val(t_cur),
        "max": t_max, "max_txt": _fmt_val(t_max),
        "pct": tp.get("pct"),
        "ratio": int(round(min(100.0, t_cur / max(t_max, 1) * 100.0))) if t_max > 0 else 0,
        "level": t_lv, "level_label": TIER_LABELS.get(t_lv, t_lv), "tier_cls": TIER_CLS.get(t_lv, "none"),
    }

    categories = []
    raw_cats = d.get("cats") or {}
    for ck in CATS:
        if ck not in raw_cats:
            continue
        cv = raw_cats[ck]
        clv = str(cv.get("lv") or "NONE").upper()
        cur, mx = int(cv.get("cur") or 0), int(cv.get("max") or 0)
        categories.append({
            "key": ck, "label": CAT_LABELS[ck],
            "cur": cur, "cur_txt": _fmt_val(cur),
            "max": mx, "max_txt": _fmt_val(mx),
            "pct": cv.get("pct"),
            "ratio": int(round(min(100.0, cur / max(mx, 1) * 100.0))) if mx > 0 else 0,
            "level": clv, "level_label": TIER_LABELS.get(clv, clv), "tier_cls": TIER_CLS.get(clv, "none"),
        })

    enriched: list[dict[str, Any]] = []
    by_id: dict[int, dict[str, Any]] = {}
    for it in d.get("items") or []:
        cid = int(it["id"])
        cfg = cfgs.get(str(cid)) or {}
        names = cfg.get(loc_key) or cfg.get("fr") or cfg.get("en") or [f"#{cid}", ""]
        ckey = category_of(cid, cfg)
        lv = str(it.get("lv") or "NONE").upper()
        val = it.get("val", 0)
        nxt, nxt_val, prog = _next_tier(lv, float(val), cfg.get("tr") or {})
        row = {
            "id": cid,
            "name": names[0],
            "desc": names[1] if len(names) > 1 else "",
            "cat": ckey,
            "cat_label": CAT_LABELS.get(ckey, ckey),
            "level": lv,
            "level_label": TIER_LABELS.get(lv, lv),
            "tier_cls": TIER_CLS.get(lv, "none"),
            "tier_rank": TIER_RANK.get(lv, 0),
            "val": val,
            "val_txt": _fmt_val(val),
            "next_label": TIER_LABELS.get(nxt, nxt) if nxt else None,
            "next_val_txt": _fmt_val(nxt_val) if nxt_val is not None else None,
            "prog": prog,
            "pct": it.get("pct") if it.get("pct") is not None else (cfg.get("pcts") or {}).get(lv),
            "pos": it.get("pos"),
            "when": logic.ago(it["ts"], now) if it.get("ts") and now else None,
        }
        enriched.append(row)
        by_id[cid] = row

    featured = [by_id[cid] for cid in (d.get("prefs") or []) if cid in by_id][:3]
    if not featured:
        featured = enriched[:3]

    cat_f = str(cat or "").upper() if str(cat or "").upper() in CAT_LABELS else ""
    tier_f = str(tier or "").upper() if str(tier or "").upper() in TIER_RANK else ""
    q_f = str(q or "").strip()
    ql = q_f.casefold()
    shown = [
        r for r in enriched
        if (not cat_f or r["cat"] == cat_f)
        and (not tier_f or r["level"] == tier_f)
        and (not ql or ql in r["name"].casefold() or ql in r["desc"].casefold())
    ]
    master_plus = sum(1 for r in enriched if r["tier_rank"] >= TIER_RANK["MASTER"])
    return {
        "loaded": True,
        "total": total,
        "categories": categories,
        "featured": featured,
        "list": shown,
        "counts": {"total": len(enriched), "shown": len(shown), "master_plus": master_plus},
        "cat": cat_f,
        "tier": tier_f,
        "q": q_f,
    }


def is_stale(fetched_at: float | None, now: float, max_age: float = MAX_AGE) -> bool:
    return fetched_at is None or now - fetched_at >= max_age


class RiotChallengesLoader:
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
        row = await repo.riot_challenges_row(puuid)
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
            plat = logic.normalize_platform(acc.get("platform") or "")
            try:
                cfg_row = await repo.riot_challenge_configs(plat)
                if not cfg_row or is_stale(cfg_row["fetched_at"], now, CONFIG_MAX_AGE):
                    raw_cfg = await m.riot.challenge_configs(plat, background=True, fresh=True)
                    if raw_cfg:
                        cfgs = compact_configs(raw_cfg)
                        try:
                            pct_raw = await m.riot.challenge_percentiles(plat, background=True, fresh=True)
                            pcts = compact_percentiles(pct_raw)
                            for k, pv in pcts.items():
                                if k in cfgs:
                                    cfgs[k]["pcts"] = pv
                        except RiotError:
                            pass
                        await repo.save_riot_challenge_configs(plat, cfgs, now)
                raw_p = await m.riot.player_challenges(puuid, plat, background=True, fresh=True)
            except RiotError as exc:
                return "nokey" if exc.__class__.__name__ in ("KeyMissing", "KeyRejected") else "error"
            except Exception:  # réseau, etc.
                return "error"
            if not raw_p:
                return "error"
            await repo.save_riot_challenges(puuid, compact_player(raw_p), logic.now_ts())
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


def loader(module: "LolModule") -> RiotChallengesLoader:
    ld = getattr(module, "_riot_challenges_loader", None)
    if ld is None:
        ld = module._riot_challenges_loader = RiotChallengesLoader(module)
    return ld
