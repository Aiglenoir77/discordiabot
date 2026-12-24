"""Mode soirée : couche « site » (évenings.py reste pur). Construit les soirées à partir de ``Site`` (membres et comptes
masqués déjà exclus, parties de la base uniquement : aucun appel Riot) et prépare l'affichage.

Aucun puuid ne sort d'ici : les membres sont désignés par leur slug de pseudo, les soirées par ``evenings.evening_id``.
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from . import evenings, logic, perf, progress
from discordiabot.i18n import _, current_locale, lazy_gettext, localize_number

if TYPE_CHECKING:
    from .public import Site

BASE = "/public/lol"
TTL = 60.0  # mémo court, comme les autres pages
PAGE_SIZE = 12
PERIODS = (("7", lazy_gettext("7 jours"), 7), ("30", lazy_gettext("30 jours"), 30), ("90", lazy_gettext("90 jours"), 90), ("", lazy_gettext("Tout"), 0))
OBJ_BONUS = 1500


def _i(p: dict[str, Any], key: str) -> int:
    try:
        return int(p.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def match_scores(data: dict[str, Any]) -> tuple[dict[str, float], str | None]:
    """{puuid: score de performance} et puuid du MVP de la partie (mêmes entrées que la page de partie)."""
    info = data.get("info") or {}
    parts = info.get("participants") or []
    if not parts:
        return {}, None
    inputs = []
    for p in parts:
        td = _i(p, "turretTakedowns") + _i(p, "inhibitorTakedowns") + _i(p, "dragonKills") + _i(p, "baronKills")
        cs = _i(p, "totalMinionsKilled") + _i(p, "neutralMinionsKilled")
        inputs.append({"k": _i(p, "kills"), "d": _i(p, "deaths"), "a": _i(p, "assists"),
                       "dmg": _i(p, "totalDamageDealtToChampions"), "vision": _i(p, "visionScore"), "cs": cs,
                       "obj": _i(p, "damageDealtToObjectives") + OBJ_BONUS * td, "team": p.get("teamId"),
                       "role": p.get("teamPosition") or "", "win": bool(p.get("win"))})
    remake = any(p.get("gameEndedInEarlySurrender") for p in parts)
    scores = perf.performance_scores(inputs, logic.duration_seconds(info))
    mvp, _ = perf.pick_badges(inputs, scores, remake=remake)
    return ({p.get("puuid"): s for p, s in zip(parts, scores)},
            parts[mvp].get("puuid") if mvp is not None else None)


def raw_games(site: "Site") -> list[dict[str, Any]]:
    """Une partie par match de ``site.match_groups`` (membres visibles seulement), au format d'``evenings``."""
    out = []
    for grp in site.match_groups:
        lead = grp["members"][0]["s"]
        dur = lead.get("duration") or 0
        end = grp["end_ts"] or lead.get("end_ts") or 0
        if not end:
            continue
        scores, mvp = match_scores(site._data.get(grp["match_id"]) or {})
        members = []
        for e in grp["members"]:
            s = e["s"]
            members.append({"uid": str(e["user_id"]), "champion": s["champion"], "champion_id": s.get("champion_id"),
                            "k": s["kills"], "d": s["deaths"], "a": s["assists"], "win": bool(s["win"]),
                            "score": scores.get(e.get("puuid")), "mvp": bool(mvp and mvp == e.get("puuid")),
                            "penta": s.get("pentakills") or 0, "cs": s.get("cs") or 0})
        out.append({"match_id": grp["match_id"], "start": end - dur, "end": end, "duration": dur,
                    "queue": lead.get("queue") or _("Partie"), "remake": bool(grp["remake"]), "kind": grp["kind"],
                    "win": grp["win"], "members": members})
    return out


