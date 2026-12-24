"""Logique pure du module League of Legends : Riot ID, routage, rangs, résumés de parties, équilibreur.

Aucune entrée/sortie ici : tout est testable sans réseau ni Discord.
"""
from __future__ import annotations

import itertools
import re
from datetime import datetime, timezone
from typing import Any, Iterable

from discordiabot.i18n import _, lazy_gettext, localize_number

UTC = timezone.utc

# --- plateformes et régions ---------------------------------------------------------------------
PLATFORMS: dict[str, str] = {
    "euw1": "Europe Ouest (EUW)",
    "eun1": lazy_gettext("Europe Nord & Est (EUNE)"),
    "na1": lazy_gettext("Amérique du Nord (NA)"),
    "kr": lazy_gettext("Corée (KR)"),
    "br1": lazy_gettext("Brésil (BR)"),
    "la1": lazy_gettext("Amérique latine Nord (LAN)"),
    "la2": lazy_gettext("Amérique latine Sud (LAS)"),
    "oc1": lazy_gettext("Océanie (OCE)"),
    "tr1": "Turquie (TR)",
    "ru": "Russie (RU)",
    "jp1": "Japon (JP)",
}
DEFAULT_PLATFORM = "euw1"
_REGION = {
    "euw1": "europe", "eun1": "europe", "tr1": "europe", "ru": "europe",
    "na1": "americas", "br1": "americas", "la1": "americas", "la2": "americas", "oc1": "americas",
    "kr": "asia", "jp1": "asia",
}


def normalize_platform(value: Any) -> str:
    v = str(value or "").strip().lower()
    return v if v in PLATFORMS else DEFAULT_PLATFORM


def region_for(platform: str, api: str = "account") -> str:
    """Valeur de routage régionale. account-v1 : europe/americas/asia ; match-v5 : idem, sauf l'Océanie (sea)."""
    platform = normalize_platform(platform)
    if api == "match" and platform == "oc1":
        return "sea"
    return _REGION[platform]


def platform_host(platform: str) -> str:
    return f"https://{normalize_platform(platform)}.api.riotgames.com"


def region_host(platform: str, api: str = "account") -> str:
    return f"https://{region_for(platform, api)}.api.riotgames.com"


# --- Riot ID ------------------------------------------------------------------------------------
_TAG_RE = re.compile(r"^[0-9A-Za-zÀ-ÿ]{2,5}$")  # i18n: ok (motif, clé ou journal)


class RiotIdError(ValueError):
    """Riot ID mal formé (message prêt à afficher)."""


def parse_riot_id(value: str) -> tuple[str, str]:
    """« Nom#TAG » → ("Nom", "TAG"). Lève RiotIdError avec un message en français."""
    text = (value or "").strip().replace("＃", "#")
    if "#" not in text:
        raise RiotIdError(_("Riot ID incomplet : écris-le sous la forme Nom#TAG (ex. Caps#EUW)."))
    name, _ignore, tag = text.rpartition("#")
    name, tag = name.strip(), tag.strip()
    if not name:
        raise RiotIdError(_("Le nom avant le # est vide."))
    if len(name) < 3 or len(name) > 16:
        raise RiotIdError(_("Le nom d'un Riot ID compte de 3 à 16 caractères."))
    if not _TAG_RE.match(tag):
        raise RiotIdError(_("Le tag après le # compte de 2 à 5 lettres ou chiffres."))
    return name, tag


def format_riot_id(game_name: str | None, tag_line: str | None) -> str:
    if not game_name:
        return "?"
    return f"{game_name}#{tag_line}" if tag_line else game_name


# --- rangs --------------------------------------------------------------------------------------
TIERS = ["IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND", "MASTER", "GRANDMASTER",
         "CHALLENGER"]
TIER_FR = {  # noms français acceptés à la saisie (analyse des rangs) ; l'affichage passe par tier_name()
    "IRON": lazy_gettext("Fer"), "BRONZE": "Bronze", "SILVER": lazy_gettext("Argent"), "GOLD": "Or", "PLATINUM": lazy_gettext("Platine"),
    "EMERALD": "Émeraude", "DIAMOND": "Diamant", "MASTER": "Maître", "GRANDMASTER": "Grand Maître",  # i18n: ok (saisie)
    "CHALLENGER": "Challenger",
}
# noms français : table d'analyse des rangs saisis ; l'affichage passe par tier_name()
_TIER_NAMES = {
    "IRON": lazy_gettext("Fer"), "BRONZE": lazy_gettext("Bronze"), "SILVER": lazy_gettext("Argent"),
    "GOLD": lazy_gettext("Or"), "PLATINUM": lazy_gettext("Platine"), "EMERALD": lazy_gettext("Émeraude"),
    "DIAMOND": lazy_gettext("Diamant"), "MASTER": lazy_gettext("Maître"), "GRANDMASTER": lazy_gettext("Grand Maître"),
    "CHALLENGER": lazy_gettext("Challenger"),
}


