"""Analyse communautaire d'une fiche champion (fonctions PURES : ni réseau, ni base, ni Riot).

Entrée : les lignes d'``analytics.build_rows`` déjà filtrées sur un champion et limitées aux membres VISIBLES (jamais de
membre ni de compte masqué : ils n'entrent pas dans ``rows``), éventuellement des chronologies compactées déjà en cache.
Sortie : des dictionnaires sérialisables, sans puuid ni identifiant Discord (les parties se retrouvent par ``mid``).

Règles d'honnêteté communes :
- l'effectif est toujours rendu (``games``) ; ``low`` vaut vrai sous ``LOW`` parties (avertissement d'échantillon faible) ;
- une affirmation rédigée (``takeaways``) exige ``CLAIM`` parties et n'emploie que le vocabulaire « corrélé » ;
- une donnée absente n'est jamais remplacée par un zéro : les moyennes ne portent que sur les parties qui la contiennent.
"""
from __future__ import annotations

from collections import defaultdict
from statistics import median
from typing import Any, Callable, Iterable

from . import analytics as an, fine, lane
from discordiabot.i18n import _, lazy_gettext, localize_number

LOW = 10        # sous ce nombre de parties : « échantillon faible »
CLAIM = 5       # minimum de parties pour une affirmation rédigée
MIN_FINE = 5    # minimum de parties à format v4 pour une moyenne de statistique fine
DURATION_STEPS = (("0-20 min", 0, 20), ("20-25 min", 20, 25), ("25-30 min", 25, 30), ("30-35 min", 30, 35),
                  ("35-40 min", 35, 40), (lazy_gettext("40 min et +"), 40, 10 ** 6))
DAMAGE_KINDS = (("phys", lazy_gettext("Physiques")), ("magic", lazy_gettext("Magiques")), ("true", lazy_gettext("Purs")))
LEAD_EDGE = 300  # écart d'or à 15 min (contre l'adversaire direct) à partir duquel on parle d'avance ou de retard
COMPLETE_COST = 2000  # coût total à partir duquel un objet compte comme « complet » (hors bottes)
PATCH_MAX = 14


def _pct(wins: int, games: int) -> int | None:
    return round(100 * wins / games) if games else None


def _avg(values: Iterable[float | None], nd: int = 1) -> float | None:
    vals = [float(v) for v in values if v is not None]
    return round(sum(vals) / len(vals), nd) if vals else None


