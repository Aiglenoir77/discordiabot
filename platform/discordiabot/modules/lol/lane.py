"""Analyse de la phase de lane (fonctions pures : ni réseau ni base).

Entrées : une chronologie compactée (``detail.compact_timeline`` : ``f`` = une ligne par minute, 10 joueurs
[or, xp, niveau, sbires] ; ``e`` = événements ``kill``/``tower``…, joueurs repérés par participantId 1 à 10) et les
participants de la partie. Pour un joueur : sbires, or et expérience à 10 et 15 min, écart face à l'adversaire direct
(même ``teamPosition`` dans l'autre équipe, un seul candidat), premier sang obtenu/subi, morts avant 10 et 15 min,
première tour de la partie. Toute donnée absente ou impossible (chronologie vide, partie plus courte que le repère,
poste inconnu) vaut ``None`` : jamais d'erreur, jamais de zéro inventé.
"""
from __future__ import annotations

from statistics import median
from typing import Any, Iterable

MARKS = (10, 15)  # repères, en minutes
ROLES = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")
#: indices dans une ligne de joueur de ``f``
_GOLD, _XP, _CS = 0, 1, 3
STATS = ("cs10", "cs15", "gold10", "gold15", "xp10", "xp15", "cs_diff10", "cs_diff15", "gold_diff10", "gold_diff15",
         "xp_diff10", "xp_diff15", "deaths10", "deaths15")


def _pid(p: dict[str, Any], index: int) -> int:
    try:
        return int(p.get("participantId") or index + 1)
    except (TypeError, ValueError):
        return index + 1


def _int(v: Any) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def frame_value(timeline: dict[str, Any] | None, pid: int, minute: int, slot: int, duration: float | None) -> int | None:
    """Valeur [or, xp, sbires] d'un joueur à la minute donnée ; None si la partie n'a pas atteint ce repère."""
    frames = (timeline or {}).get("f") or []
    if not isinstance(frames, list) or not 1 <= pid <= 10 or len(frames) <= minute:
        return None
    if duration is not None and duration < minute * 60:  # la dernière image est la fin de partie, pas la minute N
        return None
    try:
        return int(frames[minute][pid - 1][slot])
    except (IndexError, TypeError, ValueError):
        return None


def _diff(a: int | None, b: int | None) -> int | None:
    return None if a is None or b is None else a - b


def opponent(participants: list[dict[str, Any]], me: dict[str, Any]) -> tuple[int, dict[str, Any]] | None:
    """(participantId, participant) de l'adversaire direct, ou None (poste inconnu, absent ou ambigu)."""
    role = me.get("teamPosition")
    if role not in ROLES:
        return None
    found = [(_pid(p, i), p) for i, p in enumerate(participants)
             if p.get("teamId") != me.get("teamId") and p.get("teamPosition") == role]
    return found[0] if len(found) == 1 else None