def tier_name(tier: str) -> str:
    """Nom du palier dans la langue courante."""
    return str(_TIER_NAMES[tier])


TIER_EMOJI = {
    "IRON": "⚙️", "BRONZE": "🥉", "SILVER": "🥈", "GOLD": "🥇", "PLATINUM": "💠", "EMERALD": "💚",
    "DIAMOND": "💎", "MASTER": "🏅", "GRANDMASTER": "🎖️", "CHALLENGER": "👑",
}
# Couleurs d'embed Discord (jamais de violet : Maître en orange brûlé)
TIER_COLOR = {
    "IRON": 0x6B6461, "BRONZE": 0x9A6A4B, "SILVER": 0x8E9AAF, "GOLD": 0xC8AA6E, "PLATINUM": 0x4E9996,
    "EMERALD": 0x2AA876, "DIAMOND": 0x5B7FD6, "MASTER": 0xC2410C, "GRANDMASTER": 0xCD4545,
    "CHALLENGER": 0xF4C874,
}
DIVISIONS = {"IV": 0, "III": 1, "II": 2, "I": 3}
APEX = {"MASTER", "GRANDMASTER", "CHALLENGER"}
QUEUE_SOLO = "RANKED_SOLO_5x5"
QUEUE_FLEX = "RANKED_FLEX_SR"
ACCENT = 0x6B97FF
WIN_COLOR = 0x3BA55D
LOSS_COLOR = 0xED4245
#: valeur par défaut d'un joueur non classé dans l'équilibreur (Or IV)
DEFAULT_UNRANKED_VALUE = 1200


def rank_points(tier: str | None, division: str | None = None, lp: int | None = 0) -> int | None:
    """Valeur numérique d'un rang : 400 points par palier, 100 par division, + LP. None si non classé."""
    tier = (tier or "").upper()
    if tier not in TIERS:
        return None
    lp = max(0, int(lp or 0))
    if tier in APEX:
        return TIERS.index("MASTER") * 400 + lp
    return TIERS.index(tier) * 400 + DIVISIONS.get((division or "IV").upper(), 0) * 100 + min(lp, 100)


def format_rank(tier: str | None, division: str | None = None, lp: int | None = None, *,
                emoji: bool = False) -> str:
    tier = (tier or "").upper()
    if tier not in TIERS:
        return _("Non classé")
    label = tier_name(tier) if tier in APEX else f"{tier_name(tier)} {division or ''}".strip()
    if lp is not None:
        label += f" · {int(lp)} LP"
    return f"{TIER_EMOJI[tier]} {label}" if emoji else label


def winrate(wins: int | None, losses: int | None) -> float | None:
    w, lo = int(wins or 0), int(losses or 0)
    if w + lo == 0:
        return None
    return round(100 * w / (w + lo), 1)


def format_record(wins: int | None, losses: int | None) -> str:
    wr = winrate(wins, losses)
    if wr is None:
        return _("Aucune partie")
    wr_txt = f"{wr:.0f}" if wr == int(wr) else localize_number(f"{wr:.1f}")
    return _("%(wins)s V / %(losses)s D (%(winrate)s %%)", wins=int(wins or 0), losses=int(losses or 0), winrate=wr_txt)


def entry_for(entries: Iterable[dict[str, Any]] | None, queue: str) -> dict[str, Any] | None:
    for e in entries or []:
        if e.get("queueType") == queue:
            return e
    return None


def rank_fields(entries: Iterable[dict[str, Any]] | None) -> dict[str, Any]:
    """Entrées league-v4 → colonnes de la table lol_accounts (solo et flexible)."""
    out: dict[str, Any] = {}
    for prefix, queue in (("solo", QUEUE_SOLO), ("flex", QUEUE_FLEX)):
        e = entry_for(entries, queue)
        out[f"{prefix}_tier"] = (e.get("tier") or None) if e else None
        out[f"{prefix}_division"] = (e.get("rank") or None) if e else None
        out[f"{prefix}_lp"] = int(e.get("leaguePoints") or 0) if e else None
        out[f"{prefix}_wins"] = int(e.get("wins") or 0) if e else None
        out[f"{prefix}_losses"] = int(e.get("losses") or 0) if e else None
    return out


