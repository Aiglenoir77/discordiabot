"""Statistiques fines par partie (objet ``challenges`` de match-v5) : fonctions PURES (ni réseau, ni base).

Stockage (``detail.compact_full``, format 4) : par participant, ``ch`` = liste blanche d'une quarantaine de mesures de
l'objet ``challenges`` (valeurs arrondies, mesures à zéro omises : une clé absente vaut 0 quand ``ch`` existe) et
deux champs de base (``totalTimeSpentDead``, ``longestTimeSpentLiving``). ``ch`` absent = partie à l'ancien format ou
sans ``challenges`` : AUCUNE statistique fine n'est inventée, tout le reste fonctionne comme avant.

Ce module fournit : le compactage, le catalogue des statistiques (groupes, formats, sens « mieux »), la lecture d'une
partie (``game_stats``), les « exploits » d'une partie, le modèle de l'onglet « Statistiques fines » d'une partie
(joueur / adversaire direct / moyenne de la partie) et celui de la section d'analyse d'un joueur (moyennes, par minute,
tendance, records). Aucune cause n'est jamais avancée : ce sont des écarts mesurés.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable, NamedTuple
from discordiabot.i18n import _, lazy_gettext, localize_number

#: mesures conservées de l'objet ``challenges`` (liste blanche)
CH_KEYS = (
    "soloKills", "quickSoloKills", "outnumberedKills", "multikills", "takedownsFirstXMinutes",
    "enemyChampionImmobilizations", "skillshotsHit", "skillshotsDodged", "abilityUses", "teamDamagePercentage",
    "killParticipation", "damagePerMinute", "bountyGold", "killsNearEnemyTurret",
    "visionScoreAdvantageLaneOpponent", "controlWardsPlaced", "wardTakedowns", "wardsGuarded",
    "laneMinionsFirst10Minutes", "jungleCsBefore10Minutes", "maxCsAdvantageOnLaneOpponent", "turretPlatesTaken",
    "initialBuffCount", "scuttleCrabKills", "goldPerMinute", "earlyLaningPhaseGoldExpAdvantage",
    "laningPhaseGoldExpAdvantage", "maxLevelLeadLaneOpponent", "junglerKillsEarlyJungle",
    "epicMonsterSteals", "dragonTakedowns", "baronTakedowns", "riftHeraldTakedowns", "soloBaronKills",
    "saveAllyFromDeath", "effectiveHealAndShielding", "survivedSingleDigitHpCount",
    "survivedThreeImmobilizesInFight", "damageTakenOnTeamPercentage")
#: champs de base ajoutés au format compact (en plus de ceux déjà conservés)
BASE_EXTRA = ("totalTimeSpentDead", "longestTimeSpentLiving")
MIN_CH = 10

PING_SPECS = (
    ("enemyMissingPings", lazy_gettext("Ennemi manquant")),
    ("assistMePings", lazy_gettext("À l'aide")),
    ("onMyWayPings", lazy_gettext("En chemin")),
    ("dangerPings", lazy_gettext("Danger")),
    ("needVisionPings", lazy_gettext("Besoin de vision")),
    ("enemyVisionPings", lazy_gettext("Vision ennemie")),
    ("visionClearedPings", lazy_gettext("Vision nettoyée")),
    ("pushPings", lazy_gettext("Pousser")),
    ("allInPings", lazy_gettext("All-in")),
    ("commandPings", lazy_gettext("Ping d'ordre")),
)
PING_LABELS = dict(PING_SPECS)


def compact_pings(p: dict[str, Any]) -> dict[str, int] | None:
    """Compteurs de pings non nuls par type pour un participant match-v5."""
    if not isinstance(p, dict):
        return None
    out: dict[str, int] = {}
    for k, _lbl in PING_SPECS:
        v = p.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and int(v) > 0:
            out[k] = int(v)
    return out or None


def pings_breakdown(pg: Any) -> list[dict[str, Any]]:
    """Détail trié des pings pour l'affichage web."""
    if not isinstance(pg, dict):
        return []
    out = [{"key": k, "label": str(PING_LABELS[k]), "n": int(v)}
           for k, v in pg.items() if k in PING_LABELS and isinstance(v, (int, float)) and int(v) > 0]
    out.sort(key=lambda x: (-x["n"], x["label"]))
    return out  # un ``challenges`` plus petit (mode sans défis) n'est pas une statistique fine


