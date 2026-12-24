"""Replay de la partie : modèle d'affichage pur (ni réseau ni base) de l'onglet « Replay » de la page de partie.

Entrée : la chronologie compacte (``detail.compact_timeline`` : ``pp`` = positions par minute, ``ev`` = événements
positionnés, ``lt`` = instant de la dernière image, ``f`` = or/xp/niveau/sbires) et le modèle de la page (``matchview``).
Sortie : charge utile JSON compacte pour le script de la page (jamais de puuid : les noms sont ceux déjà affichés,
« Joueur masqué » pour un membre masqué), journal d'événements, état initial statique (sans JavaScript) et mini-courbe d'or.

Coordonnées : ``pp`` et ``ev`` sont en centaines d'unités de jeu (0 à 149 ; carte de 0 à 14820, origine en bas à gauche) ;
l'image de la carte (512 × 512) a son origine en haut à gauche : x % = x / MAP × 100, y % = 100 − y / MAP × 100.
Pas de symétrie rouge → bleu ici : la carte est réelle, les deux bases sont visibles.
"""
from __future__ import annotations

from html import escape
from typing import Any

from . import heat
from discordiabot.i18n import _, lazy_gettext, ngettext

MAP = 148.2            # étendue de la carte en centaines d'unités
TEAM_CLS = {100: "blue", 200: "red"}
TOWERS, INHIBS = 11, 3  # bâtiments par équipe au départ (nexus inclus pour les tourelles)
LOG_CAP = 190
DRAGONS = ("", lazy_gettext("infernal"), lazy_gettext("des océans"), lazy_gettext("des montagnes"), lazy_gettext("des nuées"), "Hextech", lazy_gettext("chimtech"), lazy_gettext("ancestral"))
EPIC = {"d": "Dragon", "b": "Baron Nashor", "h": lazy_gettext("Héraut de la Faille"), "v": lazy_gettext("Larves du Néant"), "a": "Atakhan"}
MARK = {"k": "K", "d": "D", "b": "B", "h": "H", "v": "V", "a": "A", "t": "T", "i": "I", "p": "P"}
FIGHT_GAP = 18
FIGHT_CAP = 8
CHART_W, CHART_H = 300, 64


def clock(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 60}:{s % 60:02d}"


def pct(x: float, y: float) -> tuple[float, float]:
    """(gauche %, haut %) d'un point de jeu sur l'image de la carte, borné à la carte."""
    return round(min(max(x / MAP * 100, 0), 100), 2), round(min(max(100 - y / MAP * 100, 0), 100), 2)


def frame_times(n: int, lt: int) -> list[int]:
    """Instant (s) de chaque image : une par minute, la dernière à l'instant réel de fin (``lt``)."""
    ts = [i * 60 for i in range(n)]
    if n >= 2 and lt > ts[-2]:
        ts[-1] = lt
    return ts


def usable(tl: dict[str, Any] | None) -> bool:
    pp = (tl or {}).get("pp")
    return bool(isinstance(pp, list) and len(pp) >= 2 and isinstance(tl.get("f"), list) and len(tl["f"]) >= 2
                and not tl.get("empty"))


def state_of(tl: dict[str, Any] | None) -> str:
    """ok : positions disponibles ; pending : ancienne chronologie (rechargée en fond) ; none : Riot n'en a pas fourni
    ou chronologie absente / introuvable."""
    if not tl or tl.get("empty") or not tl.get("f"):
        return "none"
    if usable(tl):
        return "ok"
    return "none" if int(tl.get("tv") or 1) >= 2 else "pending"


def detect_fights(ev: list[list[Any]], team_of: dict[int, int], dur: int) -> list[dict[str, Any]]:
    """Repère les combats marquants (>= 2 kills rapprochés ou kill + objectif) pour les raccourcis de lecture."""
    kills = [e for e in ev if e[1] == "k"]
    epics = [e for e in ev if e[1] in EPIC]
    clusters: list[list[list[Any]]] = []
    for k in kills:
        if clusters and int(k[0]) - int(clusters[-1][-1][0]) <= FIGHT_GAP:
            clusters[-1].append(k)
        else:
            clusters.append([k])
    out: list[dict[str, Any]] = []
    for cl in clusters:
        t0, t1 = int(cl[0][0]), int(cl[-1][0])
        near = [e for e in epics if t0 - 15 <= int(e[0]) <= t1 + 15]
        if len(cl) < 2 and not near:
            continue
        bk = rk = 0
        for k in cl:
            who = team_of.get(int(k[4])) or {100: 200, 200: 100}.get(team_of.get(int(k[5])))
            if who == 100:
                bk += 1
            elif who == 200:
                rk += 1
        epic_lbl = ""
        if near:
            e = near[0]
            epic_lbl = (_("Dragon %(kind)s", kind=DRAGONS[int(e[6])]) if e[1] == "d" and len(e) > 6 and 0 < int(e[6]) < len(DRAGONS)
                        else str(EPIC[e[1]]))
        n = len(cl)
        lbl = ngettext("%(cnt)s kill", "%(cnt)s kills", n, cnt=n)
        if epic_lbl:
            lbl = f"{lbl} · {epic_lbl}"
        jump = min(max(0, t0 - 3), max(dur, 0))
        out.append({
            "t": jump, "t0": t0, "t1": t1, "clock": clock(t0), "kills": n,
            "blue": bk, "red": rk, "epic": epic_lbl, "label": lbl,
            "score": n * 2 + (2 if near else 0),
            "cls": "blue" if bk > rk else ("red" if rk > bk else ""),
        })
    if len(out) > FIGHT_CAP:
        top = sorted(sorted(out, key=lambda x: (-x["score"], x["t0"]))[:FIGHT_CAP], key=lambda x: x["t0"])
        return top
    return out