async def load(site: "Site") -> list[dict[str, Any]]:
    """Soirées analysées de la communauté (la plus récente d'abord), mises en mémoire une minute."""
    m = site.module
    key = (current_locale(), hash(frozenset((g["match_id"], g["user_id"]) for g in site.games) | frozenset(site.hidden_puuids)))
    cached = getattr(m, "_evenings_cache", None)
    if cached and cached[0] == key and time.monotonic() - cached[1] < TTL:
        return cached[2]
    games = raw_games(site)
    pts: dict[str, list[tuple[str, int, str]]] = {}
    if games:
        since = (evenings.local(min(g["start"] for g in games) - 30 * 86400)).date().isoformat()
        front = {r["puuid"] for r in site.accounts}
        try:
            hist = [h for h in await m.repo.rank_history(None, since, all_accounts=True) if h.get("puuid") in front]
        except Exception:  # noqa: BLE001 — pas de relevés : on omet les LP
            hist = []
        for h in hist:
            if h.get("queue") != "solo":
                continue
            v = progress.point_value(h)
            if v is not None:
                pts.setdefault(str(h["user_id"]), []).append((h["date"], v, logic.format_rank(h.get("tier"), h.get("division"), h.get("lp"))))
    days: dict[str, set[str]] = {}
    for g in games:
        for mem in g["members"]:
            days.setdefault(mem["uid"], set()).add(evenings.local(g["start"]).date().isoformat())

    def lp_for(sess: list[dict[str, Any]]) -> dict[str, Any]:
        start, end = min(g["start"] for g in sess), max(g["end"] for g in sess)
        ids = {mem["uid"] for g in sess for mem in g["members"]}
        mine = {g["match_id"] for g in sess}
        out = {}
        for uid in ids:
            others = {evenings.local(g["start"]).date().isoformat() for g in games
                      if g["match_id"] not in mine and any(x["uid"] == uid for x in g["members"])}
            r = evenings.lp_change(sorted(pts.get(uid, [])), start, end, others)
            if r:
                out[uid] = r
        return out

    built = evenings.build_all(games, lp_for)
    m._evenings_cache = (key, time.monotonic(), built)
    return built


def by_id(built: list[dict[str, Any]], eid: str) -> dict[str, Any] | None:
    return next((e for e in built if e["id"] == eid), None)


# --- affichage -------------------------------------------------------------------------------------------------
def card(site: "Site", ev: dict[str, Any], *, games: bool = False) -> dict[str, Any]:
    """Données d'affichage d'une soirée (sans uid ni puuid : joueurs, pastilles, libellés)."""
    members = [site.player(u) for u in ev["members"]]
    moment = ev.get("moment")
    mom = None
    if moment:
        s = {"champion": moment["champion"], "champion_id": moment.get("champion_id")}
        mom = {"p": site.player(moment["uid"]), "champ": site.champ(s), "k": moment["k"], "d": moment["d"], "a": moment["a"],
               "kda_txt": evenings.kda_text(moment["k"], moment["d"], moment["a"]), "why": moment["why"],
               "url": f"{BASE}/partie/{moment['match_id']}", "n": moment["index"], "win": bool(moment.get("win"))}
    out = {"id": ev["id"], "url": f"{BASE}/soiree/{ev['id']}", "date": ev["date"], "from": ev["from"], "to": ev["to"],
           "overnight": ev["overnight"], "date_end": ev["date_end"], "span_text": ev["span_text"], "title": ev["title"],
           "titles": ev["titles"], "n": ev["n"], "wins": ev["wins"], "losses": ev["losses"], "winrate": ev["winrate"],
           "duels": ev["duels"], "results": ev["results"], "members": members, "solo": len(members) == 1,
           "moment": mom, "ago": None, "start": ev["start"], "kda_txt": ev["kda_txt"]}
    out["pas"] = [r == "W" for r in ev["results"] if r in ("W", "L")]
    out["ago"] = logic.ago(ev["end"], site.now)
    if games:
        out["games"] = [game_card(site, g, ev) for g in ev["games"]]
    return out


