"""Modèle d'affichage de la page de détail d'une partie (vue d'ensemble, dégâts, or, vision, objectifs, chronologie).

Pur : aucune requête Riot ni base. Reçoit la partie stockée (réduite ou complète), la chronologie compacte éventuelle et
un « site » qui fournit les icônes locales. Jamais de puuid ni d'identifiant Discord dans le résultat.
"""
from __future__ import annotations

from typing import Any

from . import charts, detail, fine, logic, perf, ranks as rk_mod, replay, tips, turning, winprob
from discordiabot.i18n import _, lazy_gettext, ordinal

TEAM_CLASS = {100: "blue", 200: "red"}
OBJ_LABELS = (("tower", lazy_gettext("Tours")), ("inhibitor", lazy_gettext("Inhibiteurs")), ("dragon", "Dragons"), ("baron", "Barons"),
              ("riftHerald", lazy_gettext("Hérauts")), ("horde", lazy_gettext("Larves du Néant")), ("atakhan", "Atakhan"))
FIRST_LABELS = (("champion", lazy_gettext("Premier sang")), ("tower", lazy_gettext("Première tour")), ("inhibitor", lazy_gettext("Premier inhibiteur")),
                ("dragon", lazy_gettext("Premier dragon")), ("riftHerald", lazy_gettext("Premier héraut")), ("baron", lazy_gettext("Premier baron")),
                ("horde", lazy_gettext("Premières larves")), ("atakhan", lazy_gettext("Premier Atakhan")))
DRAGON_FR = {"FIRE_DRAGON": "Infernal", "WATER_DRAGON": lazy_gettext("Océan"), "EARTH_DRAGON": lazy_gettext("Montagne"), "AIR_DRAGON": lazy_gettext("Nuée"),
             "HEXTECH_DRAGON": "Hextech", "CHEMTECH_DRAGON": lazy_gettext("Chimtech"), "ELDER_DRAGON": lazy_gettext("Ancestral")}
DRAGONS = {"FIRE_DRAGON": lazy_gettext("infernal"), "WATER_DRAGON": lazy_gettext("des océans"), "EARTH_DRAGON": lazy_gettext("des montagnes"),
           "AIR_DRAGON": lazy_gettext("des nuées"), "HEXTECH_DRAGON": "Hextech", "CHEMTECH_DRAGON": lazy_gettext("chimtech"),
           "ELDER_DRAGON": lazy_gettext("ancestral")}
LANES = {"TOP_LANE": lazy_gettext("haut"), "MID_LANE": lazy_gettext("milieu"), "BOT_LANE": lazy_gettext("bas")}
TABS = (("vue", lazy_gettext("Vue d'ensemble")), ("degats", lazy_gettext("Dégâts")), ("or", lazy_gettext("Or")), ("vision", "Vision"),
        ("fines", lazy_gettext("Statistiques fines")), ("objectifs", lazy_gettext("Objectifs")), ("proba", lazy_gettext("Probabilité de victoire")), ("analyse", lazy_gettext("Analyse")), ("replay", "Replay"), ("chronologie", lazy_gettext("Chronologie")))
OBJ_BONUS = 1500