def rank_change(old_tier: str | None, old_div: str | None, new_tier: str | None,
                new_div: str | None) -> str | None:
    """« promotion », « relegation », « placement » (premier rang) ou None (même palier/division)."""
    if not new_tier or new_tier.upper() not in TIERS:
        return None
    if not old_tier or old_tier.upper() not in TIERS:
        return "placement"
    old_p = rank_points(old_tier, old_div, 0)
    new_p = rank_points(new_tier, new_div, 0)
    if old_tier.upper() in APEX and new_tier.upper() in APEX:
        old_p, new_p = TIERS.index(old_tier.upper()), TIERS.index(new_tier.upper())
    if new_p > old_p:
        return "promotion"
    if new_p < old_p:
        return "relegation"
    return None


# --- rôles de rang ------------------------------------------------------------------------------
def normalize_role_map(raw: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(raw, dict):
        for tier, rid in raw.items():
            t = str(tier).upper()
            rid = str(rid or "").strip().strip("<@&>")
            if t in TIERS and rid.isdigit():
                out[t] = rid
    return out


def rank_role_changes(current_role_ids: Iterable[Any], role_map: dict[str, str],
                      tier: str | None) -> tuple[set[str], set[str]]:
    """Rôles à ajouter / retirer : seul le rôle du palier actuel est gardé parmi les rôles de rang."""
    current = {str(r) for r in current_role_ids}
    mapping = normalize_role_map(role_map)
    target = mapping.get((tier or "").upper())
    managed = set(mapping.values())
    to_add = {target} - current if target else set()
    to_remove = (managed & current) - ({target} if target else set())
    return to_add, to_remove


# --- files et parties ---------------------------------------------------------------------------
QUEUES = {
    0: lazy_gettext("Personnalisée"), 400: lazy_gettext("Normale (draft)"), 420: lazy_gettext("Classée solo/duo"), 430: lazy_gettext("Normale (aveugle)"),
    440: lazy_gettext("Classée flexible"), 450: "ARAM", 480: lazy_gettext("Partie rapide"), 490: lazy_gettext("Partie rapide"), 700: "Clash",
    720: "Clash ARAM", 830: lazy_gettext("Contre l'IA"), 840: lazy_gettext("Contre l'IA"), 850: lazy_gettext("Contre l'IA"), 870: lazy_gettext("Contre l'IA"),
    880: lazy_gettext("Contre l'IA"), 890: lazy_gettext("Contre l'IA"), 900: "ARURF", 1020: lazy_gettext("Un pour tous"), 1300: "Nexus Blitz",
    1700: "Arena", 1710: "Arena", 1900: "URF", 2300: "Brawl", 2400: "ARAM : Chaos",
}
RANKED_QUEUES = {420, 440}
GAME_MODES = {"CLASSIC": lazy_gettext("Faille de l'invocateur"), "ARAM": "ARAM", "CHERRY": "Arena", "URF": "URF",
              "NEXUSBLITZ": "Nexus Blitz", "ONEFORALL": lazy_gettext("Un pour tous"), "PRACTICETOOL": lazy_gettext("Entraînement")}
#: poste Riot → nom français, enregistré tel quel dans les statistiques (affichage : ``position_name``)
POSITIONS = {"TOP": "Haut", "JUNGLE": "Jungle", "MIDDLE": "Milieu", "BOTTOM": "Tireur", "UTILITY": "Support"}  # i18n: ok (données stockées)
ROLES = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]


def position_name(value: Any) -> str:
    """Poste dans la langue courante, depuis la clé Riot (« TOP ») ou le nom enregistré (« Haut ») ; '' si inconnu."""
    name = POSITIONS.get(str(value or ""), str(value or ""))
    return _(name) if name else ""


def queue_name(queue_id: Any, game_mode: str | None = None) -> str:
    try:
        q = int(queue_id)
    except (TypeError, ValueError):
        q = -1
    if q in QUEUES:
        return QUEUES[q]
    return GAME_MODES.get((game_mode or "").upper(), game_mode or _("Partie"))


PARTICIPANT_KEYS = (
    "puuid", "riotIdGameName", "riotIdTagline", "summonerName", "championId", "championName", "teamId", "win",
    "kills", "deaths", "assists", "totalMinionsKilled", "neutralMinionsKilled", "totalDamageDealtToChampions",
    "visionScore", "goldEarned", "teamPosition", "champLevel", "gameEndedInEarlySurrender", "pentaKills",
    "quadraKills", "tripleKills", "doubleKills", "firstBloodKill", "largestKillingSpree", "summoner1Id", "summoner2Id", "placement",
    "item0", "item1", "item2", "item3", "item4", "item5", "item6",
)


