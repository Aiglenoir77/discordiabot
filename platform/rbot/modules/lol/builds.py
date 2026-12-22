"""Compétences et objets d'un joueur par champion, déduits des chronologies en cache (fonctions PURES).

Entrées : parties brutes (version réduite ou complète) et chronologies compactées (``detail.compact_timeline`` : ``sk`` =
niveaux de sorts par participantId, 1 = A … 4 = R ; ``bu`` = achats ``[seconde, objet]`` hors annulations). Aucune donnée
n'est demandée à Riot ; une partie sans chronologie, ou à chronologie ancienne sans ces clés, ne compte pas.

- Ordre de montée : pour chaque partie, la séquence des 18 niveaux (``QWEQ…``), puis la priorité de maîtrise (ordre dans
  lequel Q, W, E atteignent le rang 5) et l'ouverture (6 premiers niveaux).
- Ordre d'achat : les objets FINAUX (cases 0 à 5, sans balise ni consommable ni objet de quête) dans l'ordre de leur
  premier achat ; l'agrégat retient les 3 premiers (« noyau »).
- Agrégat « le plus fréquent » : la combinaison la plus souvent rencontrée (égalité : plus de victoires, puis ordre
  alphabétique), avec son nombre de parties et son taux de victoire.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Iterable

from . import analytics, lane, logic

SLOT_KEYS = "QWER"
OPENING = 6
CORE = 3
TRINKETS = {3330, 3340, 3363, 3364}
CONSUMABLES = {2003, 2010, 2031, 2033, 2055, 2138, 2139, 2140, 2403, 2420, 2421, 2422}
QUEST = {3865, 3866, 3867, 3869, 3870, 3871, 3876, 3877}
EXCLUDED = TRINKETS | CONSUMABLES | QUEST


def skill_sequence(slots: Iterable[Any]) -> str:
    """Séquence de lettres Q/W/E/R depuis les emplacements 1 à 4 ; valeurs invalides ignorées."""
    out = []
    for s in slots or []:
        try:
            i = int(s)
        except (TypeError, ValueError):
            continue
        if 1 <= i <= 4:
            out.append(SLOT_KEYS[i - 1])
    return "".join(out[:18])


def max_order(seq: str) -> str:
    """Priorité de maîtrise des trois sorts de base, ex. « Q > E > W » ; '' sans montée de sort.

    Ordre d'arrivée au rang 5 ; ceux qui n'y arrivent pas passent après, par nombre de niveaux puis par première montée."""
    if not seq:
        return ""
    keys = []
    for k in "QWE":
        reached = [i for i, c in enumerate(seq) if c == k]
        keys.append((0, reached[4], k) if len(reached) >= 5 else (1, -len(reached), reached[0] if reached else 99, k))
    ordered = [k[-1] for k in sorted(keys)]
    return " > ".join(ordered)


def opening(seq: str, n: int = OPENING) -> str:
    return seq[:n] if len(seq) >= n else ""


def final_items(part: dict[str, Any], exclude: set[int] = EXCLUDED) -> list[int]:
    """Objets finaux d'un participant (cases 0 à 5), sans doublon de case vide, balise (case 6) ni consommable."""
    out = []
    for i in range(6):
        try:
            v = int(part.get(f"item{i}") or 0)
        except (TypeError, ValueError):
            continue
        if v > 0 and v not in exclude:
            out.append(v)
    return out


def item_order(buys: Iterable[Any], finals: Iterable[int], exclude: set[int] = EXCLUDED) -> list[int]:
    """Objets finaux dans l'ordre de leur premier achat (achats ``[seconde, objet]``)."""
    wanted = {i for i in finals if i not in exclude}
    seen: list[int] = []
    for b in sorted((b for b in buys or [] if isinstance(b, (list, tuple)) and len(b) == 2),
                    key=lambda b: analytics._i(b[0])):
        iid = analytics._i(b[1])
        if iid in wanted and iid not in seen:
            seen.append(iid)
    return seen


