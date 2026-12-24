"""Modèles d'affichage des pages « Champion », « Statistiques » et de l'onglet « Analyse » de la fiche joueur.

Pur côté données : tout vient des lignes d'``analytics`` (déjà limitées aux membres visibles) ; seul « site » fournit
icônes locales, noms et infobulles. Jamais de puuid ni d'identifiant Discord dans les résultats : les joueurs sont
des fiches ``site.player(uid)`` (nom, lien par slug).
"""
from __future__ import annotations

from typing import Any

from . import analytics as an, champdata, champstats as cs, fine, insights, logic, matchview, statcharts, tips
from discordiabot.i18n import _, lazy_gettext

TABS = (("vue", lazy_gettext("Vue d'ensemble")), ("competences", lazy_gettext("Compétences")), ("statistiques", lazy_gettext("Statistiques")), ("analyse", lazy_gettext("Analyse")), ("builds", "Builds"), ("runes", "Runes"), ("confrontations", lazy_gettext("Confrontations")),
        ("joueurs", lazy_gettext("Joueurs")), ("parties", lazy_gettext("Parties")))
#: onglets qui exigent des parties de la communauté (les deux autres ne dépendent que de la fiche Riot)
COMMUNITY_TABS = frozenset({"analyse", "builds", "runes", "confrontations", "joueurs", "parties"})
ANALYSE_SORTS = {"parties": lazy_gettext("Parties"), "winrate": "Winrate", "kda": "KDA", "cs": "CS/min", "nom": "Champion"}


def _fmt(t: dict[str, Any]) -> dict[str, Any]:
    t = dict(t)
    t["kda_txt"] = logic.fmt_num(t["kda"], 2) if t.get("kda") is not None else "—"
    t["cs_txt"] = logic.fmt_num(t["cs_min"], 1) if t.get("cs_min") is not None else "—"
    t["dur_txt"] = logic.format_duration(int(t["duration"])) if t.get("duration") else "—"
    return t


def _s(r: dict[str, Any]) -> dict[str, Any]:
    return {"champion_id": r.get("champion_id"), "champion": r.get("champion")}


def champ_of(site: Any, key: Any, name: str, cid: Any = None) -> dict[str, Any]:
    return site.champ({"champion_id": cid, "champion": name})


def _td(site: Any) -> Any:
    try:
        td = tips.of(site.module.dd)
        return td if td.items else None
    except Exception:  # noqa: BLE001
        return None


def _item(site: Any, bank: dict[str, str], td: Any, iid: Any) -> dict[str, Any]:
    sid = str(iid or "")
    url = f"/public/lol/objet/{sid}" if sid.isdigit() and int(sid) > 0 and td is not None and sid in td.items else None
    return {"icon": site.icon("item", iid), "name": tips.item_name(td, iid) or _("Objet inconnu"),
            "tip": matchview._item_tip(site, bank, td, iid), "url": url}


def _rune(site: Any, bank: dict[str, str], td: Any, rid: Any, tree: bool = False) -> dict[str, Any]:
    dd = site.module.dd
    name = dd.rune_name(rid) or (_("Arbre") if tree else "Rune")
    html = ""
    if td is not None:
        html = tips.tree_tip(td, rid, [], site.icon) if tree else tips.rune_tip(td, rid, site.icon)
    sid = str(rid or "")
    url = None
    if sid.isdigit() and int(sid) > 0 and td is not None and sid in td.runes:
        url = f"/public/lol/runes?arbre={sid}" if tree else f"/public/lol/rune/{sid}"
    return {"icon": site.icon("rune", rid), "name": name,
            "tip": matchview._reg(bank, f"{'t' if tree else 'r'}{rid}", html), "url": url}


def _spell(site: Any, bank: dict[str, str], td: Any, sid: Any) -> dict[str, Any]:
    dd = site.module.dd
    sp = dd.spell_icon_id(sid)
    icon = site.icon("spell", sp) if sp else None
    return {"icon": icon, "name": dd.spell_name(sid) or _("Sort"),
            "tip": matchview._reg(bank, f"s{sid}", tips.spell_tip(td, sid, icon) if td is not None else "")}


