"""Probabilité de victoire estimée minute par minute à partir de la chronologie stockée (fonctions pures).

Modèle logistique volontairement simple et documenté, SANS apprentissage : p(bleu) = 1 / (1 + exp(-z)) avec
    z = w_or(m) · écart d'or (milliers) + 0,10 · écart d'XP (milliers) + 0,12 · tours + 0,15 · dragons
        + 0,60 · barons + 0,70 · inhibiteurs + 0,05 · kills + 0,40 · âmes de dragon
    w_or(m) = 0,18 + 0,30 · min(m, 35) / 35   (l'écart d'or compte davantage en fin de partie)
Positif = avantage de l'équipe bleue. C'est une ESTIMATION indicative, pas une mesure officielle.
"""
from __future__ import annotations

import math
from typing import Any, Sequence
from discordiabot.i18n import _, lazy_gettext

P_MIN, P_MAX = 0.01, 0.99  # jamais de certitude absolue
W_XP, W_TOWER, W_DRAGON, W_BARON, W_INHIB, W_KILL, W_SOUL = 0.10, 0.12, 0.15, 0.60, 0.70, 0.05, 0.40
ACE_WINDOW = 40  # secondes pour tuer les 5 joueurs d'une équipe
KIND_LABEL = {"baron": "Baron Nashor", "soul": lazy_gettext("Âme de dragon"), "ace": "Ace", "inhib": lazy_gettext("Inhibiteur")}
KIND_ICON = {"baron": "B", "soul": "S", "ace": "A", "inhib": "I"}


def gold_weight(game_minute: float) -> float:
    """Poids de l'écart d'or (par millier) : croît linéairement jusqu'à la 35e minute."""
    return 0.18 + 0.30 * min(max(float(game_minute), 0.0), 35.0) / 35.0


def win_probability(minute: float, gold_diff: float = 0, xp_diff: float = 0, towers_diff: float = 0,
                    dragons_diff: float = 0, barons_diff: float = 0, kills_diff: float = 0, inhibs_diff: float = 0,
                    souls_diff: float = 0, game_minute: float | None = None) -> float:
    """Probabilité (0 à 1) que l'équipe bleue gagne ; tous les écarts sont « bleu moins rouge ».

    ``game_minute`` (par défaut ``minute``) règle le poids de l'or. Entrées invalides → 0,5. Borné à [0,01 ; 0,99]."""
    try:
        m = float(minute if game_minute is None else game_minute)
        vals = [float(x) for x in (gold_diff, xp_diff, towers_diff, dragons_diff, barons_diff, kills_diff, inhibs_diff,
                                   souls_diff)]
        if not all(math.isfinite(x) for x in vals + [m]):
            return 0.5
    except (TypeError, ValueError):
        return 0.5
    g, xp, tw, dr, ba, ki, inh, so = vals
    z = (gold_weight(m) * g / 1000.0 + W_XP * xp / 1000.0 + W_TOWER * tw + W_DRAGON * dr + W_BARON * ba
         + W_KILL * ki + W_INHIB * inh + W_SOUL * so)
    z = max(-12.0, min(12.0, z))
    return min(P_MAX, max(P_MIN, 1.0 / (1.0 + math.exp(-z))))


def _clock(t: float) -> str:
    s = max(0, int(t))
    return f"{s // 60}:{s % 60:02d}"


def _team_kills(events: Sequence[dict[str, Any]], team_of: dict[int, int]) -> list[tuple[int, int, int]]:
    """(t, équipe de la victime, équipe du tueur) pour chaque kill dont la victime est connue."""
    out = []
    for e in events:
        if e.get("k") != "kill":
            continue
        vt = team_of.get(e.get("v"))
        if vt not in (100, 200):
            continue
        out.append((int(e.get("t") or 0), vt, 300 - vt))
    return out


def detect_aces(events: Sequence[dict[str, Any]], team_of: dict[int, int]) -> list[tuple[int, int]]:
    """Aces probables (t, équipe qui a tout éliminé) : 5 victimes distinctes d'une équipe en ACE_WINDOW s."""
    out: list[tuple[int, int]] = []
    last: dict[int, int] = {}
    deaths: dict[int, list[tuple[int, Any]]] = {100: [], 200: []}
    for e in sorted((x for x in events if x.get("k") == "kill"), key=lambda x: x.get("t") or 0):
        vt, t = team_of.get(e.get("v")), int(e.get("t") or 0)
        if vt not in (100, 200):
            continue
        deaths[vt].append((t, e.get("v")))
        recent = {v for tt, v in deaths[vt] if t - tt <= ACE_WINDOW}
        if len(recent) >= 5 and t - last.get(vt, -999) > 60:
            last[vt] = t
            out.append((t, 300 - vt))
    return out


