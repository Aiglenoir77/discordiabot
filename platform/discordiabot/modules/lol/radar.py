"""Radar à 8 axes en SVG inline (fonction pure, aucune dépendance, aucun identifiant interne).

Échelle : le centre vaut 0, l'anneau extérieur 100, et l'anneau « 50 » est la référence (polygone gris).
Chaque sommet porte une icône dessinée ici (aucune ressource externe) ; un point vert marque l'axe le plus fort,
un point rouge le plus faible. Un axe sans note (``score`` None) est omis du polygone du joueur et signalé « n/d » dans son étiquette.
"""
from __future__ import annotations

import math
from html import escape
from typing import Any
from discordiabot.i18n import _, lazy_gettext

W, H = 540, 440
CX, CY, R = 270, 214, 128
ICON_R = R + 24  # rayon du centre des pastilles d'icône
GOOD, BAD = "#2fc47a", "#ff5d6c"

#: icônes maison (viewBox 24x24, trait uniquement) ; clé = clé d'axe de profile.AXES
ICONS = {
    "combat": "M5 5l14 14M19 5L5 19M3.5 8.5l5-5M15.5 20.5l5-5M20.5 8.5l-5-5M8.5 20.5l-5-5",
    "farm": "M12 3.5a8.5 8.5 0 100 17 8.5 8.5 0 000-17zM12 8a4 4 0 100 8 4 4 0 000-8z",
    "vision": "M2 12s3.8-6.5 10-6.5S22 12 22 12s-3.8 6.5-10 6.5S2 12 2 12zM12 9a3 3 0 100 6 3 3 0 000-6z",
    "aggression": "M12 3c.6 3.6 4.8 5.2 4.8 9.6A4.8 4.8 0 0112 17.4a4.8 4.8 0 01-4.8-4.8c0-1.9.9-3 2-4 .1 1.9 1 2.8 2 2.8C11.2 8.6 11 5.8 12 3zM9 21h6",
    "survival": "M12 3l7 3v5.5c0 4.3-2.8 7.4-7 9.5-4.2-2.100-7-5.200-7-9.500V6z",
    "objectives": "M12 3.5a8.5 8.5 0 100 17 8.5 8.5 0 000-17zM12 7.5a4.500 4.500 0 100 9 4.500 4.500 0 000-9zM12 11a1 1 0 100 2 1 1 0 000-2z",
    "consistency": "M3 12h3.500l2-5 3.500 10 2.500-7 1.500 2H21",
    "versatility": "M4 4h6.500v6.500H4zM13.500 4H20v6.500h-6.500zM4 13.500h6.500V20H4zM13.500 13.500H20V20h-6.500z",
}
_FALLBACK_ICON = "M12 4a8 8 0 100 16 8 8 0 000-16z"


def _pt(i: int, n: int, value: float, radius: float = R) -> tuple[float, float]:
    ang = -math.pi / 2 + 2 * math.pi * i / n
    r = radius * max(0.0, min(value, 100.0)) / 100.0
    return CX + r * math.cos(ang), CY + r * math.sin(ang)


def _poly(points: list[tuple[float, float]]) -> str:
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in points)


