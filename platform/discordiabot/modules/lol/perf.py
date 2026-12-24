"""Score de performance d'une partie et agrégations par équipe (fonctions pures, sans réseau).

Principe : chaque joueur est comparé à la MOYENNE des dix joueurs de la partie, composante par composante.
Une composante vaut `valeur / moyenne` (1,0 = dans la moyenne), plafonnée à 2,0 pour qu'un seul chiffre exceptionnel
ne fasse pas tout. Le score final est la moyenne pondérée de ces rapports, ramenée sur 100 (50 = partie moyenne) :

    composante                   poids   remarque
    KDA  (K + A) / max(D, 1)      0,25   les morts comptent via le dénominateur
    participation aux kills       0,15   (K + A) / kills de l'équipe
    dégâts aux champions          0,20
    vision par minute             0,10
    sbires par minute (CS/min)    0,10   ignoré pour le support (poste UTILITY), poids redistribué
    objectifs                     0,20   dégâts aux objectifs + 1 500 par tour/inhibiteur/dragon/baron pris

Un bonus de +3 points récompense la victoire. Pas de poste connu : toutes les composantes s'appliquent.
Si une moyenne vaut 0 (donnée absente), la composante est neutre (1,0) pour tout le monde : une donnée manquante
ne désavantage personne. MVP = meilleur score (égalité : moins de morts, puis plus de kills) ; « Boulet » = score le
plus bas, attribué seulement s'il reste nettement sous le MVP (écart d'au moins 8 points) et jamais en remake.
"""
from __future__ import annotations

from typing import Any, Iterable

CAP = 2.0
WIN_BONUS = 3.0
MIN_SPREAD = 8.0
WEIGHTS = {"kda": 0.25, "kp": 0.15, "dmg": 0.20, "vision": 0.10, "cs": 0.10, "obj": 0.20}


def _num(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def raw_components(p: dict[str, Any], team_kills: int, minutes: float) -> dict[str, float]:
    """Valeurs brutes d'un joueur (p : clés k, d, a, dmg, vision, cs, obj)."""
    k, d, a = _num(p.get("k")), _num(p.get("d")), _num(p.get("a"))
    minutes = max(minutes, 1.0)
    return {"kda": (k + a) / max(d, 1.0),
            "kp": (k + a) / team_kills if team_kills > 0 else 0.0,
            "dmg": _num(p.get("dmg")),
            "vision": _num(p.get("vision")) / minutes,
            "cs": _num(p.get("cs")) / minutes,
            "obj": _num(p.get("obj"))}


def performance_scores(players: list[dict[str, Any]], duration: float) -> list[float]:
    """Score (0 à 100) de chaque joueur, dans l'ordre. Liste vide → liste vide.

    Chaque joueur : k, d, a, dmg, vision, cs, obj, team (identifiant d'équipe), role, win."""
    if not players:
        return []
    minutes = max(_num(duration) / 60.0, 1.0)
    team_kills: dict[Any, int] = {}
    for p in players:
        team_kills[p.get("team")] = team_kills.get(p.get("team"), 0) + int(_num(p.get("k")))
    comps = [raw_components(p, team_kills.get(p.get("team"), 0), minutes) for p in players]
    means = {key: sum(c[key] for c in comps) / len(comps) for key in WEIGHTS}
    out = []
    for p, c in zip(players, comps):
        weights = dict(WEIGHTS)
        if p.get("role") == "UTILITY":
            weights.pop("cs")
        total = sum(weights.values())
        acc = 0.0
        for key, w in weights.items():
            ratio = min(c[key] / means[key], CAP) if means[key] > 0 else 1.0
            acc += w * ratio
        score = 50.0 * acc / total + (WIN_BONUS if p.get("win") else 0.0)
        out.append(round(max(0.0, min(100.0, score)), 1))
    return out


def pick_badges(players: list[dict[str, Any]], scores: list[float], *, remake: bool = False) -> tuple[int | None, int | None]:
    """(indice du MVP, indice du « Boulet »). Aucun badge en remake ou avec moins de quatre joueurs."""
    if remake or len(players) < 4 or len(scores) != len(players):
        return None, None
    def key(i: int):
        p = players[i]
        return (scores[i], -_num(p.get("d")), _num(p.get("k")))
    order = sorted(range(len(players)), key=key)
    low, high = order[0], order[-1]
    if scores[high] - scores[low] < MIN_SPREAD or low == high:
        return high, None
    return high, low


# --- agrégations par équipe ------------------------------------------------------------------------
SUM_KEYS = ("k", "d", "a", "gold", "gold_spent", "dmg", "phys", "magic", "true", "taken", "mitigated", "dmg_obj",
            "dmg_turret", "heal", "shield", "cc", "cs", "lane_cs", "jungle_cs", "vision", "wards", "wards_killed",
            "control_wards")


def team_totals(rows: Iterable[dict[str, Any]]) -> dict[str, int]:
    rows = list(rows)
    return {key: int(sum(_num(r.get(key)) for r in rows)) for key in SUM_KEYS}


def gold_gap(blue: int, red: int) -> dict[str, Any]:
    """Écart d'or entre équipes : leader, valeur absolue et pourcentage du total."""
    total = blue + red
    diff = blue - red
    return {"diff": diff, "abs": abs(diff), "lead": "blue" if diff > 0 else ("red" if diff < 0 else None),
            "pct": round(100 * abs(diff) / total, 1) if total else 0.0}


def shares(values: list[float]) -> list[int]:
    """Parts en pourcentage entières (somme 100 quand le total est non nul)."""
    total = sum(values)
    if total <= 0:
        return [0 for _ in values]
    raw = [100 * v / total for v in values]
    out = [int(x) for x in raw]
    rest = 100 - sum(out)
    for i in sorted(range(len(values)), key=lambda j: raw[j] - out[j], reverse=True)[:rest]:
        out[i] += 1
    return out