def _round(v: Any) -> float | int | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    v = float(v)
    v = round(v, 3) if abs(v) < 5 else round(v, 1)
    return int(v) if v == int(v) else v


def compact_challenges(p: dict[str, Any]) -> dict[str, Any] | None:
    """``ch`` d'un participant brut (match-v5) : liste blanche arrondie, zéros omis ; None sans ``challenges`` exploitable."""
    ch = p.get("challenges")
    if not isinstance(ch, dict) or len(ch) < MIN_CH:
        return None
    out: dict[str, Any] = {}
    for k in CH_KEYS:
        v = _round(ch.get(k))
        if v:
            out[k] = v
    pings = sum(int(v) for k, v in p.items() if k.endswith("Pings") and isinstance(v, (int, float)) and not isinstance(v, bool))
    if pings:
        out["pings"] = pings
    return out


class Stat(NamedTuple):
    key: str
    label: str
    group: str
    fmt: str          # int | d1 | d0 | pct (fraction) | pcts (fraction signée) | pct100 | sec | flag
    better: str | None  # hi | lo | None (pas de sens « mieux »)
    pm: bool          # a un sens par minute
    src: str          # ch | base | derived


GROUPS = (("combat", "Combat"), ("vision", "Vision"), ("farm", "Farm"), ("objectifs", lazy_gettext("Objectifs")),
          ("utilite", lazy_gettext("Support et utilité")), ("survie", lazy_gettext("Survie")))