def radar_svg(axes: list[dict[str, Any]], title: str, ref_label: str = lazy_gettext("Référence"), overlay: list[dict[str, Any]] | None = None,
              overlay_label: str = "", overlay_kind: str = "prev", uid: str = "rd") -> str:
    """SVG du radar ; ``axes`` = liste de ``{label, score|None[, key]}``. Les textes sont échappés.

    ``overlay`` : second polygone (mêmes axes) : ``prev`` = période précédente (gris pointillé), ``vs`` = autre joueur
    (bleu). ``uid`` rend les identifiants uniques quand la page porte plusieurs radars."""
    n = len(axes)
    if not n:
        return ""
    have = [(i, a) for i, a in enumerate(axes) if a.get("score") is not None]
    strong = max(have, key=lambda t: t[1]["score"])[0] if len(have) >= 2 else None
    weak = min(have, key=lambda t: t[1]["score"])[0] if len(have) >= 2 else None
    if strong is not None and strong == weak:
        strong = weak = None
    parts = [f'<svg class="rd" viewBox="0 0 {W} {H}" role="img" aria-labelledby="{uid}-t {uid}-d" focusable="false">',
             f'<title id="{uid}-t">{escape(title)}</title>',
             f'<desc id="{uid}-d">' + escape(_("Radar à 8 axes : "))
             + escape(", ".join(f"{a['label']} {a['score']:.0f}" if a.get("score") is not None
                                else _("%(label)s non disponible", label=a["label"]) for a in axes))
             + escape(_(". Le contour gris représente la référence (50).")) + "</desc>",
             f'<defs><linearGradient id="{uid}-g" x1="0" y1="0" x2="1" y2="1">'
             '<stop offset="0" stop-color="#e3c47e" stop-opacity=".72"/>'
             '<stop offset="1" stop-color="#4fa8ff" stop-opacity=".55"/></linearGradient>'
             f'<linearGradient id="{uid}-s" x1="0" y1="0" x2="1" y2="1">'
             '<stop offset="0" stop-color="#e3c47e"/><stop offset="1" stop-color="#4fa8ff"/></linearGradient></defs>']
    for lvl in (25, 50, 75, 100):
        ring = _poly([_pt(i, n, lvl) for i in range(n)])
        cls = "rd-ring ref" if lvl == 50 else "rd-ring"
        parts.append(f'<polygon class="{cls}" points="{ring}"/>')
    for i in range(n):
        x, y = _pt(i, n, 100)
        parts.append(f'<line class="rd-ax" x1="{CX}" y1="{CY}" x2="{x:.1f}" y2="{y:.1f}"/>')
    parts.append(f'<polygon class="rd-base" points="{_poly([_pt(i, n, 50) for i in range(n)])}">'
                 f'<title>{escape(ref_label)} (50)</title></polygon>')
    if overlay:
        ov = [(i, a) for i, a in enumerate(overlay[:n]) if a.get("score") is not None]
        if len(ov) >= 3:
            opts = _poly([_pt(i, n, a["score"]) for i, a in ov])
            parts.append(f'<polygon class="rd-{overlay_kind}" points="{opts}"><title>{escape(overlay_label)}</title></polygon>')
    parts.append('<g class="rd-pop">')
    if len(have) >= 3:
        pts = [_pt(i, n, a["score"]) for i, a in have]
        parts.append(f'<polygon class="rd-me" style="fill:url(#{uid}-g);stroke:url(#{uid}-s)" points="{_poly(pts)}"/>')
    for i, a in have:
        x, y = _pt(i, n, a["score"])
        parts.append(f'<circle class="rd-dot" cx="{x:.1f}" cy="{y:.1f}" r="3.5">'
                     f'<title>{escape(a["label"])} : {a["score"]:.0f}</title></circle>')
    parts.append("</g>")
    for i, a in enumerate(axes):
        ang = -math.pi / 2 + 2 * math.pi * i / n
        c, s = math.cos(ang), math.sin(ang)
        ix, iy = CX + ICON_R * c, CY + ICON_R * s
        state = "good" if i == strong else ("bad" if i == weak else "")
        parts.append(f'<g class="rd-ic {state}" transform="translate({ix:.1f} {iy:.1f})">'
                     f'<circle r="15"/><path d="{ICONS.get(a.get("key"), _FALLBACK_ICON)}" transform="translate(-9.6 -9.6) scale(.8)"/>')
        if state:
            parts.append(f'<circle class="rd-flag" cx="11" cy="-11" r="5"><title>'
                         f'{_("Axe le plus fort") if state == "good" else _("Axe le plus faible")}</title></circle>')
        parts.append("</g>")
        # étiquette au-delà de la pastille : côté pour les axes latéraux, dessus/dessous pour les axes verticaux
        if c > 0.3:
            anchor, lx, ly = "start", ix + 22, iy
        elif c < -0.3:
            anchor, lx, ly = "end", ix - 22, iy
        else:
            anchor, lx = "middle", ix
            ly = iy - 38 if s < 0 else iy + 36
        val = f"{a['score']:.0f}" if a.get("score") is not None else "n/d"
        parts.append(f'<text class="rd-lb" x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anchor}">'
                     f'<tspan x="{lx:.1f}" dy="-.1em">{escape(a["label"])}</tspan>'
                     f'<tspan class="rd-v" x="{lx:.1f}" dy="1.35em">{val}</tspan></text>')
    parts.append("</svg>")
    return "".join(parts)


# --- courbe de progression d'un axe (partie par partie) ----------------------------------------------------------
TW, TH = 520, 200
T_L, T_R, T_T, T_B = 34, 16, 16, 30


