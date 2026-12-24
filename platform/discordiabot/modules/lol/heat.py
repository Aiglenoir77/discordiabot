"""Cartes de chaleur des morts et des balises d'un joueur (fonctions pures : ni réseau ni base).

Entrée : chronologies compactées (``detail.compact_timeline`` : ``dp`` = morts [t, x, y, victime, tueur], ``wp`` =
balises [t, x, y, joueur, type], x et y en centaines d'unités de carte, 0 à 149). Une chronologie sans ``dp`` date
d'avant ces données : la partie est ignorée (aucun rechargement). ``wp`` est absent quand Riot ne donne pas la
position des balises : la carte des balises reste alors indisponible.
Les kills sont lus dans ``dp`` (champ tueur = le joueur ; la position est celle de la victime).
Les coordonnées de l'équipe rouge sont ramenées côté bleu (symétrie par rapport à l'anti-diagonale, qui garde les
lanes à leur place) : votre base est toujours en bas à gauche, la base adverse en haut à droite.
"""
from __future__ import annotations

from html import escape
from typing import Any, Iterable, Sequence

from .lane import _pid
from discordiabot.i18n import _, lazy_gettext

M = 149                   # coordonnée maximale (centaines d'unités)
MIN_DEATHS = 5            # en dessous, pas d'interprétation
REGIONS = (lazy_gettext("Base alliée"), lazy_gettext("Base adverse"), lazy_gettext("Lane du haut"), lazy_gettext("Lane du bas"), lazy_gettext("Lane du milieu"), lazy_gettext("Rivière"),
           lazy_gettext("Jungle alliée"), lazy_gettext("Jungle adverse"))


def normalize(x: int, y: int, team: Any) -> tuple[int, int]:
    """Ramène un point côté bleu : (x, y) pour l'équipe bleue, (M - y, M - x) pour la rouge."""
    return (M - y, M - x) if team == 200 else (x, y)


def region(x: float, y: float) -> str:
    """Zone de la carte d'un point déjà normalisé (base alliée en bas à gauche)."""
    if x < 45 and y < 45:
        return _("Base alliée")
    if x > 104 and y > 104:
        return _("Base adverse")
    if (x < 35 and y > 40) or (y > 114 and x < 109):
        return _("Lane du haut")
    if (y < 35 and x > 40) or (x > 114 and y < 109):
        return _("Lane du bas")
    if abs(x - y) < 20:
        return _("Lane du milieu")
    if abs(x + y - M) < 17:
        return _("Rivière")
    return _("Jungle alliée") if x + y < M else _("Jungle adverse")


def game_points(timeline: dict[str, Any] | None, participants: list[dict[str, Any]], puuid: str) -> dict[str, Any] | None:
    """Morts et balises (normalisées) d'un joueur dans une partie ; None si la chronologie n'a pas les positions
    (ancienne chronologie, vide) ou si le joueur est absent. ``wards`` vaut None quand aucune position de balise
    n'a été enregistrée pour la partie."""
    if not isinstance(timeline, dict) or not isinstance(timeline.get("dp"), list):
        return None
    idx = next((i for i, p in enumerate(participants or []) if p.get("puuid") == puuid), None)
    if idx is None:
        return None
    me = participants[idx]
    pid, team = _pid(me, idx), me.get("teamId")
    deaths: list[tuple[int, int]] = []
    kills: list[tuple[int, int]] = []
    for d in timeline["dp"]:
        try:
            if int(d[3]) == pid:
                deaths.append(normalize(int(d[1]), int(d[2]), team))
            elif len(d) > 4 and int(d[4]) == pid:  # tueur = le joueur : position de la victime (jamais les autres joueurs)
                kills.append(normalize(int(d[1]), int(d[2]), team))
        except (IndexError, TypeError, ValueError):
            continue
    wards = None
    if isinstance(timeline.get("wp"), list):
        wards = []
        for w in timeline["wp"]:
            try:
                if int(w[3]) == pid:
                    wards.append(normalize(int(w[1]), int(w[2]), team))
            except (IndexError, TypeError, ValueError):
                continue
    return {"deaths": deaths, "kills": kills, "wards": wards}


