"""Graphiques SVG des statistiques (carte de chaleur, courbes), au style du site public. Aucun script, jamais de violet.

Tout texte venant des données est échappé ; les fonctions renvoient '' quand il n'y a rien à tracer.
"""
from __future__ import annotations

import re
from html import escape
from typing import Any, Sequence
from discordiabot.i18n import _, lazy_gettext, lazy_pgettext, ngettext

BLUE = "#4fa8ff"
RED = "#ff5d6c"
GRID = "#213049"
MUTED = "#8793a8"
LIGHT = "#d5dce8"
DAYS = (lazy_pgettext("jour de la semaine", "Lun"), lazy_pgettext("jour de la semaine", "Mar"),
        lazy_pgettext("jour de la semaine", "Mer"), lazy_pgettext("jour de la semaine", "Jeu"),
        lazy_pgettext("jour de la semaine", "Ven"), lazy_pgettext("jour de la semaine", "Sam"),
        lazy_pgettext("jour de la semaine", "Dim"))


def esc(x: Any) -> str:
    return escape(str(x), quote=True)


def _games(n: int) -> str:
    return ngettext("%(n)s partie", "%(n)s parties", n)


def _short(label: Any) -> str:
    """Tranche de durée abrégée sous l'axe : « 25-30 min » → « 25-30 », « 40 min et + » → « 40+ »."""
    m = re.match(r"(\d+(?:-\d+)?)", str(label))
    if not m:
        return str(label)
    return m[1] if "-" in m[1] or str(label).startswith("<") else m[1] + "+"


def _mix(wr: float, games: int, peak: int) -> str:
    """Couleur d'une case : bleu au-dessus de 50 % de victoires, rouge en dessous ; l'opacité suit le nombre de parties."""
    color = BLUE if wr >= 50 else RED
    strength = min(abs(wr - 50) / 50 * 1.6, 1.0)
    weight = 0.25 + 0.75 * min(games / max(peak, 1), 1.0)
    return f'fill="{color}" fill-opacity="{0.12 + 0.78 * strength * weight:.2f}"'


def heatmap_svg(matrix: Sequence[Sequence[dict[str, int]]], *, uid: str = "hm", title: str = lazy_gettext("Winrate par jour et par heure")) -> str:
    """Carte de chaleur 7 jours × 24 heures (fuseau de l'instance). Cases vides en gris, infobulle par case."""
    if not matrix or not any(c["games"] for row in matrix for c in row):
        return ""
    peak = max(c["games"] for row in matrix for c in row)
    cw, ch, left, top = 26, 24, 38, 22
    w, h = left + 24 * cw + 6, top + 7 * ch + 6
    out = [f'<svg class="hx-heat" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" '
           f'aria-labelledby="{uid}-t"><title id="{uid}-t">{esc(title)}</title>']
    for hr in range(0, 24, 3):
        out.append(f'<text x="{left + hr * cw + cw / 2:.0f}" y="{top - 8}" font-size="10" fill="{MUTED}" '
                   f'text-anchor="middle">{hr} h</text>')
    for d, row in enumerate(matrix):
        y = top + d * ch
        out.append(f'<text x="{left - 6}" y="{y + ch / 2 + 4:.0f}" font-size="11" fill="{MUTED}" text-anchor="end">{DAYS[d]}</text>')
        for hr, c in enumerate(row):
            x = left + hr * cw
            if not c["games"]:
                out.append(f'<rect x="{x + 1}" y="{y + 1}" width="{cw - 2}" height="{ch - 2}" rx="3" fill="#ffffff" fill-opacity=".04"/>')
                continue
            wr = 100 * c["wins"] / c["games"]
            tip = _("%(v)s %(hr)s h : %(games)s partie%(v_2)s, %(round)s %% de victoires", v=DAYS[d], hr=hr, games=c['games'], v_2='s' if c['games'] > 1 else '', round=round(wr))
            out.append(f'<rect x="{x + 1}" y="{y + 1}" width="{cw - 2}" height="{ch - 2}" rx="3" {_mix(wr, c["games"], peak)}>'
                       f'<title>{esc(tip)}</title></rect>')
    out.append("</svg>")
    return "".join(out)