def champion_rows(site: Any, rows: list[dict[str, Any]], cid: str) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        if site.champ_id(_s(r)) == cid:
            out.append(r)
    return out


GAUGES = (("attack", lazy_gettext("Attaque"), "#ff8f5a"), ("defense", lazy_gettext("Défense"), "#4fa8ff"), ("magic", lazy_gettext("Magie"), "#4fd0e0"),
          ("difficulty", lazy_gettext("Difficulté"), "#e8b84a"))
TAG_FR = {**tips.TAG_FR}
FACTS = (("hp", lazy_gettext("Points de vie"), ""), ("armor", lazy_gettext("Armure"), ""), ("spellblock", lazy_gettext("Résistance magique"), ""),
         ("attackdamage", lazy_gettext("Dégâts d'attaque"), ""), ("attackrange", lazy_gettext("Portée"), ""), ("movespeed", lazy_gettext("Vitesse"), ""))
IMG_CAP = 24


def _paras(text: str) -> list[str]:
    return champdata.paragraphs(text)


def riot_view(site: Any, cid: str, name: str) -> dict[str, Any]:
    """Fiche Riot (championFull en cache disque) : jamais de téléchargement ici ; absente → état « en cours »."""
    dd = site.module.dd
    cf = champdata.of(dd)
    try:
        cf.schedule_refresh()  # tâche de fond (absent ou nouvelle version) : jamais bloquant
    except Exception:  # noqa: BLE001
        pass
    c = cf.get(cid)
    if not c:
        return {"state": "pending", "loading": cf.loading, "missing": []}
    wanted: list[tuple[str, str]] = []

    def img(kind: str, nm: str) -> str | None:
        url = site.icon_cached(kind, nm)
        if url is None:
            wanted.append((kind, nm))
        return url

    skins = []
    for sk in c["skins"]:
        n = sk["num"]
        kind, nm = ("splash", cid) if n == 0 else ("skin", f"{cid}_{n}")
        skins.append({**sk, "src": img(kind, nm), "label": sk["name"] if sk["name"] else _("Apparence %(n)s", n=n)})
    total = len(skins)
    skins = [x for x in skins if x["src"]] or skins[:1]  # seules les illustrations déjà en cache défilent ; les autres arrivent en fond
    abilities = [{"slot": "P", "name": c["passive"]["name"], "icon": img("passive", c["passive"]["img"]) if c["passive"]["img"] else None}]
    abilities += [{"slot": sp["slot"], "name": sp["name"], "icon": img("spell", sp["img"]) if sp["img"] else None}
                  for sp in c["spells"]]
    lore = c["lore"] or c["blurb"]
    paras = _paras(lore)
    blurb = c["blurb"] or (paras[0] if paras else "")
    if len(blurb) > 260:
        blurb = blurb[:260].rsplit(" ", 1)[0].rstrip(" ,;:.-") + "…"
    stats = c["stats"]
    mana = stats.get("mp") or 0
    return {"state": "ready", "c": c, "tags": [TAG_FR.get(t, t) for t in c["tags"]], "partype": c["partype"],
            "gauges": [{"key": k, "label": lab, "val": c["info"].get(k, 0), "pct": c["info"].get(k, 0) * 10, "color": col}
                       for k, lab, col in GAUGES],
            "facts": [{"label": lab, "val": stats.get(k)} for k, lab, _ in FACTS] + (
                [{"label": c["partype"] or _("Ressource"), "val": mana}] if mana and c["partype"] else []),
            "abilities": abilities, "skins": skins, "skins_total": total, "skins_loaded": sum(1 for x in skins if x["src"]),
            "lore": paras, "blurb": blurb, "lore_more": len(paras) > 1 or len(lore) > len(blurb) + 40,
            "missing": sorted(dict.fromkeys(wanted), key=lambda k: {"passive": 0, "spell": 0, "splash": 1}.get(k[0], 2))[:IMG_CAP * 2]}


SLOT_KEY = {"P": "Passif", "Q": "Q", "W": "W", "E": "E", "R": "R"}