SPECS: tuple[Stat, ...] = (
    Stat("soloKills", lazy_gettext("Kills en solo"), "combat", "int", "hi", True, "ch"),
    Stat("quickSoloKills", "Kills solo rapides", "combat", "int", "hi", True, "ch"),
    Stat("outnumberedKills", lazy_gettext("Kills en infériorité"), "combat", "int", "hi", True, "ch"),
    Stat("multikills", "Multi-kills", "combat", "int", "hi", True, "ch"),
    Stat("takedownsFirstXMinutes", lazy_gettext("Kills et assists en début de partie"), "combat", "int", "hi", False, "ch"),
    Stat("enemyChampionImmobilizations", lazy_gettext("Immobilisations d'adversaires"), "combat", "int", "hi", True, "ch"),
    Stat("skillshotsHit", lazy_gettext("Compétences ciblées touchées"), "combat", "int", "hi", True, "ch"),
    Stat("skillshotsDodged", lazy_gettext("Compétences ciblées esquivées"), "combat", "int", "hi", True, "ch"),
    Stat("abilityUses", lazy_gettext("Sorts lancés"), "combat", "int", "hi", True, "ch"),
    Stat("damagePerMinute", lazy_gettext("Dégâts par minute"), "combat", "d0", "hi", False, "ch"),
    Stat("teamDamagePercentage", lazy_gettext("Part des dégâts d'équipe"), "combat", "pct", "hi", False, "ch"),
    Stat("killParticipation", lazy_gettext("Participation aux kills"), "combat", "pct", "hi", False, "ch"),
    Stat("bountyGold", lazy_gettext("Or de primes"), "combat", "int", "hi", False, "ch"),
    Stat("visionScoreAdvantageLaneOpponent", lazy_gettext("Avantage de vision sur l'adversaire de lane"), "vision", "pcts", "hi",
         False, "ch"),
    Stat("controlWardsPlaced", lazy_gettext("Balises de contrôle posées"), "vision", "int", "hi", True, "ch"),
    Stat("wardTakedowns", lazy_gettext("Balises détruites"), "vision", "int", "hi", True, "ch"),
    Stat("wardsGuarded", lazy_gettext("Balises protégées"), "vision", "int", "hi", True, "ch"),
    Stat("cs10", lazy_gettext("Sbires avant 10 min"), "farm", "int", "hi", False, "derived"),
    Stat("jungleCsBefore10Minutes", lazy_gettext("dont monstres de jungle"), "farm", "int", "hi", False, "ch"),
    Stat("maxCsAdvantageOnLaneOpponent", lazy_gettext("Avance de sbires maximale sur l'adversaire"), "farm", "int", "hi", False, "ch"),
    Stat("turretPlatesTaken", lazy_gettext("Plaques de tourelle"), "farm", "int", "hi", False, "ch"),
    Stat("initialBuffCount", lazy_gettext("Bonus de jungle initiaux"), "farm", "int", "hi", False, "ch"),
    Stat("scuttleCrabKills", lazy_gettext("Crabes tués"), "farm", "int", "hi", False, "ch"),
    Stat("goldPerMinute", lazy_gettext("Or par minute"), "farm", "d0", "hi", False, "ch"),
    Stat("earlyLaningPhaseGoldExpAdvantage", lazy_gettext("Avance d'or et d'XP en début de lane"), "farm", "flag", "hi", False, "ch"),
    Stat("epicMonsterSteals", lazy_gettext("Monstres épiques volés"), "objectifs", "int", "hi", False, "ch"),
    Stat("dragonTakedowns", "Dragons (participations)", "objectifs", "int", "hi", False, "ch"),
    Stat("baronTakedowns", "Barons (participations)", "objectifs", "int", "hi", False, "ch"),
    Stat("riftHeraldTakedowns", lazy_gettext("Hérauts (participations)"), "objectifs", "int", "hi", False, "ch"),
    Stat("turretTakedowns", lazy_gettext("Tours (participations)"), "objectifs", "int", "hi", False, "base"),
    Stat("damageDealtToObjectives", lazy_gettext("Dégâts aux objectifs"), "objectifs", "int", "hi", True, "base"),
    Stat("saveAllyFromDeath", lazy_gettext("Alliés sauvés d'une mort"), "utilite", "int", "hi", False, "ch"),
    Stat("effectiveHealAndShielding", lazy_gettext("Soins et boucliers effectifs"), "utilite", "int", "hi", True, "ch"),
    Stat("totalHealsOnTeammates", lazy_gettext("Soins aux alliés"), "utilite", "int", "hi", True, "base"),
    Stat("totalDamageShieldedOnTeammates", lazy_gettext("Boucliers aux alliés"), "utilite", "int", "hi", True, "base"),
    Stat("timeCCingOthers", lazy_gettext("Temps de contrôle infligé"), "utilite", "sec", "hi", True, "base"),
    Stat("pings", lazy_gettext("Pings envoyés"), "utilite", "int", None, True, "derived"),
    Stat("dead_pct", lazy_gettext("Temps passé mort"), "survie", "pct100", "lo", False, "derived"),
    Stat("longestTimeSpentLiving", lazy_gettext("Plus longue vie"), "survie", "sec", "hi", False, "base"),
    Stat("survivedSingleDigitHpCount", lazy_gettext("Survies à 9 PV ou moins"), "survie", "int", "hi", False, "ch"),
    Stat("survivedThreeImmobilizesInFight", lazy_gettext("Survies à 3 immobilisations"), "survie", "int", "hi", False, "ch"),
    Stat("damageTakenOnTeamPercentage", lazy_gettext("Part des dégâts d'équipe encaissés"), "survie", "pct", None, False, "ch"),
    Stat("damageSelfMitigated", lazy_gettext("Dégâts évités ou mitigés"), "survie", "int", "hi", True, "base"),
)
BY_KEY = {s.key: s for s in SPECS}
#: indicateurs de profil (``profile.py``) → statistique fine d'origine
PROFILE = {"solo_kills": "soloKills", "multikills": "multikills", "early_td": "takedownsFirstXMinutes",
           "immob": "enemyChampionImmobilizations", "cs_adv": "maxCsAdvantageOnLaneOpponent", "cs10m": "cs10",
           "plates": "turretPlatesTaken", "vis_adv": "visionScoreAdvantageLaneOpponent",
           "ctrl_wards": "controlWardsPlaced", "ward_td": "wardTakedowns", "outnum": "outnumberedKills",
           "quick_solo": "quickSoloKills", "bounty": "bountyGold", "dead_pct": "dead_pct",
           "saves": "saveAllyFromDeath", "low_hp": "survivedSingleDigitHpCount",
           "taken_pct": "damageTakenOnTeamPercentage", "epic_steals": "epicMonsterSteals", "epic_tk": "epic_tk"}


