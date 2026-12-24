"""Graphiques SVG générés côté serveur (fonctions pures, aucune dépendance externe).

Chaque fonction renvoie une chaîne <svg> autonome : viewBox (redimensionnable), axes, libellés échappés,
valeur au survol via <title>. Couleurs = variables CSS du design system (attribut style, avec repli
en dur pour un SVG affiché hors du tableau de bord) : lisibles en thème clair comme en sombre."""
from __future__ import annotations

import math
import zlib
from datetime import date
from typing import Any, Sequence
from xml.sax.saxutils import escape as _xml_escape

from discordiabot.i18n import _

from .logic import format_int, weekday_short

# Palette : variables CSS du socle (style.css), repli en dur hors tableau de bord.
# Un seul accent (bleu) ; la seconde série (vocal) est une sarcelle (--chart-2, repli si le socle ne la définit pas).
TEXT = "var(--muted-foreground, #8b93a7)"
FG = "var(--foreground, #e6e8ee)"
GRID = "var(--border, #2a2f3a)"
ACCENT = "var(--fluid-accent, #6b97ff)"
ACCENT_2 = ACCENT
GREEN = "var(--chart-2, #2bb5a7)"  # nom conservé (compatibilité) : couleur de la série « vocal »
HEAT_EMPTY = "var(--tint, #1e222b)"
FONT = "Inter, system-ui, -apple-system, 'Segoe UI', sans-serif"


def esc(value: Any) -> str:
    """Échappement texte + attributs (guillemets compris)."""
    return _xml_escape(str(value), {'"': "&quot;", "'": "&#39;"})


def _fmt(v: float) -> str:
    """Nombre court pour les coordonnées."""
    return f"{v:.1f}".rstrip("0").rstrip(".")


def nice_ticks(lo: float, hi: float, count: int = 5) -> list[float]:
    """Graduations « rondes » couvrant [lo, hi]."""
    if hi < lo:
        lo, hi = hi, lo
    if hi == lo:
        hi = lo + 1
    raw = (hi - lo) / max(count - 1, 1)
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    if step < 1:
        step = 1  # valeurs entières (messages, membres, minutes)
    start = math.floor(lo / step) * step
    ticks, t = [], start
    while t < hi + step * 0.999:
        ticks.append(round(t, 6))
        t += step
    return ticks


def _day_label(d: str) -> str:
    try:
        x = date.fromisoformat(d)
        return f"{x.day:02d}/{x.month:02d}"
    except ValueError:
        return str(d)


def _open(width: int, height: int, title: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" class="chart" '
        f'role="img" aria-label="{esc(title)}" preserveAspectRatio="xMidYMid meet" '
        f'font-family="{esc(FONT)}" font-size="12">',
        f"<title>{esc(title)}</title>",
    ]


def _empty(width: int, height: int, title: str, text: str = "") -> str:
    empty_text = _("Pas encore de données")
    parts = _open(width, height, title)
    parts.append(f'<text x="{width / 2}" y="{height / 2}" style="fill:{TEXT}" text-anchor="middle" font-size="13">'
                 f"{esc(text or empty_text)}</text>")
    parts.append("</svg>")
    return "".join(parts)


def _axes(parts: list[str], ticks: list[float], x0: float, x1: float, y_of, unit: str) -> None:
    for t in ticks:
        y = y_of(t)
        parts.append(f'<line x1="{_fmt(x0)}" y1="{_fmt(y)}" x2="{_fmt(x1)}" y2="{_fmt(y)}" style="stroke:{GRID}" '
                     f'stroke-width="1" stroke-dasharray="2 4"/>')
        parts.append(f'<text x="{_fmt(x0 - 6)}" y="{_fmt(y + 4)}" style="fill:{TEXT}" text-anchor="end">'
                     f"{esc(format_int(t))}</text>")
    if unit:
        parts.append(f'<text x="{_fmt(x0)}" y="12" style="fill:{TEXT}" text-anchor="start">{esc(unit)}</text>')


def _x_labels(parts: list[str], labels: Sequence[str], xs: Sequence[float], y: float, max_labels: int = 8) -> None:
    n = len(labels)
    if not n:
        return
    step = max(1, math.ceil(n / max_labels))
    for i in range(0, n, step):
        parts.append(f'<text x="{_fmt(xs[i])}" y="{_fmt(y)}" style="fill:{TEXT}" text-anchor="middle">'
                     f"{esc(labels[i])}</text>")


