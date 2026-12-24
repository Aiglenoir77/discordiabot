"""Ligue interne : Elo des parties personnalisées 5v5, saisons mensuelles, détection automatique (fonctions pures).

Aucun accès base, aucun appel réseau. Les classements sont toujours recalculés en rejouant les matchs de la
saison dans l'ordre (l'annulation d'un match se résume donc à le retirer puis à rejouer).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable
from discordiabot.i18n import _, lazy_gettext

from .evenings import MONTHS as MONTHS_FR

DEFAULT_RATING = 1000.0
DEFAULT_K = 32
DEFAULT_K_NEW = 48
DEFAULT_PROVISIONAL = 5
DEFAULT_RESET_FACTOR = 0.5
#: écart de valeur d'équilibreur par point d'Elo au-dessus/au-dessous de 1000 (100 Elo ≈ un palier)
DEFAULT_BALANCE_WEIGHT = 4
#: départ dérivé du rang : 1000 + (valeur de rang − valeur des non classés) × RANK_SCALE, borné
RANK_SCALE = 0.25
RANK_START_MIN, RANK_START_MAX = 700.0, 1300.0
CUSTOM_QUEUE = 0
TEAMS = ("blue", "red")
TEAM_LABEL = {"blue": lazy_gettext("🟦 Équipe bleue"), "red": lazy_gettext("🟥 Équipe rouge")}


def expected(ra: float, rb: float) -> float:
    """Probabilité de victoire de A contre B (formule Elo classique, base 400)."""
    return 1.0 / (1.0 + 10 ** ((rb - ra) / 400.0))


def k_factor(games: int, k: int = DEFAULT_K, k_new: int = DEFAULT_K_NEW,
             provisional: int = DEFAULT_PROVISIONAL) -> int:
    """K renforcé pendant les `provisional` premières parties internes du joueur."""
    return int(k_new) if int(games) < int(provisional) else int(k)


def _avg(values: Iterable[float]) -> float:
    vals = list(values)
    return sum(vals) / len(vals) if vals else DEFAULT_RATING


def match_deltas(blue: list[tuple[str, float, int]], red: list[tuple[str, float, int]], winner: str, *,
                 k: int = DEFAULT_K, k_new: int = DEFAULT_K_NEW,
                 provisional: int = DEFAULT_PROVISIONAL) -> dict[str, float]:
    """(id, Elo, parties jouées) par équipe → variation d'Elo de chaque joueur.

    L'attendu se calcule sur l'Elo moyen des deux équipes ; chaque joueur gagne ou perd K × (résultat − attendu)."""
    if winner not in TEAMS:
        raise ValueError(_("vainqueur inconnu"))
    e_blue = expected(_avg(r for _id, r, _n in blue), _avg(r for _id, r, _n in red))
    s_blue = 1.0 if winner == "blue" else 0.0
    out: dict[str, float] = {}
    for team, score, exp in ((blue, s_blue, e_blue), (red, 1 - s_blue, 1 - e_blue)):
        for uid, _elo, games in team:
            out[str(uid)] = round(k_factor(games, k, k_new, provisional) * (score - exp), 2)
    return out


def replay(matches: list[dict[str, Any]], base: dict[str, float], start: dict[str, float],
           career_before: dict[str, int], *, k: int = DEFAULT_K, k_new: int = DEFAULT_K_NEW,
           provisional: int = DEFAULT_PROVISIONAL) -> dict[str, Any]:
    """Rejoue les matchs (ordre chronologique) : {"ratings", "stats", "per_match"}.

    base : Elo de début de saison connu ; start : Elo de départ des autres joueurs ; career_before : parties
    internes jouées avant la saison (pour le K renforcé)."""
    ratings: dict[str, float] = {}
    games = dict(career_before)
    stats: dict[str, dict[str, int]] = {}
    per_match: dict[Any, dict[str, tuple[float, float, float]]] = {}
    for m in matches:
        teams = {t: [str(u) for u in m[t]] for t in TEAMS}
        for uid in teams["blue"] + teams["red"]:
            if uid not in ratings:
                ratings[uid] = float(base.get(uid, start.get(uid, DEFAULT_RATING)))
        deltas = match_deltas([(u, ratings[u], games.get(u, 0)) for u in teams["blue"]],
                              [(u, ratings[u], games.get(u, 0)) for u in teams["red"]], m["winner"],
                              k=k, k_new=k_new, provisional=provisional)
        rows = {}
        for team in TEAMS:
            for uid in teams[team]:
                before = ratings[uid]
                ratings[uid] = round(before + deltas[uid], 2)
                rows[uid] = (before, ratings[uid], deltas[uid])
                games[uid] = games.get(uid, 0) + 1
                st = stats.setdefault(uid, {"games": 0, "wins": 0, "losses": 0})
                st["games"] += 1
                st["wins" if team == m["winner"] else "losses"] += 1
        per_match[m["id"]] = rows
    return {"ratings": ratings, "stats": stats, "per_match": per_match, "games": games}


def initial_rating(rank_value: int | None, mode: str, unranked_value: int) -> float:
    """Elo de départ : 1000, ou dérivé du rang solo (mode « rank »), borné entre 700 et 1300."""
    if mode != "rank" or rank_value is None:
        return DEFAULT_RATING
    raw = DEFAULT_RATING + (int(rank_value) - int(unranked_value)) * RANK_SCALE
    return float(round(max(RANK_START_MIN, min(RANK_START_MAX, raw))))


def soft_reset(rating: float, factor: float = DEFAULT_RESET_FACTOR) -> float:
    """Réinitialisation douce : rapproche l'Elo de 1000 (facteur 0 = remise à 1000, 1 = conservé)."""
    factor = max(0.0, min(1.0, float(factor)))
    return round(DEFAULT_RATING + (float(rating) - DEFAULT_RATING) * factor, 2)