def skills_view(riot: dict[str, Any]) -> list[dict[str, Any]]:
    """Passif + 4 compétences prêts à afficher : texte brut en paragraphes (la description courte quand l'infobulle a
    des trous), tableau par rang (délai, coût, portée) construit depuis cooldownBurn/costBurn/rangeBurn."""
    c = riot["c"]
    icons = {a["slot"]: a.get("icon") for a in riot.get("abilities") or []}
    p = c["passive"]
    out = [{"slot": "P", "key": "Passif", "name": p["name"] or "Passif", "icon": icons.get("P"), "kind": "Passif", "ultimate": False,
            "desc": _paras(p["desc"]), "tip": [], "table": None, "resource": ""}]
    for sp in c["spells"]:
        desc = _paras(sp["desc"] or (sp["tip"] if sp["tip_ok"] else ""))
        tip = _paras(sp["tip"]) if sp["tip_ok"] and sp["tip"] and sp["tip"] != sp["desc"] else []
        out.append({"slot": sp["slot"], "key": sp["slot"], "name": sp["name"] or sp["slot"], "icon": icons.get(sp["slot"]),
                    "kind": "Active", "ultimate": sp["slot"] == "R", "desc": desc, "tip": tip,
                    "table": champdata.rank_table(sp), "resource": sp["cost_type"] or c["partype"]})
    return out


def _population(cf: Any) -> dict[str, list[tuple[float, float]]]:
    cached = getattr(cf, "_pop_cache", None)
    if cached and cached[0] == id(cf.champs) and cached[1]:
        return cached[2]
    pop = champdata.population(cf.champs)
    try:
        cf._pop_cache = (id(cf.champs), True, pop)
    except AttributeError:
        pass
    return pop


def calc_view(site: Any, riot: dict[str, Any]) -> dict[str, Any]:
    """Calculateur de statistiques : tuiles (niveaux 1 et 18 affichés sans JavaScript, comparaison à tous les champions)
    et configuration compacte pour le calcul en direct (même formules, mêmes arrondis)."""
    cf = champdata.of(site.module.dd)
    c = riot["c"]
    st = c["stats"]
    pop = _population(cf)
    res_label, res_noun = champdata.resource_labels(c["partype"])
    tiles, conf = [], []
    for d in champdata.STAT_DEFS:
        key, label, noun, _bk, pk, mode, dec, unit = d
        if key in champdata.POP_NEEDS and not champdata.has_resource(st):
            continue
        if key == "mp":
            label, noun = res_label, res_noun
        elif key == "mpregen":
            label, noun = _("Régénération %(res_noun)s par 5 s", res_noun=res_noun), _("de régénération %(res_noun)s", res_noun=res_noun)
        levels = {}
        for lv in (1, champdata.LEVELS):
            v = champdata.stat_value(st, d, lv)
            cmp = champdata.compare(champdata.pop_values(pop[key], d, lv), v, dec)
            mx = cmp["max"] or 1
            levels[lv] = {"txt": champdata.fr_num(v, dec) + unit, "text": champdata.compare_text(noun, cmp),
                          "fill": round(min(100.0, 100 * v / mx), 1), "mean": round(min(100.0, 100 * cmp["mean"] / mx), 1)}
        per = champdata._num(st.get(pk)) if pk else 0.0
        tiles.append({"key": key, "label": label, "unit": unit, "dec": dec, "levels": levels,
                      "per": ("+" + champdata.fr_num(per, 3 if dec == 3 else 2) + (" %" if mode == "as" else "") + _(" par niveau")) if per else "",
                      "base": champdata.fr_num(champdata._num(st.get(d[3])), dec) + unit})
        conf.append({"k": key, "m": mode, "d": dec, "u": unit, "n": noun, "b": champdata._num(st.get(d[3])), "p": per,
                     "pop": [[round(b, 3), round(p_, 3)] for b, p_ in pop[key]]})
    return {"tiles": tiles, "conf": {"s": conf}, "total": len(cf.champs), "version": cf.version,
            "no_resource": not champdata.has_resource(st)}