def aggregate(games: Iterable[dict[str, Any] | None]) -> dict[str, Any]:
    """Cumule les parties exploitables (``None`` ignoré). ``games`` = nombre de parties avec positions de morts,
    ``ward_games`` = nombre de parties avec positions de balises."""
    deaths: list[tuple[int, int]] = []
    kills: list[tuple[int, int]] = []
    wards: list[tuple[int, int]] = []
    g = wg = 0
    for x in games:
        if not x:
            continue
        g += 1
        deaths += x["deaths"]
        kills += x.get("kills") or []
        if x["wards"] is not None:
            wg += 1
            wards += x["wards"]
    return {"games": g, "deaths": deaths, "ward_games": wg, "wards": wards,
            "kills": kills, "death_zones": zones(deaths), "kill_zones": zones(kills), "ward_zones": zones(wards)}


def zones(points: Sequence[tuple[int, int]]) -> list[dict[str, Any]]:
    """Effectifs par zone, du plus fréquent au moins fréquent (zones vides omises)."""
    cnt: dict[str, int] = {}
    for x, y in points:
        r = region(x, y)
        cnt[r] = cnt.get(r, 0) + 1
    total = len(points) or 1
    return [{"zone": r, "n": n, "pct": round(100 * n / total)}
            for r, n in sorted(cnt.items(), key=lambda kv: (-kv[1], REGIONS.index(kv[0])))]


def reading(agg: dict[str, Any], kind: str) -> str:
    """Interprétation courte, descriptive (jamais de cause). kind : 'deaths', 'kills' ou 'wards'. Chaîne vide si rien à dire."""
    pts = agg[{"deaths": "deaths", "kills": "kills"}.get(kind, "wards")]
    games = agg["ward_games"] if kind == "wards" else agg["games"]
    zs = agg[{"deaths": "death_zones", "kills": "kill_zones"}.get(kind, "ward_zones")]
    if not games:
        return ""
    if kind == "deaths" and len(pts) < MIN_DEATHS:
        return _("Seulement %(len)s mort%(v)s sur %(games)s parties : trop peu pour dégager une tendance.", len=len(pts), v='s' if len(pts) > 1 else '', games=games)
    if kind == "kills" and len(pts) < MIN_DEATHS:
        return _("Seulement %(len)s kill%(v)s sur %(games)s parties : trop peu pour dégager une tendance.", len=len(pts), v='s' if len(pts) > 1 else '', games=games)
    if kind == "wards" and len(pts) < 10:
        return _("Seulement %(len)s balise%(v)s repérée%(v)s : trop peu pour dégager une tendance.", len=len(pts), v='s' if len(pts) > 1 else '')
    top = zs[0]
    what = {"deaths": _("des morts"), "kills": _("des kills")}.get(kind, _("des balises"))
    out = _("%(pct)s %% %(what)s (%(n)s sur %(len)s) se situent en « %(lower)s »", pct=top['pct'], what=what, n=top['n'], len=len(pts), lower=top['zone'].lower())
    if len(zs) > 1 and zs[1]["n"] >= 2:
        out += _(", puis %(pct)s %% en « %(lower)s »", pct=zs[1]['pct'], lower=zs[1]['zone'].lower())
    return out + _(". Cela décrit où ça se passe, pas pourquoi.")


# --- dessin ---------------------------------------------------------------------------------------------------------
S = 300.0
#: la carte du jeu couvre 0 à ~14 820 unités : 148,2 centaines (l'image 512 × 512 a son origine en haut à gauche)
EXTENT = 148.2
#: nappes de chaleur, du froid au chaud (pas de violet) : seuil d'intensité minimale, couleur
TIERS = ((0.0, "#2bb6c9"), (0.34, "#f2c14e"), (0.68, "#ff5a47"))
PALETTE = "linear-gradient(90deg, #2bb6c9, #f2c14e 55%, #ff5a47)"


def _px(x: float, real: bool = False) -> float:
    return x * S / (EXTENT if real else M + 1)


def _py(y: float, real: bool = False) -> float:
    """y de jeu (origine en bas) → y SVG (origine en haut), commun à la vraie carte et au fond dessiné."""
    return S - y * S / (EXTENT if real else M + 1)


def _esc(x: Any) -> str:
    return escape(str(x), quote=True)