def _wl(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    rs = list(rows)
    w = sum(1 for r in rs if r["win"])
    return {"games": len(rs), "wins": w, "winrate": _pct(w, len(rs)), "low": len(rs) < LOW}


# --- poste ---------------------------------------------------------------------------------------------------
def role_performance(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Par poste : parties, winrate, KDA, CS/min, dégâts/min, or/min, vision/min, participation. Postes inconnus ignorés."""
    rs = list(rows)
    known = [r for r in rs if r["role"]]
    out = []
    for role in an.ROLES:
        sub = [r for r in known if r["role"] == role]
        if not sub:
            continue
        s = an.summary(sub)
        out.append({"role": role, "label": an.ROLE_FR[role], "games": s["games"], "wins": s["wins"],
                    "winrate": s["winrate"], "kda": s["kda"], "cs_min": s["cs_min"], "dmg_min": s["dmg_min"],
                    "vision_min": s["vision_min"], "gold_min": _avg((r.get("gold_min") for r in sub), 0),
                    "share": _pct(len(sub), len(known)), "low": len(sub) < LOW})
    out.sort(key=lambda x: (-x["games"], x["role"]))
    return out


# --- durée ---------------------------------------------------------------------------------------------------
def duration_curve(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Winrate par tranche de durée (0-20, 20-25, 25-30, 30-35, 35-40, 40+ min), effectifs inclus ; tranches vides conservées."""
    rs = list(rows)
    out = []
    for label, lo, hi in DURATION_STEPS:
        sub = [r for r in rs if lo * 60 <= (r.get("duration") or 0) < hi * 60]
        out.append({"label": label, "lo": lo, "hi": hi, **_wl(sub)})
    return out


# --- dégâts, or, participation ---------------------------------------------------------------------------------
def damage_mix(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Composition des dégâts aux champions (physiques / magiques / purs) sur les parties où elle est connue.

    Les parts sont des entiers qui totalisent exactement 100 (méthode du plus grand reste). ``games`` = parties prises
    en compte, ``of`` = parties du champion (la composition n'existe que pour les parties au détail complet)."""
    rs = list(rows)
    mixes = [r["dmix"] for r in rs if r.get("dmix")]
    tot = [sum(m[i] for m in mixes) for i in range(3)]
    grand = sum(tot)
    shares = [0, 0, 0]
    if grand > 0:
        raw = [100 * t / grand for t in tot]
        shares = [int(x) for x in raw]
        for i in sorted(range(3), key=lambda i: -(raw[i] - shares[i]))[:100 - sum(shares)]:
            shares[i] += 1
    return {"games": len(mixes), "of": len(rs), "low": len(mixes) < LOW, "known": bool(mixes),
            "parts": [{"key": k, "label": lab, "pct": shares[i], "total": tot[i]} for i, (k, lab) in enumerate(DAMAGE_KINDS)],
            "dominant": DAMAGE_KINDS[max(range(3), key=lambda i: tot[i])][1] if grand > 0 else ""}


def averages(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Dégâts/min, or/min, part de dégâts d'équipe (%), participation aux kills (%), avec les effectifs de chaque mesure."""
    rs = list(rows)
    shares = [r["dmg_share"] for r in rs if r.get("dmg_share") is not None]
    gold = [r["gold_min"] for r in rs if r.get("gold_min") is not None]
    return {"games": len(rs), "low": len(rs) < LOW,
            "dmg_min": _avg((r["dmg_min"] for r in rs), 0), "gold_min": _avg(gold, 0), "gold_n": len(gold),
            "dmg_share": round(100 * sum(shares) / len(shares)) if shares else None, "share_n": len(shares),
            "kp": _avg((r["kp"] for r in rs), 0)}


# --- sorts d'invocateur --------------------------------------------------------------------------------------
def single_spells(rows: Iterable[dict[str, Any]], top: int = 6) -> list[dict[str, Any]]:
    """Sorts d'invocateur pris UN PAR UN (chaque partie compte pour ses deux sorts) : parties, taux et winrate."""
    rs = [r for r in rows if len(r.get("spells") or ()) == 2]
    by: dict[int, list[bool]] = defaultdict(list)
    for r in rs:
        for sid in r["spells"]:
            by[sid].append(bool(r["win"]))
    out = [{"id": sid, "games": len(v), "wins": sum(v), "winrate": _pct(sum(v), len(v)),
            "pick": _pct(len(v), len(rs)), "low": len(v) < LOW} for sid, v in by.items()]
    out.sort(key=lambda x: (-x["games"], -(x["winrate"] or 0), x["id"]))
    return out[:top]


# --- duels et synergies --------------------------------------------------------------------------------------
DUEL_SORTS = {"winrate": "Winrate", "parties": lazy_gettext("Parties"), "nom": lazy_gettext("Nom")}


def duel_table(rows: Iterable[dict[str, Any]], min_games: int = an.MIN_DUEL, sort: str = "winrate") -> dict[str, Any]:
    """Tous les adversaires directs et alliés vus au moins ``min_games`` fois, triés (winrate, parties ou nom).

    Un élément = {key, champion, games, wins, winrate, low} ; ``opp_known`` / ``mate_known`` = parties où l'information existe."""
    rs = list(rows)
    opp: dict[tuple[str, str], list[bool]] = defaultdict(list)
    mate: dict[tuple[str, str], list[bool]] = defaultdict(list)
    for r in rs:
        if r.get("opp"):
            opp[r["opp"]].append(bool(r["win"]))
        for ally in dict.fromkeys(r.get("allies") or ()):
            mate[ally].append(bool(r["win"]))
    sort = sort if sort in DUEL_SORTS else "winrate"
    keyf: dict[str, Callable[[dict[str, Any]], Any]] = {
        "winrate": lambda x: (-x["winrate"], -x["games"], x["champion"].lower()),
        "parties": lambda x: (-x["games"], -x["winrate"], x["champion"].lower()),
        "nom": lambda x: (x["champion"].lower(), -x["games"])}

    def build(src: dict[tuple[str, str], list[bool]]) -> list[dict[str, Any]]:
        items = [{"key": k[0], "champion": k[1], "games": len(v), "wins": sum(v), "winrate": _pct(sum(v), len(v)),
                  "low": len(v) < LOW} for k, v in src.items() if len(v) >= min_games]
        return sorted(items, key=keyf[sort])[:12]
    return {"min": min_games, "sort": sort, "sorts": DUEL_SORTS, "opponents": build(opp), "mates": build(mate),
            "opp_known": sum(1 for r in rs if r.get("opp")), "mate_known": sum(1 for r in rs if r.get("allies"))}


# --- évolution par patch -------------------------------------------------------------------------------------
def _vkey(patch: str) -> tuple[int, int]:
    a, _, b = patch.partition(".")
    return (int(a), int(b)) if a.isdigit() and b.isdigit() else (0, 0)


def estimate_patch(end_ts: float, windows: list[tuple[float, str]]) -> str:
    """Patch estimé d'après la date de fin de partie : dernière détection de patch antérieure (``windows`` trié par date,
    couples (date de détection, patch)). '' avant la première détection connue. Approximatif : toujours signalé comme tel."""
    best = ""
    for ts, patch in windows:
        if ts <= end_ts:
            best = patch
        else:
            break
    return best


def patch_evolution(rows: Iterable[dict[str, Any]], windows: list[tuple[float, str]] | None = None) -> dict[str, Any]:
    """Winrate et effectif par patch (« 16.24 »). La version exacte vient de ``gameVersion`` ; à défaut, le patch est
    ESTIMÉ avec les dates de détection des patchs (``est`` compte ces parties-là). Parties sans patch : ``unknown``."""
    rs = list(rows)
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    est: dict[str, int] = defaultdict(int)
    unknown = 0
    for r in rs:
        patch = r.get("version") or ""
        guessed = False
        if not patch and windows and r.get("end_ts"):
            patch, guessed = estimate_patch(r["end_ts"], sorted(windows)), True
        if not patch:
            unknown += 1
            continue
        groups[patch].append(r)
        est[patch] += int(guessed)
    pts = [{"patch": p, **_wl(v), "est": est[p]} for p, v in groups.items()]
    pts.sort(key=lambda x: _vkey(x["patch"]))
    return {"points": pts[-PATCH_MAX:], "unknown": unknown, "est": sum(est.values()), "games": len(rs) - unknown}


def changes_for(champion_key: str, summaries: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Modifications d'un champion par patch, depuis des résumés de patch (``news.build_summary`` : ``new`` = version
    d'arrivée, ``champions`` = {new, changed}). Le plus récent d'abord ; une même version n'apparaît qu'une fois."""
    seen: dict[str, dict[str, Any]] = {}
    for sm in summaries:
        patch = an.patch_short((sm or {}).get("new"))
        if not patch or patch in seen:
            continue
        ch = (sm.get("champions") or {})
        hit = next((c for c in ch.get("changed") or [] if str(c.get("key")) == str(champion_key)), None)
        if hit:
            seen[patch] = {"patch": patch, "new": False, "lines": [*(hit.get("stats") or []), *(hit.get("spells") or [])]}
    return sorted(seen.values(), key=lambda x: _vkey(x["patch"]), reverse=True)


def snapshot_summaries(snaps: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Résumés (``build_summary`` réduit aux champions) entre versions consécutives de snapshots déjà en cache disque."""
    from . import news
    versions = sorted(snaps, key=lambda v: news.version_tuple(v) or (0,))
    out = []
    for old, new in zip(versions, versions[1:]):
        out.append({"old": old, "new": new, "champions": news.diff_champions(snaps[old], snaps[new])})
    return out


# --- statistiques fines ---------------------------------------------------------------------------------------
FINE_KEYS = ("soloKills", "skillshotsDodged", "maxCsAdvantageOnLaneOpponent", "visionScoreAdvantageLaneOpponent",
             "controlWardsPlaced", "wardTakedowns", "turretPlatesTaken", "epicMonsterSteals", "enemyChampionImmobilizations",
             "saveAllyFromDeath", "takedownsFirstXMinutes", "dead_pct")


def fine_means(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Moyennes par partie des statistiques fines sur les parties à format v4 (``fine`` renseigné). Sous ``MIN_FINE``
    parties : ``enough`` faux et aucune moyenne (l'effectif est quand même rendu)."""
    rs = [r for r in rows if r.get("fine")]
    n = len(rs)
    out: dict[str, Any] = {"games": n, "enough": n >= MIN_FINE, "low": n < LOW, "min": MIN_FINE, "items": []}
    if n < MIN_FINE:
        return out
    for key in FINE_KEYS:
        vals = [r["fine"].get(key) for r in rs if r["fine"].get(key) is not None]
        if not vals:
            continue
        spec = fine.BY_KEY[key]
        mean = sum(vals) / len(vals)
        item = {"key": key, "label": spec.label, "mean": mean, "txt": fine._avg_txt(key, mean), "n": len(vals)}
        if key == "epicMonsterSteals":
            item["total"] = int(round(sum(vals)))
            item["games_with"] = sum(1 for v in vals if v >= 1)
        out["items"].append(item)
    return out


def records(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Meilleure partie du champion par KDA, kills et dégâts. Un enregistrement porte ``mid`` et ``uid`` (jamais de puuid)."""
    rs = [r for r in rows if r.get("mid")]
    if not rs:
        return []
    specs = (("kda", _("Meilleur KDA"), lambda r: ((r["k"] + r["a"]) / max(r["d"], 1), r["k"], r["end_ts"] or 0),
              lambda r: f"{r['k']} / {r['d']} / {r['a']}"),
             ("kills", _("Plus de kills"), lambda r: (r["k"], (r["k"] + r["a"]) / max(r["d"], 1), r["end_ts"] or 0),
              lambda r: f"{r['k']} kills"),
             ("damage", _("Plus de dégâts aux champions"), lambda r: (r.get("damage") or 0, r["end_ts"] or 0),
              lambda r: localize_number(f"{r['damage']:,}", space=" ") + _(" dégâts")))
    out = []
    for key, title, score, label in specs:
        pool = [r for r in rs if key != "damage" or r.get("damage")]
        if not pool:
            continue
        best = max(pool, key=score)
        out.append({"key": key, "title": title, "value": label(best), "mid": best["mid"], "uid": best["uid"],
                    "win": best["win"], "kda": an.kda_of(best["k"], best["d"], best["a"]),
                    "k": best["k"], "d": best["d"], "a": best["a"], "end_ts": best["end_ts"] or 0,
                    "role": best.get("role") or ""})
    return out


# --- chronologie : avance d'or, objectifs, pics de puissance -------------------------------------------------------
def _first(events: list[dict[str, Any]], kind: str) -> dict[str, Any] | None:
    ev = sorted((e for e in events if isinstance(e, dict) and e.get("k") == kind), key=lambda e: e.get("t") or 0)
    return ev[0] if ev else None


def objectives_from_timeline(tl: dict[str, Any] | None, team: Any, duration: float = 0.0) -> dict[str, bool | None]:
    """Premier dragon et baron pour l'équipe ``team`` (100 / 200) d'après les événements ; None quand l'information n'existe
    pas (chronologie vide, équipe inconnue, partie trop courte pour un baron)."""
    out: dict[str, bool | None] = {"first_dragon": None, "baron": None}
    ev = [e for e in (tl or {}).get("e") or [] if isinstance(e, dict)]
    if not (tl or {}).get("f") or team not in (100, 200):
        return out
    d = _first(ev, "dragon")
    if d and d.get("tm") in (100, 200):
        out["first_dragon"] = d["tm"] == team
    if duration >= 20 * 60:
        out["baron"] = any(e.get("k") == "baron" and e.get("tm") == team for e in ev)
    return out


def power_spikes(tl: dict[str, Any] | None, pid: Any, finals: Iterable[int], is_complete: Callable[[int], bool]) -> list[float]:
    """Minutes du premier et du deuxième objet COMPLET (parmi les objets finaux de l'inventaire) achetés par ``pid``.
    Au plus deux valeurs, dans l'ordre ; vide sans achats chronométrés."""
    buys = ((tl or {}).get("bu") or {}).get(str(pid)) or []
    wanted = {int(i) for i in finals if is_complete(int(i))}
    seen: list[float] = []
    done: set[int] = set()
    for b in sorted((b for b in buys if isinstance(b, (list, tuple)) and len(b) == 2), key=lambda b: an._i(b[0])):
        iid = an._i(b[1])
        if iid in wanted and iid not in done:
            done.add(iid)
            seen.append(round(an._i(b[0]) / 60.0, 1))
            if len(seen) == 2:
                break
    return seen


def timeline_stats(items: Iterable[dict[str, Any]], is_complete: Callable[[int], bool] | None = None) -> dict[str, Any]:
    """Impact des objectifs, avance d'or à 15 min et pics de puissance.

    ``items`` : une entrée par partie du champion dont la chronologie est en cache :
    {"win", "team", "duration", "tl" (chronologie compactée), "lane" (``lane.lane_row``), "pid", "finals"}.
    Les parties sans l'information en question ne sont pas comptées dans cette mesure (effectif ``n`` toujours rendu)."""
    its = list(items)
    gold: dict[str, list[bool]] = {"ahead": [], "even": [], "behind": []}
    diffs: list[float] = []
    obj = {"first_tower": ([], []), "first_dragon": ([], []), "baron": ([], [])}   # (avec, sans) : listes de victoires
    first, second = [], []
    for it in its:
        win = bool(it["win"])
        ln = it.get("lane") or {}
        gd = ln.get("gold_diff15")
        if gd is not None:
            diffs.append(float(gd))
            gold["ahead" if gd >= LEAD_EDGE else ("behind" if gd <= -LEAD_EDGE else "even")].append(win)
        ft = ln.get("first_tower_got")
        got = {"first_tower": ft, **objectives_from_timeline(it.get("tl"), it.get("team"), it.get("duration") or 0)}
        for k, (yes, no) in obj.items():
            if got.get(k) is not None:
                (yes if got[k] else no).append(win)
        if is_complete is not None:
            sp = power_spikes(it.get("tl"), it.get("pid"), it.get("finals") or [], is_complete)
            if sp:
                first.append(sp[0])
            if len(sp) > 1:
                second.append(sp[1])

    def wl(w: list[bool]) -> dict[str, Any]:
        return {"games": len(w), "wins": sum(w), "winrate": _pct(sum(w), len(w)), "low": len(w) < LOW}
    labels = {"first_tower": _("Première tour"), "first_dragon": _("Premier dragon"), "baron": _("Au moins un baron")}
    gl = {"ahead": _("Avance de %(LEAD_EDGE)s or ou plus", LEAD_EDGE=LEAD_EDGE), "even": _("À égalité (moins de 300 d'écart)"),
          "behind": _("Retard de %(LEAD_EDGE)s or ou plus", LEAD_EDGE=LEAD_EDGE)}
    return {"games": len(its),
            "gold": {"n": len(diffs), "avg": round(sum(diffs) / len(diffs)) if diffs else None, "edge": LEAD_EDGE,
                     "groups": [{"key": k, "label": gl[k], **wl(gold[k])} for k in ("ahead", "even", "behind")]},
            "objectives": [{"key": k, "label": labels[k], "known": len(y) + len(n), "with": wl(y), "without": wl(n)}
                           for k, (y, n) in obj.items()],
            "spikes": {"first": {"n": len(first), "median": round(float(median(first)), 1) if first else None},
                       "second": {"n": len(second), "median": round(float(median(second)), 1) if second else None}}}


def timeline_items(rows: Iterable[dict[str, Any]], matches: dict[str, dict[str, Any]],
                   timelines: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Entrées de ``timeline_stats`` : une par ligne dont la chronologie est en cache (``matches`` = parties brutes par id,
    ``timelines`` = chronologies compactées). Le puuid ne sert qu'à repérer le joueur dans la partie et ne sort jamais."""
    out = []
    for r in rows:
        tl = timelines.get(r["mid"])
        m = matches.get(r["mid"])
        if not tl or not tl.get("f") or not m or not r.get("acct") or not r.get("pid"):
            continue
        ln = lane.lane_row(m, tl, r["acct"])
        out.append({"win": r["win"], "team": r.get("team"), "duration": r.get("duration") or 0, "tl": tl, "lane": ln,
                    "pid": r["pid"], "finals": r.get("items") or []})
    return out


# --- « À retenir » ----------------------------------------------------------------------------------------------
def takeaways(rows: Iterable[dict[str, Any]], mate: dict[str, Any] | None = None, build: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Faits rédigés par règles, au plus quatre : meilleur poste, meilleure tranche de durée, meilleur allié, build le
    plus joué. Chaque phrase repose sur au moins ``CLAIM`` parties, dit « corrélé » et n'avance jamais de cause.

    ``mate`` : meilleur allié {champion, games, winrate} (>= CLAIM parties) ; ``build`` : {names: [...], games, winrate}."""
    rs = list(rows)
    out: list[dict[str, Any]] = []
    roles = [x for x in role_performance(rs) if x["games"] >= CLAIM]
    if len(roles) >= 2:
        best = max(roles, key=lambda x: (x["winrate"], x["games"]))
        out.append({"key": "role", "icon": "target", "n": best["games"],
                    "text": _("Poste le plus corrélé aux victoires : %(label)s, %(winrate)s %% sur %(games)s parties.", label=best['label'], winrate=best['winrate'], games=best['games'])})
    elif roles:
        out.append({"key": "role", "icon": "target", "n": roles[0]["games"],
                    "text": _("Poste le plus joué : %(label)s (%(games)s parties, %(winrate)s %% de victoires).", label=roles[0]['label'], games=roles[0]['games'], winrate=roles[0]['winrate'])})
    buckets = [b for b in duration_curve(rs) if b["games"] >= CLAIM]
    if len(buckets) >= 2:
        best = max(buckets, key=lambda b: (b["winrate"], b["games"]))
        out.append({"key": "duration", "icon": "clock", "n": best["games"],
                    "text": _("Tranche de durée la plus corrélée aux victoires : %(label)s, %(winrate)s %% sur %(games)s parties.", label=best['label'], winrate=best['winrate'], games=best['games'])})
    if mate and mate.get("games", 0) >= CLAIM:
        out.append({"key": "mate", "icon": "users", "n": mate["games"], "champ": mate.get("champ"),
                    "text": _("Allié le plus corrélé aux victoires : %(champion)s, %(winrate)s %% sur %(games)s parties jouées ensemble.", champion=mate['champion'], winrate=mate['winrate'], games=mate['games'])})
    if build and build.get("games", 0) >= CLAIM:
        out.append({"key": "build", "icon": "swords", "n": build["games"], "items": build.get("items"),
                    "text": _("Build le plus joué : %(join)s, %(games)s parties (%(winrate)s %% de victoires).", join=' + '.join(build['names']), games=build['games'], winrate=build['winrate'])})
    return out[:4]
