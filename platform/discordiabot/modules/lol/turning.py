"""Analyse approfondie d'une partie à partir de sa chronologie compactée (fonctions pures : ni réseau ni base).

* ``turning_point`` : le moment où la partie s'est jouée = la fenêtre de 2 à 3 minutes qui déplace le plus la
  probabilité de victoire estimée (``winprob``), avec ce qui s'y est passé (objectif majeur, kills, écart d'or). Une
  corrélation dans le temps, jamais une cause. Pas de bascule nette (moins de ``MIN_SWING`` points) : aucun repère.
* ``team_series`` / ``player_series`` : courbes d'or et d'expérience par équipe ou par joueur.
* ``complete_ids`` / ``power_spikes`` : minute à laquelle chaque joueur termine ses objets complets, face à son
  adversaire direct. « Complet » = coût total >= 2000 or, ou objet final (qui n'entre dans aucun autre) d'au
  moins 1300 or, d'après Data Dragon déjà en cache.
Toute donnée absente donne ``None`` ou une liste vide : jamais d'erreur ni de valeur inventée.
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence
from discordiabot.i18n import _, localize_number

WINDOWS = (2, 3)          # largeurs de fenêtre testées, en minutes
MIN_SWING = 0.08          # sous 8 points de probabilité, pas de bascule nette
COMPLETE_COST = 2000      # or : objet complet d'office
FINAL_MIN_COST = 1300     # or : objet final de gamme intermédiaire
MAX_SPIKES = 3            # objets complets affichés par joueur
MAJOR = ("baron", "soul", "ace", "inhib")
TEAM_NAME = {"blue": "bleue", "red": "rouge"}


def clock(t: float) -> str:
    s = max(0, int(t))
    return f"{s // 60}:{s % 60:02d}"


def _k(v: float) -> str:
    """Or arrondi lisible : +2,3k."""
    a = abs(v)
    return localize_number(f"{a / 1000:.1f}") + "k" if a >= 1000 else str(int(round(a)))


# --- courbes ----------------------------------------------------------------------------------------------------
def team_series(frames: Sequence[Sequence[Sequence[int]]], team_of: Mapping[int, int]) -> dict[str, dict[int, list[int]]]:
    """{"gold": {100: [...], 200: [...]}, "xp": {...}} : une valeur par minute (somme des 5 joueurs de l'équipe)."""
    out: dict[str, dict[int, list[int]]] = {"gold": {100: [], 200: []}, "xp": {100: [], 200: []}}
    for fr in frames:
        sums = {100: [0, 0], 200: [0, 0]}
        for pid, vals in enumerate(fr, start=1):
            team = team_of.get(pid)
            if team in sums and len(vals) >= 2:
                sums[team][0] += vals[0]
                sums[team][1] += vals[1]
        for team in (100, 200):
            out["gold"][team].append(sums[team][0])
            out["xp"][team].append(sums[team][1])
    return out


def player_series(frames: Sequence[Sequence[Sequence[int]]], pid: int, slot: int) -> list[int]:
    """Valeur [or=0, xp=1, niveau=2, sbires=3] d'un joueur à chaque minute ; vide si le joueur est hors tableau."""
    if not 1 <= pid <= 10:
        return []
    try:
        return [int(fr[pid - 1][slot]) for fr in frames]
    except (IndexError, TypeError, ValueError):
        return []


def gold_diff(frames: Sequence[Sequence[Sequence[int]]], team_of: Mapping[int, int]) -> list[int]:
    s = team_series(frames, team_of)["gold"]
    return [b - r for b, r in zip(s[100], s[200])]


# --- point de bascule ---------------------------------------------------------------------------------------------
def turning_point(res: Mapping[str, Any] | None, frames: Sequence[Sequence[Sequence[int]]],
                  events: Sequence[Mapping[str, Any]], team_of: Mapping[int, int]) -> dict[str, Any] | None:
    """``res`` : résultat de ``winprob.analyse`` (``probs``, ``marks``). Renvoie le point de bascule ou None si la
    probabilité est indisponible. ``clear`` False = pas de bascule nette (aucune fenêtre ne déplace la probabilité
    de plus de MIN_SWING) : la phrase le dit, aucun repère n'est tracé."""
    probs = (res or {}).get("probs") or []
    n = len(probs)
    if n < 3:
        return None
    best: tuple[float, int, int] | None = None  # (|delta|, début, fin) en minutes
    for w in WINDOWS:
        for b in range(w, n):
            d = probs[b] - probs[b - w]
            if best is None or abs(d) > best[0] + 1e-12:
                best = (abs(d), b - w, b)
    if best is None:
        return None
    swing, a, b = best
    delta = probs[b] - probs[a]
    team = "blue" if delta >= 0 else "red"
    side = 100 if team == "blue" else 200
    pf = probs[a] if team == "blue" else 1 - probs[a]
    pt = probs[b] if team == "blue" else 1 - probs[b]
    t0, t1 = a * 60, b * 60
    gd = gold_diff(frames, team_of)
    gold = (gd[b] - gd[a]) * (1 if team == "blue" else -1) if len(gd) > b else 0
    kills_for = kills_against = 0
    objs: list[str] = []
    for e in events:
        t = int(e.get("t") or 0)
        if not t0 <= t <= t1 or e.get("k") != "kill":
            continue
        killer_team = team_of.get(e.get("a"))
        if killer_team == side:
            kills_for += 1
        elif killer_team in (100, 200):
            kills_against += 1
    for m in (res or {}).get("marks") or []:
        if t0 <= int(m.get("t") or 0) <= t1 and m.get("k") in MAJOR:
            objs.append(str(m.get("label") or ""))
    out: dict[str, Any] = {
        "clear": swing >= MIN_SWING, "a": a, "b": b, "t0": t0, "t1": t1, "team": team, "team_name": TEAM_NAME[team],
        "from": round(pf * 100), "to": round(pt * 100), "points": round(swing * 100), "gold": int(gold),
        "kills_for": kills_for, "kills_against": kills_against, "objs": objs, "window": _("%(clock)s à %(clock_2)s", clock=clock(t0), clock_2=clock(t1))}
    out["sentence"] = _sentence(out)
    return out


def _sentence(tp: Mapping[str, Any]) -> str:
    if not tp["clear"]:
        return (_("Aucun moment ne se détache : la probabilité de victoire estimée a évolué progressivement, sans fenêtre de 2 à 3 minutes qui la déplace de plus de %(round)s points.", round=round(MIN_SWING * 100)))
    who = _("l'équipe %(team_name)s", team_name=tp['team_name'])
    parts = []
    if tp["objs"]:
        parts.append(", ".join(o.split(" · ", 1)[-1] if " · " in o else o for o in tp["objs"][:2]))
    if tp["kills_for"] or tp["kills_against"]:
        parts.append(_("%(kills_for)s kill%(v)s contre %(kills_against)s", kills_for=tp['kills_for'], v='s' if tp['kills_for'] > 1 else '', kills_against=tp['kills_against']))
    if abs(tp["gold"]) >= 300:
        parts.append(_("%(v)s%(k)s d'or d'écart sur la fenêtre", v='+' if tp['gold'] > 0 else '−', k=_k(tp['gold'])))
    tail = _(" Sur cette fenêtre : ") + " ; ".join(parts) + "." if parts else ""
    return (_("Entre %(clock)s et %(clock_2)s, la probabilité de victoire estimée d'%(who)s passe de %(v_from)s %% à %(to)s %% (+%(points)s points).%(tail)s C'est la fenêtre où l'estimation bouge le plus, pas une cause établie.", clock=clock(tp['t0']), clock_2=clock(tp['t1']), who=who, v_from=tp['from'], to=tp['to'], points=tp['points'], tail=tail))


# --- pics de puissance --------------------------------------------------------------------------------------------
def complete_ids(items: Mapping[str, Mapping[str, Any]] | None) -> set[str]:
    """Identifiants d'objets complets d'après Data Dragon réduit (``c`` coût total, ``f`` composants)."""
    if not items:
        return set()
    parts = {str(c) for it in items.values() for c in (it.get("f") or [])}
    out = set()
    for iid, it in items.items():
        cost = int(it.get("c") or 0)
        if cost >= COMPLETE_COST or (cost >= FINAL_MIN_COST and it.get("f") and str(iid) not in parts):
            out.add(str(iid))
    return out


def completions(buys: Sequence[Sequence[int]] | None, complete: set[str], limit: int = MAX_SPIKES) -> list[tuple[int, int]]:
    """(t en secondes, objet) des premiers objets complets d'un joueur, dans l'ordre d'achat, sans doublon."""
    out: list[tuple[int, int]] = []
    seen: set[int] = set()
    for b in sorted((b for b in buys or [] if len(b) >= 2), key=lambda b: b[0]):
        iid = int(b[1])
        if str(iid) in complete and iid not in seen:
            seen.add(iid)
            out.append((int(b[0]), iid))
            if len(out) >= limit:
                break
    return out


def power_spikes(rows: Sequence[Mapping[str, Any]], buys: Mapping[str, Any] | None, complete: set[str],
                 name_of: Any) -> list[dict[str, Any]]:
    """Un duel par poste : ``rows`` = joueurs ({pid, team 100|200, role_key, champ}) ; ``buys`` = achats compacts par
    participantId (chaîne) ; ``name_of(iid)`` = nom d'objet. Seuls les postes avec un seul joueur par équipe sont
    appariés. Liste vide si aucun achat ou aucun objet complet n'est connu."""
    if not buys or not complete:
        return []
    def side(r: Mapping[str, Any]) -> dict[str, Any]:
        sp = [{"t": t, "clock": clock(t), "item": name_of(i), "iid": i}
              for t, i in completions(buys.get(str(r["pid"])), complete)]
        return {"pid": r["pid"], "champ": r.get("champ"), "spikes": sp}
    out = []
    for role in ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"):
        blue = [r for r in rows if r.get("role_key") == role and r.get("team") == 100]
        red = [r for r in rows if r.get("role_key") == role and r.get("team") == 200]
        if len(blue) != 1 or len(red) != 1:
            continue
        b, r = side(blue[0]), side(red[0])
        if not b["spikes"] and not r["spikes"]:
            continue
        duel: dict[str, Any] = {"role": role, "blue": b, "red": r, "gap": None, "ahead": None, "gap_txt": ""}
        if b["spikes"] and r["spikes"]:
            gap = r["spikes"][0]["t"] - b["spikes"][0]["t"]  # positif : le bleu termine son premier objet plus tôt
            duel["gap"] = abs(gap)
            if abs(gap) >= 30:
                duel["ahead"] = "blue" if gap > 0 else "red"
                duel["gap_txt"] = (_("Premier objet complet : équipe %(v)s en avance de %(clock)s", v=TEAM_NAME[duel['ahead']], clock=clock(abs(gap))))
            else:
                duel["gap_txt"] = _("Premier objet complet au même moment")
        out.append(duel)
    return out