def _glow(points: Sequence[tuple[int, int]], cell: int = 6) -> list[tuple[float, float, float]]:
    """Cellules de chaleur lissées (centre x, centre y, intensité 0..1) sur une grille de ``cell`` unités."""
    n = (M + 1) // cell + 1
    grid = [[0.0] * n for _ in range(n)]
    for x, y in points:
        cx, cy = min(n - 1, x // cell), min(n - 1, y // cell)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                gx, gy = cx + dx, cy + dy
                if 0 <= gx < n and 0 <= gy < n:
                    grid[gx][gy] += 1.0 if dx == dy == 0 else (0.5 if dx == 0 or dy == 0 else 0.25)
    peak = max((v for row in grid for v in row), default=0.0)
    if peak <= 0:
        return []
    return [((gx + .5) * cell, (gy + .5) * cell, (grid[gx][gy] / peak) ** 0.8)
            for gx in range(n) for gy in range(n) if grid[gx][gy] > 0]


def centroids(points: Sequence[tuple[int, int]], top: int = 3) -> list[dict[str, Any]]:
    """Centre, effectif et part des ``top`` zones les plus fréquentes (repères numérotés de la carte)."""
    by: dict[str, list[tuple[int, int]]] = {}
    for x, y in points:
        by.setdefault(region(x, y), []).append((x, y))
    total = len(points) or 1
    out = [{"zone": r, "n": len(p), "pct": round(100 * len(p) / total),
            "x": sum(a for a, _ in p) / len(p), "y": sum(b for _, b in p) / len(p)} for r, p in by.items()]
    out.sort(key=lambda z: (-z["n"], REGIONS.index(z["zone"])))
    return out[:top]


def _backdrop(uid: str, map_url: str | None) -> list[str]:
    """Fond : vraie carte (assombrie) quand l'image est en cache, sinon la Faille stylisée dessinée par nous."""
    if map_url:
        return [f'<image href="{_esc(map_url)}" x="0" y="0" width="300" height="300" preserveAspectRatio="none"/>',
                '<rect width="300" height="300" fill="#050b16" fill-opacity=".52"/>']
    o = ['<rect width="300" height="300" fill="#0a1220"/>',
         '<polygon points="0,0 0,300 300,300" fill="#4fa8ff" fill-opacity=".05"/>'
         '<polygon points="0,0 300,0 300,300" fill="#ff6b7a" fill-opacity=".05"/>',
         '<line x1="0" y1="0" x2="300" y2="300" stroke="#2f7fd0" stroke-opacity=".16" stroke-width="30"/>',
         '<line x1="0" y1="0" x2="300" y2="300" stroke="#4fa8ff" stroke-opacity=".14" stroke-width="1.5" stroke-dasharray="3 5"/>']
    lane = 'fill="none" stroke="#8793a8" stroke-opacity=".2" stroke-width="15" stroke-linecap="round" stroke-linejoin="round"'
    a, b, c = (_px(12), _py(12)), (_px(12), _py(138)), (_px(138), _py(138))
    d, e = (_px(138), _py(12)), (_px(138), _py(138))
    o.append(f'<polyline points="{a[0]:.0f},{a[1]:.0f} {b[0]:.0f},{b[1]:.0f} {c[0]:.0f},{c[1]:.0f}" {lane}/>')
    o.append(f'<polyline points="{a[0]:.0f},{a[1]:.0f} {d[0]:.0f},{d[1]:.0f} {e[0]:.0f},{e[1]:.0f}" {lane}/>')
    o.append(f'<line x1="{a[0]:.0f}" y1="{a[1]:.0f}" x2="{e[0]:.0f}" y2="{e[1]:.0f}" stroke="#8793a8" stroke-opacity=".2" '
             'stroke-width="15" stroke-linecap="round"/>')
    o.append(f'<circle cx="{_px(15):.0f}" cy="{_py(15):.0f}" r="26" fill="#4fa8ff" fill-opacity=".16" stroke="#4fa8ff" stroke-opacity=".5"/>')
    o.append(f'<circle cx="{_px(134):.0f}" cy="{_py(134):.0f}" r="26" fill="#ff6b7a" fill-opacity=".14" stroke="#ff6b7a" stroke-opacity=".5"/>')
    lab = 'font-size="9" fill="#8793a8" text-anchor="middle" font-family="sans-serif"'
    o.append(f'<text x="{_px(88):.0f}" y="{_py(70):.0f}" {lab}>{_esc(_("Milieu"))}</text>')
    return o


def map_svg(points: Sequence[tuple[int, int]], *, uid: str, title: str, desc: str, kind: str = "deaths",
            map_url: str | None = None) -> str:
    """Carte de chaleur : nappes douces (flou gaussien) sur la vraie Faille assombrie (``map_url``) ou, à défaut, sur le
    fond dessiné. Base alliée en bas à gauche ; repères numérotés (focus clavier + infobulle) sur les trois zones
    principales. SVG sans script."""
    real = bool(map_url)
    unit = {"deaths": _("mort"), "kills": _("kill"), "wards": _("balise")}.get(kind, _("point"))
    o = [f'<svg class="hm" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 300" role="group" '
         f'aria-labelledby="{uid}-t {uid}-d"><title id="{uid}-t">{_esc(title)}</title><desc id="{uid}-d">{_esc(desc)}</desc>',
         f'<defs><filter id="{uid}-b" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="6"/></filter>'
         f'<clipPath id="{uid}-c"><rect x="0" y="0" width="300" height="300" rx="14"/></clipPath></defs>',
         f'<g class="hm-map{" real" if real else ""}" clip-path="url(#{uid}-c)">']
    o += _backdrop(uid, map_url)
    glow = _glow(points)
    if glow:
        for lo, col in TIERS:
            hi = next((t[0] for t in TIERS if t[0] > lo), 9)
            cells = [g for g in glow if lo <= g[2] < hi or (hi == 9 and g[2] >= lo)]
            if cells:
                o.append(f'<g class="hm-in" filter="url(#{uid}-b)">' + "".join(
                    f'<circle cx="{_px(x, real):.1f}" cy="{_py(y, real):.1f}" r="10" fill="{col}" '
                    f'fill-opacity="{min(.85, .16 + .75 * v):.2f}"/>' for x, y, v in cells) + "</g>")
        o.append('<g class="hm-in">' + "".join(
            f'<circle cx="{_px(x + .5, real):.1f}" cy="{_py(y + .5, real):.1f}" r="1.6" fill="#fff" fill-opacity=".8"/>'
            for x, y in points[:400]) + "</g>")
    lab = 'font-size="9.5" font-weight="700" font-family="sans-serif" fill="#fff" stroke="#050b16" stroke-width="3" paint-order="stroke" '
    o.append(f'<text x="8" y="292" {lab}>{_esc(_("Votre base"))}</text><text x="292" y="16" text-anchor="end" {lab}>{_esc(_("Base adverse"))}</text>')
    for i, z in enumerate(centroids(points), 1):
        cx, cy = _px(z["x"] + .5, real), _py(z["y"] + .5, real)
        tip = f"{i}. {z['zone']} : {z['n']} {unit}{'s' if z['n'] > 1 else ''} ({z['pct']} %)"
        o.append(f'<g class="hm-pin" tabindex="0" role="img" aria-label="{_esc(tip)}"><title>{_esc(tip)}</title>'
                 f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="8" fill="#050b16" fill-opacity=".85" stroke="#fff" stroke-width="1.4"/>'
                 f'<text x="{cx:.1f}" y="{cy + 3.4:.1f}" text-anchor="middle" font-size="10" font-weight="700" fill="#fff" '
                 f'font-family="sans-serif">{i}</text></g>')
    o.append("</g>")
    o.append('<rect x=".5" y=".5" width="299" height="299" rx="14" fill="none" stroke="#213049"/></svg>')
    return "".join(o)


CARDS = (("deaths", lazy_gettext("Où vous mourez"), lazy_gettext("mort"), "deaths", "death_zones", "games", "hm-d"),
         ("kills", lazy_gettext("Où vous faites le plus de kills"), lazy_gettext("kill"), "kills", "kill_zones", "games", "hm-k"),
         ("wards", lazy_gettext("Balises"), lazy_gettext("balise"), "wards", "ward_zones", "ward_games", "hm-w"))


def view(agg: dict[str, Any], map_url: str | None = None) -> dict[str, Any]:
    """Modèle d'affichage de l'onglet Analyse : cartes SVG, effectifs et interprétations. Chaque carte vaut None
    quand ses données manquent (aucune chronologie récente avec positions ; balises non fournies par Riot).
    ``map_url`` : image locale de la vraie carte (None : fond dessiné)."""
    out: dict[str, Any] = {"recent": agg.get("recent", 0), "games": agg["games"], "real": bool(map_url),
                           "deaths": None, "kills": None, "wards": None}
    for key, title, unit, pk, zk, gk, uid in CARDS:
        games = agg.get(gk, 0)
        if not games:
            continue
        pts = agg.get(pk) or []
        out[key] = {
            "n": len(pts), "games": games, "zones": agg.get(zk, [])[:4], "text": reading(agg, key), "unit": unit,
            "svg": map_svg(pts, uid=uid, kind=key, map_url=map_url, title=_("Carte de chaleur : %(lower)s", lower=title.lower()),
                           desc=_("%(len)s %(unit)s%(v)s sur %(games)s parties, votre base en bas à gauche.", len=len(pts), unit=unit, v='s' if len(pts) > 1 else '', games=games))}
    return out
