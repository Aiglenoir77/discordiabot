"""Agrégations pures du site communautaire (/public/lol) : slugs, moyennes, champions, records, duos.

Entrées : listes de « jeux » {"user_id", "match_id", "s": résumé logic.summarize} déjà filtrées sur les
membres visibles. Aucune requête réseau, aucun accès base.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from typing import Any, Iterable

_SLUG_RE = re.compile(r"[^a-z0-9]+")
SLUG_OK = re.compile(r"^[a-z0-9-]{1,60}$")


def slugify(game_name: str | None, tag_line: str | None = None) -> str:
    """Pseudo Riot normalisé : « Jôueur Un#EUW » → « joueur-un-euw »."""
    raw = f"{game_name or ''} {tag_line or ''}"
    raw = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode().lower()
    return _SLUG_RE.sub("-", raw).strip("-")[:60] or "joueur"


def assign_slugs(rows: Iterable[dict[str, Any]]) -> dict[str, str]:
    """user_id → slug unique (suffixe -2, -3… en cas de collision, ordre de liaison)."""
    out: dict[str, str] = {}
    used: set[str] = set()
    for r in sorted(rows, key=lambda r: (r.get("linked_at") or 0, str(r["user_id"]))):
        base = slugify(r.get("game_name"), r.get("tag_line"))
        slug, n = base, 2
        while slug in used:
            slug, n = f"{base}-{n}", n + 1
        used.add(slug)
        out[str(r["user_id"])] = slug
    return out