def _i(p: dict[str, Any], key: str) -> int:
    try:
        return int(p.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def clock(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 60}:{s % 60:02d}"


def _runes(site: Any, p: dict[str, Any], bank: dict[str, str] | None = None, td: Any = None) -> list[dict[str, Any]]:
    """Rune clé + arbre secondaire en icônes ; toutes les runes dans l'infobulle."""
    perks = p.get("perks") if isinstance(p.get("perks"), dict) else {}
    prim, sub = perks.get("p") or [], perks.get("s") or []
    dd = site.module.dd
    names = lambda ids: [dd.rune_name(i) or str(i) for i in ids if i]  # noqa: E731
    out = []
    if len(prim) > 1 and prim[1]:
        out.append({"icon": site.icon("rune", prim[1]), "name": dd.rune_name(prim[1]) or _("Rune clé"),
                    "title": f"{dd.rune_name(prim[0]) or _("Arbre principal")} : " + ", ".join(names(prim[1:])),
                    "tip": _reg(bank, f"r{prim[1]}", tips.rune_tip(td, prim[1], site.icon, prim[2:]) if td else "")})
    if sub and sub[0]:
        out.append({"icon": site.icon("rune", sub[0]), "name": dd.rune_name(sub[0]) or _("Arbre secondaire"),
                    "title": f"{dd.rune_name(sub[0]) or _("Arbre secondaire")} : " + ", ".join(names(sub[1:])),
                    "tip": _reg(bank, f"t{sub[0]}", tips.tree_tip(td, sub[0], sub[1:], site.icon) if td else "")})
    return out


def _reg(bank: dict[str, str] | None, key: str, html: str) -> str | None:
    """Range une infobulle dans la banque de la page ; renvoie sa clé, ou None si elle est vide."""
    if bank is None or not html:
        return None
    bank.setdefault(key, html)
    return key


def _spells(site: Any, p: dict[str, Any], bank: dict[str, str] | None = None, td: Any = None) -> list[dict[str, Any]]:
    dd = site.module.dd
    out = []
    for key in ("summoner1Id", "summoner2Id"):
        sid = p.get(key)
        name = dd.spell_name(sid)
        if not name:
            continue
        sp = dd.spell_icon_id(sid)
        icon = site.icon("spell", sp) if sp else None
        out.append({"name": name, "icon": icon,
                    "tip": _reg(bank, f"s{sid}", tips.spell_tip(td, sid, icon) if td else "")})
    return out


def _item_tip(site: Any, bank: dict[str, str], td: Any, iid: Any) -> str | None:
    if not iid or td is None:
        return None
    key = f"i{iid}"
    if key not in bank:
        html = tips.item_tip(td, iid, site.icon)
        if not html:
            return None
        bank[key] = html
    return key


def _pills(ob: dict[str, Any]) -> list[dict[str, Any]]:
    """Objectifs en pastilles : sigle, libellé, nombre (toujours présents, même à zéro)."""
    spec = (("tower", "🏰", _("Tours")), ("inhibitor", "💎", _("Inhibiteurs")), ("dragon", "🐉", "Dragons"),
            ("baron", "👹", "Barons"), ("riftHerald", "👁️", _("Hérauts")), ("horde", "🪱", _("Larves du Néant")))
    return [{"sym": sym, "label": label, "n": int((ob.get(key) or {}).get("kills") or 0)}
            for key, sym, label in spec if key in ob]


def _dragon_types(tl: dict[str, Any] | None) -> dict[int, list[str]]:
    """Types de dragons pris par équipe (id d'équipe → noms français, dans l'ordre), d'après la chronologie ; {} si absente."""
    out: dict[int, list[str]] = {}
    for e in (tl or {}).get("e") or []:
        if e.get("k") == "dragon" and e.get("m") in DRAGONS and e.get("tm") in (100, 200):
            out.setdefault(e["tm"], []).append(DRAGON_FR.get(e["m"], DRAGONS[e["m"]]))
    return out


def _objectives(t: dict[str, Any], other: dict[str, Any] | None, bank: dict[str, str],
                dragons: dict[int, list[str]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Pastilles (en-têtes) et lignes (onglet Objectifs) d'objectifs d'une équipe, avec infobulle et texte accessible."""
    ob, oob = t.get("objectives") or {}, (other or {}).get("objectives") or {}
    sym = {"tower": "🏰", "inhibitor": "💎", "dragon": "🐉", "baron": "👹", "riftHerald": "👁️", "horde": "🪱",
           "atakhan": "🔥"}
    pills, rows = [], []
    for kind, label in OBJ_LABELS:
        if kind not in ob:
            continue
        n = int((ob.get(kind) or {}).get("kills") or 0)
        on = int((oob.get(kind) or {}).get("kills") or 0) if other and kind in oob else None
        types = dragons.get(t["id"]) if kind == "dragon" else None
        first = bool((ob.get(kind) or {}).get("first"))
        team, oname = detail.team_label(t["id"]), detail.team_label(other["id"]) if other else None
        args = (kind, team, n, oname if on is not None else None, on, first, types)
        key = f"o{kind}{t['id']}"
        html = tips.objective_tip(*args)
        if html:
            bank.setdefault(key, html)
        item = {"kind": kind, "sym": sym.get(kind, "•"), "label": label, "n": n, "tip": key if html else None,
                "aria": tips.objective_text(*args)}
        rows.append(item)
        if kind in ("tower", "inhibitor", "dragon", "baron", "riftHerald", "horde"):
            pills.append(item)
    return pills, rows


def _stat_rows(order: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Comparatif bleu / rouge : une ligne par statistique, part de la barre côté bleu en %."""
    if len(order) < 2:
        return []
    b, r = order[0], order[1]
    def ob(t, k):
        return int((t["objectives"].get(k) or {}).get("kills") or 0)
    spec = [("Kills", b["kills"], r["kills"]), (_("Or"), b["gold"], r["gold"]), (_("Dégâts"), b["dmg"], r["dmg"]),
            ("Vision", b["tot"].get("vision", 0), r["tot"].get("vision", 0)), (_("Sbires"), b["tot"].get("cs", 0), r["tot"].get("cs", 0))]
    if any(t["objectives"] for t in (b, r)):
        spec += [(_("Tours"), ob(b, "tower"), ob(r, "tower")), ("Dragons", ob(b, "dragon"), ob(r, "dragon")),
                 ("Barons", ob(b, "baron"), ob(r, "baron")), (_("Hérauts"), ob(b, "riftHerald"), ob(r, "riftHerald"))]
    out = []
    for label, x, y in spec:
        tot = x + y
        out.append({"label": label, "b": x, "r": y, "bp": round(100 * x / tot) if tot else 50, "none": not tot,
                    "big": label in (_("Or"), _("Dégâts"))})
    return out


def build(site: Any, data: dict[str, Any], by_puuid: dict[str, Any], hidden: set[str],
          timeline: dict[str, Any] | None = None, selected: int = 0, base: str = "",
          ranks: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    info = data.get("info") or {}
    full = bool(data.get("full"))
    parts = info.get("participants") or []
    enriched = full and any("physicalDamageDealtToChampions" in p for p in parts)
    dur = logic.duration_seconds(info)
    minutes = max(dur / 60.0, 1.0)
    remake = any(p.get("gameEndedInEarlySurrender") for p in parts)
    teams: dict[Any, dict[str, Any]] = {}
    for t in info.get("teams") or []:
        teams[t.get("teamId")] = {"id": t.get("teamId"), "win": bool(t.get("win")), "objectives": t.get("objectives") or {},
                                  "bans": t.get("bans") if isinstance(t.get("bans"), list) else []}
    for p in parts:
        teams.setdefault(p.get("teamId"), {"id": p.get("teamId"), "win": bool(p.get("win")), "objectives": {}})

    bank: dict[str, str] = {}
    try:
        td = tips.of(site.module.dd)
    except Exception:  # noqa: BLE001 — les infobulles ne doivent jamais casser la page
        td = None
    td = td if td is not None and td.items else None
    rows_all: list[dict[str, Any]] = []
    for idx, p in enumerate(parts):
        k, d, a = _i(p, "kills"), _i(p, "deaths"), _i(p, "assists")
        lane_cs, jungle_cs = _i(p, "totalMinionsKilled"), _i(p, "neutralMinionsKilled")
        dmg = _i(p, "totalDamageDealtToChampions")
        takedowns = _i(p, "turretTakedowns") + _i(p, "inhibitorTakedowns") + _i(p, "dragonKills") + _i(p, "baronKills")
        who = by_puuid.get(p.get("puuid"))
        if who is None:
            rid = _("Joueur masqué") if p.get("puuid") in hidden else logic.format_riot_id(
                p.get("riotIdGameName") or p.get("summonerName"), p.get("riotIdTagline"))
            who = {"name": rid or _("Joueur"), "url": None, "icon": None, "letter": (rid or "J")[:1].upper()}
        if p.get("puuid") in by_puuid:  # membre : rang déjà connu, aucun appel
            rk = rk_mod.display(who.get("rank_tier"), who.get("rank_div"), who.get("rank_lp"))
        elif p.get("puuid") in hidden:
            rk = None
        else:
            c = (ranks or {}).get(p.get("puuid"))
            rk = rk_mod.display(c.get("tier"), c.get("division"), c.get("lp")) if c else rk_mod.display(None, known=False)
        phys, magic, true = (_i(p, x) for x in ("physicalDamageDealtToChampions", "magicDamageDealtToChampions",
                                                 "trueDamageDealtToChampions"))
        s = {"champion_id": p.get("championId"), "champion": p.get("championName")}
        pid_ = _i(p, "participantId") or idx + 1
        cs = lane_cs + jungle_cs
        row = {
            "pid": _i(p, "participantId") or idx + 1, "team": p.get("teamId"), "role_key": p.get("teamPosition") or "",
            "who": who, "member": p.get("puuid") in by_puuid,
            "champ": site.champ(s, bank, key=f"cp{pid_}", role=logic.position_name(p.get("teamPosition")),
                                level=p.get("champLevel"), kda=(k, d, a)), "level": p.get("champLevel"),
            "k": k, "d": d, "a": a, "kda_txt": _("Parfait") if d == 0 and (k + a) else logic.fmt_num((k + a) / max(d, 1), 2),
            "icons": [site.icon("item", p[f"item{i}"]) if p.get(f"item{i}") else None for i in range(6)],
            "trinket": site.icon("item", p["item6"]) if p.get("item6") else None,
            "item_ids": [p.get(f"item{i}") or 0 for i in range(7)],
            "item_names": [tips.item_name(td, p.get(f"item{i}")) for i in range(7)], "rk": rk,
            "dmg": dmg, "phys": phys, "magic": magic, "true": true,
            "gold": _i(p, "goldEarned"), "gold_spent": _i(p, "goldSpent"), "gpm": round(_i(p, "goldEarned") / minutes),
            "cs": cs, "lane_cs": lane_cs, "jungle_cs": jungle_cs, "cs_min": round(cs / minutes, 1),
            "vision": _i(p, "visionScore"), "vis_min": round(_i(p, "visionScore") / minutes, 2),
            "wards": _i(p, "wardsPlaced"), "wards_killed": _i(p, "wardsKilled"),
            "control_wards": _i(p, "visionWardsBoughtInGame"), "detector": _i(p, "detectorWardsPlaced"),
            "taken": _i(p, "totalDamageTaken"), "mitigated": _i(p, "damageSelfMitigated"),
            "dmg_obj": _i(p, "damageDealtToObjectives"), "dmg_turret": _i(p, "damageDealtToTurrets"),
            "heal": _i(p, "totalHeal"), "heal_team": _i(p, "totalHealsOnTeammates"),
            "shield": _i(p, "totalDamageShieldedOnTeammates"), "cc": _i(p, "timeCCingOthers"),
            "role": logic.position_name(p.get("teamPosition")),
            "spells": _spells(site, p, bank, td), "runes": _runes(site, p, bank, td) if enriched else [],
            "item_tips": [_item_tip(site, bank, td, p.get(f"item{i}")) for i in range(7)],
            "penta": _i(p, "pentaKills"), "quadra": _i(p, "quadraKills"), "triple": _i(p, "tripleKills"),
            "spree": _i(p, "largestKillingSpree"), "splash": None,
            "fb": bool(p.get("firstBloodKill")), "ft": bool(p.get("firstTowerKill")),
            "_obj": _i(p, "damageDealtToObjectives") + OBJ_BONUS * takedowns, "win": bool(p.get("win")),
            "score": None, "mvp": False, "boulet": False,
            # statistiques fines : jamais pour un joueur masqué (membre ou compte)
            "hidden": p.get("puuid") in hidden, "fine": None if p.get("puuid") in hidden else fine.game_stats(p, minutes),
            "pings_detail": [] if p.get("puuid") in hidden or not full else fine.pings_breakdown(p.get("pg")),
            "pings_total": 0 if p.get("puuid") in hidden or not isinstance(p.get("pg"), dict) else sum(p.get("pg").values()),
            "placement": _i(p, "subteamPlacement") or _i(p, "placement"),
            "augments": [int(p[f"playerAugment{i}"]) for i in range(1, 5) if _i(p, f"playerAugment{i}") > 0]}
        rows_all.append(row)

    # score de performance et badges
    inputs = [{"k": r["k"], "d": r["d"], "a": r["a"], "dmg": r["dmg"], "vision": r["vision"], "cs": r["cs"],
               "obj": r["_obj"], "team": r["team"], "role": r["role_key"], "win": r["win"]} for r in rows_all]
    scores = perf.performance_scores(inputs, dur)
    mvp, boulet = perf.pick_badges(inputs, scores, remake=remake)
    for i, r in enumerate(rows_all):
        r["score"] = scores[i] if scores else None
        r["score_txt"] = logic.fmt_num(scores[i], 1) if scores else "—"
        r["mvp"], r["boulet"] = i == mvp, i == boulet

    order_idx = sorted(range(len(rows_all)), key=lambda i: -(rows_all[i]["score"] or 0)) if scores else []
    for pos, i in enumerate(order_idx, start=1):
        rows_all[i]["perf_rank"] = ordinal(pos)
        rows_all[i]["perf_pos"] = pos
    for r in rows_all:
        r.setdefault("perf_rank", ""), r.setdefault("perf_pos", 0)
        r["multi"] = ("Penta" if r["penta"] else "Quadra" if r["quadra"] else "Triple" if r["triple"] else
                      (_("Série de %(n)s", n=r["spree"]) if r["spree"] >= 6 else ""))
    max_dmg = max([r["dmg"] for r in rows_all] or [0]) or 1
    max_taken = max([r["taken"] + r["mitigated"] for r in rows_all] or [0]) or 1
    max_gold = max([r["gold"] for r in rows_all] or [0]) or 1
    max_vis = max([r["vision"] for r in rows_all] or [0]) or 1
    for r in rows_all:
        r["dmg_pct"] = round(100 * r["dmg"] / max_dmg)
        r["taken_pct"] = round(100 * (r["taken"] + r["mitigated"]) / max_taken)
        r["gold_pct"] = round(100 * r["gold"] / max_gold)
        r["vis_pct"] = round(100 * r["vision"] / max_vis)

    for t in teams.values():
        rows = [r for r in rows_all if r["team"] == t["id"]]
        tot = perf.team_totals(rows)
        t.update(tot=tot, players=rows, kills=tot["k"], gold=tot["gold"], dmg=tot["dmg"],
                 cls=TEAM_CLASS.get(t["id"], ""), name=detail.team_label(t["id"]))
        ob = t["objectives"]
        t["obj"] = [(label, ob[key]["kills"]) for key, label in OBJ_LABELS if key in ob]
        t["firsts"] = [label for key, label in FIRST_LABELS if (ob.get(key) or {}).get("first")]
        if _("Premier sang") not in t["firsts"] and any(r["fb"] for r in rows):
            t["firsts"].insert(0, _("Premier sang"))
        if _("Première tour") not in t["firsts"] and any(r["ft"] for r in rows):
            t["firsts"].insert(1 if _("Premier sang") in t["firsts"] else 0, _("Première tour"))
        t["kp_base"] = max(tot["k"], 1)
        for r in rows:
            r["kp"] = round(100 * (r["k"] + r["a"]) / t["kp_base"])
        bans = sorted((b for b in (t.get("bans") or []) if isinstance(b, dict) and _i(b, "championId") > 0),
                      key=lambda b: _i(b, "pickTurn"))
        t["bans"] = []
        for n_, b in enumerate(bans, start=1):
            c = site.champ({"champion_id": b.get("championId"), "champion": ""}, bank)
            c["order"] = n_
            c["title"] = _("Bannissement %(n)s : %(name)s", n=n_, name=c["name"])
            t["bans"].append(c)
        t["kda"] = (sum(r["k"] for r in rows), sum(r["d"] for r in rows), sum(r["a"] for r in rows))
        t["first_blood"] = _("Premier sang") in t["firsts"]
        t["first_tower"] = _("Première tour") in t["firsts"]
    order = sorted(teams.values(), key=lambda t: (t["id"] is None, t["id"] or 0))
    dragons = _dragon_types(timeline)
    for t in order:
        other = next((o for o in order if o is not t and o["id"] in (100, 200)), None)
        t["pills"], t["obj_rows"] = _objectives(t, other, bank, dragons)
    for t, share in zip(order, perf.shares([t["dmg"] for t in order])):
        t["dmg_share"] = share
    blue = next((t for t in order if t["id"] == 100), None)
    red = next((t for t in order if t["id"] == 200), None)
    gap = perf.gold_gap(blue["gold"] if blue else 0, red["gold"] if red else 0) if blue and red else None
    winner = next((t["name"] for t in order if t["win"]), None) if not remake else None
    view: dict[str, Any] = {
        "teams": order, "full": full, "enriched": enriched, "queue": logic.queue_name(info.get("queueId"), info.get("gameMode")),
        "duration": logic.format_duration(dur), "when": logic.ago(logic.match_end_ts(info), site.now),
        "mode": info.get("gameMode") or "", "winner": winner, "winner_cls": next((t["cls"] for t in order if t["win"]), ""),
        "has_obj": any(t["obj"] for t in order), "remake": remake, "gap": gap,
        "mvp": rows_all[mvp] if mvp is not None else None, "boulet": rows_all[boulet] if boulet is not None else None,
        "players": rows_all}
    view["tips"] = bank
    view["stats"] = _stat_rows(order)
    try:  # onglet « Statistiques fines » : ne casse jamais la page
        fv = fine.match_view([{"pid": r["pid"], "team": r["team"], "role_key": r["role_key"], "name": r["who"]["name"],
                               "champ": r["champ"]["name"], "cls": TEAM_CLASS.get(r["team"], ""), "hidden": r["hidden"],
                               "member": r["member"], "stats": r["fine"]} for r in rows_all],
                              selected, lambda pid: f"{base}?j={pid}#fines")
    except Exception:  # noqa: BLE001
        fv = {"available": False}
    fv["pending"] = full and not fv.get("available")
    sel_pid = (fv.get("sel") or {}).get("pid") if fv.get("available") else None
    sel_player = next((r for r in rows_all if r["pid"] == sel_pid), None) if sel_pid else None
    fv["pings"] = sel_player["pings_detail"] if sel_player else []
    fv["pings_total"] = sel_player["pings_total"] if sel_player else 0
    view["fines"] = fv
    me = next((r for r in rows_all if r["member"]), None) or (view["mvp"] or (rows_all[0] if rows_all else None))
    view["me"] = me
    if me:
        raw = parts[rows_all.index(me)]
        if raw is not None:  # nom interne du champion (pas le libellé) pour retrouver le fichier
            me["splash"] = site.art("splash", {"champion_id": raw.get("championId"), "champion": raw.get("championName")})
        view["result"] = "REMAKE" if remake else (_("VICTOIRE") if me["win"] else _("DÉFAITE"))
        view["result_cls"] = "remake" if remake else ("win" if me["win"] else "loss")
    else:
        view["result"], view["result_cls"] = ("REMAKE" if remake else ""), "remake"
    view["tabs"] = [(k, label) for k, label in TABS if k != "degats" or enriched] if full else []
    view["timeline"] = _timeline(view, timeline, selected, base, td)
    try:  # onglet « Replay » : jamais d'erreur de page
        view["replay"] = replay.build(view, timeline, selected, base)
    except Exception:  # noqa: BLE001
        view["replay"] = {"state": "none", "base": base} if full else None
    return view


def _prob(byp: dict[int, dict[str, Any]], frames: list, raw_events: list) -> dict[str, Any] | None:
    """Probabilité de victoire estimée : courbe SVG et résumé ; None si impossible (jamais d'erreur de page)."""
    try:
        team_of = {pid: r["team"] for pid, r in byp.items()}
        res = winprob.analyse(frames, raw_events, team_of)
        if not res:
            return None
        res["turn"] = turning.turning_point(res, frames, raw_events, team_of)
        tp = res["turn"]
        band = (tp["t0"], tp["t1"]) if tp and tp["clear"] else None
        pc = lambda p: f"{round(p * 100)} %"  # noqa: E731
        res["svg"] = charts.prob_chart(
            res["probs"], uid="hx-pw", events=res["marks"], title=_("Probabilité de victoire estimée de l'équipe bleue"),
            desc=_("Estimation de la probabilité de victoire de l'équipe bleue minute par minute ; au-dessus de %(half)s l'équipe bleue est favorite, en dessous l'équipe rouge.", half="50 %"), band=band)
        res["bmax"], res["bmin"] = pc(res["blue_max"][0]), pc(res["blue_min"][0])
        res["rmax"], res["rmin"] = pc(res["red_max"][0]), pc(res["red_min"][0])
        res["bmax_m"], res["bmin_m"] = res["blue_max"][1], res["blue_min"][1]
        res["rmax_m"], res["rmin_m"] = res["red_max"][1], res["red_min"][1]
        d = res["decisive"]
        d["from_txt"], d["to_txt"] = pc(d["from"]), pc(d["to"])
        d["pts"] = round(d["points"])
        res["final_txt"] = pc(res["final"])
        return res
    except Exception:  # noqa: BLE001
        return None


def _team_of(view: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {r["pid"]: r for r in view["players"]}


def _timeline(view: dict[str, Any], tl: dict[str, Any] | None, selected: int, base: str, td: Any = None) -> dict[str, Any] | None:
    """Graphiques et événements ; None si la chronologie est absente ou vide."""
    if not tl or not tl.get("f") or tl.get("empty"):
        return None
    byp = _team_of(view)
    frames = tl["f"]
    gold_diff, xp_diff, lvl_diff = [], [], []
    for fr in frames:
        sums = {100: [0, 0, 0], 200: [0, 0, 0]}
        for pid, vals in enumerate(fr, start=1):
            team = (byp.get(pid) or {}).get("team")
            if team in sums:
                for j in range(3):
                    sums[team][j] += vals[j]
        gold_diff.append(sums[100][0] - sums[200][0])
        xp_diff.append(sums[100][1] - sums[200][1])
        lvl_diff.append(sums[100][2] - sums[200][2])
    events = []
    for e in tl.get("e") or []:
        who = byp.get(e.get("a"))
        name = who["who"]["name"] if who else ""
        champ = who["champ"]["name"] if who else ""
        k, t = e.get("k"), e.get("t", 0)
        team = {100: "blue", 200: "red"}.get(e.get("tm") or (who or {}).get("team"))
        if k in ("tower", "inhib"):  # tm = camp du bâtiment détruit : l'autre équipe l'a pris
            team = {100: "red", 200: "blue"}.get(e.get("tm"))
            lane = LANES.get(e.get("l") or "", "")
            label = (_("Inhibiteur") if k == "inhib" else _("Tour")) + (f" ({lane})" if lane else "")
            icon = "I" if k == "inhib" else "T"
        elif k == "dragon":
            sub = DRAGONS.get(e.get("m") or "")
            label, icon = _("Dragon %(kind)s", kind=sub) if sub else _("Dragon"), "D"
        elif k in ("baron", "herald", "horde", "atakhan"):
            label = {"baron": "Baron Nashor", "herald": _("Héraut de la Faille"), "horde": _("Larves du Néant"),
                     "atakhan": "Atakhan"}[k]
            icon = {"baron": "B", "herald": "H", "horde": "L", "atakhan": "A"}[k]
        elif k == "kill":
            v = byp.get(e.get("v"))
            team = (who or {}).get("team") and {100: "blue", 200: "red"}.get(who["team"])
            victim = (v or {}).get("champ", {}).get("name", "?")
            label, icon = _("Kill : %(v)s élimine %(get)s", v=champ or "?", get=victim), "K"
            first_label = _("Premier sang : %(v)s élimine %(get)s", v=champ or "?", get=victim)
        elif k == "multi":
            label, icon = f"{['', '', '', 'Triple', 'Quadra', 'Penta'][min(max(e.get('n', 3), 3), 5)]} kill", "M"
        else:
            continue
        events.append({"bounty": int(e.get("g") or 0), "t": t, "k": k, "team": team, "icon": icon, "clock": clock(t), "who": name, "champ": champ,
                       "text": label + (f" · {champ}" if champ and k != "kill" else ""),
                       "label": f"{clock(t)} · {label}" + (f" · {champ}" if champ and k != "kill" else ""),
                       "first_label": first_label if k == "kill" else ""})
    # kills : seuls le premier sang et les gros kills (prime élevée) figurent sur le graphique
    kills = [e for e in events if e["k"] == "kill"]
    key_kills = [e for i, e in enumerate(kills) if i == 0 or e["bounty"] >= 400]
    if key_kills:
        key_kills[0]["label"] = f"{key_kills[0]['clock']} · {key_kills[0]['first_label']}"
    marks = sorted([e for e in events if e["k"] not in ("kill",)] + key_kills, key=lambda e: e["t"])[:40]
    sel = selected if selected in byp else 0
    chart_player = chart_cs = None
    sel_row = opp = None
    if sel:
        sel_row = byp[sel]
        opp = next((r for r in view["players"] if r["team"] != sel_row["team"] and r["role_key"] and
                    r["role_key"] == sel_row["role_key"]), None)
        def curve(pid, j):
            return [fr[pid - 1][j] for fr in frames]
        series_g = [{"label": f"{sel_row['who']['name']} ({sel_row['champ']['name']})", "team": TEAM_CLASS.get(sel_row["team"]),
                     "values": curve(sel, 0)}]
        series_c = [dict(series_g[0], values=curve(sel, 3))]
        if opp:
            lab = f"{opp['who']['name']} ({opp['champ']['name']})"
            series_g.append({"label": lab, "team": TEAM_CLASS.get(opp["team"]), "values": curve(opp["pid"], 0)})
            series_c.append({"label": lab, "team": TEAM_CLASS.get(opp["team"]), "values": curve(opp["pid"], 3)})
        chart_player = charts.lines_chart(series_g, uid="hx-pg", title=_("Or du joueur par minute"), unit="")
        chart_cs = charts.lines_chart(series_c, uid="hx-pc", title=_("Sbires du joueur par minute"))
    prob = _prob(byp, frames, tl.get("e") or [])
    turn = (prob or {}).get("turn")
    band = (turn["t0"], turn["t1"]) if turn and turn["clear"] else None
    analysis = _analysis(view, byp, tl, frames, turn, band, selected, base, td)
    if band:  # repère sur la frise des objectifs
        mid = (turn["t0"] + turn["t1"]) // 2
        text = _("Point de bascule : %(window)s, avantage à l'équipe %(team_name)s", window=turn['window'], team_name=turn['team_name'])
        row = {"bounty": 0, "t": mid, "k": "bascule", "team": turn["team"], "icon": "★", "clock": clock(mid), "who": "",
               "champ": "", "text": text, "label": f"{clock(mid)} · {text}"}
        events = sorted(events + [row], key=lambda e: e["t"])
    return {
        "analysis": analysis,
        "prob": prob,
        "gold_svg": charts.diff_chart(gold_diff, uid="hx-gold", events=marks, title=_("Écart d'or entre équipes par minute"),
                                      desc=_("Écart d'or cumulé, positif en faveur de l'équipe bleue, négatif en faveur de l'équipe rouge."), band=band),
        "xp_svg": charts.diff_chart(xp_diff, uid="hx-xp", events=[], title=_("Écart d'expérience entre équipes par minute"),
                                    desc=_("Écart d'expérience cumulée, positif en faveur de l'équipe bleue.")),
        "player_svg": chart_player, "cs_svg": chart_cs,
        "gold_final": gold_diff[-1] if gold_diff else 0, "gold_peak": max(gold_diff, key=abs) if gold_diff else 0,
        "xp_final": xp_diff[-1] if xp_diff else 0, "lvl_final": lvl_diff[-1] if lvl_diff else 0,
        "events": [e for e in events if e["k"] not in ("kill", "multi")],
        "marks": marks, "selected": sel, "sel_row": sel_row, "opp": opp,
        "choices": [{"pid": r["pid"], "name": r["who"]["name"], "champ": r["champ"]["name"], "cls": TEAM_CLASS.get(r["team"], ""),
                     "url": f"{base}?j={r['pid']}#chronologie"} for r in view["players"]],
    }


def _analysis(view: dict[str, Any], byp: dict[int, dict[str, Any]], tl: dict[str, Any], frames: list,
              turn: dict[str, Any] | None, band: Any, selected: int, base: str, td: Any) -> dict[str, Any]:
    """Onglet Analyse : point de bascule, courbes d'or et d'expérience, pics de puissance. Chaque bloc vaut None
    quand ses données manquent (jamais d'erreur de page)."""
    team_of = {pid: r["team"] for pid, r in byp.items()}
    out: dict[str, Any] = {"turn": turn, "teams": None, "player": None, "spikes": None, "choices": []}
    try:
        ts = turning.team_series(frames, team_of)
        if len(frames) >= 2:
            def pair(slot: str, label: str, uid: str) -> str:
                return charts.lines_chart(
                    [{"label": _("Équipe bleue"), "team": "blue", "values": ts[slot][100]},
                     {"label": _("Équipe rouge"), "team": "red", "values": ts[slot][200]}],
                    uid=uid, title=_("%(label)s cumulé par équipe", label=label), band=band,
                    desc=_("%(label)s cumulé de l'équipe bleue et de l'équipe rouge, minute par minute.", label=label))
            out["teams"] = {"gold_svg": pair("gold", _("Or"), "hx-tg"), "xp_svg": pair("xp", _("Expérience"), "hx-tx")}
        me = view.get("me")
        sel = selected if selected in byp else (me["pid"] if me and me["pid"] in byp else 0)
        out["selected"] = sel
        out["choices"] = [{"pid": r["pid"], "name": r["who"]["name"], "champ": r["champ"]["name"],
                           "cls": TEAM_CLASS.get(r["team"], ""), "url": f"{base}?j={r['pid']}#analyse"}
                          for r in view["players"]]
        if sel:
            row = byp[sel]
            opp = next((r for r in view["players"] if r["team"] != row["team"] and r["role_key"]
                        and r["role_key"] == row["role_key"]), None)
            def ser(r, slot):
                return {"label": f"{r['who']['name']} ({r['champ']['name']})", "team": TEAM_CLASS.get(r["team"]),
                        "values": turning.player_series(frames, r["pid"], slot)}
            rows = [row] + ([opp] if opp else [])
            out["player"] = {
                "row": row, "opp": opp,
                "gold_svg": charts.lines_chart([ser(r, 0) for r in rows], uid="hx-pa", title=_("Or du joueur et de son adversaire direct"), band=band),
                "xp_svg": charts.lines_chart([ser(r, 1) for r in rows], uid="hx-px", title=_("Expérience du joueur et de son adversaire direct"), band=band)}
        items = getattr(td, "items", None) if td is not None else None
        out["spikes_ready"] = bool(items) and bool(tl.get("bu"))
        if out["spikes_ready"]:
            players = [{"pid": r["pid"], "team": r["team"], "role_key": r["role_key"], "champ": r["champ"]["name"]}
                       for r in view["players"]]
            out["spikes"] = turning.power_spikes(players, tl.get("bu"), turning.complete_ids(items),
                                                 lambda iid: tips.item_name(td, iid)) or None
    except Exception:  # noqa: BLE001 — l'analyse ne doit jamais casser la page
        pass
    return out