def game_card(site: "Site", g: dict[str, Any], ev: dict[str, Any]) -> dict[str, Any]:
    state = "remake" if g["remake"] else ("duel" if g["kind"] == "duel" else ("win" if g["win"] else "loss"))
    lines = []
    for m in g["members"]:
        lines.append({"p": site.player(m["uid"]), "champ": site.champ({"champion": m["champion"], "champion_id": m.get("champion_id")}),
                      "k": m["k"], "d": m["d"], "a": m["a"], "kda_txt": evenings.kda_text(m["k"], m["d"], m["a"]),
                      "mvp": m["mvp"], "score": None if m.get("score") is None else localize_number(f"{m['score']:.1f}")})
    return {"n": g["index"], "state": state, "result": {"win": _("Victoire"), "loss": _("Défaite"), "duel": _("Duel entre amis"), "remake": _("Remake")}[state],
            "url": f"{BASE}/partie/{g['match_id']}", "queue": g["queue"], "time": evenings.clock(g["start"]),
            "duration": logic.format_duration(g["duration"]), "lines": lines, "friends": g["kind"] in ("allies", "duel")}


def rankings(site: "Site", ev: dict[str, Any]) -> dict[str, Any] | None:
    """Classements internes (au moins deux membres) : MVP, meilleur KDA, plus de kills, plus de morts."""
    if len(ev["members"]) < 2:
        return None

    def row(e, extra):
        return {"p": site.player(e["uid"]), "champ": site.champ({"champion": e["champion"], "champion_id": e.get("champion_id")}),
                "kda_txt": evenings.kda_text(e["k"], e["d"], e["a"]), "k": e["k"], "d": e["d"], "a": e["a"], "n": e["index"],
                "url": f"{BASE}/partie/{e['match_id']}", "extra": extra}

    mv = ev["mvp"]
    out = {"mvp": {"p": site.player(mv["uid"]), "avg": localize_number(f"{mv['avg']:.1f}"), "games": len(mv["scores"])} if mv else None,
           "boulet": {"p": site.player(ev["boulet"]["uid"]), "avg": localize_number(f"{ev['boulet']['avg']:.1f}"),
                      "d": ev["boulet"]["d"]} if ev["boulet"] else None,
           "kda": row(ev["kda_best"], None) if ev["kda_best"] else None,
           "kills": row(ev["kills_best"], None) if ev["kills_best"] else None,
           "deaths": row(ev["deaths_worst"], None) if ev["deaths_worst"] else None,
           "members": [{"p": site.player(p["uid"]), "games": p["games"], "wins": p["wins"], "kda_txt": evenings.kda_text(p["k"], p["d"], p["a"]),
                        "avg": None if p["avg"] is None else localize_number(f"{p['avg']:.1f}")} for p in ev["per_member"]]}
    return out


def lp_lines(site: "Site", ev: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for uid, r in ev["lp"].items():
        out.append({"p": site.player(uid), "from": r["from"], "to": r["to"], "delta": r["delta"],
                    "txt": f"{r['delta']:+d}".replace("-", "−")})
    return sorted(out, key=lambda x: -x["delta"])


def filter_evenings(site: "Site", built: list[dict[str, Any]], member: str, period: str) -> list[dict[str, Any]]:
    uid = site.uid_by_slug.get(member) if member else None
    days = next((d for k, _, d in PERIODS if k == period), 0)
    out = []
    for ev in built:
        if uid and uid not in ev["members"]:
            continue
        if days and ev["end"] < site.now - days * 86400:
            continue
        out.append(ev)
    return out


def recent_for(site: "Site", built: list[dict[str, Any]], uid: str, limit: int = 3) -> list[dict[str, Any]]:
    return [card(site, e) for e in built if uid in e["members"]][:limit]


def embed_data(site: "Site", ev: dict[str, Any]) -> dict[str, Any]:
    """Données de l'embed Discord (noms seulement)."""
    c = card(site, ev)
    return {"id": ev["id"], "title": ev["title"], "date": ev["date"], "from": ev["from"], "to": ev["to"],
            "span": ev["span_text"], "n": ev["n"], "wins": ev["wins"], "losses": ev["losses"], "winrate": ev["winrate"],
            "duels": ev["duels"], "kda": ev["kda_txt"], "names": [m["name"] for m in c["members"]],
            "moment": ({"name": c["moment"]["p"]["name"], "champ": c["moment"]["champ"]["name"], "kda": c["moment"]["kda_txt"],
                        "why": c["moment"]["why"]} if c["moment"] else None),
            "streak": ev["streaks"]["win"], "end": ev["end"]}
