"""Profil de joueur à 8 axes (radar), comparé à une référence : fonctions PURES (ni réseau, ni base).

Entrées : parties brutes (match-v5 en cache), chronologies compactées (``lane.py``, facultatives) et, pour la
référence « communauté », les parties des autres membres suivis. Aucune donnée n'est demandée à Riot.

Référence et notes
------------------
Chaque axe regroupe quelques indicateurs ; chacun donne une note de 0 à 100 où **50 = la référence** :
- indicateur « plus haut = mieux » : ``50 × min(joueur / référence, 2)`` ; « plus bas = mieux » (morts) : rapport
  inversé (``référence / joueur``), plafonné de même ; écart d'or à 15 min : ``50 + 50 × clamp(écart / 1500, -1, 1)`` ;
- l'axe = moyenne des indicateurs DISPONIBLES (renormalisation) ; aucun indicateur disponible → axe ``None``.
Les indicateurs qui dépendent d'une chronologie (cs@10, cs@15, écart d'or à 15 min, morts avant 15 min) sont ignorés
pour les parties sans chronologie ; le nombre de parties concernées est renvoyé (``lane_games``).

Bases de référence (``base``) :
- ``opponents`` : moyenne des adversaires des MÊMES parties, face au même poste quand l'adversaire direct est identifié
  (``lane.opponent``), sinon tous les adversaires. Pour la régularité et la polyvalence, seules les parties où
  l'adversaire direct est connu servent (sinon l'axe vaut None) ; les postes ne comptent pas dans la polyvalence
  (l'adversaire joue le même poste par construction) ;
- ``community`` : moyenne des autres membres visibles, seulement si au moins 3 membres ont assez de parties
  (même poste que le joueur si assez de parties, sinon tous postes) ; morts avant 15 min : repli sur 1 mort.

Axes : Combat (KDA, participation, dégâts/min), Farm (CS/min, cs@10, cs@15), Vision (score/min), Agressivité (kills,
premier sang, dégâts/min, avance d'or à 15 min), Survie (morts/min, morts avant 15 min), Objectifs (dégâts aux
objectifs/min, tours, dragons+barons, objectifs d'équipe ; ces données n'existent que dans le détail complet
d'une partie, pas dans la version réduite), Régularité (écart-type du score de ``perf.py`` : plus faible = mieux),
Polyvalence (part de champions distincts effectifs, part de postes distincts pour la communauté).

Indicateurs fins (objet ``challenges`` de match-v5, conservé dans le détail complet de format 4 ; voir ``fine.py``).
Ils s'ajoutent aux indicateurs ci-dessus quand la partie les a ; sans eux (partie à l'ancien format, pas encore
rechargée), l'axe se renormalise sur les indicateurs restants, exactement comme avant. Un indicateur dont la valeur
moyenne est nulle pour le joueur ET pour sa référence (« aucun cas observé ») est écarté plutôt que noté 50 :
- Combat : ``solo_kills`` kills en solo, ``multikills`` multi-kills, ``early_td`` kills et assists en début de partie,
  ``immob`` immobilisations d'adversaires (plus haut = mieux) ;
- Farm : ``cs_adv`` avance de sbires maximale sur l'adversaire de lane (écart, échelle 20 sbires), ``cs10m`` sbires et
  monstres avant 10 min, ``plates`` plaques de tourelle prises (plus haut = mieux) ;
- Vision : ``vis_adv`` avantage de vision sur l'adversaire de lane (écart relatif, échelle 50 %), ``ctrl_wards``
  balises de contrôle posées, ``ward_td`` balises détruites (plus haut = mieux) ;
- Agressivité : ``outnum`` kills en infériorité numérique, ``quick_solo`` kills solo rapides, ``bounty`` or de primes ;
- Survie : ``dead_pct`` part de la partie passée mort (plus bas = mieux), ``saves`` alliés sauvés d'une mort,
  ``low_hp`` survies à 9 PV ou moins, ``taken_pct`` part des dégâts d'équipe encaissés (comparée à l'adversaire de même
  poste : plus haut = mieux, un rôle de tank s'y lit naturellement) ;
- Objectifs : ``epic_steals`` monstres épiques volés, ``epic_tk`` dragons, barons et hérauts auxquels le joueur a
  participé (plus haut = mieux).
Les écarts (``cs_adv``, ``vis_adv``) sont mesurés contre l'adversaire de lane : la référence « adversaires » vaut 0
(note 50 + 50 × écart / échelle, bornée 0-100) ; la référence « communauté » est la moyenne des autres membres.

Style de jeu (premier critère rempli, dans cet ordre ; défaut « Polyvalent ») :
1. « Départ en force » : avance d'or à 15 min dans au moins 60 % des parties mesurées (au moins 3) ;
2. « Finisseur » : au moins 3 parties en retard d'or à 15 min et au moins la moitié gagnées ;
3. « Fer de lance » : Agressivité ≥ 65 ;  4. « Gardien de la carte » : Vision ≥ 65 ;
5. « Chasseur d'objectifs » : Objectifs ≥ 65 ;  6. « Régulier » : Régularité ≥ 65 ;  7. « Polyvalent » (défaut).

Détail par axe (page Analyse) : chaque axe porte ses ``tiles`` (sous-indicateurs : joueur, référence, note), ``stats``
(moyennes lisibles), ``series`` (note de l'axe partie par partie, ``game_axis_scores`` : mêmes formules, appliquées à UNE
partie face à son adversaire ; absente pour Régularité/Polyvalence) et ``goal`` (indicateur le plus faible, cible = la
référence ou +10 %, gain en points d'axe). ``positions`` situe le joueur parmi les AUTRES membres visibles (≥ 3 avec
assez de parties), notes anonymes face à leurs propres adversaires.

Sous ``MIN_GAMES`` parties exploitables (remakes exclus) : ``insufficient=True``, aucune note.
"""
from __future__ import annotations

from collections import Counter
from statistics import pstdev
from typing import Any, Iterable

from . import analytics, fine, lane, logic, perf
from discordiabot.i18n import _, lazy_gettext, localize_number

MIN_GAMES = 5
DEFAULT_N = 10
#: plafond de la période affichée ; l'évolution lit jusqu'à 2 périodes (``MAX_FETCH`` parties)
MAX_N = 30
MAX_FETCH = 2 * MAX_N
#: en dessous, l'échantillon est signalé « faible » (les notes bougent vite)
LOW_SAMPLE = 10
PERIODS = (10, 20, 30)
MIN_COMMUNITY_MEMBERS = 3
CAP = 2.0
GOLD_SCALE = 1500.0
HIGH = 65
LEAD_SHARE = 60
EARLY_DEATHS_REF = 1.0

AXES = (("combat", "Combat"), ("farm", "Farm"), ("vision", "Vision"), ("aggression", lazy_gettext("Agressivité")),
        ("survival", lazy_gettext("Survie")), ("objectives", lazy_gettext("Objectifs")), ("consistency", lazy_gettext("Régularité")),
        ("versatility", lazy_gettext("Polyvalence")))
