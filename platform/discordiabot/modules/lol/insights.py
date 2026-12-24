"""Moteur d'observations par règles sur les parties d'un joueur (fonctions PURES : ni réseau, ni base).

Entrées : les lignes d'``analytics.build_rows`` du joueur (une par partie, remakes exclus), des mesures de phase de lane
facultatives (``lane`` : match_id → {"gold_diff15", "deaths15"}) et des noms de coéquipiers membres (``names``).

Règles
------
- Rien du tout sous ``MIN_GAMES`` (10) parties : ``enough`` est faux et la liste vide. Un membre ou un compte masqué
  n'a jamais d'observation (``hidden=True`` → liste vide).
- Chaque règle compare deux groupes et ne produit une phrase QUE si les deux groupes ont assez de parties (``MIN_GROUP``,
  5 ; 4 pour les mesures de chronologie ; ``MIN_MATE`` = 3 pour un coéquipier) ET si l'écart est net : au moins 15 points
  de winrate (20 si un groupe a moins de 10 parties). Les chiffres affichés sont exacts, jamais arrondis à l'avantage.
- Aucune formulation causale : le vocabulaire est « corrélé », « coïncide », « s'observe » ; jamais « à cause de ».
- Observations fines (``fine_observations``, objet ``challenges``) : effectif minimal ``MIN_FINE`` (5) parties avec
  statistiques fines par comparaison ; comparaison à l'adversaire direct des MÊMES parties (écart relatif d'au moins
  ``FINE_REL`` = 20 % et écart absolu minimal) ou victoires contre défaites (écart d'au moins 30 %). Même vocabulaire
  prudent : « écart corrélé », « mesuré », jamais de cause.
- Chaque observation : {key, severity (« high » | « medium » | « low »), text, evidence {n, valeur, ref}} ; ``n`` =
  parties concernées, ``valeur`` = chiffre principal (winrate en %, ou moyenne) et ``ref`` = valeur de comparaison.
  La liste est triée par importance décroissante (écart × racine de l'effectif).
"""
from __future__ import annotations

from collections import defaultdict
from statistics import median
from typing import Any, Iterable

from . import clock
from . import fine as fine_mod
from discordiabot.i18n import _, lazy_gettext, localize_number

MIN_GAMES = 10       # parties minimum pour afficher quoi que ce soit
MIN_GROUP = 5        # parties minimum par groupe comparé
MIN_LANE_GROUP = 4   # idem pour les mesures de chronologie (moins de parties disposent d'une chronologie)
MIN_MATE = 3         # parties ensemble minimum pour un coéquipier
GAP = 15.0           # écart net de winrate (points)
GAP_SMALL = 20.0     # écart exigé quand un groupe a moins de 10 parties
SESSION_GAP = 3600   # une partie qui démarre moins d'une heure après la fin de la précédente est dans la même soirée
MAX_ITEMS = 8
DAYPARTS = ((lazy_gettext("la nuit (0 h - 6 h)"), 0, 6), (lazy_gettext("le matin (6 h - 12 h)"), 6, 12), (lazy_gettext("l'après-midi (12 h - 18 h)"), 12, 18),
            (lazy_gettext("la soirée (18 h - 24 h)"), 18, 24))
WEEKDAYS = (lazy_gettext("le lundi"), lazy_gettext("le mardi"), lazy_gettext("le mercredi"), lazy_gettext("le jeudi"), lazy_gettext("le vendredi"), lazy_gettext("le samedi"), lazy_gettext("le dimanche"))


def _wr(rows: list[dict[str, Any]]) -> tuple[int, int, float]:
    n = len(rows)
    w = sum(1 for r in rows if r["win"])
    return n, w, (100.0 * w / n if n else 0.0)


def _p(x: float) -> str:
    return f"{round(x)} %"


def _d(x: float, nd: int = 2) -> str:
    return localize_number(f"{x:.{nd}f}")


def _games(n: int) -> str:
    return _("%(n)s partie%(v)s", n=n, v='s' if n > 1 else '')


def _net(n1: int, n2: int, diff: float) -> bool:
    """Écart assez net pour des groupes de cette taille."""
    return abs(diff) >= (GAP if min(n1, n2) >= 10 else GAP_SMALL)