def svg_line_chart(points: Sequence[tuple[str, float | None]], title: str = "", unit: str = "",
                   width: int = 720, height: int = 240, color: str = ACCENT_2) -> str:
    """Courbe (jours en abscisse). Les valeurs None sont des trous (aucun point)."""
    known = [v for _, v in points if v is not None]
    if not points or not known:
        return _empty(width, height, title)
    left, right, top, bottom = 48, 14, 22, 28
    lo, hi = min(known), max(known)
    pad = max(1, (hi - lo) * 0.1)
    ticks = nice_ticks(max(0, lo - pad), hi + pad)
    y_lo, y_hi = ticks[0], ticks[-1]
    pw, ph = width - left - right, height - top - bottom
    n = len(points)
    xs = [left + (pw * i / (n - 1) if n > 1 else pw / 2) for i in range(n)]

    def y_of(v: float) -> float:
        return top + ph - (v - y_lo) / ((y_hi - y_lo) or 1) * ph

    parts = _open(width, height, title)
    _axes(parts, ticks, left, width - right, y_of, unit)
    # segments continus (coupés aux trous)
    segment: list[str] = []
    paths: list[str] = []
    for i, (_, v) in enumerate(points):
        if v is None:
            if segment:
                paths.append(" ".join(segment))
            segment = []
            continue
        segment.append(f"{'M' if not segment else 'L'}{_fmt(xs[i])},{_fmt(y_of(v))}")
    if segment:
        paths.append(" ".join(segment))
    # aire sous la courbe (dégradé vertical de l'accent vers transparent)
    gid = "st-area-" + format(zlib.crc32(f"{title}|{n}|{points[:3]}".encode()), "x")
    parts.append(f'<defs><linearGradient id="{gid}" x1="0" y1="0" x2="0" y2="1">'
                 f'<stop offset="0" style="stop-color:{color};stop-opacity:0.28"/>'
                 f'<stop offset="1" style="stop-color:{color};stop-opacity:0"/></linearGradient></defs>')
    base_y = _fmt(top + ph)
    for d in paths:
        xs_seg = [c.split(",")[0][1:] for c in d.split(" ")]
        parts.append(f'<path d="{d} L{xs_seg[-1]},{base_y} L{xs_seg[0]},{base_y} Z" fill="url(#{gid})" stroke="none"/>')
    for d in paths:
        parts.append(f'<path d="{d}" fill="none" style="stroke:{color}" stroke-width="2.5" stroke-linejoin="round" '
                     f'stroke-linecap="round"/>')
    r = 3 if n <= 60 else 2
    for i, (label, v) in enumerate(points):
        if v is None:
            continue
        parts.append(f'<circle cx="{_fmt(xs[i])}" cy="{_fmt(y_of(v))}" r="{r}" class="pt" style="fill:{color}">'
                     f"<title>{esc(_day_label(label))} : {esc(format_int(v))}{(' ' + esc(unit)) if unit else ''}"
                     f"</title></circle>")
    _x_labels(parts, [_day_label(lbl) for lbl, _ in points], xs, height - 8)
    parts.append("</svg>")
    return "".join(parts)


def svg_bar_chart(points: Sequence[tuple[str, float | None]], title: str = "", unit: str = "",
                  width: int = 720, height: int = 240, color: str = ACCENT, day_labels: bool = True) -> str:
    """Barres verticales (une par jour). Tooltip : jour et valeur."""
    if not points:
        return _empty(width, height, title)
    left, right, top, bottom = 48, 14, 22, 28
    values = [v or 0 for _, v in points]
    ticks = nice_ticks(0, max(values) or 1)
    y_hi = ticks[-1] or 1
    pw, ph = width - left - right, height - top - bottom
    n = len(points)
    slot = pw / n
    bw = max(1.0, slot * 0.72)

    def y_of(v: float) -> float:
        return top + ph - v / y_hi * ph

    parts = _open(width, height, title)
    _axes(parts, ticks, left, width - right, y_of, unit)
    xs = []
    for i, (label, _) in enumerate(points):
        v = values[i]
        cx = left + slot * i + slot / 2
        xs.append(cx)
        y = y_of(v)
        h = max(0.0, top + ph - y)
        shown = _day_label(label) if day_labels else str(label)
        parts.append(f'<rect x="{_fmt(cx - bw / 2)}" y="{_fmt(y)}" width="{_fmt(bw)}" height="{_fmt(h)}" '
                     f'rx="2" class="bar" style="fill:{color}"><title>{esc(shown)} : {esc(format_int(v))}'
                     f"{(' ' + esc(unit)) if unit else ''}</title></rect>")
    labels = [_day_label(lbl) if day_labels else str(lbl) for lbl, _ in points]
    _x_labels(parts, labels, xs, height - 8)
    parts.append("</svg>")
    return "".join(parts)