LABELS = dict(AXES)
#: (axe, indicateur, sens) ; sens : hi = plus haut mieux, lo = plus bas mieux, diff = écart (échelle GOLD_SCALE)
METRICS = (("combat", "kda", "hi"), ("combat", "kp", "hi"), ("combat", "dmg_min", "hi"),
           ("farm", "cs_min", "hi"), ("farm", "cs10", "hi"), ("farm", "cs15", "hi"),
           ("vision", "vision_min", "hi"),
           ("aggression", "kills", "hi"), ("aggression", "fb", "hi"), ("aggression", "dmg_min", "hi"),
           ("aggression", "gold_diff15", "diff"),
           ("survival", "deaths_min", "lo"), ("survival", "deaths15", "lo"),
           ("objectives", "dmg_obj_min", "hi"), ("objectives", "turrets", "hi"), ("objectives", "epic", "hi"),
           ("objectives", "team_obj", "hi"),
           # indicateurs fins (challenges) : absents sans statistiques fines, l'axe se renormalise
           ("combat", "solo_kills", "hi"), ("combat", "multikills", "hi"), ("combat", "early_td", "hi"),
           ("combat", "immob", "hi"),
           ("farm", "cs_adv", "diff"), ("farm", "cs10m", "hi"), ("farm", "plates", "hi"),
           ("vision", "vis_adv", "diff"), ("vision", "ctrl_wards", "hi"), ("vision", "ward_td", "hi"),
           ("aggression", "outnum", "hi"), ("aggression", "quick_solo", "hi"), ("aggression", "bounty", "hi"),
           ("survival", "dead_pct", "lo"), ("survival", "saves", "hi"), ("survival", "low_hp", "hi"),
           ("survival", "taken_pct", "hi"),
           ("objectives", "epic_steals", "hi"), ("objectives", "epic_tk", "hi"))
FINE_KEYS = frozenset(fine.PROFILE)
#: échelle (valeur donnant 0 ou 100) et pas de défi des indicateurs « écart »
SCALES = {"gold_diff15": GOLD_SCALE, "cs_adv": 20.0, "vis_adv": 0.5}
STEPS = {"gold_diff15": 300.0, "cs_adv": 5.0, "vis_adv": 0.1}
NO_FINE = lazy_gettext("Statistiques fines non encore en cache : la partie est rechargée une fois par le rattrapage de fond.")
NO_CASE = lazy_gettext("Aucun cas observé sur ces parties (ni pour vous ni pour la référence).")

TEAM_OBJECTIVES = ("tower", "inhibitor", "dragon", "baron", "riftHerald", "horde", "atakhan")
OBJ_KEYS = ("dmg_obj_min", "turrets", "epic", "team_obj")
NO_OBJECTIVES = (lazy_gettext("Les données d'objectifs ne sont pas encore en cache pour ces parties : elles ne sont stockées que dans le détail complet d'une partie, qui se charge quand on ouvre sa page."))
LANE_KEYS = ("cs10", "cs15", "gold_diff15", "deaths15")

ADVICE = {
    "combat": lazy_gettext("Soigner les combats : n'engager qu'avec l'équipe, viser les cibles accessibles et sortir vivant des échanges."),
    "farm": lazy_gettext("Travailler les sbires : viser un farm régulier, surtout avant 15 minutes, sans lâcher la vague pour rien."),
    "vision": lazy_gettext("Poser et acheter plus de balises de contrôle, et nettoyer celles de l'adversaire avant les objectifs."),
    "aggression": lazy_gettext("Oser davantage : chercher les échanges favorables et convertir l'avance d'or en pression sur la carte."),
    "survival": lazy_gettext("Réduire les morts évitables : surveiller la minicarte et reculer quand un adversaire disparaît de l'écran."),
    "objectives": lazy_gettext("Penser objectifs : enchaîner tours, dragons et Nashor après chaque combat gagné."),
    "consistency": lazy_gettext("Chercher des parties plus constantes : garder le même plan de jeu, même après un mauvais début."),
    "versatility": lazy_gettext("Élargir un peu son répertoire : quelques champions et un second poste de secours aident à s'adapter."),
}
STYLES = {
    "fast_start": (lazy_gettext("Départ en force"), lazy_gettext("Prend souvent l'avantage d'or dès la phase de lane.")),
    "closer": (lazy_gettext("Finisseur"), lazy_gettext("Revient et gagne même quand la lane tourne mal.")),
    "spearhead": (lazy_gettext("Fer de lance"), lazy_gettext("Joue à l'agression : kills, premier sang et pression constante.")),
    "warden": (lazy_gettext("Gardien de la carte"), lazy_gettext("Contrôle la vision mieux que ses adversaires.")),
    "objectives": (lazy_gettext("Chasseur d'objectifs"), lazy_gettext("Transforme ses avantages en tours, dragons et barons.")),
    "steady": (lazy_gettext("Régulier"), lazy_gettext("Performances très stables d'une partie à l'autre.")),
    "versatile": (lazy_gettext("Polyvalent"), lazy_gettext("Aucun trait dominant : un profil équilibré.")),
}


# --- extraction par partie -----------------------------------------------------------------------------------
def _f(p: dict[str, Any], *keys: str) -> float | None:
    """Premier champ numérique présent ; None si aucun (donnée absente ≠ zéro)."""
    for k in keys:
        if p.get(k) is not None:
            try:
                return float(p[k])
            except (TypeError, ValueError):
                return None
    return None


def _pm(p: dict[str, Any], team_kills: int, minutes: float) -> dict[str, float | None]:
    k, d, a = (_f(p, x) or 0.0 for x in ("kills", "deaths", "assists"))
    obj = _f(p, "damageDealtToObjectives")
    dragon, baron = _f(p, "dragonKills"), _f(p, "baronKills")
    return {
        "kda": (k + a) / max(d, 1.0), "kp": (k + a) / team_kills if team_kills > 0 else None,
        "dmg_min": (_f(p, "totalDamageDealtToChampions") or 0.0) / minutes,
        "cs_min": ((_f(p, "totalMinionsKilled") or 0.0) + (_f(p, "neutralMinionsKilled") or 0.0)) / minutes,
        "vision_min": (_f(p, "visionScore") or 0.0) / minutes, "kills": k,
        "fb": 1.0 if p.get("firstBloodKill") else 0.0, "deaths_min": d / minutes,
        "dmg_obj_min": obj / minutes if obj is not None else None, "turrets": _f(p, "turretTakedowns", "turretKills"),
        "epic": None if dragon is None and baron is None else (dragon or 0.0) + (baron or 0.0),
        **fine.profile_metrics(fine.game_stats(p, minutes))}


def _team_objectives(info: dict[str, Any]) -> dict[Any, float]:
    """Objectifs pris par équipe (tours, inhibiteurs, dragons, nashors, hérauts, larves, atakhan) ; équipes sans
    donnée d'objectifs absentes du résultat (donnée manquante ≠ zéro)."""
    out: dict[Any, float] = {}
    for t in info.get("teams") or []:
        obj = t.get("objectives")
        if isinstance(obj, dict) and obj:
            out[t.get("teamId")] = float(sum(int((obj.get(k) or {}).get("kills") or 0) for k in TEAM_OBJECTIVES))
    return out


def _role(p: dict[str, Any]) -> str:
    r = p.get("teamPosition")
    return r if r in lane.ROLES else ""