def trim_match(match: dict[str, Any]) -> dict[str, Any]:
    """Réduit une réponse match-v5 aux champs utiles (stockée indéfiniment en base)."""
    info = match.get("info") or {}
    meta = match.get("metadata") or {}
    return {
        "metadata": {"matchId": meta.get("matchId") or "", "participants": list(meta.get("participants") or [])},
        "info": {
            "gameCreation": info.get("gameCreation"), "gameDuration": info.get("gameDuration"),
            "gameEndTimestamp": info.get("gameEndTimestamp"), "gameStartTimestamp": info.get("gameStartTimestamp"),
            "gameMode": info.get("gameMode"), "queueId": info.get("queueId"),
            **({"gameVersion": str(info["gameVersion"])[:24]} if info.get("gameVersion") else {}),
            "participants": [{k: p.get(k) for k in PARTICIPANT_KEYS if k in p} for p in info.get("participants") or []],
            "teams": [{"teamId": t.get("teamId"), "win": t.get("win")} for t in info.get("teams") or []],
        },
    }


def duration_seconds(info: dict[str, Any]) -> int:
    d = int(info.get("gameDuration") or 0)
    # Avant le patch 11.20, gameDuration était en millisecondes (sans gameEndTimestamp)
    if not info.get("gameEndTimestamp") and d > 20_000:
        d //= 1000
    return d


def match_end_ts(info: dict[str, Any]) -> float:
    """Horodatage (s) de fin de partie."""
    if info.get("gameEndTimestamp"):
        return int(info["gameEndTimestamp"]) / 1000
    start = info.get("gameStartTimestamp") or info.get("gameCreation") or 0
    return int(start) / 1000 + duration_seconds(info)


def format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60} min {seconds % 60:02d} s" if seconds >= 60 else f"{seconds} s"


def kda_ratio(kills: int, deaths: int, assists: int) -> float | None:
    """(K + A) / D ; None = parfait (aucune mort)."""
    if deaths == 0:
        return None
    return round((kills + assists) / deaths, 2)


def format_kda_ratio(kills: int, deaths: int, assists: int) -> str:
    r = kda_ratio(kills, deaths, assists)
    return _("KDA parfait") if r is None else localize_number(f"{r:.2f}") + " KDA"


def fmt_num(n: float | int, decimals: int = 0) -> str:
    if decimals:
        return localize_number(f"{n:.{decimals}f}")
    return localize_number(f"{int(round(n)):,}", space=" ")


def participant(match: dict[str, Any], puuid: str) -> dict[str, Any] | None:
    for p in (match.get("info") or {}).get("participants") or []:
        if p.get("puuid") == puuid:
            return p
    return None


def summarize(match: dict[str, Any], puuid: str) -> dict[str, Any] | None:
    """Résumé d'une partie pour un joueur : KDA, CS/min, dégâts, vision, durée, résultat, file."""
    p = participant(match, puuid)
    if p is None:
        return None
    info = match.get("info") or {}
    dur = duration_seconds(info)
    minutes = dur / 60 if dur else 0
    cs = int(p.get("totalMinionsKilled") or 0) + int(p.get("neutralMinionsKilled") or 0)
    k, d, a = int(p.get("kills") or 0), int(p.get("deaths") or 0), int(p.get("assists") or 0)
    remake = bool(p.get("gameEndedInEarlySurrender"))
    team_kills = sum(int(x.get("kills") or 0) for x in info.get("participants") or []
                     if x.get("teamId") == p.get("teamId"))
    return {
        "match_id": (match.get("metadata") or {}).get("matchId") or "",
        "puuid": puuid,
        "champion_id": p.get("championId"),
        "champion": p.get("championName") or "?",
        "kills": k, "deaths": d, "assists": a,
        "kda": kda_ratio(k, d, a),
        "kda_text": format_kda_ratio(k, d, a),
        "cs": cs,
        "cs_per_min": round(cs / minutes, 1) if minutes else 0.0,
        "damage": int(p.get("totalDamageDealtToChampions") or 0),
        "vision": int(p.get("visionScore") or 0),
        "gold": int(p.get("goldEarned") or 0),
        "kill_participation": round(100 * (k + a) / team_kills) if team_kills else 0,
        "win": bool(p.get("win")),
        "remake": remake,
        "result": _("Remake") if remake else (_("Victoire") if p.get("win") else _("Défaite")),
        "duration": dur,
        "duration_text": format_duration(dur),
        "queue_id": info.get("queueId"),
        "queue": queue_name(info.get("queueId"), info.get("gameMode")),
        "position": POSITIONS.get(p.get("teamPosition") or "", ""),
        "team_id": p.get("teamId"),
        "end_ts": match_end_ts(info),
        "pentakills": int(p.get("pentaKills") or 0),
        "riot_id": format_riot_id(p.get("riotIdGameName") or p.get("summonerName"), p.get("riotIdTagline")),
    }