def _build_view(site: Any, mine: list[dict[str, Any]], td: Any, bank: dict[str, str]) -> dict[str, Any]:
    """Builds de la communauté (inventaires finaux) avec icônes et infobulles : même modèle pour l'onglet Builds et Analyse."""
    boots = completed = None
    if td is not None:
        boots = {int(i) for i, it in td.items.items() if "1001" in (it.get("f") or [])} | {1001}
        completed = lambda iid: ((td.items.get(str(iid)) or {}).get("c") or 9999) >= 1500  # noqa: E731
    b = an.builds(mine, boots, completed)
    for key in ("boots", "starters", "items"):
        b[key] = [dict(x, item=_item(site, bank, td, x["ids"][0]), low=x["games"] < cs.LOW) for x in b[key]]
    for key in ("combos3", "combos5"):
        b[key] = [dict(x, items=[_item(site, bank, td, i) for i in x["ids"]], low=x["games"] < cs.LOW) for x in b[key]]
    return b


def _takeaways(site: Any, mine: list[dict[str, Any]], td: Any, bank: dict[str, str]) -> list[dict[str, Any]]:
    """« À retenir » du rail droit : règles de ``champstats.takeaways`` (5 parties minimum par affirmation)."""
    mate = None
    best = an.duels_synergies(mine, min_games=cs.CLAIM, top=1)["mates"]["best"]
    if best:
        m0 = best[0]
        mate = dict(m0, champ=site.champ({"champion_id": m0["key"], "champion": m0["champion"]}))
    build = None
    b = _build_view(site, mine, td, bank)
    top = next((x for x in b["combos3"] if x["games"] >= cs.CLAIM), None)
    if top:
        build = {"names": [i["name"] for i in top["items"]], "games": top["games"], "winrate": top["winrate"], "items": top["items"]}
    return cs.takeaways(mine, mate, build)


def analyse_view(site: Any, mine: list[dict[str, Any]], td: Any, bank: dict[str, str], sort: str = "winrate") -> dict[str, Any]:
    """Onglet « Analyse » (partie synchrone, tout en mémoire) ; les calculs sur chronologies viennent de la route."""
    roles = cs.role_performance(mine)
    dur = cs.duration_curve(mine)
    peak = max((r["games"] for r in roles), default=0) or 1
    dm = cs.damage_mix(mine)
    avg = cs.averages(mine)
    spells = [dict(x, **_spell(site, bank, td, x["id"])) for x in cs.single_spells(mine)]
    duels = cs.duel_table(mine, sort=sort)
    for kind in ("opponents", "mates"):
        duels[kind] = [dict(x, champ=site.champ({"champion_id": x["key"], "champion": x["champion"]})) for x in duels[kind]]
    fm = cs.fine_means(mine)
    recs = []
    for rec in cs.records(mine):
        recs.append(dict(rec, p=site.player(rec["uid"]), url=f"{site_base(site)}/partie/{rec['mid']}",
                         ago=logic.ago(rec["end_ts"], site.now) if rec["end_ts"] else ""))
    return {"n": len(mine), "low": len(mine) < cs.LOW, "low_at": cs.LOW, "roles": roles, "role_peak": peak,
            "role_unknown": len(mine) - sum(r["games"] for r in roles),
            "dur": dur, "dur_svg": statcharts.duration_svg(dur), "dur_n": sum(b["games"] for b in dur),
            "dmg": dm, "avg": avg, "spells": spells, "builds": _build_view(site, mine, td, bank), "duels": duels,
            "fine": fm, "records": recs}


def patch_view(rows: list[dict[str, Any]], windows: list[tuple[float, str]], changes: list[dict[str, Any]]) -> dict[str, Any]:
    """Évolution par patch : points, courbe SVG avec repères de modification, liste des changements."""
    evo = cs.patch_evolution(rows, windows)
    svg = statcharts.patch_svg(evo["points"], [c["patch"] for c in changes])
    return {**evo, "svg": svg, "changes": changes}