def _obs(key: str, text: str, n: int, valeur: float, ref: float | None, diff: float, n_min: int) -> dict[str, Any]:
    importance = abs(diff) * (min(n_min, 25) ** 0.5)
    return {"key": key, "severity": "high" if importance >= 90 else ("medium" if importance >= 55 else "low"),
            "text": text, "evidence": {"n": n, "valeur": round(valeur, 1), "ref": None if ref is None else round(ref, 1)},
            "_imp": importance}


def sessions(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Parties triées avec leur rang dans la soirée (``pos``) et le résultat de la partie précédente de la même soirée
    (``prev_win``, None pour la première). Une soirée = parties enchaînées à moins d'une heure d'intervalle."""
    rs = sorted((r for r in rows if r.get("end_ts")), key=lambda r: (r["end_ts"], r["mid"]))
    out, pos, prev = [], 0, None
    for r in rs:
        start = r["end_ts"] - (r.get("duration") or 0)
        if prev is not None and start - prev["end_ts"] <= SESSION_GAP:
            pos += 1
        else:
            pos, prev = 1, None
        out.append({**r, "pos": pos, "prev_win": None if prev is None else bool(prev["win"])})
        prev = r
    return out


def _fatigue(rs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    s = sessions(rs)
    first = [r for r in s if r["pos"] == 1]
    second = [r for r in s if r["pos"] == 2]
    late = [r for r in s if r["pos"] >= 3]
    n1, _w1, p1 = _wr(first)
    n2, _w2, p2 = _wr(second)
    n3, _w3, p3 = _wr(late)
    if n1 >= MIN_GROUP and n3 >= MIN_GROUP and _net(n1, n3, p3 - p1):
        worse = p3 < p1
        mid = _(", %(p)s à la 2e (%(games)s)", p=_p(p2), games=_games(n2)) if n2 >= MIN_GROUP else ""
        text = (_("Winrate de %(p)s à partir de la 3e partie d'une même soirée (%(games)s) contre %(p_2)s en 1re partie (%(games_2)s)%(mid)s : l'écart est corrélé à l'enchaînement, %(v)s au fil de la soirée (corrélation, pas une cause).", p=_p(p3), games=_games(n3), p_2=_p(p1), games_2=_games(n1), mid=mid, v=_("la forme baisse") if worse else _("vous semblez monter en régime")))
        out.append(_obs("session_streak", text, n1 + n3, p3, p1, p3 - p1, min(n1, n3)))
    after_l = [r for r in s if r["prev_win"] is False]
    after_w = [r for r in s if r["prev_win"] is True]
    nl, _wl, pl = _wr(after_l)
    nw, _ww, pw = _wr(after_w)
    if nl >= MIN_GROUP and nw >= MIN_GROUP and _net(nl, nw, pl - pw):
        text = (_("Winrate de %(p)s dans la partie qui suit une défaite (%(games)s) contre %(p_2)s après une victoire (%(games_2)s), dans la même soirée : écart corrélé à l'enchaînement des résultats, sans lien de cause établi.", p=_p(pl), games=_games(nl), p_2=_p(pw), games_2=_games(nw)))
        out.append(_obs("after_defeat", text, nl + nw, pl, pw, pl - pw, min(nl, nw)))
    return out


def _slots(rows: list[dict[str, Any]], keyf) -> tuple[Any, Any, dict[Any, list]] | None:
    g: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        k = keyf(r)
        if k is not None:
            g[k].append(r)
    ok = {k: v for k, v in g.items() if len(v) >= MIN_GROUP}
    if len(ok) < 2:
        return None
    best = max(ok, key=lambda k: (_wr(ok[k])[2], len(ok[k]), -k))
    worst = min(ok, key=lambda k: (_wr(ok[k])[2], -len(ok[k]), k))
    return (best, worst, ok) if best != worst else None


def _time(rs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []

    def part(r):
        h = r.get("hour")
        return None if h is None else next(i for i, (_l, lo, hi) in enumerate(DAYPARTS) if lo <= h < hi)
    for key, keyf, name in (("daypart", part, lambda k: DAYPARTS[k][0]), ("weekday", lambda r: r.get("weekday"), lambda k: WEEKDAYS[k])):
        res = _slots(rs, keyf)
        if not res:
            continue
        best, worst, ok = res
        nb, _wb, pb = _wr(ok[best])
        nw, _ww, pw = _wr(ok[worst])
        if not _net(nb, nw, pb - pw):
            continue
        text = (_("Meilleur créneau : %(name)s, %(p)s de victoires (%(games)s) ; moins bon : %(name_2)s, %(p_2)s (%(games_2)s). L'écart coïncide avec le moment de jeu, il n'en prouve pas la cause (fuseau %(tz)s, créneaux de %(MIN_GROUP)s parties minimum).", name=name(best), p=_p(pb), games=_games(nb), name_2=name(worst), p_2=_p(pw), games_2=_games(nw), MIN_GROUP=MIN_GROUP, tz=clock.NAME))
        out.append(_obs(f"slot_{key}", text, nb + nw, pb, pw, pb - pw, min(nb, nw)))
    return out


def _champions(rs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    n, _w, base = _wr(rs)
    g: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rs:
        g[r["key"]].append(r)
    stats = [(rows[0]["champion"], *_wr(rows)) for rows in g.values() if len(rows) >= MIN_GROUP]
    out = []
    if stats:
        name, cn, _cw, cp = max(stats, key=lambda x: (x[3], x[1], x[0]))
        if cp - base >= GAP and cp > 50:
            out.append(_obs("champion_best", _("Meilleur champion : %(name)s, %(p)s de victoires sur %(games)s, contre %(p_2)s toutes parties confondues (%(games_2)s).", name=name, p=_p(cp), games=_games(cn), p_2=_p(base), games_2=_games(n)), cn, cp, base, cp - base, cn))
        name, cn, _cw, cp = min(stats, key=lambda x: (x[3], -x[1], x[0]))
        if base - cp >= GAP and cp < 50:
            out.append(_obs("champion_worst", _("Champion le plus difficile : %(name)s, %(p)s de victoires sur %(games)s, contre %(p_2)s toutes parties confondues (%(games_2)s).", name=name, p=_p(cp), games=_games(cn), p_2=_p(base), games_2=_games(n)), cn, cp, base, cp - base, cn))
    return out


def _lane(rs: list[dict[str, Any]], lane: dict[str, dict[str, Any]] | None) -> list[dict[str, Any]]:
    out = []
    if not lane:
        return out
    gold = [(r, lane[r["mid"]].get("gold_diff15")) for r in rs if r["mid"] in lane]
    gold = [(r, v) for r, v in gold if v is not None]
    ahead = [r for r, v in gold if v > 0]
    behind = [r for r, v in gold if v < 0]
    na, _wa, pa = _wr(ahead)
    nb, _wb, pb = _wr(behind)
    if na >= MIN_LANE_GROUP and nb >= MIN_LANE_GROUP and _net(na, nb, pa - pb):
        out.append(_obs("gold15", _("Avec de l'avance d'or à 15 min, %(p)s de victoires (%(games)s) ; en retard, %(p_2)s (%(games_2)s) : l'avance d'or à 15 min est fortement corrélée au résultat (parties avec chronologie).", p=_p(pa), games=_games(na), p_2=_p(pb), games_2=_games(nb)),
                        na + nb, pa, pb, pa - pb, min(na, nb)))
    deaths = [(r, lane[r["mid"]].get("deaths15")) for r in rs if r["mid"] in lane]
    deaths = [(r, v) for r, v in deaths if v is not None]
    early = [r for r, v in deaths if v >= 2]
    clean = [r for r, v in deaths if v == 0]
    ne, _we, pe = _wr(early)
    nc, _wc, pc = _wr(clean)
    if ne >= MIN_LANE_GROUP and nc >= MIN_LANE_GROUP and _net(ne, nc, pe - pc):
        out.append(_obs("early_deaths", _("Avec 2 morts ou plus avant 15 min, %(p)s de victoires (%(games)s) contre %(p_2)s sans mort précoce (%(games_2)s) : les défaites coïncident avec un début de partie coûteux (corrélation).", p=_p(pe), games=_games(ne), p_2=_p(pc), games_2=_games(nc)),
                        ne + nc, pe, pc, pe - pc, min(ne, nc)))
    return out


def _vision(rs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    wins = [r for r in rs if r["win"]]
    losses = [r for r in rs if not r["win"]]
    if len(wins) < MIN_GROUP or len(losses) < MIN_GROUP:
        return []
    vw = sum(r["vision_min"] for r in wins) / len(wins)
    vl = sum(r["vision_min"] for r in losses) / len(losses)
    if vl <= 0 or abs(vw - vl) / max(vw, vl) < 0.15:
        return []
    med = median(r["vision_min"] for r in rs)
    hi = [r for r in rs if r["vision_min"] > med]
    lo = [r for r in rs if r["vision_min"] <= med]
    nh, _wh, ph = _wr(hi)
    nl, _wl, pl = _wr(lo)
    split = (_(" ; au-dessus de votre médiane (%(d)s/min), %(p)s de victoires (%(games)s) contre %(p_2)s en dessous (%(games_2)s)", d=_d(med), p=_p(ph), games=_games(nh), p_2=_p(pl), games_2=_games(nl))
             if nh >= MIN_GROUP and nl >= MIN_GROUP else "")
    side = _("plus haute") if vw > vl else _("plus basse")
    rel = 100.0 * (vw - vl) / vl
    return [_obs("vision", _("Vision moyenne de %(d)s/min dans vos victoires (%(games)s) contre %(d_2)s/min dans vos défaites (%(games_2)s)%(split)s : une vision %(side)s s'observe dans les victoires (corrélation, pas une cause).", d=_d(vw), games=_games(len(wins)), d_2=_d(vl), games_2=_games(len(losses)), split=split, side=side),
                 len(rs), vw, vl, rel / 2.0, min(len(wins), len(losses)))]


def _mates(rs: list[dict[str, Any]], partners: list[dict[str, Any]] | None, names: dict[str, str] | None) -> list[dict[str, Any]]:
    if not partners:
        return []
    n, _w, base = _wr(rs)
    names = names or {}
    good = [p for p in partners if p["games"] >= MIN_MATE and p.get("uid") in names]
    out = []
    if good:
        b = max(good, key=lambda p: (p["winrate"], p["games"]))
        w = min(good, key=lambda p: (p["winrate"], -p["games"]))
        if b["winrate"] - base >= GAP and b["winrate"] > 50:
            out.append(_obs("mate_best", _("Avec %(v)s, %(p)s de victoires sur %(games)s ensemble, contre %(p_2)s toutes parties confondues (%(games_2)s).", v=names[b['uid']], p=_p(b['winrate']), games=_games(b['games']), p_2=_p(base), games_2=_games(n)), b["games"], b["winrate"], base,
                            b["winrate"] - base, b["games"]))
        if w is not b and base - w["winrate"] >= GAP and w["winrate"] < 50:
            out.append(_obs("mate_worst", _("Avec %(v)s, %(p)s de victoires sur %(games)s ensemble, contre %(p_2)s toutes parties confondues (%(games_2)s) : écart corrélé, à relativiser sur un si petit effectif.", v=names[w['uid']], p=_p(w['winrate']), games=_games(w['games']), p_2=_p(base), games_2=_games(n)), w["games"], w["winrate"], base, w["winrate"] - base, w["games"]))
    return out


def observations(rows: Iterable[dict[str, Any]], lane: dict[str, dict[str, Any]] | None = None,
                 partners: list[dict[str, Any]] | None = None, names: dict[str, str] | None = None,
                 hidden: bool = False, limit: int = MAX_ITEMS) -> dict[str, Any]:
    """Observations classées (voir l'en-tête du module). ``hidden`` : membre ou compte masqué → toujours vide."""
    rs = [r for r in rows if not hidden]
    n = len(rs)
    res: dict[str, Any] = {"games": n, "min": MIN_GAMES, "enough": n >= MIN_GAMES, "items": []}
    if hidden or n < MIN_GAMES:
        return res
    items = (_fatigue(rs) + _time(rs) + _champions(rs) + _lane(rs, lane) + _vision(rs) + _mates(rs, partners, names))
    items.sort(key=lambda o: (-o["_imp"], o["key"]))
    res["items"] = [{k: v for k, v in o.items() if k != "_imp"} for o in items[:max(0, limit)]]
    return res


# --- observations fines (challenges) -------------------------------------------------------------------------------
MIN_FINE = 5
FINE_REL = 0.20      # écart relatif minimal face aux adversaires
FINE_WIN_REL = 0.30  # écart relatif minimal entre victoires et défaites
#: (statistique, verbe, complément, écart absolu minimal par partie) : « Vous esquivez 18 % de compétences ciblées de plus… »
FINE_OPP = (("skillshotsDodged", lazy_gettext("esquivez"), lazy_gettext("compétences ciblées"), 1.0), ("skillshotsHit", lazy_gettext("touchez"), lazy_gettext("compétences ciblées"), 1.0),
            ("soloKills", lazy_gettext("réalisez"), lazy_gettext("kills en solo"), 0.3), ("controlWardsPlaced", lazy_gettext("posez"), lazy_gettext("balises de contrôle"), 0.5),
            ("wardTakedowns", lazy_gettext("détruisez"), lazy_gettext("balises adverses"), 0.5), ("turretPlatesTaken", lazy_gettext("prenez"), lazy_gettext("plaques de tourelle"), 0.5),
            ("enemyChampionImmobilizations", lazy_gettext("infligez"), lazy_gettext("immobilisations"), 1.0),
            ("takedownsFirstXMinutes", lazy_gettext("participez à"), lazy_gettext("kills en début de partie"), 0.5))
FINE_WIN = (("soloKills", lazy_gettext("de kills en solo"), 0.3), ("controlWardsPlaced", lazy_gettext("de balises de contrôle posées"), 0.5),
            ("turretPlatesTaken", lazy_gettext("de plaques de tourelle"), 0.5), ("takedownsFirstXMinutes", lazy_gettext("de kills et assists en début de partie"), 0.5),
            ("dead_pct", lazy_gettext("de temps passé mort (en %(u)s de la partie)", u="%"), 1.0))


def _fmean(vals: list[float]) -> float:
    return sum(vals) / len(vals)


def fine_observations(games: Iterable[dict[str, Any]], limit: int = 4) -> list[dict[str, Any]]:
    """Observations fines d'un joueur à partir de ``profile.extract_games`` (``fine``, ``fine_ref``, ``win``). Chaque
    comparaison exige ``MIN_FINE`` parties ; vide sinon. Mêmes champs que ``observations`` (key, severity, text, evidence)."""
    gs = [g for g in games if g.get("fine")]
    out: list[dict[str, Any]] = []
    for key, verb, noun, min_abs in FINE_OPP:
        pairs = [(g["fine"][key], g["fine_ref"][key]) for g in gs if g.get("fine_ref") and g["fine"].get(key) is not None
                 and g["fine_ref"].get(key) is not None]
        if len(pairs) < MIN_FINE:
            continue
        mine, ref = _fmean([a for a, _b in pairs]), _fmean([b for _a, b in pairs])
        if ref <= 0 or abs(mine - ref) < min_abs or abs(mine - ref) / ref < FINE_REL:
            continue
        rel = 100.0 * (mine - ref) / ref
        more = rel > 0
        text = (_("Vous %(verb)s %(round)s %% de %(noun)s %(v)s que vos adversaires directs (%(d)s contre %(d_2)s par partie, %(games)s) : un écart mesuré, corrélé à votre façon de jouer, sans cause établie.", verb=verb, round=round(abs(rel)), noun=noun, v=_("de plus") if more else _("de moins"), d=_d(mine, 1), d_2=_d(ref, 1), games=_games(len(pairs))))
        out.append(_obs(f"fine_{key}", text, len(pairs), mine, ref, rel / 2.0, len(pairs)))
    for key, noun, min_abs in FINE_WIN:
        w = [g["fine"][key] for g in gs if g["win"] and g["fine"].get(key) is not None]
        l = [g["fine"][key] for g in gs if not g["win"] and g["fine"].get(key) is not None]
        if len(w) < MIN_FINE or len(l) < MIN_FINE:
            continue
        mw, ml = _fmean(w), _fmean(l)
        top = max(mw, ml)
        if top <= 0 or abs(mw - ml) < min_abs or abs(mw - ml) / top < FINE_WIN_REL:
            continue
        side = _("plus") if mw > ml else _("moins")
        text = (_("Vos victoires comptent en moyenne %(d)s %(noun)s contre %(d_2)s dans vos défaites (%(games)s et %(games_2)s) : vous en avez %(side)s quand vous gagnez ; l'écart est corrélé au résultat, ce n'est pas une cause.", d=_d(mw, 1), noun=noun, d_2=_d(ml, 1), games=_games(len(w)), games_2=_games(len(l)), side=side))
        out.append(_obs(f"fine_win_{key}", text, len(w) + len(l), mw, ml, 100.0 * (mw - ml) / top / 2.0, min(len(w), len(l))))
    out.sort(key=lambda o: (-o["_imp"], o["key"]))
    return [{k: v for k, v in o.items() if k != "_imp"} for o in out[:max(0, limit)]]