def summary_line(s: dict[str, Any], champion_name: str | None = None) -> str:
    icon = "⚪" if s["remake"] else ("🟦" if s["win"] else "🟥")
    return (f"{icon} **{champion_name or s['champion']}** {s['kills']}/{s['deaths']}/{s['assists']} · "
            f"{fmt_num(s['cs_per_min'], 1)} CS/min · {s['queue']} · {s['duration_text']}")


def new_match_ids(ids: list[str], seen: set[str]) -> list[str]:
    """Identifiants non vus, du plus ancien au plus récent (match-v5 renvoie du plus récent au plus ancien)."""
    return [m for m in reversed(ids) if m not in seen]


def group_friends(match: dict[str, Any], linked: dict[str, Any]) -> list[Any]:
    """Membres liés (dictionnaire puuid → ligne) présents dans la partie, dans l'ordre des participants."""
    out = []
    for p in (match.get("info") or {}).get("participants") or []:
        row = linked.get(p.get("puuid"))
        if row is not None:
            out.append(row)
    return out


def is_recent(match: dict[str, Any], now_ts: float, max_age_hours: float = 12) -> bool:
    end = match_end_ts(match.get("info") or {})
    return end > 0 and now_ts - end <= max_age_hours * 3600


# --- exploits -----------------------------------------------------------------------------------
#: type → (emoji, libellé, légendaire)
FEATS: dict[str, tuple[str, str, bool]] = {
    "penta": ("🏆", "Pentakill", True),
    "quadra": ("🔥", "Quadrakill", False),
    "triple": ("⚡", "Triple kill", False),
    "perfect": ("✨", lazy_gettext("Partie parfaite"), False),
    "godlike": ("💀", "Godlike", False),
    "first_blood": ("🩸", lazy_gettext("Premier sang"), False),
    "cs10": ("🌾", lazy_gettext("Fermier d'élite"), False),
    "win_streak": ("📈", lazy_gettext("Série de victoires"), False),
    "lp_comeback": ("🧗", lazy_gettext("Remontée en classée"), False),
    "tilt": ("🫖", lazy_gettext("Pause thé conseillée"), False),
}
#: types actifs par défaut (le triple kill est facultatif)
DEFAULT_FEAT_KINDS = {k: k != "triple" for k in FEATS}
WIN_STREAK_STEPS = (3, 5, 10)
TILT_LOSSES = 5
LP_COMEBACK_LOSSES = 3
#: compteurs exposés (future page communautaire)
FEAT_COUNTERS = ("penta", "quadra", "perfect")


def feat_kinds(cfg: dict[str, Any] | None) -> dict[str, bool]:
    """Types d'exploits actifs d'après la configuration (clés inconnues ignorées, manquantes = défaut)."""
    raw = (cfg or {}).get("feat_kinds")
    out = dict(DEFAULT_FEAT_KINDS)
    if isinstance(raw, dict):
        out.update({k: bool(v) for k, v in raw.items() if k in FEATS})
    return out


def results_history(summaries: Iterable[dict[str, Any] | None]) -> list[bool]:
    """Résumés (ordre chronologique) → victoires/défaites, remakes exclus."""
    return [bool(s["win"]) for s in summaries if s and not s.get("remake")]


def _streak(results: list[bool], value: bool) -> int:
    n = 0
    for r in reversed(results):
        if r is not value:
            break
        n += 1
    return n