def extract_games(matches: Iterable[dict[str, Any]], puuid: str, lane_rows: Iterable[dict[str, Any]] | None = None,
                  n: int = DEFAULT_N) -> list[dict[str, Any]]:
    """Une entrée par partie exploitable (remakes et parties sans le joueur exclus) parmi les ``n`` plus récentes.

    Chaque entrée : ``me`` / ``ref`` (indicateurs du joueur et de ses adversaires), ``perf`` / ``ref_perf`` (score de
    ``perf.py``), ``matched`` (adversaire direct identifié), ``lane`` (chronologie exploitable), résultat, champion, poste."""
    n = max(1, min(int(n), MAX_FETCH))
    by_id = {r.get("match_id"): r for r in (lane_rows or [])}
    ordered = sorted((m for m in matches if m), key=lambda m: analytics._i((m.get("info") or {}).get("gameEndTimestamp")),
                     reverse=True)
    out: list[dict[str, Any]] = []
    for m in ordered[:n]:
        info = m.get("info") or {}
        parts = info.get("participants") or []
        me = next((p for p in parts if p.get("puuid") == puuid), None)
        dur = logic.duration_seconds(info)
        if me is None or me.get("gameEndedInEarlySurrender") or dur < 300:
            continue
        minutes = dur / 60.0
        tk: dict[Any, int] = {}
        for p in parts:
            tk[p.get("teamId")] = tk.get(p.get("teamId"), 0) + int(_f(p, "kills") or 0)
        players = []
        for p in parts:
            extra = sum(_f(p, x) or 0.0 for x in ("turretTakedowns", "inhibitorTakedowns", "dragonKills", "baronKills"))
            players.append({"k": p.get("kills"), "d": p.get("deaths"), "a": p.get("assists"), "team": p.get("teamId"),
                            "dmg": p.get("totalDamageDealtToChampions"), "vision": p.get("visionScore"),
                            "cs": (_f(p, "totalMinionsKilled") or 0) + (_f(p, "neutralMinionsKilled") or 0),
                            "obj": (_f(p, "damageDealtToObjectives") or 0) + 1500 * extra,
                            "role": _role(p), "win": bool(p.get("win"))})
        scores = perf.performance_scores(players, dur)
        score_of = {id(p): s for p, s in zip(parts, scores)}
        opp = lane.opponent(parts, me)
        refs = [opp[1]] if opp else [p for p in parts if p.get("teamId") != me.get("teamId")]
        if not refs:
            continue
        mine = _pm(me, tk.get(me.get("teamId"), 0), minutes)
        rms = [_pm(p, tk.get(p.get("teamId"), 0), minutes) for p in refs]
        ref = {}
        for key in mine:
            vals = [r[key] for r in rms if r[key] is not None]
            ref[key] = sum(vals) / len(vals) if vals else None
        for key in ("cs_adv", "vis_adv"):  # écart contre l'adversaire de lane : la référence est 0
            ref[key] = 0.0 if mine.get(key) is not None else None
        fs = fine.game_stats(me, minutes)
        fref: dict[str, float] | None = None
        if fs:
            ref_stats = [x for x in (fine.game_stats(p, minutes) for p in refs) if x]
            fref = {k: sum(x[k] for x in ref_stats if x.get(k) is not None) / n
                    for k in fs if (n := sum(1 for x in ref_stats if x.get(k) is not None))} or None
        team_obj = _team_objectives(info)
        enemy = [v for k, v in team_obj.items() if k != me.get("teamId")]
        mine["team_obj"] = team_obj.get(me.get("teamId"))
        ref["team_obj"] = sum(enemy) / len(enemy) if enemy else None
        row = by_id.get((m.get("metadata") or {}).get("matchId"))
        has_lane = bool(row) and lane.usable(row)
        for key in LANE_KEYS:
            mine[key], ref[key] = (row.get(key) if has_lane else None), None
        if has_lane:
            for mark in ("cs10", "cs15"):
                d = row.get(f"cs_diff{mark[2:]}")
                if row.get(mark) is not None and d is not None:
                    ref[mark] = row[mark] - d
            if row.get("gold_diff15") is not None:
                ref["gold_diff15"] = 0.0
        out.append({"mid": (m.get("metadata") or {}).get("matchId") or "", "win": bool(me.get("win")),
                    "champion": me.get("championName") or "?", "role": _role(me), "matched": bool(opp), "lane": has_lane,
                    "k": int(_f(me, "kills") or 0), "d": int(_f(me, "deaths") or 0), "a": int(_f(me, "assists") or 0),
                    "minutes": round(minutes, 2), "me": mine, "ref": ref, "perf": score_of[id(me)],
                    "ref_perf": sum(score_of[id(p)] for p in refs) / len(refs),
                    "ref_champion": opp[1].get("championName") if opp else None,
                    "fine": {k: v for k, v in fs.items() if v is not None} if fs else None, "fine_ref": fref})
    return out


# --- notes -------------------------------------------------------------------------------------------------------
def _ratio(mine: float, ref: float, inverse: bool) -> float:
    if inverse:
        mine, ref = ref, mine
    if ref > 0:
        return min(mine / ref, CAP)
    return CAP if mine > 0 else 1.0


def sub_score(mine: float, ref: float, kind: str, scale: float = GOLD_SCALE) -> float:
    """Note 0-100 d'un indicateur (50 = référence) ; ``scale`` = écart donnant 0 ou 100 pour les écarts."""
    if kind == "diff":
        return 50.0 + 50.0 * max(-1.0, min(1.0, (mine - ref) / scale))
    return 50.0 * _ratio(mine, ref, kind == "lo")


def _mean(vals: list[float]) -> float | None:
    return sum(vals) / len(vals) if vals else None


def _simpson_share(items: list[str], cap: int) -> float | None:
    """Part de catégories distinctes « effectives » (inverse de l'indice de Simpson / plafond)."""
    items = [i for i in items if i]
    if not items:
        return None
    c = Counter(items)
    n = len(items)
    return (1.0 / sum((v / n) ** 2 for v in c.values())) / max(1, min(n, cap))


def _std(vals: list[float]) -> float | None:
    return max(pstdev(vals), 1.0) if len(vals) >= 4 else None


def member_inputs(games: list[dict[str, Any]]) -> dict[str, Any]:
    """Valeurs moyennes d'un membre (sert de brique à la référence communauté)."""
    return {"games": len(games), "role": _main_role(games)[0], "std": _std([g["perf"] for g in games]),
            "champ_share": _simpson_share([g["champion"] for g in games], len(games)),
            "role_share": _simpson_share([g["role"] for g in games], 5)}


def community_reference(members: list[list[dict[str, Any]]], role: str = "",
                        min_games: int = MIN_GAMES) -> dict[str, Any] | None:
    """Référence communauté depuis les parties (``extract_games``) des AUTRES membres ; None sous 3 membres valides."""
    valid = [g for g in members if len(g) >= min_games]
    if len(valid) < MIN_COMMUNITY_MEMBERS:
        return None
    pool = [g for ms in valid for g in ms if role and g["role"] == role]
    used_role = role if len(pool) >= 2 * min_games else ""
    if not used_role:
        pool = [g for ms in valid for g in ms]
    metrics = {}
    for key in {k for _a, k, _s in METRICS}:
        v = _mean([g["me"][key] for g in pool if g["me"].get(key) is not None])
        if v is not None:
            metrics[key] = v
    infos = [member_inputs(ms) for ms in valid]
    return {"members": len(valid), "games": sum(len(g) for g in valid), "role": used_role, "metrics": metrics,
            "std": _mean([i["std"] for i in infos if i["std"] is not None]),
            "champ_share": _mean([i["champ_share"] for i in infos if i["champ_share"] is not None]),
            "role_share": _mean([i["role_share"] for i in infos if i["role_share"] is not None])}