def _gold_series(frames: list, team_of: dict[int, int]) -> tuple[list[int], list[int]]:
    blue, red = [], []
    for fr in frames:
        b = r = 0
        for pid, vals in enumerate(fr, start=1):
            t = team_of.get(pid)
            if t == 100:
                b += int(vals[0])
            elif t == 200:
                r += int(vals[0])
        blue.append(b)
        red.append(r)
    return blue, red


def _chart(diff: list[int], times: list[int], dur: int, band: tuple[int, int] | None) -> str:
    """Mini-courbe d'écart d'or (positif = équipe bleue) ; le repère du curseur (``#rp-cur``) est déplacé par le script."""
    if len(diff) < 2 or dur <= 0:
        return ""
    top = max(max(abs(v) for v in diff), 500)
    mid = CHART_H / 2

    def xy(i: int) -> str:
        return f"{times[i] / dur * CHART_W:.1f},{mid - diff[i] / top * (mid - 4):.1f}"

    pts = " ".join(xy(i) for i in range(len(diff)))
    area = f"M0,{mid:.1f} L" + " L".join(xy(i) for i in range(len(diff))) + f" L{times[len(diff) - 1] / dur * CHART_W:.1f},{mid:.1f} Z"
    bd = ""
    if band:
        x0, x1 = band[0] / dur * CHART_W, band[1] / dur * CHART_W
        bd = f'<rect class="bd" x="{x0:.1f}" y="0" width="{max(x1 - x0, 2):.1f}" height="{CHART_H}"/>'
    return (f'<svg class="rp-chart" viewBox="0 0 {CHART_W} {CHART_H}" preserveAspectRatio="none" role="img" '
            f'aria-label="{escape(_("Écart d\'or entre les équipes au fil de la partie : positif en faveur de l\'équipe bleue"))}">'
            f'{bd}<path class="ar" d="{area}"/><line class="zero" x1="0" x2="{CHART_W}" y1="{mid}" y2="{mid}"/>'
            f'<polyline class="ln" points="{pts}"/><line id="rp-cur" class="cur" x1="0" x2="0" y1="0" y2="{CHART_H}"/></svg>')