def standings(ratings: dict[str, float], stats: dict[str, dict[str, int]]) -> list[dict[str, Any]]:
    """Classement : Elo décroissant, puis victoires, puis identifiant (stable). Seuls les joueurs ayant joué."""
    rows = []
    for uid, st in stats.items():
        if not st.get("games"):
            continue
        g = st["games"]
        rows.append({"user_id": uid, "rating": round(ratings.get(uid, DEFAULT_RATING)), "elo": ratings.get(uid),
                     "games": g, "wins": st["wins"], "losses": st["losses"],
                     "winrate": round(100 * st["wins"] / g) if g else None})
    rows.sort(key=lambda r: (-(r["elo"] or 0), -r["wins"], r["user_id"]))
    for i, r in enumerate(rows, start=1):
        r["rank"] = i
    return rows


def season_key(dt: datetime) -> str:
    return f"{dt.year:04d}-{dt.month:02d}"


def season_label(key: str) -> str:
    """« 2026-12 » → « décembre 2026 »."""
    try:
        year, month = key.split("-")
        return f"{MONTHS_FR[int(month) - 1]} {int(year)}"
    except (ValueError, IndexError, AttributeError):
        return str(key or "")


def balance_value(rank_value: int, elo: float, weight: int = DEFAULT_BALANCE_WEIGHT) -> int:
    """Valeur d'équilibreur : rang solo ajusté par l'Elo interne (100 Elo au-dessus de 1000 ≈ un palier)."""
    return max(0, int(round(int(rank_value) + (float(elo) - DEFAULT_RATING) * int(weight))))


def detect_winner(match: dict[str, Any], blue: Iterable[str], red: Iterable[str]) -> str | None:
    """Partie personnalisée (file 0) contenant les joueurs liés des deux équipes, chacun du bon côté → vainqueur.

    blue/red : puuids des joueurs liés de chaque équipe (au moins un par équipe). None si la partie ne correspond pas."""
    info = match.get("info") or {}
    if info.get("queueId") != CUSTOM_QUEUE and info.get("gameType") != "CUSTOM_GAME":
        return None
    side = {p.get("puuid"): (p.get("teamId"), bool(p.get("win"))) for p in info.get("participants") or []}
    blue, red = [p for p in blue if p], [p for p in red if p]
    if not blue or not red or any(p not in side for p in blue + red):
        return None
    blue_teams = {side[p][0] for p in blue}
    red_teams = {side[p][0] for p in red}
    if len(blue_teams) != 1 or len(red_teams) != 1 or blue_teams == red_teams:
        return None
    return "blue" if side[blue[0]][1] else "red"