#: affichage des indicateurs : (libellé, décimales, facteur d'affichage, suffixe, aide)
FMT = {
    "kda": ("KDA", 2, 1, "", lazy_gettext("(kills + assists) / morts")),
    "kp": (lazy_gettext("Participation aux kills"), 0, 100, " %", lazy_gettext("part des kills d'équipe où le joueur intervient")),
    "dmg_min": (lazy_gettext("Dégâts aux champions / min"), 0, 1, "", lazy_gettext("dégâts infligés aux champions par minute")),
    "cs_min": (lazy_gettext("Sbires / min"), 1, 1, "", lazy_gettext("sbires et monstres par minute")),
    "cs10": (lazy_gettext("Sbires à 10 min"), 0, 1, "", lazy_gettext("chronologie requise")),
    "cs15": (lazy_gettext("Sbires à 15 min"), 0, 1, "", lazy_gettext("chronologie requise")),
    "vision_min": ("Vision / min", 2, 1, "", lazy_gettext("score de vision par minute")),
    "kills": (lazy_gettext("Kills par partie"), 1, 1, "", lazy_gettext("moyenne par partie")),
    "fb": (lazy_gettext("Premier sang"), 0, 100, " %", lazy_gettext("parties où le joueur prend le premier sang")),
    "gold_diff15": (lazy_gettext("Écart d'or à 15 min"), 0, 1, "", lazy_gettext("face à l'adversaire direct ; chronologie requise")),
    "deaths_min": (lazy_gettext("Morts / min"), 2, 1, "", lazy_gettext("moins = mieux")),
    "deaths15": (lazy_gettext("Morts avant 15 min"), 1, 1, "", lazy_gettext("moins = mieux ; chronologie requise")),
    "dmg_obj_min": (lazy_gettext("Dégâts aux objectifs / min"), 0, 1, "", lazy_gettext("tours, dragons, Nashor")),
    "turrets": (lazy_gettext("Tours détruites"), 1, 1, "", lazy_gettext("par partie")),
    "epic": ("Dragons + barons", 1, 1, "", lazy_gettext("par partie")),
    "team_obj": (lazy_gettext("Objectifs d'équipe"), 1, 1, "", lazy_gettext("tours, inhibiteurs, monstres épiques, par partie")),
    "solo_kills": (lazy_gettext("Kills en solo"), 1, 1, "", lazy_gettext("par partie (statistiques fines)")),
    "multikills": ("Multi-kills", 1, 1, "", lazy_gettext("par partie (statistiques fines)")),
    "early_td": (lazy_gettext("Kills et assists en début de partie"), 1, 1, "", lazy_gettext("par partie (statistiques fines)")),
    "immob": (lazy_gettext("Immobilisations d'adversaires"), 1, 1, "", lazy_gettext("par partie (statistiques fines)")),
    "cs_adv": (lazy_gettext("Avance de sbires sur l'adversaire"), 0, 1, "", lazy_gettext("maximum atteint face à l'adversaire de lane")),
    "cs10m": (lazy_gettext("Sbires et monstres avant 10 min"), 0, 1, "", lazy_gettext("statistiques fines")),
    "plates": (lazy_gettext("Plaques de tourelle"), 1, 1, "", lazy_gettext("par partie (statistiques fines)")),
    "vis_adv": (lazy_gettext("Avantage de vision sur l'adversaire"), 0, 100, " %", lazy_gettext("face à l'adversaire de lane")),
    "ctrl_wards": (lazy_gettext("Balises de contrôle posées"), 1, 1, "", lazy_gettext("par partie (statistiques fines)")),
    "ward_td": (lazy_gettext("Balises détruites"), 1, 1, "", lazy_gettext("par partie (statistiques fines)")),
    "outnum": (lazy_gettext("Kills en infériorité"), 1, 1, "", lazy_gettext("par partie (statistiques fines)")),
    "quick_solo": ("Kills solo rapides", 1, 1, "", lazy_gettext("par partie (statistiques fines)")),
    "bounty": (lazy_gettext("Or de primes"), 0, 1, "", lazy_gettext("par partie (statistiques fines)")),
    "dead_pct": (lazy_gettext("Temps passé mort"), 1, 1, " %", lazy_gettext("part de la partie ; moins = mieux")),
    "saves": (lazy_gettext("Alliés sauvés d'une mort"), 1, 1, "", lazy_gettext("par partie (statistiques fines)")),
    "low_hp": (lazy_gettext("Survies à 9 PV ou moins"), 1, 1, "", lazy_gettext("par partie (statistiques fines)")),
    "taken_pct": (lazy_gettext("Dégâts d'équipe encaissés"), 0, 100, " %", lazy_gettext("part encaissée, face à l'adversaire de même poste")),
    "epic_steals": (lazy_gettext("Monstres épiques volés"), 2, 1, "", lazy_gettext("par partie (statistiques fines)")),
    "epic_tk": (lazy_gettext("Dragons, barons et hérauts"), 1, 1, "", lazy_gettext("participations par partie (statistiques fines)")),
    "perf_std": (lazy_gettext("Écart du score de partie"), 1, 1, "", lazy_gettext("écart-type du score de performance ; moins = mieux")),
    "champions": (lazy_gettext("Variété de champions"), 0, 100, " %", lazy_gettext("part de champions distincts effectifs")),
    "roles": (lazy_gettext("Variété de postes"), 0, 100, " %", lazy_gettext("part de postes distincts effectifs")),
}
NEEDS_LANE = ("cs10", "cs15", "gold_diff15", "deaths15")
EXTRA_METRICS = (("consistency", "perf_std", "lo"), ("versatility", "champions", "hi"), ("versatility", "roles", "hi"))
SERIES_MIN = 3
NO_SERIES = {"consistency": lazy_gettext("Cet axe compare l'écart entre toutes les parties : il n'existe pas de note partie par partie."),
             "versatility": lazy_gettext("Cet axe mesure la variété sur l'ensemble des parties : il n'existe pas de note partie par partie.")}


def _txt(key: str, v: float | None, signed: bool = False) -> str:
    if v is None:
        return "n/d"
    _l, dec, mult, suf, _h = FMT[key]
    v = v * mult
    out = f"{v:+,.{dec}f}" if signed else f"{v:,.{dec}f}"
    return localize_number(out) + suf


def _tile_reason(key: str, games: list[dict[str, Any]], community: dict[str, Any] | None) -> str:
    if key in FINE_KEYS:
        return NO_CASE if any(g.get("fine") for g in games) else NO_FINE
    if key in NEEDS_LANE and not any(g["lane"] for g in games):
        return _("Aucune chronologie en cache pour ces parties.")
    if key in OBJ_KEYS and not any(g["me"].get(key) is not None for g in games):
        return _("Données d'objectifs non encore en cache.")
    if key in ("perf_std", "champions") and not community:
        return _("Il faut au moins 4 parties face à un adversaire direct identifié.")
    if community and key not in ("perf_std", "champions", "roles"):
        return _("Pas de valeur de référence côté communauté.")
    return _("Donnée indisponible pour ces parties.")