def build(view: dict[str, Any], tl: dict[str, Any] | None, selected: int, base: str) -> dict[str, Any] | None:
    """Modèle de l'onglet. None si la partie n'a pas de détail complet (l'onglet n'existe alors pas)."""
    if not view.get("full"):
        return None
    st = state_of(tl)
    out: dict[str, Any] = {"state": st, "base": base}
    if st != "ok":
        return out
    players = sorted(view["players"], key=lambda r: r["pid"])
    pids = {r["pid"] for r in players}
    team_of = {r["pid"]: r["team"] for r in players}
    n = min(len(tl["pp"]), len(tl["f"]))
    pp = [[[int(q[0]), int(q[1])] for q in fr[:10]] for fr in tl["pp"][:n]]
    times = frame_times(n, int(tl.get("lt") or 0))
    dur = max(times[-1], 1)
    ev = []
    for e in tl.get("ev") or []:
        try:
            if e[1] in ("k", "d", "b", "h", "v", "a", "t", "i", "p") and int(e[0]) >= 0:
                ev.append(e)
        except (IndexError, TypeError, ValueError):
            continue
    ev.sort(key=lambda e: e[0])
    gb, gr = _gold_series(tl["f"][:n], team_of)
    diff = [b - r for b, r in zip(gb, gr)]
    sel = selected if selected in pids else 0
    turn = ((view.get("timeline") or {}).get("prob") or {}).get("turn")
    band = (turn["t0"], min(turn["t1"], dur)) if turn and turn.get("clear") else None

    cname = {r["pid"]: r["champ"]["name"] for r in players}
    log = []
    for i, e in enumerate(ev):
        k, t = e[1], int(e[0])
        if len(log) >= LOG_CAP:
            continue
        if k == "k":
            kil, vic = int(e[4]), int(e[5])
            who = team_of.get(kil) or {100: 200, 200: 100}.get(team_of.get(vic))
            if kil in pids:
                text = _("%(v)s élimine %(get)s", v=cname[kil], get=cname.get(vic, '?'))
                if len(e) > 6:
                    text += f" ({len(e) - 6} assist{'s' if len(e) > 7 else ''})"
            else:
                text = _("%(get)s est exécuté", get=cname.get(vic, '?'))
        elif k in EPIC:
            who = int(e[5]) or team_of.get(int(e[4]))
            text = (_("Dragon %(kind)s", kind=DRAGONS[int(e[6])]) if k == "d" and len(e) > 6 and 0 < int(e[6]) < len(DRAGONS)
                    else str(EPIC[k]))
            if int(e[4]) in pids:
                text += f" · {cname[int(e[4])]}"
        elif k == "p":  # plaque de tourelle : e[4] = équipe qui la perd
            lost = int(e[4])
            who = {100: 200, 200: 100}.get(lost)
            text = _("Plaque de tourelle prise (côté bleu)") if lost == 100 else _("Plaque de tourelle prise (côté rouge)")
        else:  # bâtiment : e[5] = équipe qui le perd
            lost = int(e[5])
            who = {100: 200, 200: 100}.get(lost)
            blue = lost == 100
            text = ((_("Inhibiteur bleu détruit") if blue else _("Inhibiteur rouge détruit")) if k == "i"
                    else (_("Tour bleue détruite") if blue else _("Tour rouge détruite")))
        grp = "fight" if k == "k" else ("obj" if k in EPIC or k in ("t", "i", "p") else "other")
        log.append({"i": i, "t": t, "clock": clock(t), "k": k, "grp": grp, "mark": MARK[k], "cls": TEAM_CLS.get(who, ""),
                    "text": text, "mine": bool(sel and ((k == "k" and sel in (int(e[4]), int(e[5]))) or
                                                          (k in EPIC and int(e[4]) == sel)))})
    init = []
    for r in players:
        x, y = pp[0][r["pid"] - 1]
        left, top = pct(x, y) if x >= 0 else (50.0, 50.0)
        init.append({"pid": r["pid"], "cls": TEAM_CLS.get(r["team"], ""), "left": left, "top": top,
                     "name": r["who"]["name"], "champ": r["champ"]["name"], "icon": r["champ"].get("icon"),
                     "letter": r["champ"].get("letter") or (r["champ"]["name"] or "?")[:1],
                     "on": r["pid"] == sel, "url": f"{base}?j={r['pid']}#replay"})
    teams = [{"cls": c, "id": tid, "name": _("Équipe bleue") if tid == 100 else _("Équipe rouge"),
              "gold": (gb if tid == 100 else gr)[0], "kills": 0, "towers": TOWERS, "inhibs": INHIBS, "plates": 0}
             for c, tid in (("blue", 100), ("red", 200))]
    fights = detect_fights(ev, team_of, dur)
    payload = {
        "p": [[r["pid"], 0 if r["team"] == 100 else 1, r["who"]["name"], r["champ"]["name"], r["champ"].get("icon") or "",
               r["champ"].get("letter") or (r["champ"]["name"] or "?")[:1]] for r in players],
        "pp": pp, "ev": ev, "lt": times[-1], "gb": gb, "gr": gr, "sel": sel, "t0": 0,
        "tp": list(band) if band else None, "tot": TOWERS, "ti": INHIBS}
    out.update(backdrop="".join(heat._backdrop("rp", None)), payload=payload, log=log, init=init, teams=teams, dur=dur, dur_clock=clock(dur), sel=sel,
               fights=fights, init_t=0,
               svg=_chart(diff, times, dur, band), band=band,
               band_style=(f"left:{band[0] / dur * 100:.2f}%;width:{max((band[1] - band[0]) / dur * 100, 1):.2f}%"
                           if band else ""),
               chips=[{"pid": r["pid"], "name": r["who"]["name"], "champ": r["champ"]["name"],
                       "cls": TEAM_CLS.get(r["team"], ""), "on": r["pid"] == sel, "url": f"{base}?j={r['pid']}#replay"}
                      for r in players],
               band_text=_("%(clock)s à %(clock_2)s", clock=clock(band[0]), clock_2=clock(band[1])) if band else "")
    return out