def lane_stats(timeline: dict[str, Any] | None, participants: list[dict[str, Any]], puuid: str,
               duration: float | None = None) -> dict[str, Any]:
    """Phase de lane d'un joueur dans une partie (dict à plat, sérialisable). Joueur absent → toutes valeurs None."""
    out: dict[str, Any] = {"role": None, "opp_champion": None, "first_blood_got": None, "first_blood_lost": None,
                           "first_tower_got": None, "first_tower_t": None}
    out.update({k: None for k in STATS})
    out["has_timeline"] = isinstance((timeline or {}).get("f"), list) and bool(timeline["f"])
    index = next((i for i, p in enumerate(participants or []) if p.get("puuid") == puuid), None)
    if index is None:
        return out
    me = participants[index]
    pid = _pid(me, index)
    team = me.get("teamId")
    role = me.get("teamPosition")
    out["role"] = role if role in ROLES else None
    opp = opponent(participants, me)
    opp_pid = opp[0] if opp else None
    if opp:
        out["opp_champion"] = opp[1].get("championName") or None
    for m in MARKS:
        for name, slot in (("cs", _CS), ("gold", _GOLD), ("xp", _XP)):
            mine = frame_value(timeline, pid, m, slot, duration)
            out[f"{name}{m}"] = mine
            if opp_pid:
                out[f"{name}_diff{m}"] = _diff(mine, frame_value(timeline, opp_pid, m, slot, duration))
    events = [e for e in (timeline or {}).get("e") or [] if isinstance(e, dict)]
    kills = sorted((e for e in events if e.get("k") == "kill"), key=lambda e: e.get("t") or 0)
    if kills:
        out["first_blood_got"] = kills[0].get("a") == pid
        out["first_blood_lost"] = kills[0].get("v") == pid
    for m in MARKS:
        if out["has_timeline"] and (duration is None or duration >= m * 60):
            out[f"deaths{m}"] = sum(1 for e in kills if e.get("v") == pid and (e.get("t") or 0) < m * 60)
    towers = sorted((e for e in events if e.get("k") == "tower"), key=lambda e: e.get("t") or 0)
    if towers and team in (100, 200):
        out["first_tower_got"] = towers[0].get("tm") not in (team, 0, None)
        out["first_tower_t"] = int(towers[0].get("t") or 0)
    return out


def lane_row(match: dict[str, Any] | None, timeline: dict[str, Any] | None, puuid: str) -> dict[str, Any]:
    """Ligne simple pour une partie brute (match-v5 mis en cache) + sa chronologie compactée (ou None)."""
    info = (match or {}).get("info") or {}
    dur = _int(info.get("gameDuration"))
    if dur and dur > 100000:  # anciennes parties : durée en millisecondes
        dur //= 1000
    parts = info.get("participants") or []
    me = next((p for p in parts if p.get("puuid") == puuid), {})
    remake = bool(me.get("gameEndedInEarlySurrender")) or (dur is not None and 0 < dur < 300)
    row = lane_stats(None if remake else timeline, parts, puuid, dur)
    row.update(match_id=((match or {}).get("metadata") or {}).get("matchId") or "", duration=dur, remake=remake,
               champion=me.get("championName") or None, win=bool(me.get("win")) if me else None)
    return row


def usable(row: dict[str, Any]) -> bool:
    """Ligne exploitable : au moins un repère de lane connu."""
    return any(row.get(k) is not None for k in ("cs10", "cs15", "gold10", "gold15"))


def _rate(values: list[bool]) -> int | None:
    return round(100 * sum(values) / len(values)) if values else None


def aggregate(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Moyennes, médianes et pourcentages sur des lignes ``lane_row`` ; ``games`` = total, ``analyzed`` = exploitables."""
    rows = list(rows)
    good = [r for r in rows if usable(r)]
    avg: dict[str, float | None] = {}
    med: dict[str, float | None] = {}
    count: dict[str, int] = {}
    for k in STATS:
        vals = [r[k] for r in good if r.get(k) is not None]
        count[k] = len(vals)
        avg[k] = round(sum(vals) / len(vals), 1) if vals else None
        med[k] = round(float(median(vals)), 1) if vals else None
    gd = [r["gold_diff15"] > 0 for r in good if r.get("gold_diff15") is not None]
    cd = [r["cs_diff15"] > 0 for r in good if r.get("cs_diff15") is not None]
    fb = [bool(r["first_blood_got"]) for r in good if r.get("first_blood_got") is not None]
    fbl = [bool(r["first_blood_lost"]) for r in good if r.get("first_blood_lost") is not None]
    ft = [bool(r["first_tower_got"]) for r in good if r.get("first_tower_got") is not None]
    return {"games": len(rows), "analyzed": len(good), "avg": avg, "median": med, "count": count,
            "gold_lead15_pct": _rate(gd), "cs_lead15_pct": _rate(cd), "first_blood_pct": _rate(fb),
            "first_blood_lost_pct": _rate(fbl), "first_tower_pct": _rate(ft)}