def _sub_detail(games: list[dict[str, Any]], community: dict[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    """Sous-indicateurs de chaque axe (tuiles) : valeur du joueur, référence, note 0-100 (None si indisponible)."""
    tiles: dict[str, list[dict[str, Any]]] = {k: [] for k, _l in AXES}

    def add(axis: str, key: str, kind: str, mine: float | None, ref: float | None, n: int) -> None:
        ok = mine is not None and ref is not None
        score = sub_score(mine, ref, kind, SCALES.get(key, GOLD_SCALE)) if ok else None
        label, _d, _m, _s, hint = FMT[key]
        tiles[axis].append({
            "key": key, "label": label, "hint": hint, "kind": kind, "mine": mine, "ref": ref, "n": n,
            "score": None if score is None else max(0.0, min(100.0, score)),
            "mine_txt": _txt(key, mine, kind == "diff"), "ref_txt": _txt(key, ref, kind == "diff"),
            "reason": None if ok else _tile_reason(key, games, community)})
    any_fine = any(g.get("fine") for g in games)
    for axis, key, kind in METRICS:
        if key in FINE_KEYS and not any_fine:
            continue  # aucune statistique fine en cache : pas de tuile vide (voir la section « Statistiques fines »)
        pairs = []
        for g in games:
            mine = g["me"].get(key)
            if mine is None:
                continue
            ref = community["metrics"].get(key) if community else g["ref"].get(key)
            if ref is None and key == "deaths15":
                ref = EARLY_DEATHS_REF
            if ref is not None:
                pairs.append((mine, ref))
        if pairs and key in FINE_KEYS and not any(abs(p[0]) > 1e-9 or abs(p[1]) > 1e-9 for p in pairs):
            add(axis, key, kind, None, None, 0)  # aucun cas observé : écarté plutôt que noté 50
        elif pairs:
            add(axis, key, kind, sum(p[0] for p in pairs) / len(pairs), sum(p[1] for p in pairs) / len(pairs), len(pairs))
        else:
            add(axis, key, kind, None, None, 0)
    my_std = _std([g["perf"] for g in games])
    ref_std = community["std"] if community else _std([g["ref_perf"] for g in games if g["matched"]])
    both = my_std is not None and ref_std is not None
    add("consistency", "perf_std", "lo", my_std if both else None, ref_std if both else None, len(games) if both else 0)
    matched = [g for g in games if g["matched"]]
    mine_c = _simpson_share([g["champion"] for g in games], len(games))
    ref_c = community["champ_share"] if community else (
        _simpson_share([g["ref_champion"] for g in matched], len(matched)) if len(matched) >= 3 else None)
    okc = mine_c is not None and bool(ref_c)
    add("versatility", "champions", "hi", mine_c if okc else None, ref_c if okc else None, len(games) if okc else 0)
    if community and community.get("role_share"):
        mine_r = _simpson_share([g["role"] for g in games], 5)
        add("versatility", "roles", "hi", mine_r, community["role_share"], len(games) if mine_r is not None else 0)
    return tiles


def _avg(games: list[dict[str, Any]], fn) -> float | None:
    vals = []
    for g in games:
        try:
            v = fn(g)
        except (KeyError, TypeError):
            v = None
        if v is not None:
            vals.append(v)
    return sum(vals) / len(vals) if vals else None


def _minutes(g: dict[str, Any]) -> float:
    return g.get("minutes") or 30.0


def _per_game(key: str):
    """Valeur par partie d'un indicateur exprimé par minute (indicateur × durée)."""
    return lambda g: None if g["me"].get(key) is None else g["me"][key] * _minutes(g)


#: chiffres clés fins ajoutés à chaque axe quand disponibles : (indicateur, libellé, décimales)
FINE_STATS = {"combat": (("solo_kills", lazy_gettext("Kills en solo par partie"), 1), ("immob", lazy_gettext("Immobilisations par partie"), 1)),
              "farm": (("cs10m", lazy_gettext("Sbires et monstres avant 10 min (moy.)"), 0), ("plates", lazy_gettext("Plaques de tourelle par partie"), 1)),
              "vision": (("ctrl_wards", lazy_gettext("Balises de contrôle posées par partie"), 1), ("ward_td", lazy_gettext("Balises détruites par partie"), 1)),
              "aggression": (("outnum", lazy_gettext("Kills en infériorité par partie"), 1),),
              "survival": (("dead_pct", lazy_gettext("Part de la partie passée mort"), 1), ("low_hp", lazy_gettext("Survies à 9 PV ou moins par partie"), 1)),
              "objectives": (("epic_tk", lazy_gettext("Dragons, barons et hérauts (participations)"), 1),
                             ("epic_steals", lazy_gettext("Monstres épiques volés par partie"), 2))}


def key_stats(games: list[dict[str, Any]], axis: str) -> list[dict[str, str]]:
    """Chiffres clés lisibles d'un axe (moyennes par partie, par minute…) : liste ``{label, value}``."""
    def num(v: float | None, dec: int = 1, suffix: str = "") -> str:
        return "n/d" if v is None else localize_number(f"{v:,.{dec}f}") + suffix

    def me(key: str):
        return lambda g: g["me"].get(key)
    n = len(games)
    out: list[tuple[str, str]] = []
    mins = _avg(games, lambda g: g.get("minutes"))
    if axis == "combat":
        k, d, a = (_avg(games, lambda g, x=x: g[x]) for x in "kda")
        out = [(_("Kills / morts / assists par partie"), " / ".join(num(v) for v in (k, d, a))),
               (_("Dégâts aux champions par partie"), num(_avg(games, _per_game("dmg_min")), 0)),
               (_("Participation moyenne aux kills"), num(None if _avg(games, me("kp")) is None else 100 * _avg(games, me("kp")), 0, " %"))]
    elif axis == "farm":
        out = [(_("Sbires par partie"), num(_avg(games, _per_game("cs_min")), 0)), (_("Sbires par minute"), num(_avg(games, me("cs_min")), 1)),
               (_("Sbires à 10 min (moy.)"), num(_avg(games, me("cs10")), 0)), (_("Sbires à 15 min (moy.)"), num(_avg(games, me("cs15")), 0))]
    elif axis == "vision":
        out = [(_("Score de vision par partie"), num(_avg(games, _per_game("vision_min")), 0)),
               (_("Score de vision par minute"), num(_avg(games, me("vision_min")), 2)), (_("Durée moyenne d'une partie"), num(mins, 0, " min"))]
    elif axis == "aggression":
        fb = sum(1 for g in games if g["me"].get("fb"))
        out = [(_("Kills par partie"), num(_avg(games, me("kills")), 1)), (_("Premiers sangs"), _("%(fb)s partie%(v)s sur %(n)s", fb=fb, v='s' if fb > 1 else '', n=n)),
               (_("Dégâts aux champions par partie"), num(_avg(games, _per_game("dmg_min")), 0)),
               (_("Écart d'or moyen à 15 min"), num(_avg(games, me("gold_diff15")), 0))]
    elif axis == "survival":
        few = sum(1 for g in games if g["d"] <= 5)
        out = [(_("Morts par partie"), num(_avg(games, lambda g: g["d"]), 1)), (_("Morts par minute"), num(_avg(games, me("deaths_min")), 2)),
               (_("Parties à 5 morts ou moins"), _("%(few)s sur %(n)s", few=few, n=n)), (_("Morts avant 15 min (moy.)"), num(_avg(games, me("deaths15")), 1))]
    elif axis == "objectives":
        out = [(_("Tours détruites par partie"), num(_avg(games, me("turrets")), 1)), (_("Dragons + barons par partie"), num(_avg(games, me("epic")), 1)),
               (_("Dégâts aux objectifs par partie"), num(_avg(games, _per_game("dmg_obj_min")), 0)),
               (_("Objectifs d'équipe par partie"), num(_avg(games, me("team_obj")), 1))]
    elif axis == "consistency":
        perfs = [g["perf"] for g in games]
        out = [(_("Score de partie moyen"), num(sum(perfs) / len(perfs) if perfs else None, 0)),
               (_("Meilleure partie"), num(max(perfs) if perfs else None, 0)), (_("Pire partie"), num(min(perfs) if perfs else None, 0))]
    elif axis == "versatility":
        champs, roles = {g["champion"] for g in games}, {g["role"] for g in games if g["role"]}
        out = [(_("Champions différents"), _("%(len)s sur %(n)s parties", len=len(champs), n=n)), (_("Postes joués"), str(len(roles)) if roles else "n/d")]
    for key, label, dec in FINE_STATS.get(axis, ()):
        v = _avg(games, me(key))
        if v is not None:
            out.append((label, num(v, dec, " %" if key == "dead_pct" else "")))
    return [{"label": a, "value": b} for a, b in out]


def game_axis_scores(g: dict[str, Any], community: dict[str, Any] | None = None) -> dict[str, float | None]:
    """Note 0-100 de CHAQUE axe pour UNE partie (fonction pure) : moyenne des notes des indicateurs disponibles de la
    partie face à la référence (adversaire direct de la partie, ou moyenne communauté). Régularité et Polyvalence
    n'ont pas de note par partie (None)."""
    vals: dict[str, list[float]] = {k: [] for k, _l in AXES}
    for axis, key, kind in METRICS:
        mine = g["me"].get(key)
        ref = community["metrics"].get(key) if community else g["ref"].get(key)
        if ref is None and key == "deaths15" and mine is not None:
            ref = EARLY_DEATHS_REF
        if mine is not None and ref is not None and not (key in FINE_KEYS and kind != "diff" and mine == 0 and ref == 0):
            vals[axis].append(sub_score(mine, ref, kind, SCALES.get(key, GOLD_SCALE)))
    return {k: (round(max(0.0, min(100.0, sum(v) / len(v))), 1) if v else None) for k, v in vals.items()}


def axis_series(games: list[dict[str, Any]], axis: str, community: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Note de l'axe partie par partie, de la plus ancienne à la plus récente (parties sans note exclues)."""
    out = []
    for g in reversed(games):
        s = game_axis_scores(g, community).get(axis)
        if s is not None:
            out.append({"mid": g.get("mid") or "", "score": s, "win": g["win"], "champion": g["champion"],
                        "kda": f"{g['k']}/{g['d']}/{g['a']}"})
    return out


def _diversified(items: list[str]) -> list[str]:
    """Mêmes parties où la dernière répétition est remplacée par une catégorie nouvelle (simulation d'un défi)."""
    cnt = Counter(items)
    for i in range(len(items) - 1, -1, -1):
        if cnt[items[i]] > 1:
            return items[:i] + ["__nouveau__"] + items[i + 1:]
    return list(items)


def _count_txt(v: float, dec: int = 0) -> str:
    return localize_number(f"{v:,.{dec}f}")


def axis_goal(axis: str, tiles: list[dict[str, Any]], games: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Défi concret pour progresser sur un axe : on prend l'indicateur le plus faible (note la plus basse) et on fixe une
    cible simple — la référence s'il est en dessous, sinon un pas de +10 % (d'or : +300). ``gain`` = points d'axe gagnés
    si la cible était tenue en moyenne (note de l'indicateur recalculée, moyenne renormalisée). None si aucun indicateur."""
    ok = [t for t in tiles if t["score"] is not None]
    if not ok:
        return None
    t = min(ok, key=lambda x: (x["score"], tiles.index(x)))
    mine, ref, kind, key = t["mine"], t["ref"], t["kind"], t["key"]
    mn = _avg(games, lambda g: g.get("minutes")) or 30.0
    if t["score"] >= 100:
        return {"metric": t["label"], "key": key, "text": _("Maintenir %(lower)s à ce niveau.", lower=t['label'].lower()), "gain": 0,
                "from_txt": t["mine_txt"], "to_txt": t["mine_txt"], "kind": "keep"}
    if key == "champions" or key == "roles":
        items = [g["champion"] if key == "champions" else g["role"] for g in games]
        cap = len(games) if key == "champions" else 5
        new = _simpson_share(_diversified(items), cap)
        target = new if new is not None and new > mine else mine
        text = (_("Essayer un champion que vous n'avez pas joué sur ces parties.") if key == "champions"
                else _("Jouer un second poste lors des prochaines parties."))
        tgt_txt = _txt(key, target)
    else:
        lower = kind == "lo"
        if kind == "diff":
            target = 0.0 if mine < 0 else mine + STEPS.get(key, 300.0)
        elif lower:
            target = ref if mine > ref else mine * 0.9
        else:
            target = ref if mine < ref else mine * 1.1
        tgt_txt = _txt(key, target, kind == "diff")
        if key == "deaths_min":
            n = max(1, round(target * mn))
            text = _("%(n)s mort%(v)s ou moins par partie.", n=n, v='s' if n > 1 else '')
        elif key == "deaths15":
            n = int(target)
            text = _("Aucune mort avant 15 min.") if n < 1 else _("%(n)s mort%(v)s ou moins avant 15 min.", n=n, v='s' if n > 1 else '')
        elif key == "vision_min":
            text = _("Atteindre %(tgt_txt)s de vision par minute (environ %(count_txt)s par partie).", tgt_txt=tgt_txt, count_txt=_count_txt(target * mn))
        elif key == "cs_min":
            text = _("Atteindre %(tgt_txt)s sbires par minute (environ %(count_txt)s par partie).", tgt_txt=tgt_txt, count_txt=_count_txt(target * mn))
        elif key in ("cs10", "cs15"):
            text = _("Atteindre %(tgt_txt)s sbires à %(v)s min.", tgt_txt=tgt_txt, v=key[2:])
        elif key == "kda":
            text = _("Atteindre un KDA de %(tgt_txt)s.", tgt_txt=tgt_txt)
        elif key == "kp":
            text = _("Participer à %(tgt_txt)s des kills de l'équipe.", tgt_txt=tgt_txt)
        elif key == "dmg_min":
            text = _("Infliger %(tgt_txt)s dégâts par minute (environ %(count_txt)s par partie).", tgt_txt=tgt_txt, count_txt=_count_txt(target * mn))
        elif key == "kills":
            text = _("Atteindre %(tgt_txt)s kills par partie.", tgt_txt=tgt_txt)
        elif key == "fb":
            text = _("Prendre le premier sang dans %(tgt_txt)s des parties.", tgt_txt=tgt_txt)
        elif key == "gold_diff15":
            text = (_("Ne pas être en retard d'or à 15 min.") if target == 0 else _("Avoir %(tgt_txt)s d'or d'avance à 15 min.", tgt_txt=tgt_txt))
        elif key == "dmg_obj_min":
            text = _("Infliger %(tgt_txt)s dégâts aux objectifs par minute.", tgt_txt=tgt_txt)
        elif key in FINE_KEYS and kind == "diff":
            text = (_("Ne pas être en retard sur ce point face à l'adversaire de lane.") if target == 0
                    else _("Atteindre %(tgt_txt)s : %(lower)s.", tgt_txt=tgt_txt, lower=t['label'].lower()))
        elif key == "dead_pct":
            text = _("Passer moins de %(tgt_txt)s de la partie mort.", tgt_txt=tgt_txt)
        elif key in FINE_KEYS:
            text = _("Atteindre %(tgt_txt)s : %(lower)s, par partie.", tgt_txt=tgt_txt, lower=t['label'].lower())
        elif key in ("turrets", "epic", "team_obj"):
            text = _("Atteindre %(tgt_txt)s %(lower)s par partie.", tgt_txt=tgt_txt, lower=t['label'].lower())
        else:
            text = _("Rester sous %(tgt_txt)s points d'écart entre vos parties.", tgt_txt=tgt_txt)
    new_score = (sub_score(target, ref, kind, SCALES.get(key, GOLD_SCALE)) if key not in ("champions", "roles")
                 else sub_score(target, ref, "hi"))
    gain = round((min(100.0, new_score) - t["score"]) / len(ok))
    return {"metric": t["label"], "key": key, "text": text, "gain": max(0, gain), "from_txt": t["mine_txt"], "to_txt": tgt_txt,
            "kind": "goal"}


def member_axis_scores(games: list[dict[str, Any]]) -> dict[str, int | None]:
    """Notes d'un membre face à ses propres adversaires (base « adversaires »), pour situer un joueur dans la communauté."""
    return {a["key"]: a["score"] for a in _axes(games, None)}


def positions(axes: list[dict[str, Any]], peers: list[dict[str, int | None]]) -> dict[str, dict[str, Any]] | None:
    """Position du joueur parmi les autres membres visibles ayant assez de parties ; None sous 3 autres membres.
    Les notes des autres sont anonymes : ni nom ni identifiant n'en sortent."""
    if len(peers) < MIN_COMMUNITY_MEMBERS:
        return None
    out: dict[str, dict[str, Any]] = {}
    for a in axes:
        theirs = sorted(p[a["key"]] for p in peers if p.get(a["key"]) is not None)
        if a["score"] is None or len(theirs) < MIN_COMMUNITY_MEMBERS:
            continue
        out[a["key"]] = {"me": a["score"], "peers": theirs, "of": len(theirs) + 1,
                         "rank": 1 + sum(1 for v in theirs if v > a["score"]),
                         "below": sum(1 for v in theirs if v < a["score"])}
    return out


def _axes(games: list[dict[str, Any]], community: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Les 8 axes (``score`` None si indisponible) pour la base « adversaires » (community None) ou « communauté »."""
    detail = _sub_detail(games, community)
    out = []
    for key, label in AXES:
        tiles = detail[key]
        vals = [t["score"] for t in tiles if t["score"] is not None]
        score = round(max(0.0, min(100.0, sum(t["score"] for t in tiles if t["score"] is not None) / len(vals)))) if vals else None
        series = axis_series(games, key, community) if key not in NO_SERIES else []
        out.append({"key": key, "label": label, "score": score, "gap": None if score is None else score - 50,
                    "used": [t["key"] for t in tiles if t["score"] is not None],
                    "reason": NO_OBJECTIVES if score is None and key == "objectives"
                    and not any(g["me"].get(k) is not None for g in games for k in OBJ_KEYS) else None,
                    "tiles": tiles, "stats": key_stats(games, key),
                    "series": series if len(series) >= SERIES_MIN else None,
                    "series_reason": NO_SERIES.get(key) or (None if len(series) >= SERIES_MIN else
                                                            _("Pas assez de parties avec cette mesure pour tracer une courbe.")),
                    "goal": axis_goal(key, tiles, games)})
    return out


def _radar(games: list[dict[str, Any]], base: str, community: dict[str, Any] | None = None) -> dict[str, Any]:
    label = (_("Adversaires des mêmes parties (même poste quand il est connu)") if base == "opponents"
             else _("Moyenne des autres membres suivis (%(members)s membres)", members=community['members']))
    out = {"base": base, "base_label": label, "games": len(games), "matched_games": sum(1 for g in games if g["matched"]),
           "lane_games": sum(1 for g in games if g["lane"]), "axes": _axes(games, community),
           "fine_games": sum(1 for g in games if g.get("fine")),
           "objective_games": sum(1 for g in games if any(g["me"].get(k) is not None for k in OBJ_KEYS))}
    if community:
        out.update(members=community["members"], community_games=community["games"],
                   community_role=community["role"] or None)
    return out


# --- synthèse, style, conseils --------------------------------------------------------------------------------
def _main_role(games: list[dict[str, Any]]) -> tuple[str, int]:
    c = Counter(g["role"] for g in games if g["role"])
    if not c:
        return "", 0
    role, cnt = sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[0]
    return role, cnt


def rank_info(account: dict[str, Any] | None) -> dict[str, Any] | None:
    """Rang solo (sinon flex) déjà en base ; None si non classé ou inconnu."""
    for q, name in (("solo", "Solo/duo"), ("flex", "Flex")):
        tier = ((account or {}).get(f"{q}_tier") or "").upper()
        if tier in logic.TIERS:
            lp, div = (account or {}).get(f"{q}_lp"), (account or {}).get(f"{q}_division")
            return {"queue": q, "queue_label": name, "tier": tier, "division": div, "lp": lp,
                    "wins": (account or {}).get(f"{q}_wins"), "losses": (account or {}).get(f"{q}_losses"),
                    "text": logic.format_rank(tier, div, lp)}
    return None


def banner(games: list[dict[str, Any]], rank: dict[str, Any] | None = None) -> dict[str, Any]:
    n = len(games)
    wins = sum(1 for g in games if g["win"])
    k, d, a = (sum(g[x] for g in games) for x in ("k", "d", "a"))
    role, cnt = _main_role(games)
    champs = []
    by: dict[str, list[dict[str, Any]]] = {}
    for g in games:
        by.setdefault(g["champion"], []).append(g)
    for name, gs in by.items():
        w = sum(1 for g in gs if g["win"])
        champs.append({"champion": name, "games": len(gs), "wins": w, "winrate": analytics.pct(w, len(gs)),
                       "kda": analytics.kda_of(sum(g["k"] for g in gs), sum(g["d"] for g in gs),
                                               sum(g["a"] for g in gs))})
    champs.sort(key=lambda c: (-c["games"], -c["wins"], c["champion"].lower()))
    return {"games": n, "wins": wins, "losses": n - wins, "winrate": analytics.pct(wins, n),
            "kda": analytics.kda_of(k, d, a) if n else None,
            "role": {"role": role, "label": analytics.ROLE_FR.get(role, ""), "games": cnt} if role else None,
            "champions": champs[:3], "rank": rank}


def pick_style(games: list[dict[str, Any]], axes: list[dict[str, Any]]) -> dict[str, Any]:
    """Style de jeu nommé (règles dans la docstring du module)."""
    score = {a["key"]: a["score"] for a in axes}
    diffs = [(g["me"]["gold_diff15"], g["win"]) for g in games if g["me"].get("gold_diff15") is not None]
    ahead = sum(1 for d, _w in diffs if d > 0)
    behind = [w for d, w in diffs if d < 0]
    key, reason = "versatile", _("Aucun critère de style marqué.")
    if len(diffs) >= 3 and 100 * ahead / len(diffs) >= LEAD_SHARE:
        key, reason = "fast_start", _("Avance d'or à 15 min dans %(ahead)s parties sur %(len)s mesurées.", ahead=ahead, len=len(diffs))
    elif len(behind) >= 3 and 2 * sum(behind) >= len(behind):
        key, reason = "closer", _("%(sum)s victoires sur %(len)s parties en retard d'or à 15 min.", sum=sum(behind), len=len(behind))
    else:
        for k, axis in (("spearhead", "aggression"), ("warden", "vision"), ("objectives", "objectives"),
                        ("steady", "consistency")):
            if (score.get(axis) or 0) >= HIGH:
                key, reason = k, _("Axe %(v)s nettement au-dessus de la référence.", v=LABELS[axis])
                break
    name, desc = STYLES[key]
    return {"key": key, "name": name, "description": desc, "reason": reason}


def _pick(axes: list[dict[str, Any]], worst: bool) -> dict[str, Any] | None:
    ok = [a for a in axes if a["score"] is not None]
    if not ok:
        return None
    idx = {k: i for i, (k, _l) in enumerate(AXES)}
    a = (min(ok, key=lambda x: (x["gap"], idx[x["key"]])) if worst
         else max(ok, key=lambda x: (x["gap"], -idx[x["key"]])))
    out = {"key": a["key"], "label": a["label"], "score": a["score"], "gap": a["gap"]}
    if worst:
        out.update(advice=ADVICE[a["key"]], below_reference=a["gap"] < 0)
    else:
        out["above_reference"] = a["gap"] > 0
    return out


def build_profile(games: list[dict[str, Any]], *, requested: int = DEFAULT_N,
                  community: dict[str, Any] | None = None, rank: dict[str, Any] | None = None,
                  peers: list[dict[str, int | None]] | None = None) -> dict[str, Any]:
    """Profil complet à partir de ``extract_games`` (et d'une référence ``community_reference`` facultative).
    ``peers`` = ``member_axis_scores`` des autres membres visibles ayant assez de parties (position dans la communauté)."""
    base = {"requested": requested, "games": len(games), "min_games": MIN_GAMES, "insufficient": len(games) < MIN_GAMES,
            "banner": banner(games, rank), "lane_games": sum(1 for g in games if g["lane"]), "radar": None,
            "community": None, "weak": None, "strong": None, "style": None, "positions": None,
            "peer_count": len(peers or [])}
    if base["insufficient"]:
        return base
    radar = _radar(games, "opponents")
    base.update(radar=radar, weak=_pick(radar["axes"], True), strong=_pick(radar["axes"], False),
                style=pick_style(games, radar["axes"]), positions=positions(radar["axes"], peers or []))
    if community:
        base["community"] = _radar(games, "community", community)
    return base


# --- filtres (période, file, champion) ----------------------------------------------------------------------------
#: (clé d'URL, libellé, identifiants de file) ; ``None`` = toutes les files
QUEUES = (("all", lazy_gettext("Toutes les files"), None), ("solo", lazy_gettext("Classé solo/duo"), (420,)), ("flex", lazy_gettext("Classé flex"), (440,)),
          ("normal", lazy_gettext("Normales"), (400, 430, 490)))
QUEUE_IDS = {k: ids for k, _l, ids in QUEUES}
QUEUE_LABELS = {k: lbl for k, lbl, _i in QUEUES}
FLAT = 2  # écart d'axe (points) sous lequel on parle de stabilité


def parse_queue(value: Any) -> str:
    return value if value in QUEUE_IDS else "all"


def parse_period(value: Any) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return DEFAULT_N
    return n if n in PERIODS else DEFAULT_N


def filter_matches(matches: Iterable[dict[str, Any]], puuid: str, queue: str = "all",
                   champion: str = "") -> list[dict[str, Any]]:
    """Parties du joueur correspondant à la file et au champion demandés (fonction pure ; l'ordre est conservé)."""
    ids = QUEUE_IDS.get(queue)
    out = []
    for m in matches:
        info = (m or {}).get("info") or {}
        if ids and analytics._i(info.get("queueId")) not in ids:
            continue
        if champion:
            me = next((p for p in info.get("participants") or [] if p.get("puuid") == puuid), None)
            if not me or me.get("championName") != champion:
                continue
        out.append(m)
    return out


def sample_state(n: int) -> str:
    """none (aucune partie), insufficient (< MIN_GAMES), low (< LOW_SAMPLE), ok."""
    return "none" if n <= 0 else "insufficient" if n < MIN_GAMES else "low" if n < LOW_SAMPLE else "ok"


# --- évolution : période actuelle contre la précédente ------------------------------------------------------------
def _dir(delta: float | None, flat: float = FLAT) -> str:
    if delta is None:
        return "na"
    return "flat" if abs(delta) < flat else ("up" if delta > 0 else "dn")


def evolution(cur: list[dict[str, Any]], prev: list[dict[str, Any]],
              cur_axes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Compare la période actuelle (``cur``) à la précédente (``prev``), deux listes de ``extract_games``. Chaque période
    est notée face aux adversaires de SES propres parties (mêmes formules que le radar). Fonction pure.

    ``available`` n'est vrai que si les deux périodes ont au moins ``MIN_GAMES`` parties exploitables ; sinon ``reason``
    dit pourquoi. Aucune cause n'est avancée : ce sont des écarts mesurés."""
    out: dict[str, Any] = {"cur_games": len(cur), "prev_games": len(prev), "available": False, "reason": None,
                           "axes": [], "winrate": None, "kda": None, "best": None, "worst": None}
    if len(cur) < MIN_GAMES:
        out["reason"] = _("La période actuelle n'a que %(len)s partie%(v)s exploitable%(v)s.", len=len(cur), v='s' if len(cur) > 1 else '')
        return out
    if len(prev) < MIN_GAMES:
        out["reason"] = (_("%(len)s partie%(v)s avant la période actuelle : il en faut au moins %(MIN_GAMES)s pour comparer. Les prochaines parties jouées feront avancer la période.", len=len(prev), v='s' if len(prev) > 1 else '', MIN_GAMES=MIN_GAMES))
        return out
    a_cur = cur_axes if cur_axes is not None else _axes(cur, None)
    a_prev = _axes(prev, None)
    rows = []
    for a, b in zip(a_cur, a_prev):
        d = None if a["score"] is None or b["score"] is None else a["score"] - b["score"]
        rows.append({"key": a["key"], "label": a["label"], "cur": a["score"], "prev": b["score"], "delta": d, "dir": _dir(d)})
    bc, bp = banner(cur), banner(prev)
    wd = None if bc["winrate"] is None or bp["winrate"] is None else round(bc["winrate"] - bp["winrate"], 1)
    kd = None if bc["kda"] is None or bp["kda"] is None else round(bc["kda"] - bp["kda"], 2)
    moved = [r for r in rows if r["delta"] is not None]
    best = max(moved, key=lambda r: r["delta"], default=None)
    worst = min(moved, key=lambda r: r["delta"], default=None)
    out.update(available=True, axes=rows, prev_axes=a_prev,
               winrate={"cur": bc["winrate"], "prev": bp["winrate"], "delta": wd, "dir": _dir(wd, 3)},
               kda={"cur": bc["kda"], "prev": bp["kda"], "delta": kd, "dir": _dir(kd, 0.2)},
               best=best if best and best["delta"] >= FLAT else None,
               worst=worst if worst and worst["delta"] <= -FLAT else None)
    return out


# --- comparaison de deux joueurs -----------------------------------------------------------------------------------
def compare_axes(a_axes: list[dict[str, Any]], b_axes: list[dict[str, Any]]) -> dict[str, Any]:
    """Écarts axe par axe (A moins B) et jusqu'à 3 forces / 3 faiblesses RELATIVES de A face à B. Chaque joueur est noté
    face à SES propres adversaires : la comparaison porte sur ces notes, pas sur des valeurs brutes. Fonction pure."""
    rows = []
    for a, b in zip(a_axes, b_axes):
        d = None if a["score"] is None or b["score"] is None else a["score"] - b["score"]
        rows.append({"key": a["key"], "label": a["label"], "a": a["score"], "b": b["score"], "diff": d, "dir": _dir(d)})
    ok = [r for r in rows if r["diff"] is not None]
    idx = {k: i for i, (k, _l) in enumerate(AXES)}
    strengths = sorted((r for r in ok if r["diff"] >= FLAT), key=lambda r: (-r["diff"], idx[r["key"]]))[:3]
    weaknesses = sorted((r for r in ok if r["diff"] <= -FLAT), key=lambda r: (r["diff"], idx[r["key"]]))[:3]
    return {"rows": rows, "strengths": strengths, "weaknesses": weaknesses, "compared": len(ok),
            "ahead": sum(1 for r in ok if r["diff"] > 0), "behind": sum(1 for r in ok if r["diff"] < 0)}