def champion_view(site: Any, rows: list[dict[str, Any]], cid: str, tab: str, sort: str = "winrate") -> dict[str, Any] | None:
    mine = champion_rows(site, rows, cid)
    if not mine and not site.dd_has_champion(cid):
        return None
    tab = tab if tab in dict(TABS) else "vue"
    if mine:
        s0 = _s(mine[0])
        champ = site.champ(s0)
        splash = site.art("splash", s0)
    else:  # champion Data Dragon jamais joué par la communauté : fiche Riot seule, sans 404
        champ = site.champ({"champion": cid})
        splash = site.icon("splash", cid)
    summ = _fmt(an.summary(mine))
    bank: dict[str, str] = {}
    td = _td(site)
    view: dict[str, Any] = {"cid": cid, "champ": champ, "splash": splash, "tab": tab, "tabs": TABS,
                            "sum": summ, "bank": bank, "total_rows": len(rows), "community": bool(mine)}
    view["riot"] = riot_view(site, cid, champ["name"])
    if not mine:
        view["tabs"] = tuple(t for t in TABS if t[0] not in COMMUNITY_TABS)
    if view["riot"].get("state") == "ready":
        if tab == "competences":
            view["skills"] = skills_view(view["riot"])
        elif tab == "statistiques":
            view["calc"] = calc_view(site, view["riot"])
    if not mine:
        return view
    view["takeaways"] = _takeaways(site, mine, td, bank)
    if tab == "analyse":
        view["an"] = analyse_view(site, mine, td, bank, sort)
    if tab == "vue":
        view["top_players"] = [dict(_fmt(p), p=site.player(p["uid"])) for p in an.champion_players(mine)][:6]
        view["weeks"] = an.weekly(mine)[-26:]
        view["roles"] = an.by_role(mine)
        known = sum(r["games"] for r in view["roles"])
        view["role_known"] = known
        view["role_unknown"] = len(mine) - known
        view["weeks_svg"] = statcharts.lines_svg(
            [{"label": "Winrate hebdomadaire (%)", "color": statcharts.BLUE, "max": 100,
              "values": [w["winrate"] for w in view["weeks"]], "unit": " %"}], uid="wk", title=_("Évolution du winrate par semaine"))
    elif tab == "builds":
        view["builds"] = _build_view(site, mine, td, bank)
    elif tab == "runes":
        rn = an.runes(mine)
        rn["keystones"] = [dict(x, rune=_rune(site, bank, td, x["id"]), tree=_rune(site, bank, td, x["tree"], True))
                           for x in rn["keystones"]]
        rn["primary"] = [dict(x, rune=_rune(site, bank, td, x["id"], True)) for x in rn["primary"]]
        rn["secondary"] = [dict(x, rune=_rune(site, bank, td, x["id"], True)) for x in rn["secondary"]]
        view["runes"] = rn
        view["spells"] = [dict(x, list=[_spell(site, bank, td, i) for i in x["ids"]]) for x in an.spells(mine)]
    elif tab == "confrontations":
        ms = an.matchups(mine)
        by_key = {}
        for r in mine:
            if r["opp"]:
                by_key.setdefault(r["opp"][0], r["opp"][1])
        view["matchups"] = [dict(x, champ=site.champ({"champion_id": x["key"], "champion": x["champion"]})) for x in ms]
        view["matchup_known"] = sum(1 for r in mine if r["opp"])
        view["duels"] = duels_view(site, mine)
    elif tab == "joueurs":
        view["players"] = [dict(_fmt(p), p=site.player(p["uid"])) for p in an.champion_players(mine)]
    elif tab == "parties":
        wanted = {(r["mid"], r["uid"]) for r in mine}
        games = [g for g in site.games if (g["match_id"], str(g["user_id"])) in wanted and not g["s"].get("remake")]
        games.sort(key=lambda g: (g["s"].get("end_ts") or 0), reverse=True)
        view["games"] = [{**site.game(g), "p": site.player(g["user_id"]), "url": f"{site_base(site)}/partie/{g['match_id']}"}
                         for g in games[:25]]
        view["games_total"] = len(games)
    return view