def _counted(games: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Parties prises en compte (remakes exclus)."""
    return [g for g in games if not g["s"].get("remake")]


def kda_of(k: int, d: int, a: int) -> float:
    """(K + A) / max(D, 1) : une partie sans mort compte comme une mort pour rester comparable."""
    return round((k + a) / max(d, 1), 2)


def totals(games: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Parties, victoires, winrate, KDA moyen (sur les totaux), moyennes K/D/A et CS/min moyen."""
    gs = _counted(games)
    n = len(gs)
    wins = sum(1 for g in gs if g["s"]["win"])
    k = sum(g["s"]["kills"] for g in gs)
    d = sum(g["s"]["deaths"] for g in gs)
    a = sum(g["s"]["assists"] for g in gs)
    return {
        "games": n, "wins": wins, "losses": n - wins,
        "winrate": round(100 * wins / n) if n else None,
        "kda": kda_of(k, d, a) if n else None,
        "avg_k": round(k / n, 1) if n else 0.0, "avg_d": round(d / n, 1) if n else 0.0,
        "avg_a": round(a / n, 1) if n else 0.0,
        "cs_per_min": round(sum(g["s"]["cs_per_min"] for g in gs) / n, 1) if n else None,
    }


def by_champion(games: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Statistiques par champion, triées par parties puis winrate ; « players » = parties par membre."""
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for g in _counted(games):
        groups[str(g["s"].get("champion_id") or g["s"]["champion"])].append(g)
    out = []
    for key, gs in groups.items():
        t = totals(gs)
        per: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for g in gs:
            per[str(g["user_id"])].append(g)
        players = sorted(({"user_id": uid, **totals(pg)} for uid, pg in per.items()),
                         key=lambda p: (-p["games"], -(p["winrate"] or 0), -(p["kda"] or 0)))
        out.append({"key": key, "champion": gs[0]["s"]["champion"], "champion_id": gs[0]["s"].get("champion_id"),
                    "players": players, **t})
    out.sort(key=lambda c: (-c["games"], -(c["winrate"] or 0), c["champion"].lower()))
    return out


def longest_win_streak(games: Iterable[dict[str, Any]]) -> int:
    """Plus longue série de victoires (parties triées chronologiquement ; remakes ignorés)."""
    best = cur = 0
    for g in sorted(_counted(games), key=lambda g: g["s"].get("end_ts") or 0):
        cur = cur + 1 if g["s"]["win"] else 0
        best = max(best, cur)
    return best


def recent_form(games: Iterable[dict[str, Any]], n: int = 5) -> list[bool]:
    """n derniers résultats (le plus récent en dernier)."""
    gs = sorted(_counted(games), key=lambda g: g["s"].get("end_ts") or 0)
    return [g["s"]["win"] for g in gs[-n:]]


def records(games: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any] | None]:
    """Records du serveur : meilleur KDA sur une partie, plus de kills, plus longue série, plus de pentas."""
    gs = _counted(games)
    out: dict[str, dict[str, Any] | None] = {"kda": None, "kills": None, "streak": None, "pentas": None}
    if not gs:
        return out

    def first(key):  # à égalité, la partie la plus ancienne garde le record
        return max(gs, key=lambda g: (key(g), -(g["s"].get("end_ts") or 0)))

    g = first(lambda g: (kda_of(g["s"]["kills"], g["s"]["deaths"], g["s"]["assists"]), g["s"]["kills"]))
    out["kda"] = {"user_id": g["user_id"], "value": kda_of(g["s"]["kills"], g["s"]["deaths"], g["s"]["assists"]),
                  "game": g}
    g = first(lambda g: g["s"]["kills"])
    out["kills"] = {"user_id": g["user_id"], "value": g["s"]["kills"], "game": g}
    per: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for g in gs:
        per[str(g["user_id"])].append(g)
    streaks = sorted(((longest_win_streak(pg), uid) for uid, pg in per.items()), key=lambda x: (-x[0], x[1]))
    if streaks and streaks[0][0] > 0:
        out["streak"] = {"user_id": streaks[0][1], "value": streaks[0][0], "game": None}
    pentas = sorted(((sum(g["s"].get("pentakills") or 0 for g in pg), uid) for uid, pg in per.items()),
                    key=lambda x: (-x[0], x[1]))
    if pentas and pentas[0][0] > 0:
        out["pentas"] = {"user_id": pentas[0][1], "value": pentas[0][0], "game": None}
    return out


def teammates(user_id: str, games: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Membres croisés dans les mêmes parties que user_id : parties ensemble, victoires du membre, même équipe."""
    by_match: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for g in games:
        by_match[g["match_id"]].append(g)
    per: dict[str, dict[str, Any]] = {}
    for gs in by_match.values():
        me = next((g for g in gs if str(g["user_id"]) == str(user_id)), None)
        if me is None or me["s"].get("remake"):
            continue
        for g in gs:
            if str(g["user_id"]) == str(user_id):
                continue
            d = per.setdefault(str(g["user_id"]), {"user_id": str(g["user_id"]), "games": 0, "wins": 0, "allied": 0})
            d["games"] += 1
            d["wins"] += 1 if me["s"]["win"] else 0
            d["allied"] += 1 if g["s"].get("team_id") == me["s"].get("team_id") else 0
    out = list(per.values())
    for d in out:
        d["winrate"] = round(100 * d["wins"] / d["games"]) if d["games"] else None
    out.sort(key=lambda d: (-d["games"], -d["wins"], d["user_id"]))
    return out


def group_matches(entries: Iterable[dict[str, Any]], *, profiles: bool = True) -> list[dict[str, Any]]:
    """Une entrée par partie (match_id), tous les membres présents regroupés, la plus récente d'abord.

    Entrées : {"user_id", "match_id", "s", ...} — une par compte lié visible présent dans la partie. Un membre qui
    a joué avec plusieurs comptes la même partie ne compte qu'une fois (première entrée). Sans fiches publiques
    (profiles faux), seul le premier membre est exposé. Résultat par partie : {"match_id", "end_ts", "members",
    "kind" (None | "allies" | "duel"), "win" (résultat de l'équipe si « allies »), "remake"}."""
    by_match: dict[str, list[dict[str, Any]]] = {}
    for e in entries:
        by_match.setdefault(e["match_id"], []).append(e)
    out = []
    for mid, es in by_match.items():
        seen: set[str] = set()
        members = []
        for e in es:
            if str(e["user_id"]) in seen:
                continue
            seen.add(str(e["user_id"]))
            members.append(e)
        if not profiles:
            members = members[:1]
        lead = members[0]["s"].get("team_id")
        members.sort(key=lambda e: 0 if e["s"].get("team_id") == lead else 1)  # tri stable : équipe du premier d'abord
        teams = {e["s"].get("team_id") for e in members}
        kind = None if len(members) < 2 else ("allies" if len(teams) == 1 else "duel")
        first = members[0]["s"]
        out.append({"match_id": mid, "end_ts": first.get("end_ts") or 0, "members": members, "kind": kind,
                    "win": bool(first["win"]) if kind != "duel" else None, "remake": bool(first.get("remake"))})
    out.sort(key=lambda g: (-g["end_ts"], g["match_id"]))
    return out
