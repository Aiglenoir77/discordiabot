"""Graphiques SVG Hextech générés côté serveur (aucune bibliothèque, aucun script).

Palette : bleu (équipe bleue), rouge (équipe rouge), or. Jamais de violet. Tout texte provenant des données est échappé.
"""
from __future__ import annotations

from html import escape
from typing import Any, Sequence

from discordiabot.i18n import _, localize_number

BLUE = "#0ac8b9"
RED = "#e8475a"
GOLD = "#c8aa6e"
GRID = "#1e2d3d"
TEXT = "#a09b8c"
LIGHT = "#f0e6d2"
TEAM_COLOR = {"blue": BLUE, "red": RED, None: GOLD}
W, H = 720, 260
PAD_L, PAD_R, PAD_T, PAD_B = 52, 14, 14, 44


def esc(x: Any) -> str:
    return escape(str(x), quote=True)


def _fmt(v: float, unit: str = "") -> str:
    a = abs(v)
    s = localize_number(f"{v / 1000:.1f}k".replace(".0k", "k")) if a >= 1000 else str(int(round(v)))
    return s + unit


def _scale(lo: float, hi: float, ticks: int = 4) -> tuple[float, float, list[float]]:
    """Bornes « rondes » et graduations pour [lo, hi] ; toujours un intervalle non nul."""
    if hi - lo < 1e-9:
        hi, lo = hi + 1, lo - 1
    span = hi - lo
    raw = span / ticks
    mag = 10 ** (len(str(int(raw))) - 1) if raw >= 1 else 1
    step = next((m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw), 10 * mag)
    a = (lo // step) * step
    b = -((-hi) // step) * step
    vals, v = [], a
    while v <= b + 1e-9 and len(vals) < 12:
        vals.append(v)
        v += step
    return a, b, vals


def _frame(uid: str, title: str, desc: str, lo: float, hi: float, minutes: int, unit: str,
           mid: float = 0.0) -> tuple[list[str], Any, Any]:
    lo, hi, ticks = _scale(lo, hi)
    pw, ph = W - PAD_L - PAD_R, H - PAD_T - PAD_B
    x = lambda m: PAD_L + (pw * m / max(minutes, 1))  # noqa: E731
    y = lambda v: PAD_T + ph * (1 - (v - lo) / (hi - lo))  # noqa: E731
    out = [f'<svg class="hx-chart" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" '
           f'aria-labelledby="{uid}-t {uid}-d" preserveAspectRatio="xMidYMid meet">',
           f'<title id="{uid}-t">{esc(title)}</title><desc id="{uid}-d">{esc(desc)}</desc>']
    for v in ticks:
        yy = y(v)
        zero = abs(v - mid) < 1e-9
        out.append(f'<line x1="{PAD_L}" y1="{yy:.1f}" x2="{W - PAD_R}" y2="{yy:.1f}" '
                   f'stroke="{GOLD if zero else GRID}" stroke-width="{1.2 if zero else 1}" '
                   f'{"" if zero else "stroke-dasharray=\"3 4\" "}/>')
        out.append(f'<text x="{PAD_L - 8}" y="{yy + 4:.1f}" text-anchor="end" font-size="11" fill="{TEXT}">'
                   f'{esc(_fmt(v, unit))}</text>')
    step = 5 if minutes > 12 else (2 if minutes > 6 else 1)
    for m in range(0, minutes + 1, step):
        out.append(f'<text x="{x(m):.1f}" y="{PAD_T + ph + 16}" text-anchor="middle" font-size="11" fill="{TEXT}">{m}</text>')
    out.append(f'<text x="{W - PAD_R}" y="{H - 4}" text-anchor="end" font-size="10" fill="{TEXT}">minutes</text>')
    return out, x, y


def _markers(events: Sequence[dict[str, Any]], x: Any, minutes: int) -> list[str]:
    out = []
    base = H - 16
    for e in events:
        try:
            m = float(e["t"]) / 60.0
        except (KeyError, TypeError, ValueError):
            continue
        if not 0 <= m <= minutes + 0.5:
            continue
        cx = x(min(m, minutes))
        color = TEAM_COLOR.get(e.get("team"), GOLD)
        out.append(f'<g><title>{esc(e.get("label", ""))}</title>'
                   f'<path d="M{cx:.1f} {base - 6} L{cx + 5:.1f} {base} L{cx:.1f} {base + 6} L{cx - 5:.1f} {base} Z" '
                   f'fill="{color}" stroke="#010a13" stroke-width="1"/></g>')
    return out


def _band(x: Any, band: Any, minutes: int) -> str:
    """Repère du point de bascule : bande dorée verticale (t0, t1 en secondes) avec son étiquette."""
    try:
        a, b = float(band[0]) / 60.0, float(band[1]) / 60.0
    except (TypeError, ValueError, IndexError):
        return ""
    a, b = max(0.0, min(a, minutes)), max(0.0, min(b, minutes))
    if b <= a:
        return ""
    x0, x1 = x(a), x(b)
    return (f'<g class="hx-band"><title>{_("Point de bascule")}</title><rect x="{x0:.1f}" y="{PAD_T}" width="{x1 - x0:.1f}" '
            f'height="{H - PAD_T - PAD_B}" fill="{GOLD}" fill-opacity=".16" stroke="{GOLD}" stroke-opacity=".7" '
            f'stroke-dasharray="4 3"/><text x="{(x0 + x1) / 2:.1f}" y="{PAD_T + 11}" text-anchor="middle" font-size="10" '
            f'font-weight="700" fill="{LIGHT}">Bascule</text></g>')


def diff_chart(values: Sequence[float], *, uid: str, title: str, unit: str = "",
               events: Sequence[dict[str, Any]] = (), desc: str = "", band: Any = None) -> str:
    """Écart par minute (positif = avantage bleu). Aire bleue au-dessus de zéro, rouge en dessous."""
    vals = [float(v) for v in values]
    if len(vals) < 2:
        return ""
    minutes = len(vals) - 1
    lim = max(max(abs(v) for v in vals), 1.0)
    out, x, y = _frame(uid, title, desc or title, -lim, lim, minutes, unit)
    zero = y(0)
    pts = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(vals))
    poly = f"{x(0):.1f},{zero:.1f} {pts} {x(minutes):.1f},{zero:.1f}"
    out.append(f'<defs><clipPath id="{uid}-up"><rect x="{PAD_L}" y="0" width="{W}" height="{zero:.1f}"/></clipPath>'
               f'<clipPath id="{uid}-dn"><rect x="{PAD_L}" y="{zero:.1f}" width="{W}" height="{H}"/></clipPath>'
               f'<linearGradient id="{uid}-gu" gradientUnits="userSpaceOnUse" x1="0" y1="{PAD_T}" x2="0" y2="{zero:.1f}">'
               f'<stop offset="0" stop-color="{BLUE}" stop-opacity=".62"/><stop offset="1" stop-color="{BLUE}" stop-opacity=".05"/></linearGradient>'
               f'<linearGradient id="{uid}-gd" gradientUnits="userSpaceOnUse" x1="0" y1="{zero:.1f}" x2="0" y2="{H - PAD_B}">'
               f'<stop offset="0" stop-color="{RED}" stop-opacity=".05"/><stop offset="1" stop-color="{RED}" stop-opacity=".62"/></linearGradient></defs>')
    if band:
        out.append(_band(x, band, minutes))
    out.append(f'<polygon points="{poly}" fill="url(#{uid}-gu)" clip-path="url(#{uid}-up)"/>')
    out.append(f'<polygon points="{poly}" fill="url(#{uid}-gd)" clip-path="url(#{uid}-dn)"/>')
    for e in events:  # repères verticaux discrets sous les losanges
        try:
            m = float(e["t"]) / 60.0
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= m <= minutes + 0.5:
            out.append(f'<line x1="{x(min(m, minutes)):.1f}" y1="{PAD_T}" x2="{x(min(m, minutes)):.1f}" y2="{H - PAD_B}" '
                       f'stroke="{TEAM_COLOR.get(e.get("team"), GOLD)}" stroke-opacity=".16" stroke-width="1"/>')
    out.append(f'<polyline points="{pts}" fill="none" stroke="{LIGHT}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>')
    out.extend(_markers(events, x, minutes))
    out.append("</svg>")
    return "".join(out)


def lines_chart(series: Sequence[dict[str, Any]], *, uid: str, title: str, unit: str = "",
                events: Sequence[dict[str, Any]] = (), desc: str = "", band: Any = None) -> str:
    """Courbes (série : label, team 'blue'|'red'|None, values). Légende intégrée."""
    series = [s for s in series if len(s.get("values") or []) >= 2]
    if not series:
        return ""
    minutes = max(len(s["values"]) for s in series) - 1
    allv = [float(v) for s in series for v in s["values"]]
    out, x, y = _frame(uid, title, desc or title, min(0.0, min(allv)), max(allv), minutes, unit)
    if band:
        out.append(_band(x, band, minutes))
    dashes = ("", "6 4", "2 3")
    seen: dict[str, int] = {}
    legend = []
    for s in series:
        team = s.get("team")
        n = seen.get(team, 0)
        seen[team] = n + 1
        color = TEAM_COLOR.get(team, GOLD)
        pts = " ".join(f"{x(i):.1f},{y(float(v)):.1f}" for i, v in enumerate(s["values"]))
        dash = dashes[n % 3]
        out.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.2" stroke-linejoin="round"'
                   f'{f" stroke-dasharray=\"{dash}\"" if dash else ""}><title>{esc(s.get("label", ""))}</title></polyline>')
        legend.append((color, dash, s.get("label", "")))
    lx = PAD_L + 6
    for color, dash, label in legend[:6]:
        out.append(f'<line x1="{lx}" y1="{PAD_T + 8}" x2="{lx + 18}" y2="{PAD_T + 8}" stroke="{color}" stroke-width="2.2"'
                   f'{f" stroke-dasharray=\"{dash}\"" if dash else ""}/>'
                   f'<text x="{lx + 23}" y="{PAD_T + 12}" font-size="11" fill="{LIGHT}">{esc(str(label)[:24])}</text>')
        lx += 36 + 6.2 * min(len(str(label)), 24)
    out.extend(_markers(events, x, minutes))
    out.append("</svg>")
    return "".join(out)