def detect_feats(participant: dict[str, Any], history: list[bool] | None = None, *, duration: int = 0,
                 queue_id: Any = None, lp_delta: str | None = None,
                 kinds: dict[str, bool] | None = None) -> list[dict[str, Any]]:
    """Exploits d'un joueur dans une partie. Pure, sans réseau.

    participant : entrée match-v5 du joueur ; history : résultats précédents du membre (chronologique, sans la
    partie courante ni les remakes) ; duration en secondes ; lp_delta : « +18 LP » si connu.
    Renvoie [{"feat", "emoji", "label", "detail", "legendary"}], du plus prestigieux au plus anecdotique."""
    kinds = DEFAULT_FEAT_KINDS if kinds is None else kinds
    if not participant or participant.get("gameEndedInEarlySurrender"):
        return []
    k, d, a = (int(participant.get(x) or 0) for x in ("kills", "deaths", "assists"))
    win = bool(participant.get("win"))
    found: list[tuple[str, str]] = []
    penta, quadra, triple = (int(participant.get(x) or 0) for x in ("pentaKills", "quadraKills", "tripleKills"))
    if penta:
        found.append(("penta", f"{penta} pentakills" if penta > 1 else _("Cinq champions d'un coup")))
    elif quadra:
        found.append(("quadra", _("Quatre champions d'affilée")))
    elif triple:
        found.append(("triple", _("Trois champions d'affilée")))
    # 0 mort : KDA = K + A (convention Riot, divisé par 1) ; KDA ≥ 10 couvre aussi K + A ≥ 15
    if d == 0 and k + a >= 10:
        found.append(("perfect", _("%(k)s/%(d)s/%(a)s sans mourir une seule fois", k=k, d=d, a=a)))
    spree = int(participant.get("largestKillingSpree") or 0)
    if spree >= 10:
        found.append(("godlike", _("Série de %(spree)s éliminations sans mourir", spree=spree)))
    if participant.get("firstBloodKill"):
        found.append(("first_blood", _("Le premier sang de la partie")))
    minutes = duration / 60 if duration else 0
    cs = int(participant.get("totalMinionsKilled") or 0) + int(participant.get("neutralMinionsKilled") or 0)
    if minutes >= 10 and cs / minutes >= 10:
        found.append(("cs10", f"{fmt_num(cs / minutes, 1)} CS/min"))
    history = list(history or [])
    results = history + [win]
    if win:
        streak = _streak(results, True)
        if streak in WIN_STREAK_STEPS:
            found.append(("win_streak", _("%(streak)s victoires d'affilée", streak=streak)))
        losses_before = _streak(history, False)
        if queue_id in RANKED_QUEUES and losses_before >= LP_COMEBACK_LOSSES:
            found.append(("lp_comeback", _("Victoire après %(losses_before)s défaites", losses_before=losses_before)
                                         + (f" · {lp_delta}" if lp_delta else "")))
    elif _streak(results, False) == TILT_LOSSES:  # une seule fois par série
        found.append(("tilt", _("%(TILT_LOSSES)s défaites d'affilée : un verre d'eau, une pause, et ça repart", TILT_LOSSES=TILT_LOSSES)))
    out = []
    for feat, detail in found:
        if not kinds.get(feat, False):
            continue
        emoji, label, legendary = FEATS[feat]
        out.append({"feat": feat, "emoji": emoji, "label": label, "detail": detail, "legendary": legendary})
    return out