def _heat_style(v: int, vmax: int) -> str:
    """Case vide = teinte neutre ; sinon accent avec une opacité croissante (racine : étale les faibles valeurs)."""
    if v <= 0 or vmax <= 0:
        return f"fill:{HEAT_EMPTY}"
    t = 0.12 + 0.88 * math.sqrt(v / vmax)
    return f"fill:{ACCENT};fill-opacity:{t:.2f}"


def svg_heatmap(grid: Sequence[Sequence[int]], title: str = "", unit: str = "messages",
                width: int = 720, height: int = 230) -> str:
    """Carte de chaleur 7 (lundi..dimanche) × 24 heures."""
    left, top, right, bottom = 40, 8, 6, 22
    cw = (width - left - right) / 24
    ch = (height - top - bottom) / 7
    vmax = max((max(row) for row in grid), default=0) if grid else 0
    parts = _open(width, height, title)
    for d in range(7):
        y = top + d * ch
        parts.append(f'<text x="{left - 6}" y="{_fmt(y + ch / 2 + 4)}" style="fill:{TEXT}" text-anchor="end">'
                     f"{esc(weekday_short(d))}</text>")
        row = grid[d] if d < len(grid) else [0] * 24
        for h in range(24):
            v = int(row[h]) if h < len(row) else 0
            x = left + h * cw
            parts.append(f'<rect x="{_fmt(x + 1)}" y="{_fmt(y + 1)}" width="{_fmt(cw - 2)}" height="{_fmt(ch - 2)}" '
                         f'rx="3" class="cell" style="{_heat_style(v, vmax)}"><title>{esc(weekday_short(d))} {h:02d} h–'
                         f"{(h + 1) % 24:02d} h : {esc(format_int(v))} {esc(unit)}</title></rect>")
    for h in range(0, 24, 3):
        parts.append(f'<text x="{_fmt(left + h * cw + cw / 2)}" y="{height - 6}" style="fill:{TEXT}" '
                     f'text-anchor="middle">{h:02d} h</text>')
    parts.append("</svg>")
    return "".join(parts)


def svg_hbar_chart(items: Sequence[dict[str, Any]], title: str = "", unit: str = "",
                   width: int = 720, row_height: int = 30, color: str = ACCENT) -> str:
    """Barres horizontales pour un top : items = [{"label", "value", "image" (URL, optionnelle)}]."""
    if not items:
        return _empty(width, 80, title)
    label_w, right, top = min(210, round(width * 0.34)), 56, 6
    height = top * 2 + row_height * len(items)
    vmax = max(int(it.get("value") or 0) for it in items) or 1
    pw = width - label_w - right
    parts = _open(width, height, title)
    for i, it in enumerate(items):
        y = top + i * row_height
        v = int(it.get("value") or 0)
        label = str(it.get("label") or "")
        if len(label) > 26:
            label = label[:25] + "…"
        tx = 8
        img = it.get("image")
        if img:
            parts.append(f'<image href="{esc(img)}" x="4" y="{_fmt(y + 4)}" width="{row_height - 8}" '
                         f'height="{row_height - 8}" preserveAspectRatio="xMidYMid slice"/>')
            tx = row_height + 2
        parts.append(f'<text x="{tx}" y="{_fmt(y + row_height / 2 + 4)}" style="fill:{FG}">{esc(label)}</text>')
        bw = max(2.0, v / vmax * pw)
        parts.append(f'<rect x="{label_w}" y="{_fmt(y + 5)}" width="{_fmt(bw)}" height="{row_height - 10}" rx="3" '
                     f'class="bar" style="fill:{color}"><title>{esc(it.get("label") or "")} : {esc(format_int(v))}'
                     f"{(' ' + esc(unit)) if unit else ''}</title></rect>")
        parts.append(f'<text x="{_fmt(label_w + bw + 6)}" y="{_fmt(y + row_height / 2 + 4)}" style="fill:{TEXT}">'
                     f"{esc(format_int(v))}</text>")
    parts.append("</svg>")
    return "".join(parts)