def has_fine(p: dict[str, Any]) -> bool:
    return isinstance(p.get("ch"), dict)


def _f(v: Any) -> float | None:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def stat_value(p: dict[str, Any], key: str, minutes: float | None = None) -> float | None:
    """Valeur d'une statistique pour un participant compact ; None si indisponible (donnée absente ≠ zéro)."""
    ch = p.get("ch")
    if not isinstance(ch, dict):
        return None
    if key == "cs10":
        return (_f(ch.get("laneMinionsFirst10Minutes")) or 0.0) + (_f(ch.get("jungleCsBefore10Minutes")) or 0.0)
    if key == "epic_tk":
        return sum(_f(ch.get(k)) or 0.0 for k in ("dragonTakedowns", "baronTakedowns", "riftHeraldTakedowns"))
    if key == "pings":
        return _f(ch.get("pings")) or 0.0
    if key == "dead_pct":
        dead = _f(p.get("totalTimeSpentDead"))
        secs = (minutes or 0) * 60
        return None if dead is None or secs <= 0 else 100.0 * dead / secs
    spec = BY_KEY.get(key)
    if spec is None:
        return None
    if spec.src == "base":
        return _f(p.get(key))
    return _f(ch.get(key)) or 0.0


def game_stats(p: dict[str, Any], minutes: float | None = None) -> dict[str, float | None] | None:
    """Toutes les statistiques fines d'un participant ; None sans ``ch`` (ancien format ou sans défis)."""
    if not has_fine(p):
        return None
    return {s.key: stat_value(p, s.key, minutes) for s in SPECS} | {"epic_tk": stat_value(p, "epic_tk", minutes)}


def profile_metrics(stats: dict[str, float | None] | None) -> dict[str, float | None]:
    """Indicateurs de profil d'une partie (None partout sans statistiques fines)."""
    return {k: (stats.get(src) if stats else None) for k, src in PROFILE.items()}


# --- formats ---------------------------------------------------------------------------------------------------
def _num(v: float, dec: int = 0, signed: bool = False) -> str:
    out = f"{v:+,.{dec}f}" if signed else f"{v:,.{dec}f}"
    return localize_number(out).replace("-", "−")