# --- classement ---------------------------------------------------------------------------------
def leaderboard(rows: Iterable[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(classés triés par rang solo puis LP, non classés). Ajoute rank, points, label, record, winrate."""
    ranked, unranked = [], []
    for r in rows:
        r = dict(r)
        pts = rank_points(r.get("solo_tier"), r.get("solo_division"), r.get("solo_lp"))
        r["points"] = pts
        r["label"] = format_rank(r.get("solo_tier"), r.get("solo_division"))
        r["record"] = format_record(r.get("solo_wins"), r.get("solo_losses"))
        r["winrate"] = winrate(r.get("solo_wins"), r.get("solo_losses"))
        (ranked if pts is not None else unranked).append(r)
    ranked.sort(key=lambda r: (-r["points"], -(r.get("solo_lp") or 0), -(r["winrate"] or 0),
                               str(r.get("display_name") or r.get("game_name") or "").lower()))
    for i, r in enumerate(ranked, start=1):
        r["rank"] = i
    unranked.sort(key=lambda r: str(r.get("display_name") or r.get("game_name") or "").lower())
    return ranked, unranked


# --- plusieurs comptes par membre ----------------------------------------------------------------
def group_accounts(rows: Iterable[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """user_id → comptes du membre, le principal d'abord."""
    out: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        out.setdefault(str(r["user_id"]), []).append(r)
    for accs in out.values():
        accs.sort(key=lambda r: (not r.get("is_main"), r.get("linked_at") or 0, str(r.get("puuid"))))
    return out


def account_label(row: dict[str, Any]) -> str:
    """« Exemple#EUW (smurf) » : Riot ID du compte et son étiquette éventuelle."""
    rid = format_riot_id(row.get("game_name"), row.get("tag_line"))
    return f"{rid} ({row['label']})" if row.get("label") else rid


def member_rows(rows: Iterable[dict[str, Any]], source: str = "main") -> list[dict[str, Any]]:
    """Une ligne par membre : son compte principal (source « main ») ou son meilleur rang solo (« best »).

    Le pseudo, l'avatar et l'identifiant restent ceux du membre. Si le principal manque (masqué), le premier
    compte fourni le remplace."""
    out = []
    for uid, accs in group_accounts(rows).items():
        chosen = accs[0]
        if source == "best":
            ranked = [(rank_points(a.get("solo_tier"), a.get("solo_division"), a.get("solo_lp")), a) for a in accs]
            ranked = [x for x in ranked if x[0] is not None]
            if ranked:
                chosen = max(ranked, key=lambda x: x[0])[1]
        out.append(dict(chosen, user_id=uid, display_name=accs[0].get("display_name") or chosen.get("display_name"),
                        accounts_count=len(accs)))
    return out


# --- récap hebdomadaire -------------------------------------------------------------------------
def weekly_stats(games: Iterable[tuple[str, dict[str, Any]]], min_games: int = 3) -> dict[str, Any]:
    """games : (user_id, résumé) dans l'ordre chronologique. Meilleur KDA, plus de victoires, plus longue série."""
    per: dict[str, dict[str, Any]] = {}
    for uid, s in games:
        if s.get("remake"):
            continue
        d = per.setdefault(uid, {"games": 0, "wins": 0, "k": 0, "d": 0, "a": 0, "streak": 0, "best_streak": 0})
        d["games"] += 1
        d["k"] += s["kills"]
        d["d"] += s["deaths"]
        d["a"] += s["assists"]
        if s["win"]:
            d["wins"] += 1
            d["streak"] += 1
            d["best_streak"] = max(d["best_streak"], d["streak"])
        else:
            d["streak"] = 0
    result: dict[str, Any] = {"players": len(per), "games": sum(d["games"] for d in per.values()),
                              "best_kda": None, "most_wins": None, "best_streak": None}
    eligible = [(uid, d) for uid, d in per.items() if d["games"] >= min_games]
    if eligible:
        uid, d = max(eligible, key=lambda x: ((x[1]["k"] + x[1]["a"]) / max(1, x[1]["d"]), x[1]["games"]))
        result["best_kda"] = {"user_id": uid, "ratio": round((d["k"] + d["a"]) / max(1, d["d"]), 2),
                              "games": d["games"]}
    if per:
        uid, d = max(per.items(), key=lambda x: (x[1]["wins"], -x[1]["games"]))
        if d["wins"]:
            result["most_wins"] = {"user_id": uid, "wins": d["wins"], "games": d["games"]}
        uid, d = max(per.items(), key=lambda x: (x[1]["best_streak"], x[1]["wins"]))
        if d["best_streak"] >= 2:
            result["best_streak"] = {"user_id": uid, "streak": d["best_streak"]}
    return result


# --- équilibreur 5v5 ----------------------------------------------------------------------------
class BalanceError(ValueError):
    """Composition impossible (message prêt à afficher)."""


def player_value(tier: str | None, division: str | None, lp: int | None, unranked_value: int) -> int:
    pts = rank_points(tier, division, lp)
    return int(unranked_value) if pts is None else pts


def _role_gaps(team: list[dict[str, Any]]) -> int:
    """Postes non couverts : affectation maximale joueurs → postes préférés (joueurs sans préférence = flexibles)."""
    roles = list(ROLES[: len(team)]) if len(team) < len(ROLES) else list(ROLES)
    flexible = [p for p in team if not p.get("roles")]
    picky = [p for p in team if p.get("roles")]
    match: dict[str, int] = {}

    def assign(i: int, visited: set[str]) -> bool:
        for role in picky[i]["roles"]:
            if role in roles and role not in visited:
                visited.add(role)
                if role not in match or assign(match[role], visited):
                    match[role] = i
                    return True
        return False

    for i in range(len(picky)):
        assign(i, set())
    uncovered = len(roles) - len(match)
    return max(0, uncovered - len(flexible))


def balance(players: list[dict[str, Any]], *, use_roles: bool = False, role_weight: int = 150,
            limit: int = 10) -> list[dict[str, Any]]:
    """Répartitions classées de la meilleure à la moins bonne (recherche exhaustive).

    players : [{"id", "name", "value", "roles": [...]}], nombre pair de 2 à 10.
    Chaque solution : {"blue", "red", "blue_total", "red_total", "blue_avg", "red_avg", "diff", "role_gaps", "score"}.
    Les doublons miroir (bleu ↔ rouge) sont exclus en fixant le premier joueur dans l'équipe bleue."""
    n = len(players)
    if n < 2:
        raise BalanceError(_("Il faut au moins 2 joueurs."))
    if n > 10:
        raise BalanceError(_("10 joueurs au maximum (5 contre 5)."))
    if n % 2:
        raise BalanceError(_("Nombre de joueurs impair (%(n)s) : ajoute ou retire un joueur pour des équipes égales.", n=n))
    ids = [str(p.get("id")) for p in players]
    if len(set(ids)) != n:
        raise BalanceError(_("Un joueur figure deux fois dans la liste."))
    half = n // 2
    first, rest = players[0], players[1:]
    sols = []
    for combo in itertools.combinations(range(len(rest)), half - 1):
        blue = [first] + [rest[i] for i in combo]
        red = [rest[i] for i in range(len(rest)) if i not in combo]
        bt = sum(int(p["value"]) for p in blue)
        rt = sum(int(p["value"]) for p in red)
        diff = abs(bt - rt)
        gaps = (_role_gaps(blue) + _role_gaps(red)) if use_roles else 0
        sols.append({
            "blue": sorted(blue, key=lambda p: -int(p["value"])),
            "red": sorted(red, key=lambda p: -int(p["value"])),
            "blue_total": bt, "red_total": rt,
            "blue_avg": round(bt / half), "red_avg": round(rt / half),
            "diff": diff, "role_gaps": gaps, "score": diff + gaps * int(role_weight),
            "key": tuple(sorted(str(p.get("id")) for p in blue)),
        })
    sols.sort(key=lambda s: (s["score"], s["diff"], s["key"]))
    return sols[: max(1, limit)]


def value_to_rank_label(value: int) -> str:
    """Valeur numérique → rang approximatif (« Or II »), pour afficher la moyenne d'une équipe."""
    value = max(0, int(value))
    idx = min(value // 400, TIERS.index("MASTER"))
    tier = TIERS[idx]
    if tier in APEX:
        return f"{tier_name(tier)} {value - 2800} LP"
    div = ["IV", "III", "II", "I"][min(3, (value % 400) // 100)]
    return f"{tier_name(tier)} {div}"


def parse_extra_players(text: str, unranked_value: int, limit: int = 10) -> tuple[list[dict[str, Any]], list[str]]:
    """Lignes « Pseudo, Or II » ou « Pseudo, 1500 » ou « Pseudo » (non classé) → joueurs supplémentaires."""
    players, errors = [], []
    for i, line in enumerate((text or "").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        name, _sep, rank = line.partition(",")
        name = name.strip()[:32]
        rank = rank.strip()
        if not name:
            errors.append(_("Ligne %(i)s : pseudo manquant.", i=i))
            continue
        value = parse_rank_text(rank, unranked_value) if rank else int(unranked_value)
        if value is None:
            errors.append(_("Ligne %(i)s : rang « %(rank)s » non reconnu (ex. Or II, Diamant IV, Maître 120, 1500).", i=i, rank=rank))
            continue
        players.append({"id": f"x{i}:{name}", "name": name, "value": value, "roles": [], "label": rank or _("Non classé")})
        if len(players) >= limit:
            break
    return players, errors


_FR_TO_TIER = {_k.lower(): _v for _v, _k in TIER_FR.items()}
_FR_TO_TIER.update({"emeraude": "EMERALD", "maitre": "MASTER", "grand maitre": "GRANDMASTER",
                    "grandmaitre": "GRANDMASTER", "gm": "GRANDMASTER", "plat": "PLATINUM", "diam": "DIAMOND"})
_FR_TO_TIER.update({t.lower(): t for t in TIERS})


def parse_rank_text(text: str, unranked_value: int) -> int | None:
    t = (text or "").strip().lower()
    if not t:
        return int(unranked_value)
    if t.isdigit():
        return min(int(t), 5000)
    if t in ("non classé", "non classe", "nc", "unranked"):  # i18n: ok (motif, clé ou journal)
        return int(unranked_value)
    m = re.match(r"^([a-zéèêàâîôûç ]+?)\s*(?:(iv|iii|ii|i|[1-4])\b)?\s*(\d+)?\s*(lp|pl)?$", t)  # i18n: ok (motif, clé ou journal)
    if not m:
        return None
    tier = _FR_TO_TIER.get(m.group(1).strip())
    if not tier:
        return None
    div = m.group(2) or "IV"
    if div.isdigit():
        div = {"1": "I", "2": "II", "3": "III", "4": "IV"}[div]
    return rank_points(tier, div.upper(), int(m.group(3) or 0))


# --- divers -------------------------------------------------------------------------------------
def now_ts() -> float:
    return datetime.now(UTC).timestamp()


def ago(ts: float | None, now: float) -> str:
    if not ts:
        return _("jamais")
    s = max(0, int(now - float(ts)))
    if s < 60:
        return _("à l'instant")
    if s < 3600:
        return _("il y a %(n)s min", n=s // 60)
    if s < 86400:
        return _("il y a %(n)s h", n=s // 3600)
    return _("il y a %(n)s j", n=s // 86400)


def parse_user_ids(text: str) -> list[int]:
    """Mentions et identifiants dans un texte libre (« @a <@123> 456 ») → ids uniques, dans l'ordre."""
    out: list[int] = []
    for m in re.finditer(r"<@!?(\d{15,21})>|\b(\d{15,21})\b", text or ""):
        uid = int(m.group(1) or m.group(2))
        if uid not in out:
            out.append(uid)
    return out