def trend_svg(points: list[dict[str, Any]], title: str, url_of=None) -> str:
    """Courbe SVG de la note d'un axe (0-100) sur les parties, de la plus ancienne à la plus récente, avec la ligne de
    référence 50. ``points`` : ``{score, win, champion, kda, mid}`` ; ``url_of(mid)`` donne l'adresse de la partie (points
    cliquables) ou None. Aucun identifiant interne : les textes sont échappés, la page en porte plusieurs à la fois."""
    n = len(points)
    if n < 2:
        return ""
    w, h = TW - T_L - T_R, TH - T_T - T_B

    def xy(i: int, v: float) -> tuple[float, float]:
        return T_L + w * i / (n - 1), T_T + h * (1 - max(0.0, min(v, 100.0)) / 100.0)
    pts = [xy(i, p["score"]) for i, p in enumerate(points)]
    line = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f} {y:.1f}" for i, (x, y) in enumerate(pts))
    area = f"{line} L{pts[-1][0]:.1f} {T_T + h:.1f} L{pts[0][0]:.1f} {T_T + h:.1f}Z"
    desc = ", ".join(f"{p['score']:.0f}" for p in points)
    parts = [f'<svg class="tr" viewBox="0 0 {TW} {TH}" role="img" aria-label="{escape(title)} : {escape(desc)} '
             f'({escape(_("de la plus ancienne à la plus récente ; 50 = référence"))})" focusable="false">']
    for lvl in (0, 100):
        y = xy(0, lvl)[1]
        parts.append(f'<line class="tr-g" x1="{T_L}" x2="{TW - T_R}" y1="{y:.1f}" y2="{y:.1f}"/>')
        parts.append(f'<text class="tr-t" x="{T_L - 8}" y="{y + 4:.1f}" text-anchor="end">{lvl}</text>')
    y50 = xy(0, 50)[1]
    parts.append(f'<line class="tr-ref" x1="{T_L}" x2="{TW - T_R}" y1="{y50:.1f}" y2="{y50:.1f}"/>')
    parts.append(f'<text class="tr-t ref" x="{T_L - 8}" y="{y50 + 4:.1f}" text-anchor="end">50</text>')
    parts.append(f'<path class="tr-area" d="{area}"/><path class="tr-line" pathLength="1" d="{line}"/>')
    parts.append('<g class="tr-pts">')
    for (x, y), p in zip(pts, points):
        tip = f"{p['champion']} · {p['kda']} · {_('note %(score)s', score=format(p['score'], '.0f'))} · {_('victoire') if p['win'] else _('défaite')}"
        dot = (f'<circle class="tr-pt {"win" if p["win"] else "loss"}" cx="{x:.1f}" cy="{y:.1f}" r="5">'
               f'<title>{escape(tip)}</title></circle>')
        url = url_of(p.get("mid")) if url_of and p.get("mid") else None
        parts.append(f'<a class="tr-a" href="{escape(url, quote=True)}" aria-label="{escape(tip, quote=True)}">'
                     f'<circle class="tr-hit" cx="{x:.1f}" cy="{y:.1f}" r="13"/>{dot}</a>' if url else dot)
    parts.append("</g>")
    lx, ly = pts[-1]
    parts.append(f'<text class="tr-last" x="{lx:.1f}" y="{max(ly - 11, 11):.1f}" text-anchor="end">{points[-1]["score"]:.0f}</text>')
    parts.append(f'<text class="tr-t" x="{T_L}" y="{TH - 8}">{escape(_("plus ancienne"))}</text>'
                 f'<text class="tr-t" x="{TW - T_R}" y="{TH - 8}" text-anchor="end">{escape(_("plus récente"))}</text></svg>')
    return "".join(parts)


# --- mini-radar du tableau de bord (rail droit) : sans icônes ni identifiants, étiquettes courtes -----------------------
MW, MH, MCX, MCY, MR = 320, 232, 160, 116, 72


def mini_svg(axes: list[dict[str, Any]], title: str) -> str:
    """Petit radar (polygone du joueur, anneau de référence 50, étiquettes) ; mêmes notes que ``radar_svg``, aucun identifiant."""
    n = len(axes)
    if not n:
        return ""

    def pt(i: int, v: float, extra: float = 0.0) -> tuple[float, float]:
        ang = -math.pi / 2 + 2 * math.pi * i / n
        r = MR * max(0.0, min(v, 100.0)) / 100.0 + extra
        return MCX + r * math.cos(ang), MCY + r * math.sin(ang)
    parts = [f'<svg class="rdm" viewBox="0 0 {MW} {MH}" role="img" aria-label="{escape(title)} : '
             + escape(", ".join(f"{a['label']} {a['score']:.0f}" if a.get("score") is not None else f"{a['label']} n/d" for a in axes))
             + '" focusable="false">']
    for lvl, cls in ((100, "rdm-g"), (50, "rdm-g ref")):
        parts.append(f'<polygon class="{cls}" points="{_poly([pt(i, lvl) for i in range(n)])}"/>')
    for i in range(n):
        x, y = pt(i, 100)
        parts.append(f'<line class="rdm-a" x1="{MCX}" y1="{MCY}" x2="{x:.1f}" y2="{y:.1f}"/>')
    have = [(i, a) for i, a in enumerate(axes) if a.get("score") is not None]
    if len(have) >= 3:
        parts.append(f'<polygon class="rdm-me" points="{_poly([pt(i, a["score"]) for i, a in have])}"/>')
    for i, a in have:
        x, y = pt(i, a["score"])
        parts.append(f'<circle class="rdm-d" cx="{x:.1f}" cy="{y:.1f}" r="2.6"/>')
    for i, a in enumerate(axes):
        x, y = pt(i, 100, 11)
        c = math.cos(-math.pi / 2 + 2 * math.pi * i / n)
        anchor = "start" if c > 0.3 else ("end" if c < -0.3 else "middle")
        parts.append(f'<text class="rdm-t" x="{x:.1f}" y="{y + 3.5:.1f}" text-anchor="{anchor}">{escape(a["label"])}</text>')
    parts.append("</svg>")
    return "".join(parts)