def prob_chart(probs: Sequence[float], *, uid: str, title: str, events: Sequence[dict[str, Any]] = (), desc: str = "", band: Any = None) -> str:
    """Probabilité de victoire de l'équipe bleue par minute (0 à 1) : bleu au-dessus de 50 %, rouge en dessous."""
    vals = [min(100.0, max(0.0, float(p) * 100)) for p in probs]
    if len(vals) < 2:
        return ""
    minutes = len(vals) - 1
    out, x, y = _frame(uid, title, desc or title, 0, 100, minutes, " %", mid=50.0)
    mid = y(50)
    if band:
        out.append(_band(x, band, minutes))
    pts = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(vals))
    poly = f"{x(0):.1f},{mid:.1f} {pts} {x(minutes):.1f},{mid:.1f}"
    out.append(f'<defs><clipPath id="{uid}-up"><rect x="{PAD_L}" y="0" width="{W}" height="{mid:.1f}"/></clipPath>'
               f'<clipPath id="{uid}-dn"><rect x="{PAD_L}" y="{mid:.1f}" width="{W}" height="{H}"/></clipPath></defs>')
    out.append(f'<polygon points="{poly}" fill="{BLUE}" fill-opacity=".34" clip-path="url(#{uid}-up)"/>')
    out.append(f'<polygon points="{poly}" fill="{RED}" fill-opacity=".34" clip-path="url(#{uid}-dn)"/>')
    out.append(f'<polyline points="{pts}" fill="none" stroke="{LIGHT}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>')
    out.extend(_markers(events, x, minutes))
    out.append("</svg>")
    return "".join(out)
