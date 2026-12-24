"""Statistiques avancées de la communauté et pages par champion : agrégations PURES (aucun réseau, aucune base).

Entrée : des « lignes » (une par partie jouée par un membre visible, remakes exclus) fabriquées par ``build_rows`` à
partir des parties réduites (``lol_matches``) et, quand elles existent, des parties détaillées (``lol_match_full``).

Limites documentées (affichées sur les pages) :
- partie réduite (toujours stockée) : champion, poste, KDA, CS, dégâts, vision, durée, sorts d'invocateur, objets
  FINAUX (inventaire à la fin de la partie), premier sang, adversaire de couloir ;
- partie détaillée (stockée seulement pour les parties ouvertes sur le site) : runes, premier dragon / première tour
  (objectifs d'équipe). Les statistiques concernées ne portent que sur ces parties : le nombre de parties prises en
  compte est toujours affiché ;
- l'objet d'achat initial n'est pas conservé (la chronologie des achats n'est pas stockée) : on n'affiche que les
  objets de départ encore présents dans l'inventaire final ;
- aucun chargement Riot n'est déclenché : tout vient de la base.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from itertools import combinations
from typing import Any, Iterable

from . import fine as fine_mod
from .clock import TZ
from discordiabot.i18n import _, lazy_gettext

ROLES = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")
ROLE_FR = {"TOP": lazy_gettext("Haut"), "JUNGLE": "Jungle", "MIDDLE": lazy_gettext("Milieu"), "BOTTOM": lazy_gettext("Tireur"), "UTILITY": "Support"}
WEEKDAYS = (lazy_gettext("Lundi"), lazy_gettext("Mardi"), lazy_gettext("Mercredi"), lazy_gettext("Jeudi"), lazy_gettext("Vendredi"), lazy_gettext("Samedi"), lazy_gettext("Dimanche"))
DURATION_BUCKETS = (("< 20 min", 0, 20 * 60), ("20-30 min", 20 * 60, 30 * 60), ("30-40 min", 30 * 60, 40 * 60),
                    (lazy_gettext("40 min et +"), 40 * 60, 10 ** 9))
MIN_GAMES = 5          # minimum de parties pour un classement ou un champion « performant »
MIN_DUO = 3            # minimum de parties pour un duo
MIN_MATCHUP = 2        # minimum de parties pour une confrontation
MIN_DUEL = 3           # minimum de parties pour un duel direct ou une synergie (adversaires, coéquipiers)
#: bottes (repli quand Data Dragon n'est pas chargé) ; avec Data Dragon : tout objet construit à partir de 1001
BOOTS = frozenset({1001, 3005, 3006, 3009, 3010, 3013, 3020, 3047, 3111, 3117, 3158, 2422, 3170, 3171, 3172, 3173,
                   3174, 3175, 3176, 3177})
#: objets de départ connus (boucliers/lames de Doran, sombre sceau, couperet, lames de jungle…)
STARTERS = frozenset({1054, 1055, 1056, 1035, 1039, 1082, 1083, 1101, 1102, 1103, 1036, 1037, 1038, 3850, 3854,
                      3858, 3862, 3866, 3869, 3870, 3871, 3876, 3877})
CONSUMABLES = frozenset({2003, 2031, 2033, 2055, 2138, 2139, 2140, 2010, 2420, 2421, 2423, 2424})
TRINKETS = frozenset({3340, 3363, 3364})


def _i(v: Any) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def pct(wins: int, games: int) -> int | None:
    return round(100 * wins / games) if games else None


def kda_of(k: int, d: int, a: int) -> float:
    return round((k + a) / max(d, 1), 2)


# --- construction des lignes ----------------------------------------------------------------------------
def slim_full(data: dict[str, Any] | None, wanted: set[str]) -> dict[str, Any] | None:
    """Réduit une partie détaillée à ce qui sert aux statistiques (runes, poste individuel, objectifs d'équipe)."""
    if not data or not data.get("full"):
        return None
    info = data.get("info") or {}
    parts: dict[str, dict[str, Any]] = {}
    dur = _i(info.get("gameDuration"))
    dur = dur // 1000 if dur > 20_000 and not info.get("gameEndTimestamp") else dur
    for p in info.get("participants") or []:
        if p.get("puuid") in wanted:
            parts[p["puuid"]] = {"perks": p.get("perks"), "pos": p.get("individualPosition") or "",
                                 "ft": p.get("firstTowerKill"), "dm": _dmix(p),
                                 "fine": fine_mod.game_stats(p, dur / 60.0) if dur >= 300 else None}
    teams: dict[Any, dict[str, Any]] = {}
    for t in info.get("teams") or []:
        obj = t.get("objectives") if isinstance(t.get("objectives"), dict) else None
        if obj is not None:
            teams[t.get("teamId")] = {k: bool((obj.get(k) or {}).get("first")) for k in ("tower", "dragon", "champion")
                                      if k in obj}
    return {"parts": parts, "teams": teams, "ver": info.get("gameVersion") or ""}


def _dmix(p: dict[str, Any]) -> tuple[int, int, int] | None:
    """(physiques, magiques, purs) aux champions, ou None si la partie ne les contient pas (ancien format)."""
    keys = ("physicalDamageDealtToChampions", "magicDamageDealtToChampions", "trueDamageDealtToChampions")
    if not any(k in p for k in keys):
        return None
    out = tuple(max(_i(p.get(k)), 0) for k in keys)
    return out if sum(out) > 0 else None


def patch_short(version: Any) -> str:
    """« 16.24.123.4567 » → « 16.24 » ; '' si la version est absente ou illisible."""
    parts = str(version or "").split(".")
    return f"{int(parts[0])}.{int(parts[1])}" if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit() else ""


def _perks(raw: Any) -> tuple[int, int, int] | None:
    """(arbre principal, rune clé, arbre secondaire) ou None si les runes ne sont pas exploitables."""
    if not isinstance(raw, dict):
        return None
    p, s = raw.get("p"), raw.get("s")
    if not (isinstance(p, list) and len(p) >= 2 and isinstance(s, list) and s):
        return None
    tree, key, sub = _i(p[0]), _i(p[1]), _i(s[0])
    return (tree, key, sub) if tree and key and sub else None


def _perks_detail(raw: Any) -> tuple[int, int, tuple[int, ...]] | None:
    """(arbre principal, arbre secondaire, toutes les runes choisies) ou None."""
    if not isinstance(raw, dict):
        return None
    p = [_i(x) for x in (raw.get("p") or []) if _i(x)]
    s = [_i(x) for x in (raw.get("s") or []) if _i(x)]
    if len(p) < 2 or not s:
        return None
    runes = tuple(dict.fromkeys(p[1:] + s[1:]))
    return (p[0], s[0], runes) if runes else None


def build_rows(games: Iterable[dict[str, Any]], data_by_match: dict[str, dict[str, Any]],
               full_by_match: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Une ligne par partie de membre visible (remakes exclus). ``games`` : {"user_id","match_id","puuid","s"}."""
    full_by_match = full_by_match or {}
    rows: list[dict[str, Any]] = []
    for g in games:
        s = g["s"]
        if s.get("remake"):
            continue
        mid, puuid = g["match_id"], g.get("puuid")
        data = data_by_match.get(mid) or {}
        parts = (data.get("info") or {}).get("participants") or []
        me = next((p for p in parts if p.get("puuid") == puuid), {}) if puuid else {}
        full = full_by_match.get(mid)
        fp = (full or {}).get("parts", {}).get(puuid) or {}
        role = me.get("teamPosition") or fp.get("pos") or me.get("individualPosition") or ""
        role = role if role in ROLES else ""
        team = s.get("team_id")
        opp = None
        if role:
            o = next((p for p in parts if p.get("teamId") != team and p.get("teamPosition") == role), None)
            if o and o.get("championId"):
                opp = (str(o.get("championId")), o.get("championName") or "?")
        minutes = max((s.get("duration") or 0) / 60.0, 1 / 60)
        allies = tuple((str(a.get("championId")), a.get("championName") or "?") for a in parts
                       if a.get("teamId") == team and a.get("puuid") != puuid and a.get("championId"))
        fb = None
        if any(p.get("firstBloodKill") for p in parts):
            fb = any(p.get("firstBloodKill") for p in parts if p.get("teamId") == team)
        ft = fd = None
        ft_team = ((full or {}).get("teams") or {}).get(team) or {}
        if "tower" in ft_team:
            ft = ft_team["tower"]
        if "dragon" in ft_team:
            fd = ft_team["dragon"]
        items = [x for x in (_i(me.get(f"item{i}")) for i in range(6)) if x]
        dmg = _i(me.get("totalDamageDealtToChampions"))
        team_dmg = sum(_i(p.get("totalDamageDealtToChampions")) for p in parts if p.get("teamId") == team)
        pidx = next((i for i, p in enumerate(parts) if puuid and p.get("puuid") == puuid), None)
        ts = s.get("end_ts") or 0
        local = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(TZ) if ts else None
        rows.append({
            "uid": str(g["user_id"]), "acct": puuid, "mid": mid, "key": str(s.get("champion_id") or s.get("champion")),
            "champion": s.get("champion") or "?", "champion_id": s.get("champion_id"), "role": role,
            "win": bool(s.get("win")), "k": s["kills"], "d": s["deaths"], "a": s["assists"],
            "cs_min": float(s.get("cs_per_min") or 0), "dmg_min": (s.get("damage") or 0) / minutes,
            "vision": s.get("vision") or 0, "vision_min": (s.get("vision") or 0) / minutes,
            "kp": s.get("kill_participation") or 0, "duration": s.get("duration") or 0,
            "penta": s.get("pentakills") or 0, "quadra": _i(me.get("quadraKills")), "team": team,
            "queue": s.get("queue") or _("Partie"), "queue_id": s.get("queue_id"), "end_ts": ts,
            "hour": local.hour if local else None, "weekday": local.weekday() if local else None,
            "items": items, "spells": tuple(sorted(x for x in (_i(me.get("summoner1Id")), _i(me.get("summoner2Id"))) if x)),
            "trinket": _i(me.get("item6")), "perks": _perks(fp.get("perks")),
            "perks_detail": _perks_detail(fp.get("perks")), "full": bool(full), "fine": fp.get("fine"), "opp": opp, "allies": allies,
            "first_blood": fb, "first_tower": ft, "first_dragon": fd,
            "gold_min": _i(me.get("goldEarned")) / minutes if me.get("goldEarned") is not None else None,
            "damage": dmg, "dmg_share": (dmg / team_dmg) if team_dmg > 0 and me else None,
            "pid": (_i(me.get("participantId")) or pidx + 1) if pidx is not None else None,
            "dmix": fp.get("dm"),
            "version": patch_short((data.get("info") or {}).get("gameVersion") or (full or {}).get("ver"))})
    return rows


# --- agrégats de base ---------------------------------------------------------------------------------------
def summary(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    rs = list(rows)
    n = len(rs)
    wins = sum(1 for r in rs if r["win"])
    k, d, a = (sum(r[x] for r in rs) for x in ("k", "d", "a"))

    def avg(key: str, nd: int = 1):
        return round(sum(r[key] for r in rs) / n, nd) if n else None
    return {"games": n, "wins": wins, "losses": n - wins, "winrate": pct(wins, n),
            "kda": kda_of(k, d, a) if n else None, "avg_k": avg("k"), "avg_d": avg("d"), "avg_a": avg("a"),
            "kills": k, "deaths": d, "assists": a, "cs_min": avg("cs_min"), "dmg_min": avg("dmg_min", 0),
            "vision": avg("vision"), "vision_min": avg("vision_min", 2), "kp": avg("kp", 0),
            "duration": avg("duration", 0), "penta": sum(r["penta"] for r in rs), "quadra": sum(r["quadra"] for r in rs)}


def group(rows: Iterable[dict[str, Any]], keyf) -> dict[Any, list[dict[str, Any]]]:
    out: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        k = keyf(r)
        if k is not None and k != "":
            out[k].append(r)
    return out


def wl(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    rs = list(rows)
    w = sum(1 for r in rs if r["win"])
    return {"games": len(rs), "wins": w, "winrate": pct(w, len(rs))}


def by_role(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    g = group(rows, lambda r: r["role"])
    return [{"role": k, "label": ROLE_FR[k], **summary(g[k])} for k in ROLES if k in g]


def by_queue(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    g = group(rows, lambda r: r["queue"])
    out = [{"label": k, **wl(v)} for k, v in g.items()]
    return sorted(out, key=lambda x: (-x["games"], x["label"]))


def by_hour(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """24 entrées (0 à 23 h, fuseau de l'instance), parties à zéro incluses."""
    g = group(rows, lambda r: r["hour"])
    return [{"hour": h, **wl(g.get(h, []))} for h in range(24)]


def by_weekday(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    g = group(rows, lambda r: r["weekday"])
    return [{"day": d, "label": WEEKDAYS[d], **wl(g.get(d, []))} for d in range(7)]


def heatmap(rows: Iterable[dict[str, Any]]) -> list[list[dict[str, int]]]:
    """7 lignes (lundi→dimanche) × 24 colonnes : {"games","wins"}."""
    m = [[{"games": 0, "wins": 0} for _ in range(24)] for _ in range(7)]
    for r in rows:
        if r["hour"] is None or r["weekday"] is None:
            continue
        c = m[r["weekday"]][r["hour"]]
        c["games"] += 1
        c["wins"] += 1 if r["win"] else 0
    return m


def by_duration(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    rs = list(rows)
    return [{"label": label, **wl(r for r in rs if lo <= r["duration"] < hi)} for label, lo, hi in DURATION_BUCKETS]


def objectives_impact(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Winrate selon que l'équipe a pris le premier sang / la première tour / le premier dragon.

    ``known`` = parties où l'information est disponible (le premier sang vient des parties réduites, les deux autres
    seulement des parties détaillées)."""
    rs = list(rows)
    out = []
    for key, label in (("first_blood", _("Premier sang")), ("first_tower", _("Première tour")),
                       ("first_dragon", _("Premier dragon"))):
        known = [r for r in rs if r[key] is not None]
        out.append({"key": key, "label": label, "known": len(known), "with": wl(r for r in known if r[key]),
                    "without": wl(r for r in known if not r[key])})
    return out


def duos(rows: Iterable[dict[str, Any]], min_games: int = MIN_DUO) -> list[dict[str, Any]]:
    """Paires de membres dans la même équipe : parties ensemble et winrate (``uids`` triés, déduit par membre)."""
    by_team: dict[tuple[str, Any], dict[str, dict[str, Any]]] = defaultdict(dict)
    for r in rows:
        by_team[(r["mid"], r["team"])].setdefault(r["uid"], r)
    pairs: dict[tuple[str, str], list[bool]] = defaultdict(list)
    for members in by_team.values():
        if len(members) < 2:
            continue
        win = any(r["win"] for r in members.values())
        for a, b in combinations(sorted(members), 2):
            pairs[(a, b)].append(win)
    out = [{"uids": k, "games": len(v), "wins": sum(v), "winrate": pct(sum(v), len(v))}
           for k, v in pairs.items() if len(v) >= min_games]
    out.sort(key=lambda d: (-(d["winrate"] or 0), -d["games"], d["uids"]))
    return out


def player_aggregates(rows: Iterable[dict[str, Any]], min_games: int = MIN_GAMES) -> list[dict[str, Any]]:
    return [{"uid": uid, **summary(rs)} for uid, rs in group(rows, lambda r: r["uid"]).items() if len(rs) >= min_games]


def rankings(rows: Iterable[dict[str, Any]], min_games: int = MIN_GAMES, top: int = 5) -> dict[str, list[dict[str, Any]]]:
    """Classements par joueur (minimum de parties) : KDA moyen, kills, CS/min, vision moyenne, pentakills."""
    agg = player_aggregates(rows, min_games)

    def best(key, positive=False):
        lst = [a for a in agg if a[key] is not None and (a[key] > 0 or not positive)]
        return sorted(lst, key=lambda a: (-a[key], -a["games"], a["uid"]))[:top]
    return {"kda": best("kda"), "kills": best("kills", True), "cs_min": best("cs_min"),
            "vision": best("vision"), "penta": best("penta", True)}


def by_champion(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for key, rs in group(rows, lambda r: r["key"]).items():
        out.append({"key": key, "champion": rs[0]["champion"], "champion_id": rs[0]["champion_id"], **summary(rs)})
    out.sort(key=lambda c: (-c["games"], -(c["winrate"] or 0), c["champion"].lower()))
    return out


def champion_performance(rows: Iterable[dict[str, Any]], min_games: int = MIN_GAMES, top: int = 5) -> dict[str, list]:
    """Champions les plus / moins performants (winrate, minimum de parties) ; jamais le même dans les deux listes."""
    champs = [c for c in by_champion(rows) if c["games"] >= min_games]
    best = sorted((c for c in champs if c["winrate"] >= 50), key=lambda c: (-c["winrate"], -c["games"], c["champion"]))
    worst = sorted((c for c in champs if c["winrate"] < 50), key=lambda c: (c["winrate"], -c["games"], c["champion"]))
    return {"best": best[:top], "worst": worst[:top]}


# --- page champion -------------------------------------------------------------------------------------------
def weekly(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Winrate par semaine (lundi de la semaine, fuseau de l'instance), ordre chronologique."""
    g: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if not r["end_ts"]:
            continue
        d = datetime.fromtimestamp(r["end_ts"], tz=timezone.utc).astimezone(TZ).date()
        monday = d.fromordinal(d.toordinal() - d.weekday())
        g[monday.isoformat()].append(r)
    return [{"week": k, **wl(v)} for k, v in sorted(g.items())]


def _is_boot(iid: int, boots: frozenset | set | None) -> bool:
    return iid in (boots if boots is not None else BOOTS)


def builds(rows: Iterable[dict[str, Any]], boots: set[int] | frozenset[int] | None = None,
           completed: Any = None, min_games: int = 2) -> dict[str, Any]:
    """Objets les plus joués, regroupés par rôle : bottes, objets de départ conservés, objets principaux et
    combinaisons (3 objets, 5 objets) non ordonnées.

    ``completed(iid) -> bool`` (optionnel) retient les objets terminés ; sans lui tout objet hors bottes, consommables
    et trinkets est retenu. Basé sur l'inventaire FINAL : l'ordre d'achat n'est pas connu."""
    rs = [r for r in rows if r["items"]]
    n = len(rs)
    boot_c: dict[int, list[bool]] = defaultdict(list)
    start_c: dict[int, list[bool]] = defaultdict(list)
    item_c: dict[int, list[bool]] = defaultdict(list)
    combo3: dict[tuple, list[bool]] = defaultdict(list)
    combo5: dict[tuple, list[bool]] = defaultdict(list)
    for r in rs:
        core = []
        for iid in set(r["items"]):
            if _is_boot(iid, boots):
                boot_c[iid].append(r["win"])
            elif iid in STARTERS:
                start_c[iid].append(r["win"])
            elif iid in CONSUMABLES or iid in TRINKETS:
                continue
            elif completed is None or completed(iid):
                core.append(iid)
                item_c[iid].append(r["win"])
        core.sort()
        if len(core) >= 3:
            for combo in combinations(core, 3):
                combo3[combo].append(r["win"])
        if len(core) >= 5:
            combo5[tuple(core[:5])].append(r["win"])

    def fmt(c: dict, size: int = 1, floor: int = 1) -> list[dict[str, Any]]:
        out = [{"ids": (k,) if size == 1 else k, "games": len(v), "wins": sum(v), "winrate": pct(sum(v), len(v)),
                "pick": pct(len(v), n)} for k, v in c.items() if len(v) >= floor]
        out.sort(key=lambda x: (-x["games"], -(x["winrate"] or 0), x["ids"]))
        return out
    # combinaisons de 3 : on garde les plus fréquentes sans doublons de sous-ensembles trop proches
    c3 = fmt(combo3, 3, min_games)[:5]
    return {"games": n, "boots": fmt(boot_c)[:3], "starters": fmt(start_c)[:3], "items": fmt(item_c)[:8],
            "combos3": c3, "combos5": fmt(combo5, 5, min_games)[:3]}


def runes(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Runes clés, arbres principaux et secondaires, avec winrate. ``games`` = parties avec runes connues."""
    rows = list(rows)
    rs = [r for r in rows if r["perks"]]
    total = len(rows)

    def agg(keyf):
        g = group(rs, keyf)
        out = [{"id": k, **wl(v)} for k, v in g.items()]
        out.sort(key=lambda x: (-x["games"], -(x["winrate"] or 0), x["id"] if isinstance(x["id"], int) else 0))
        return out
    keys = agg(lambda r: r["perks"][1])
    for k in keys:
        k["tree"] = next(r["perks"][0] for r in rs if r["perks"][1] == k["id"])
    pairs = agg(lambda r: (r["perks"][1], r["perks"][2]))
    return {"games": len(rs), "of": total, "keystones": keys[:6], "primary": agg(lambda r: r["perks"][0])[:5],
            "secondary": agg(lambda r: r["perks"][2])[:5], "pairs": pairs[:5]}


def spells(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    g = group(rows, lambda r: r["spells"] if len(r["spells"]) == 2 else None)
    out = [{"ids": k, **wl(v)} for k, v in g.items()]
    out.sort(key=lambda x: (-x["games"], -(x["winrate"] or 0), x["ids"]))
    return out[:5]


def matchups(rows: Iterable[dict[str, Any]], min_games: int = MIN_MATCHUP) -> list[dict[str, Any]]:
    """Winrate contre les champions adverses du même poste (poste connu seulement), minimum de parties."""
    g = group(rows, lambda r: r["opp"])
    out = [{"key": k[0], "champion": k[1], **wl(v)} for k, v in g.items() if len(v) >= min_games]
    out.sort(key=lambda x: (-x["games"], -(x["winrate"] or 0), x["champion"]))
    return out


def _ranked_split(items: list[dict[str, Any]], top: int) -> dict[str, list[dict[str, Any]]]:
    """Meilleurs (winrate > 50 %) et pires (winrate < 50 %) : jamais le même élément des deux côtés."""
    best = sorted((x for x in items if x["winrate"] > 50), key=lambda x: (-x["winrate"], -x["games"], x["champion"]))
    worst = sorted((x for x in items if x["winrate"] < 50), key=lambda x: (x["winrate"], -x["games"], x["champion"]))
    return {"best": best[:top], "worst": worst[:top]}


def duels_synergies(rows: Iterable[dict[str, Any]], min_games: int = MIN_DUEL, top: int = 3) -> dict[str, Any]:
    """Duels et synergies d'un champion ou d'un joueur (``rows`` déjà filtrées), depuis la base de la communauté.

    ``opponents`` : adversaires DIRECTS (même poste, champion d'en face), ``mates`` : champions alliés de la même équipe ;
    chacun avec ``best`` / ``worst`` (au moins ``min_games`` parties, winrate de nos parties contre / avec ce champion).
    ``opp_known`` / ``mate_known`` : parties où l'information existe (poste connu, partie complète)."""
    rs = list(rows)
    opp = group(rs, lambda r: r["opp"])
    opponents = [{"key": k[0], "champion": k[1], **wl(v)} for k, v in opp.items() if len(v) >= min_games]
    mates_g: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rs:
        for key, name in dict.fromkeys(r.get("allies") or ()):
            mates_g[(key, name)].append(r)
    mates = [{"key": k[0], "champion": k[1], **wl(v)} for k, v in mates_g.items() if len(v) >= min_games]
    return {"min": min_games, "opp_known": sum(1 for r in rs if r["opp"]), "mate_known": sum(1 for r in rs if r.get("allies")),
            "opponents": _ranked_split(opponents, top), "mates": _ranked_split(mates, top)}


def partners(rows: Iterable[dict[str, Any]], all_rows: Iterable[dict[str, Any]], min_games: int = MIN_DUO) -> list[dict[str, Any]]:
    """Coéquipiers MEMBRES d'un joueur : pour chaque autre membre vu dans la même équipe (``all_rows`` = toute la
    communauté), parties ensemble et victoires ; au moins ``min_games`` parties ensemble. Triés par winrate."""
    mine = {(r["mid"], r["team"]): r for r in rows}
    if not mine:
        return []
    uid = next(iter(mine.values()))["uid"]
    together: dict[str, list[bool]] = defaultdict(list)
    seen: set[tuple[str, Any, str]] = set()
    for r in all_rows:
        k = (r["mid"], r["team"])
        if r["uid"] != uid and k in mine and (k[0], k[1], r["uid"]) not in seen:
            seen.add((k[0], k[1], r["uid"]))
            together[r["uid"]].append(bool(mine[k]["win"]))
    out = [{"uid": u, **{"games": len(v), "wins": sum(v), "winrate": pct(sum(v), len(v))}}
           for u, v in together.items() if len(v) >= min_games]
    out.sort(key=lambda d: (-(d["winrate"] or 0), -d["games"], d["uid"]))
    return out


def champion_players(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Membres jouant le champion ; ``best`` marque le meilleur (winrate, puis KDA, avec au moins 2 parties si possible)."""
    out = [{"uid": uid, **summary(rs)} for uid, rs in group(rows, lambda r: r["uid"]).items()]
    out.sort(key=lambda p: (-p["games"], -(p["winrate"] or 0), p["uid"]))
    pool = [p for p in out if p["games"] >= 2] or out
    for p in out:
        p["best"] = False
    if pool:
        max(pool, key=lambda p: (p["winrate"] or 0, p["kda"] or 0, p["games"]))["best"] = True
    return out


# --- fiche joueur : analyse ---------------------------------------------------------------------------------
METRICS = (("kda", "KDA", False), ("cs_min", "CS/min", False), ("dmg_min", lazy_gettext("Dégâts/min"), False),
           ("vision_min", "Vision/min", False), ("kp", lazy_gettext("Participation aux kills"), False),
           ("d", lazy_gettext("Morts par partie"), True))
THRESHOLD = 10  # écart (en %) à partir duquel on parle de force ou de faiblesse
ADVICE = {
    "kda": lazy_gettext("Jouer un peu plus prudemment : chaque mort évitée améliore directement le KDA."),
    "cs_min": lazy_gettext("Travailler les sbires : viser quelques sbires de plus par minute, surtout avant 15 minutes."),
    "dmg_min": lazy_gettext("Chercher plus de combats utiles : rester en vie dans les combats d'équipe augmente les dégâts."),
    "vision_min": lazy_gettext("Placer et acheter davantage de balises de contrôle, et nettoyer celles de l'adversaire."),
    "kp": lazy_gettext("Rejoindre davantage les combats de son équipe et suivre les objectifs."),
    "d": lazy_gettext("Réduire les morts évitables : surveiller la minicarte et reculer quand les adversaires manquent à l'écran."),
}


def _metric(r: dict[str, Any], key: str) -> float:
    if key == "kda":
        return (r["k"] + r["a"]) / max(r["d"], 1)
    return float(r[key])


def role_baselines(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Moyenne communautaire de chaque indicateur, par poste ('' = tous postes confondus)."""
    rs = list(rows)
    out: dict[str, dict[str, float]] = {}
    for role, sub in [("", rs)] + [(k, v) for k, v in group(rs, lambda r: r["role"]).items()]:
        out[role] = {key: sum(_metric(r, key) for r in sub) / len(sub) for key, _l, _inv in METRICS} if sub else {}
    return out


def compare(player_rows: list[dict[str, Any]], community_rows: list[dict[str, Any]],
            min_games: int = MIN_GAMES) -> list[dict[str, Any]]:
    """Moyennes du joueur comparées à celles de la communauté, à postes joués équivalents (écart en %)."""
    if len(player_rows) < min_games or not community_rows:
        return []
    base = role_baselines(community_rows)
    out = []
    for key, label, inverse in METRICS:
        mine = sum(_metric(r, key) for r in player_rows) / len(player_rows)
        exp = sum((base.get(r["role"]) or base[""])[key] for r in player_rows) / len(player_rows)
        if exp <= 0:
            continue
        diff = round(100 * (mine - exp) / exp)
        good = -diff if inverse else diff
        out.append({"key": key, "label": label, "mine": round(mine, 2), "community": round(exp, 2), "diff": diff,
                    "verdict": "force" if good >= THRESHOLD else ("faiblesse" if good <= -THRESHOLD else "neutre")})
    return out


def recommendations(comparison: list[dict[str, Any]]) -> list[str]:
    weak = sorted((c for c in comparison if c["verdict"] == "faiblesse"),
                  key=lambda c: -abs(c["diff"]))[:3]
    if not comparison:
        return []
    if not weak:
        return [_("Aucun point faible marqué : continuer sur cette lancée.")]
    return [ADVICE[c["key"]] for c in weak]


def evolution(rows: Iterable[dict[str, Any]], n: int = 30, window: int = 10) -> list[dict[str, Any]]:
    """n dernières parties (ancienne → récente) : KDA de la partie et winrate glissant sur ``window`` parties."""
    last = sorted(rows, key=lambda r: (r["end_ts"], r["mid"]))[-n:]
    out = []
    for i, r in enumerate(last):
        w = last[max(0, i - window + 1):i + 1]
        out.append({"kda": round((r["k"] + r["a"]) / max(r["d"], 1), 2), "win": r["win"],
                    "winrate": round(100 * sum(1 for x in w if x["win"]) / len(w)), "mid": r["mid"]})
    return out


def player_report(player_rows: list[dict[str, Any]], community_rows: list[dict[str, Any]]) -> dict[str, Any]:
    comp = compare(player_rows, community_rows)
    return {"summary": summary(player_rows), "roles": by_role(player_rows), "champions": by_champion(player_rows),
            "hours": by_hour(player_rows), "evolution": evolution(player_rows), "compare": comp,
            "advice": recommendations(comp), "enough": len(player_rows) >= MIN_GAMES}


def build_lane_rows(puuid: str, matches: Iterable[dict[str, Any]], timelines: dict[str, dict[str, Any]],
                    n: int = 20) -> list[dict[str, Any]]:
    """Lignes de phase de lane (voir ``lane.py``) pour les ``n`` dernières parties de ``puuid``, de la plus récente à
    la plus ancienne. ``matches`` : parties brutes en cache ; ``timelines`` : chronologies compactées par match_id
    (une partie sans chronologie donne une ligne à valeurs None, jamais d'appel réseau)."""
    from . import lane  # import tardif : lane.py ne dépend de rien d'autre
    ordered = sorted((m for m in matches if m), key=lambda m: _i((m.get("info") or {}).get("gameEndTimestamp")),
                     reverse=True)
    out = []
    for m in ordered[:max(0, int(n))]:
        mid = (m.get("metadata") or {}).get("matchId") or ""
        out.append(lane.lane_row(m, timelines.get(mid), puuid))
    return out