def analyse(frames: Sequence[Sequence[Sequence[int]]], events: Sequence[dict[str, Any]],
            team_of: dict[int, int]) -> dict[str, Any] | None:
    """Courbe et résumé. ``frames`` : une ligne par minute, par joueur [or, xp, niveau, sbires] ; ``events`` : événements
    compacts ; ``team_of`` : participantId → 100|200. Renvoie None s'il y a moins de deux minutes de données."""
    if len(frames) < 2:
        return None
    evs = sorted((e for e in events if isinstance(e, dict)), key=lambda e: e.get("t") or 0)
    # dérive les événements par équipe preneuse (100 bleu / 200 rouge)
    timed: list[tuple[int, str, int]] = []  # (t, genre, équipe qui en profite)
    dragons = {100: 0, 200: 0}
    for e in evs:
        t, k = int(e.get("t") or 0), e.get("k")
        killer = team_of.get(e.get("a"))
        if k in ("tower", "inhib"):  # tm = camp du bâtiment détruit
            team = 300 - e["tm"] if e.get("tm") in (100, 200) else killer
            if team in (100, 200):
                timed.append((t, k, team))
        elif k in ("dragon", "baron"):
            team = e.get("tm") if e.get("tm") in (100, 200) else killer
            if team not in (100, 200):
                continue
            timed.append((t, k, team))
            if k == "dragon" and not str(e.get("m") or "").startswith("ELDER"):
                dragons[team] += 1
                if dragons[team] == 4:
                    timed.append((t, "soul", team))
    kills = [(t, 300 - vt) for t, vt, _ in _team_kills(evs, team_of)]
    aces = detect_aces(evs, team_of)
    timed += [(t, "ace", team) for t, team in aces]
    timed.sort()
    n = len(frames)
    probs: list[float] = []
    for i in range(n):
        lim = i * 60
        cnt = {k: 0 for k in ("tower", "inhib", "dragon", "baron", "soul", "kill")}
        for t, k, team in timed:
            if t <= lim and k in cnt:
                cnt[k] += 1 if team == 100 else -1
        for t, team in kills:
            if t <= lim:
                cnt["kill"] += 1 if team == 100 else -1
        g = x = 0
        for pid, vals in enumerate(frames[i], start=1):
            sign = 1 if team_of.get(pid) == 100 else (-1 if team_of.get(pid) == 200 else 0)
            if sign and len(vals) >= 2:
                g += sign * vals[0]
                x += sign * vals[1]
        probs.append(win_probability(i, g, x, cnt["tower"], cnt["dragon"], cnt["baron"], cnt["kill"], cnt["inhib"],
                                     cnt["soul"]))
    marks = [{"t": t, "k": k, "team": "blue" if team == 100 else "red", "clock": _clock(t),
              "label": f"{_clock(t)} · {KIND_LABEL[k]} ({_("équipe bleue") if team == 100 else _("équipe rouge")})"}
             for t, k, team in timed if k in KIND_LABEL and t <= (n - 1) * 60 + 30]
    deltas = [(probs[i] - probs[i - 1], i) for i in range(1, n)]
    d, at = max(deltas, key=lambda x: abs(x[0]))
    near = [m for m in marks if at * 60 - 60 <= m["t"] <= at * 60]
    hi, lo = max(range(n), key=lambda i: probs[i]), min(range(n), key=lambda i: probs[i])
    return {
        "probs": probs, "marks": marks,
        "decisive": {"minute": at, "delta": d, "from": probs[at - 1], "to": probs[at],
                     "team": "blue" if d >= 0 else "red", "points": abs(d) * 100,
                     "cause": near[0]["label"] if near else ""},
        "blue_max": (probs[hi], hi), "blue_min": (probs[lo], lo),
        "red_max": (1 - probs[lo], lo), "red_min": (1 - probs[hi], hi), "final": probs[-1],
    }


# --- prédiction AVANT partie (rangs + taux de victoire solo des joueurs connus) ----------------------------------
PRE_SCALE = 700.0        # écart de rang moyen (points, 400 par palier) pour z = 1
PRE_W_WR = 0.03          # par point de pourcentage d'écart de taux de victoire moyen
PRE_MIN_GAMES = 20       # un taux de victoire n'est retenu qu'au-delà de ce nombre de parties classées
PRE_MIN_RANKED = 1       # joueurs classés minimum par équipe, sinon aucune prédiction
PRE_VERSION = "pre-v1"  # identifiant de la formule, stocké avec chaque prédiction mesurée (predictions.py)
PRE_MIN, PRE_MAX = 35, 65  # bornes (%) : une estimation sur les rangs ne justifie jamais plus de certitude


def prematch(blue: Sequence[dict[str, Any] | None], red: Sequence[dict[str, Any] | None]) -> dict[str, Any] | None:
    """Chances de victoire estimées avant partie. Chaque joueur : {"pts": points de rang ou None, "wr": taux de
    victoire en % ou None, "games": parties classées} (None/{} = inconnu). Méthode : z = écart de points de rang
    moyen / 700 + 0,03 · écart de taux de victoire moyen (joueurs ≥ 20 parties) ; p = logistique(z) bornée à 35-65 %.
    Renvoie {"blue", "red" (% entiers, somme 100), "known" (joueurs classés), "total"} ou None si une équipe a moins
    de 1 joueur classé (pas de prédiction sans données)."""
    def side(players):
        pts = [float(p["pts"]) for p in players if p and p.get("pts") is not None]
        wrs = [float(p["wr"]) for p in players if p and p.get("wr") is not None and int(p.get("games") or 0) >= PRE_MIN_GAMES]
        return pts, wrs
    bp, bw = side(blue)
    rp, rw = side(red)
    if len(bp) < PRE_MIN_RANKED or len(rp) < PRE_MIN_RANKED:
        return None
    z = (sum(bp) / len(bp) - sum(rp) / len(rp)) / PRE_SCALE
    if bw and rw:
        z += PRE_W_WR * (sum(bw) / len(bw) - sum(rw) / len(rw))
    p = 100.0 / (1.0 + math.exp(-max(-12.0, min(12.0, z))))
    b = int(round(min(PRE_MAX, max(PRE_MIN, p))))
    return {"blue": b, "red": 100 - b, "known": len(bp) + len(rp), "total": len(blue) + len(red)}