def duels_view(site: Any, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Duels (adversaires directs) et synergies (champions alliés) avec icônes ; effectif minimal ``MIN_DUEL``."""
    d = an.duels_synergies(rows)

    def dress(lst: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [dict(x, champ=site.champ({"champion_id": x["key"], "champion": x["champion"]})) for x in lst]
    for kind in ("opponents", "mates"):
        d[kind] = {k: dress(v) for k, v in d[kind].items()}
    d["any"] = any(d[k][b] for k in ("opponents", "mates") for b in ("best", "worst"))
    return d


def player_insights(site: Any, uid: str, player_rows: list[dict[str, Any]], all_rows: list[dict[str, Any]],
                    lane_by_match: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Observations par règles et « Duels et synergies » de la fiche Analyse. Membre inconnu ou masqué (absent de
    ``site.by_uid``) : rien n'est calculé."""
    if uid not in getattr(site, "by_uid", {}):
        return {"obs": insights.observations([], hidden=True), "duels": None, "mates": []}
    partners = an.partners(player_rows, all_rows)
    names = {p["uid"]: site.player(p["uid"])["name"] for p in partners if p["uid"] in site.by_uid}
    obs = insights.observations(player_rows, lane_by_match, partners, names)
    mates = [dict(p, p=site.player(p["uid"])) for p in partners if p["uid"] in site.by_uid]
    return {"obs": obs, "duels": duels_view(site, player_rows), "mates": mates,
            "mates_best": [m for m in mates if m["winrate"] > 50][:3],
            "mates_worst": sorted((m for m in mates if m["winrate"] < 50), key=lambda m: (m["winrate"], -m["games"]))[:3]}


def site_base(site: Any) -> str:
    from .public import BASE
    return BASE


#: records communautaires fins (meilleure partie unique d'un membre visible) : (statistique, titre)
FINE_RECORDS = (("soloKills", lazy_gettext("Plus de kills en solo")), ("skillshotsDodged", lazy_gettext("Plus de compétences esquivées")),
                ("visionScoreAdvantageLaneOpponent", lazy_gettext("Meilleur avantage de vision sur son adversaire")),
                ("controlWardsPlaced", lazy_gettext("Plus de balises de contrôle posées")), ("wardTakedowns", lazy_gettext("Plus de balises détruites")),
                ("turretPlatesTaken", lazy_gettext("Plus de plaques de tourelle")), ("enemyChampionImmobilizations", lazy_gettext("Plus d'immobilisations")),
                ("saveAllyFromDeath", lazy_gettext("Plus d'alliés sauvés")), ("epicMonsterSteals", lazy_gettext("Plus de monstres épiques volés")),
                ("multikills", lazy_gettext("Plus de multi-kills")))


def fine_records(site: Any, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Meilleure partie de chaque statistique fine parmi les membres VISIBLES (``rows`` ne contient que ceux-là)."""
    out = []
    for key, title in FINE_RECORDS:
        best = None
        for r in rows:
            v = (r.get("fine") or {}).get(key)
            if v is not None and v > 0 and (best is None or (v, r["end_ts"] or 0) > (best[0], best[1]["end_ts"] or 0)):
                best = (v, r)
        if best:
            v, r = best
            out.append({"title": title, "value": fine.fmt(key, v), "who": site.player(r["uid"]),
                        "champ": site.champ({"champion_id": r["champion_id"], "champion": r["champion"]}),
                        "url": f"{site_base(site)}/partie/{r['mid']}", "ago": logic.ago(r["end_ts"], site.now) if r["end_ts"] else "",
                        "win": r["win"]})
    return out


def stats_view(site: Any, rows: list[dict[str, Any]]) -> dict[str, Any]:
    def player(uid: str) -> dict[str, Any]:
        return site.player(uid)
    hours = an.by_hour(rows)
    rk = an.rankings(rows)
    specs = (("kda", _("Meilleur KDA moyen"), lambda a: f"{logic.fmt_num(a['kda'], 2)} KDA"),
             ("kills", _("Plus de kills"), lambda a: f"{a['kills']} kills"),
             ("cs_min", _("Meilleur CS/min"), lambda a: f"{logic.fmt_num(a['cs_min'], 1)} CS/min"),
             ("vision", _("Meilleur score de vision"), lambda a: _("%(fmt_num)s de vision", fmt_num=logic.fmt_num(a['vision'], 1))),
             ("penta", _("Plus de pentakills"), lambda a: f"{a['penta']} penta{'s' if a['penta'] > 1 else ''}"))
    ranking = [{"key": k, "title": t, "rows": [{"p": player(a["uid"]), "value": f(a), "games": a["games"]}
                                              for a in rk[k]]} for k, t, f in specs]
    perf = an.champion_performance(rows)
    for key in ("best", "worst"):
        perf[key] = [dict(_fmt(c), champ=site.champ({"champion_id": c["champion_id"], "champion": c["champion"]}))
                     for c in perf[key]]
    pairs = [dict(d, a=player(d["uids"][0]), b=player(d["uids"][1])) for d in an.duos(rows)[:10]]
    return {"sum": _fmt(an.summary(rows)), "n": len(rows), "full_n": sum(1 for r in rows if r["full"]),
            "roles": an.by_role(rows), "queues": an.by_queue(rows), "hours": hours, "weekdays": an.by_weekday(rows),
            "heat": statcharts.heatmap_svg(an.heatmap(rows)), "durations": an.by_duration(rows),
            "impact": an.objectives_impact(rows), "duos": pairs, "ranking": ranking, "perf": perf,
            "fine_records": fine_records(site, rows), "fine_n": sum(1 for r in rows if r.get("fine")),
            "min_games": an.MIN_GAMES, "min_duo": an.MIN_DUO,
            "peak_hour": max((h["games"] for h in hours), default=0) or 1}


def player_analysis(site: Any, player_rows: list[dict[str, Any]], community: list[dict[str, Any]],
                    sort: str = "parties") -> dict[str, Any]:
    rep = an.player_report(player_rows, community)
    champs = []
    for c in rep["champions"]:
        champs.append(dict(_fmt(c), champ=site.champ({"champion_id": c["champion_id"], "champion": c["champion"]})))
    keys = {"parties": lambda c: (-c["games"], -(c["winrate"] or 0), c["champ"]["name"].lower()),
            "winrate": lambda c: (-(c["winrate"] or 0), -c["games"], c["champ"]["name"].lower()),
            "kda": lambda c: (-(c["kda"] or 0), -c["games"], c["champ"]["name"].lower()),
            "cs": lambda c: (-(c["cs_min"] or 0), -c["games"], c["champ"]["name"].lower()),
            "nom": lambda c: (c["champ"]["name"].lower(), -c["games"])}
    sort = sort if sort in keys else "parties"
    champs.sort(key=keys[sort])
    ev = rep["evolution"]
    kda_svg = statcharts.lines_svg(
        [{"label": _("KDA par partie"), "color": statcharts.BLUE, "values": [e["kda"] for e in ev],
          "wins": [e["win"] for e in ev], "unit": ""}], uid="kda", title=_("Évolution du KDA sur les dernières parties"))
    wr_svg = statcharts.lines_svg(
        [{"label": _("Winrate glissant sur 10 parties (%(u)s)", u="%"), "color": statcharts.RED, "max": 100,
          "values": [e["winrate"] for e in ev], "unit": " %"}], uid="wrl", title=_("Évolution du winrate"))
    for c in rep["compare"]:
        c["txt"] = f"{'+' if c['diff'] > 0 else ('−' if c['diff'] < 0 else '')}{abs(c['diff'])} %"
    return {**rep, "sum": _fmt(rep["summary"]), "champions": champs, "sort": sort, "sorts": ANALYSE_SORTS,
            "kda_svg": kda_svg, "wr_svg": wr_svg, "roles": [_fmt(r) for r in rep["roles"]],
            "peak_hour": max((h["games"] for h in rep["hours"]), default=0) or 1, "min_games": an.MIN_GAMES,
            "full_n": sum(1 for r in player_rows if r["full"])}