def lines_svg(series: Sequence[dict[str, Any]], *, uid: str = "ev", title: str = lazy_gettext("Évolution"),
              height: int = 190, y_max: float | None = None) -> str:
    """Courbes sur les mêmes abscisses (série : label, color, values, unit). Légende en haut à gauche, axe gradué."""
    series = [s for s in series if len(s.get("values") or []) >= 2]
    if not series:
        return ""
    n = max(len(s["values"]) for s in series)
    w, left, right, top, bottom = 720, 40, 12, 26, 20
    h = height
    pw, ph = w - left - right, h - top - bottom
    out = [f'<svg class="hx-line" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" '
           f'aria-labelledby="{uid}-t"><title id="{uid}-t">{esc(title)}</title>']
    lx = left
    for s in series:
        out.append(f'<line x1="{lx}" y1="11" x2="{lx + 16}" y2="11" stroke="{s["color"]}" stroke-width="2.4"/>'
                   f'<text x="{lx + 21}" y="15" font-size="13" fill="{LIGHT}">{esc(s["label"])}</text>')
        lx += 46 + 7.4 * len(str(s["label"]))
    for k, s in enumerate(series):
        vals = [float(v) for v in s["values"]]
        hi = float(s.get("max") or y_max or max(max(vals), 1.0))
        x = lambda i: left + pw * i / max(n - 1, 1)  # noqa: E731
        y = lambda v: top + ph * (1 - min(max(v, 0.0), hi) / hi)  # noqa: E731
        if k == 0:
            for frac in (0, 0.5, 1):
                yy = top + ph * (1 - frac)
                out.append(f'<line x1="{left}" y1="{yy:.1f}" x2="{w - right}" y2="{yy:.1f}" stroke="{GRID}" stroke-width="1"/>'
                           f'<text x="{left - 6}" y="{yy + 4:.1f}" font-size="12" fill="{MUTED}" text-anchor="end">'
                           f'{(hi * frac):.0f}{esc(s.get("unit", ""))}</text>')
        pts = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(vals))
        if k == 0:  # aire douce sous la première courbe
            out.append(f'<defs><linearGradient id="{uid}-g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{s["color"]}" '
                       f'stop-opacity=".32"/><stop offset="1" stop-color="{s["color"]}" stop-opacity="0"/></linearGradient></defs>'
                       f'<polygon points="{x(0):.1f},{top + ph:.1f} {pts} {x(len(vals) - 1):.1f},{top + ph:.1f}" fill="url(#{uid}-g)"/>')
        out.append(f'<polyline points="{pts}" fill="none" stroke="{s["color"]}" stroke-width="2.2" '
                   f'stroke-linejoin="round" stroke-linecap="round"/>')
        if k == 0:
            for i, v in enumerate(vals):
                win = (s.get("wins") or [None] * n)[i] if i < len(s.get("wins") or []) else None
                if win is not None:
                    out.append(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="3" fill="{BLUE if win else RED}"/>')
    out.append("</svg>")
    return "".join(out)


def duration_svg(buckets: Sequence[dict[str, Any]], *, uid: str = "dur", title: str = lazy_gettext("Winrate selon la durée de la partie")) -> str:
    """Courbe de victoire par tranche de durée : ligne des 50 %, points proportionnels à l'effectif, effectif sous chaque
    tranche. Tranches vides = trou dans la courbe ; tranches de moins de 10 parties = point creux (échantillon faible)."""
    if not buckets or not any(b["games"] for b in buckets):
        return ""
    w, h, left, right, top, bottom = 520, 250, 44, 12, 22, 62
    pw, ph = w - left - right, h - top - bottom
    n = len(buckets)
    x = lambda i: left + pw * (i + 0.5) / n  # noqa: E731
    y = lambda v: top + ph * (1 - v / 100)  # noqa: E731
    out = [f'<svg class="hx-line" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" aria-labelledby="{uid}-t">'
           f'<title id="{uid}-t">{esc(title)}</title>']
    for frac, cls in ((0, ""), (25, ""), (50, "mid"), (75, ""), (100, "")):
        yy = y(frac)
        stroke, dash = (LIGHT, ' stroke-dasharray="5 5"') if cls else (GRID, "")
        out.append(f'<line x1="{left}" y1="{yy:.1f}" x2="{w - right}" y2="{yy:.1f}" stroke="{stroke}" stroke-width="1"{dash}'
                   f'{" stroke-opacity=\".7\"" if cls else ""}/><text x="{left - 6}" y="{yy + 4:.1f}" font-size="14" fill="{MUTED}" '
                   f'text-anchor="end">{frac} %</text>')
    pts = [(i, b) for i, b in enumerate(buckets) if b["games"] and b["winrate"] is not None]
    run: list[str] = []
    runs: list[list[str]] = []
    prev = -2
    for i, b in pts:
        if i != prev + 1 and run:
            runs.append(run)
            run = []
        run.append(f"{x(i):.1f},{y(b['winrate']):.1f}")
        prev = i
    if run:
        runs.append(run)
    for r in runs:
        if len(r) > 1:
            out.append(f'<polyline points="{" ".join(r)}" fill="none" stroke="{BLUE}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>')
    peak = max(b["games"] for b in buckets) or 1
    for i, b in enumerate(buckets):
        out.append(f'<text x="{x(i):.1f}" y="{h - 34}" font-size="15" fill="{LIGHT}" text-anchor="middle">{esc(_short(b["label"]))}</text>'
                   f'<text x="{x(i):.1f}" y="{h - 16}" font-size="14" fill="{MUTED}" text-anchor="middle">{esc(_games(b["games"]))}</text>')
        if not b["games"] or b["winrate"] is None:
            continue
        r = 4 + 6 * (b["games"] / peak) ** 0.5
        low = b["games"] < 10
        color = BLUE if b["winrate"] >= 50 else RED
        fill = "none" if low else color
        out.append(f'<circle cx="{x(i):.1f}" cy="{y(b["winrate"]):.1f}" r="{r:.1f}" fill="{fill}" stroke="{color}" stroke-width="2.2">'
                   f'<title>{esc(_("%(label)s : %(games)s, %(winrate)s %% de victoires", label=b["label"], games=_games(b["games"]), winrate=b["winrate"]))}'
                   f'{_(" (échantillon faible)") if low else ""}</title></circle>'
                   f'<text x="{x(i):.1f}" y="{y(b["winrate"]) - r - 6:.1f}" font-size="15" font-weight="700" fill="{LIGHT}" text-anchor="middle">{b["winrate"]} %</text>')
    out.append("</svg>")
    return "".join(out)


AMBER = "#e8b84a"


def patch_svg(points: Sequence[dict[str, Any]], changed: Sequence[str] = (), *, uid: str = "pat",
              title: str = lazy_gettext("Winrate par patch")) -> str:
    """Winrate par patch (abscisse = patchs consécutifs observés ou modifiés) : ligne des 50 %, points proportionnels à
    l'effectif (creux sous 10 parties) et repère ambre vertical aux patchs où Riot a modifié le champion."""
    pts = {p["patch"]: p for p in points}
    from .champstats import _vkey  # import tardif : champstats importe analytics, pas l'inverse
    if not pts:
        return ""
    lo, hi = min(pts, key=_vkey), max(pts, key=_vkey)
    axis = sorted({*pts, *(c for c in changed if _vkey(lo) <= _vkey(c) <= _vkey(hi))}, key=_vkey)
    if len(axis) < 2:
        return ""
    w, h, left, right, top, bottom = 520, 250, 44, 12, 24, 58
    pw, ph = w - left - right, h - top - bottom
    n = len(axis)
    x = lambda i: left + 26 + (pw - 52) * i / max(n - 1, 1)  # noqa: E731
    y = lambda v: top + ph * (1 - v / 100)  # noqa: E731
    out = [f'<svg class="hx-line" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" aria-labelledby="{uid}-t">'
           f'<title id="{uid}-t">{esc(title)}</title>']
    for frac in (0, 25, 50, 75, 100):
        yy = y(frac)
        mid = frac == 50
        out.append(f'<line x1="{left}" y1="{yy:.1f}" x2="{w - right}" y2="{yy:.1f}" stroke="{LIGHT if mid else GRID}" stroke-width="1"'
                   f'{" stroke-dasharray=\"5 5\" stroke-opacity=\".7\"" if mid else ""}/>'
                   f'<text x="{left - 6}" y="{yy + 4:.1f}" font-size="14" fill="{MUTED}" text-anchor="end">{frac} %</text>')
    step = max(1, -(-n // 7))
    for i, p in enumerate(axis):
        if p in changed:
            out.append(f'<line x1="{x(i):.1f}" y1="{top - 4}" x2="{x(i):.1f}" y2="{top + ph}" stroke="{AMBER}" stroke-width="2" stroke-dasharray="3 3">'
                       f'<title>{esc(_("Patch %(p)s : modification de Riot", p=p))}</title></line>'
                       f'<path d="M{x(i) - 6:.1f} {top - 4} l6 -9 l6 9 z" fill="{AMBER}"/>')
        if i % step == 0 or p in changed:
            n_g = pts[p]["games"] if p in pts else 0
            out.append(f'<text x="{x(i):.1f}" y="{h - 32}" font-size="15" fill="{LIGHT}" text-anchor="middle">{esc(p)}</text>'
                       f'<text x="{x(i):.1f}" y="{h - 14}" font-size="13" fill="{MUTED}" text-anchor="middle">{n_g} p.</text>')
    run: list[str] = []
    runs: list[list[str]] = []
    for i, p in enumerate(axis):
        if p in pts and pts[p]["winrate"] is not None:
            run.append(f"{x(i):.1f},{y(pts[p]['winrate']):.1f}")
        elif run:
            runs.append(run)
            run = []
    if run:
        runs.append(run)
    for r in runs:
        if len(r) > 1:
            out.append(f'<polyline points="{" ".join(r)}" fill="none" stroke="{BLUE}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>')
    peak = max(p["games"] for p in pts.values()) or 1
    for i, p in enumerate(axis):
        d = pts.get(p)
        if not d or d["winrate"] is None:
            continue
        r = 4 + 6 * (d["games"] / peak) ** 0.5
        color = BLUE if d["winrate"] >= 50 else RED
        low = d["games"] < 10
        out.append(f'<circle cx="{x(i):.1f}" cy="{y(d["winrate"]):.1f}" r="{r:.1f}" fill="{"none" if low else color}" stroke="{color}" stroke-width="2.2">'
                   f'<title>{esc(_("Patch %(label)s : %(games)s, %(winrate)s %% de victoires", label=p, games=_games(d["games"]), winrate=d["winrate"]))}'
                   f'{_(" (échantillon faible)") if low else ""}</title></circle>')
    out.append("</svg>")
    return "".join(out)