def build_games(matches: Iterable[dict[str, Any]], timelines: dict[str, dict[str, Any]], puuid: str) -> list[dict[str, Any]]:
    """Une entrée par partie du joueur (remakes exclus), la plus récente d'abord ; ``tl`` indique qu'une chronologie
    avec compétences/achats était en cache."""
    out = []
    ordered = sorted((m for m in matches if m), reverse=True,
                     key=lambda m: analytics._i((m.get("info") or {}).get("gameEndTimestamp")))
    for m in ordered:
        info = m.get("info") or {}
        parts = info.get("participants") or []
        idx = next((i for i, p in enumerate(parts) if p.get("puuid") == puuid), None)
        if idx is None or parts[idx].get("gameEndedInEarlySurrender") or logic.duration_seconds(info) < 300:
            continue
        me = parts[idx]
        mid = (m.get("metadata") or {}).get("matchId") or ""
        tl = timelines.get(mid) or {}
        pid = str(lane._pid(me, idx))
        has = isinstance(tl.get("sk"), dict) or isinstance(tl.get("bu"), dict)
        seq = skill_sequence((tl.get("sk") or {}).get(pid)) if has else ""
        items = item_order((tl.get("bu") or {}).get(pid), final_items(me)) if has else []
        out.append({"mid": mid, "champion": me.get("championName") or "?", "win": bool(me.get("win")),
                    "tl": has and bool(seq or items), "skills": seq, "items": items})
    return out


def _best(counter: Counter, wins: Counter) -> tuple[Any, int, int] | None:
    if not counter:
        return None
    key = sorted(counter, key=lambda k: (-counter[k], -wins[k], str(k)))[0]
    return key, counter[key], wins[key]


def _pack(best: tuple[Any, int, int] | None, total: int) -> dict[str, Any] | None:
    if best is None:
        return None
    key, n, w = best
    return {"key": key, "games": n, "wins": w, "winrate": analytics.pct(w, n), "of": total}


def aggregate(games: Iterable[dict[str, Any]], champion: str) -> dict[str, Any]:
    """Ordre de sorts et d'achat le plus fréquent pour ``champion`` (parties avec chronologie seulement)."""
    mine = [g for g in games if g["champion"] == champion]
    data = [g for g in mine if g["tl"]]
    prio, openc, core = Counter(), Counter(), Counter()
    pw, ow, cw = Counter(), Counter(), Counter()
    full: dict[Any, list[int]] = {}
    for g in data:
        for counter, wins, key in ((prio, pw, max_order(g["skills"])), (openc, ow, opening(g["skills"])),
                                   (core, cw, tuple(g["items"][:CORE]) or None)):
            if key:
                counter[key] += 1
                wins[key] += int(g["win"])
        if g["items"]:
            full.setdefault(tuple(g["items"][:CORE]), g["items"])
    c = _pack(_best(core, cw), sum(core.values()))
    if c:
        c["full"] = full.get(c["key"], list(c["key"]))
        c["key"] = list(c["key"])
    return {"champion": champion, "games": len(mine), "with_data": len(data),
            "priority": _pack(_best(prio, pw), sum(prio.values())),
            "opening": _pack(_best(openc, ow), sum(openc.values())), "items": c}


def community_order(games: Iterable[dict[str, Any]], champion: str) -> dict[str, Any]:
    """Ordre de montée des sorts le plus joué par la communauté pour ``champion`` (parties de plusieurs membres déjà
    réunies par ``build_games``). ``seq`` = la séquence RÉELLE (jamais recomposée) qui suit le mieux l'ordre le plus
    fréquent niveau par niveau parmi les parties de la priorité de maîtrise dominante ; ``priority`` en donne l'effectif
    et le taux de victoire. Sans chronologie : ``seq`` vide, effectifs à zéro."""
    mine = [g for g in games if g["champion"] == champion]
    agg = aggregate(mine, champion)
    out = {"champion": champion, "games": agg["games"], "with_data": agg["with_data"], "priority": agg["priority"],
           "opening": agg["opening"], "seq": "", "seq_games": 0}
    prio = agg["priority"]
    if not prio:
        return out
    same = [g for g in mine if g["tl"] and g["skills"] and max_order(g["skills"]) == prio["key"]]
    modal = []
    for i in range(18):
        cnt = Counter(g["skills"][i] for g in same if len(g["skills"]) > i)
        modal.append(sorted(cnt, key=lambda k: (-cnt[k], k))[0] if cnt else "")
    best = max(same, key=lambda g: (sum(1 for i, c in enumerate(g["skills"][:18]) if modal[i] == c), len(g["skills"]),
                                    g["skills"]))
    out["seq"] = best["skills"][:18]
    out["seq_games"] = sum(1 for g in same if g["skills"][:18] == out["seq"])
    return out