def clock(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    return f"{s // 60}:{s % 60:02d}"


def fmt(key: str, v: float | None, signed: bool = False) -> str:
    """Valeur lisible à la française ; ``n/d`` si absente."""
    if v is None:
        return "n/d"
    kind = BY_KEY[key].fmt if key in BY_KEY else "d1"
    if kind == "int":
        return _num(v, 0 if abs(v - round(v)) < 1e-9 else 1)
    if kind == "d1":
        return _num(v, 1)
    if kind == "d0":
        return _num(v, 0)
    if kind == "pct":
        return _num(100 * v, 0) + " %"
    if kind == "pcts":
        return _num(100 * v, 0, True) + " %"
    if kind == "pct100":
        return _num(v, 0) + " %"
    if kind == "sec":
        return clock(v)
    if kind == "flag":
        return _("oui") if v >= 0.5 else _("non")
    return _num(v, 1)


def _avg_txt(key: str, v: float | None) -> str:
    """Moyenne par partie : une décimale pour les petits comptes."""
    if v is None:
        return "n/d"
    kind = BY_KEY[key].fmt
    if kind == "int":
        return _num(v, 0 if abs(v - round(v)) < 1e-9 or abs(v) >= 20 else 1)
    if kind == "flag":
        return _("%(v)s %% des parties", v=_num(100 * v, 0))
    return fmt(key, v)


# --- exploits d'une partie -----------------------------------------------------------------------------------------
#: (clé, seuil, texte au singulier, texte au pluriel) ; ordre = importance. Seuils sobres, aucune conclusion causale.
EXPLOITS = (
    ("epicMonsterSteals", 1, lazy_gettext("Vol d'un monstre épique"), lazy_gettext("{n} monstres épiques volés")),
    ("survivedSingleDigitHpCount", 1, lazy_gettext("Survie à 9 PV ou moins"), lazy_gettext("{n} survies à 9 PV ou moins")),
    ("soloKills", 2, "", lazy_gettext("{n} kills en solo")),
    ("outnumberedKills", 2, "", lazy_gettext("{n} kills en infériorité")),
    ("quickSoloKills", 1, lazy_gettext("Kill solo rapide"), lazy_gettext("{n} kills solo rapides")),
    ("multikills", 2, "", "{n} multi-kills"),
    ("saveAllyFromDeath", 2, "", lazy_gettext("{n} alliés sauvés d'une mort")),
    ("takedownsFirstXMinutes", 4, "", lazy_gettext("{n} kills ou assists en début de partie")),
    ("maxCsAdvantageOnLaneOpponent", 25, "", lazy_gettext("{n} sbires d'avance au maximum sur son adversaire")),
    ("skillshotsDodged", 20, "", lazy_gettext("{n} compétences ciblées esquivées")),
    ("turretPlatesTaken", 4, "", lazy_gettext("{n} plaques de tourelle")),
    ("wardTakedowns", 8, "", lazy_gettext("{n} balises détruites")))
MAX_EXPLOITS = 4


def exploits(stats: dict[str, float | None] | None) -> list[dict[str, Any]]:
    """Exploits d'un joueur sur une partie (au plus ``MAX_EXPLOITS``)."""
    out: list[dict[str, Any]] = []
    if not stats:
        return out
    for key, thr, one, many in EXPLOITS:
        v = stats.get(key)
        if v is None or v < thr:
            continue
        n = int(round(v))
        out.append({"key": key, "n": n, "text": one if (n == 1 and one) else many.format(n=n)})
        if len(out) >= MAX_EXPLOITS:
            break
    return out


# --- onglet « Statistiques fines » d'une partie -----------------------------------------------------------------------
TILES = ("soloKills", "skillshotsDodged", "wardTakedowns", "turretPlatesTaken", "enemyChampionImmobilizations", "dead_pct")
TILE_COLORS = {"combat": "#c8aa6e", "vision": "#4fa8ff", "farm": "#2fc47a", "objectifs": "#e8b84a",
               "utilite": "#4fa8ff", "survie": "#ff6b7a"}


def _better(key: str, mine: float | None, other: float | None) -> str:
    spec = BY_KEY.get(key)
    if spec is None or spec.better is None or mine is None or other is None or abs(mine - other) < 1e-9:
        return ""
    return "me" if (mine > other) == (spec.better == "hi") else "opp"


def match_view(players: list[dict[str, Any]], selected: int = 0, link: Callable[[int], str] | None = None) -> dict[str, Any]:
    """Modèle de l'onglet d'une partie. ``players`` : une entrée par participant avec ``pid``, ``team``, ``role_key``, ``name``,
    ``champ`` (nom), ``cls``, ``hidden`` (membre ou compte masqué : jamais de donnée), ``member``, ``stats`` (``game_stats`` ou None).

    Les joueurs masqués sont exclus de tout : sélecteur, exploits, moyenne de la partie, adversaire direct."""
    elig = [p for p in players if not p.get("hidden")]
    with_fine = [p for p in elig if p.get("stats")]
    out: dict[str, Any] = {"available": bool(with_fine), "choices": [], "tiles": [], "groups": [], "exploits": [],
                           "sel": None, "opp": None, "n_avg": len(with_fine)}
    if not with_fine:
        return out
    pick = next((p for p in with_fine if p["pid"] == selected), None) or next(
        (p for p in with_fine if p.get("member")), None) or with_fine[0]
    opp = next((o for o in with_fine if o["team"] != pick["team"] and o.get("role_key") and o["role_key"] == pick.get("role_key")), None)
    out["sel"] = {k: pick.get(k) for k in ("pid", "name", "champ", "cls")}
    out["opp"] = {k: opp.get(k) for k in ("pid", "name", "champ", "cls")} if opp else None
    out["choices"] = [{"pid": p["pid"], "name": p["name"], "champ": p["champ"], "cls": p["cls"], "on": p["pid"] == pick["pid"],
                       "url": link(p["pid"]) if link else ""} for p in with_fine]
    out["exploits"] = [{"name": p["name"], "champ": p["champ"], "cls": p["cls"], "badges": ex}
                       for p in with_fine if (ex := exploits(p["stats"]))]
    out["my_exploits"] = exploits(pick["stats"])

    def avg(key: str) -> float | None:
        vals = [p["stats"][key] for p in with_fine if p["stats"].get(key) is not None]
        return sum(vals) / len(vals) if vals else None

    def row(spec: Stat) -> dict[str, Any] | None:
        me = pick["stats"].get(spec.key)
        ov = opp["stats"].get(spec.key) if opp else None
        av = avg(spec.key)
        vals = [v for v in (me, ov, av) if v is not None]
        if not vals or all(abs(v) < 1e-9 for v in vals):
            return None
        top = max(abs(v) for v in vals) or 1.0

        def w(v: float | None) -> int:
            return 0 if v is None else max(2, round(100 * abs(v) / top)) if abs(v) > 1e-9 else 0
        return {"key": spec.key, "label": spec.label, "better": spec.better,
                "me": fmt(spec.key, me), "opp": fmt(spec.key, ov) if opp else "n/d", "avg": _avg_txt(spec.key, av),
                "me_w": w(me), "opp_w": w(ov), "avg_w": w(av), "me_neg": (me or 0) < 0, "opp_neg": (ov or 0) < 0,
                "lead": _better(spec.key, me, ov), "vs_avg": _better(spec.key, me, av)}
    for gkey, glabel in GROUPS:
        rows = [r for s in SPECS if s.group == gkey and (r := row(s))]
        if rows:
            out["groups"].append({"key": gkey, "label": glabel, "rows": rows})
    for key in TILES:
        spec = BY_KEY[key]
        v = pick["stats"].get(key)
        if v is not None:
            out["tiles"].append({"label": spec.label, "value": fmt(key, v), "color": TILE_COLORS[spec.group],
                                 "avg": _avg_txt(key, avg(key))})
    return out


# --- section « Statistiques fines » de l'analyse d'un joueur -------------------------------------------------------------
MIN_FINE = 5       # parties avec statistiques fines pour afficher des moyennes ; idem pour les observations
MIN_PREV = 3       # parties de la période précédente pour parler de tendance
EPS = {"int": 0.3, "d1": 0.3, "d0": 15.0, "pct": 0.02, "pcts": 0.03, "pct100": 2.0, "sec": 20.0, "flag": 0.15}
RECORD_KEYS = ("soloKills", "multikills", "skillshotsDodged", "wardTakedowns", "turretPlatesTaken", "epicMonsterSteals",
               "saveAllyFromDeath", "outnumberedKills", "enemyChampionImmobilizations", "effectiveHealAndShielding",
               "damagePerMinute", "longestTimeSpentLiving")
HEADLINE = ("soloKills", "skillshotsDodged", "controlWardsPlaced", "turretPlatesTaken", "enemyChampionImmobilizations",
            "damagePerMinute")


def _vals(games: Iterable[dict[str, Any]], key: str) -> list[tuple[dict[str, Any], float]]:
    return [(g, g["fine"][key]) for g in games if g.get("fine") and g["fine"].get(key) is not None]


def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def trend(key: str, cur: float | None, prev: float | None) -> dict[str, Any]:
    """Tendance entre deux moyennes : sens (up / dn / flat / na) et ton (ok / ko / flat) selon le sens « mieux »."""
    spec = BY_KEY[key]
    if cur is None or prev is None:
        return {"dir": "na", "tone": "flat", "txt": "n/d"}
    diff = cur - prev
    rel = abs(diff) / max(abs(prev), 1e-9) if abs(prev) > 1e-9 else (1.0 if abs(diff) > 1e-9 else 0.0)
    if rel < 0.15 or abs(diff) < EPS.get(spec.fmt, 0.3):
        return {"dir": "flat", "tone": "flat", "txt": "stable"}
    up = diff > 0
    tone = "flat" if spec.better is None else ("ok" if up == (spec.better == "hi") else "ko")
    shown = fmt(key, abs(diff)).replace(" %", " pts") if spec.fmt in ("pct", "pcts", "pct100") else fmt(key, abs(diff))
    return {"dir": "up" if up else "dn", "tone": tone, "txt": ("+" if up else "−") + shown}


def analysis_view(cur: list[dict[str, Any]], prev: list[dict[str, Any]],
                  match_url: Callable[[str], str | None] | None = None) -> dict[str, Any]:
    """Section d'analyse. ``cur`` / ``prev`` : parties de ``profile.extract_games`` (``fine``, ``fine_ref``, ``minutes``,
    ``mid``, ``champion``, ``win``). ``ok`` faux sous ``MIN_FINE`` parties avec statistiques fines."""
    n = sum(1 for g in cur if g.get("fine"))
    out: dict[str, Any] = {"games": n, "total": len(cur), "min": MIN_FINE, "ok": n >= MIN_FINE, "tiles": [], "groups": [],
                           "records": [], "prev_games": sum(1 for g in prev if g.get("fine"))}
    if not out["ok"]:
        return out
    for gkey, glabel in GROUPS:
        rows = []
        for s in (x for x in SPECS if x.group == gkey):
            pairs = _vals(cur, s.key)
            if not pairs:
                continue
            mean = _mean([v for _g, v in pairs])
            opp = _mean([g["fine_ref"][s.key] for g, _v in pairs if g.get("fine_ref") and g["fine_ref"].get(s.key) is not None])
            if (mean is None or abs(mean) < 1e-9) and (opp is None or abs(opp) < 1e-9):
                continue
            mins = sum(g.get("minutes") or 0 for g, _v in pairs)
            per_min = sum(v for _g, v in pairs) / mins if s.pm and mins > 0 else None
            pp = _vals(prev, s.key)
            prev_mean = _mean([v for _g, v in pp]) if len(pp) >= MIN_PREV else None
            best = None
            if s.better == "hi" and s.fmt in ("int", "d0", "sec", "pct"):
                g, v = max(pairs, key=lambda gv: (gv[1], gv[0].get("mid") or ""))
                if v > 0:
                    url = match_url(g.get("mid") or "") if match_url else None
                    best = {"txt": fmt(s.key, v), "champion": g.get("champion"), "win": g.get("win"), "url": url,
                            "ago": None}
            rows.append({"key": s.key, "label": s.label, "better": s.better, "n": len(pairs),
                         "avg": _avg_txt(s.key, mean), "opp": _avg_txt(s.key, opp) if opp is not None else "n/d",
                         "pm": None if per_min is None else _num(per_min, 2 if per_min < 10 else 1) + " / min",
                         "trend": trend(s.key, mean, prev_mean), "best": best,
                         "lead": _better(s.key, mean, opp)})
        if rows:
            out["groups"].append({"key": gkey, "label": glabel, "rows": rows})
    rows_by_key = {r["key"]: r for gr in out["groups"] for r in gr["rows"]}
    out["tiles"] = [dict(rows_by_key[k], color=TILE_COLORS[BY_KEY[k].group]) for k in HEADLINE if k in rows_by_key][:4]
    for k in RECORD_KEYS:
        r = rows_by_key.get(k)
        if r and r["best"]:
            out["records"].append({"key": k, "label": r["label"], **r["best"]})
    out["records"] = out["records"][:8]
    return out
