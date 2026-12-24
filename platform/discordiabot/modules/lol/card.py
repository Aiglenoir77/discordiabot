"""Carte image du récap de fin de partie (Pillow) et cache disque des icônes Data Dragon.

render_match_card(data) est pure : dictionnaire préparé -> octets PNG (à appeler via asyncio.to_thread).
"""
from __future__ import annotations

import asyncio
import io
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import logic
from discordiabot.i18n import _, localize_number

log = logging.getLogger("discordiabot.lol")

FONT_DIR = "/usr/share/fonts/truetype/dejavu/"
WIDTH = 1000
HEADER_H = 76
SINGLE_ROW_H = 344
MULTI_ROW_H = 112
MAX_ROWS = 5

# Thème sombre bleu (design system : accent #6B97FF, pas de violet)
BG = (17, 21, 30)
PANEL = (26, 32, 45)
SLOT = (40, 47, 62)
SLOT_EDGE = (55, 64, 82)
TEXT = (236, 240, 247)
MUTED = (146, 157, 178)
ACCENT = (107, 151, 255)
WIN = (59, 165, 93)
WIN_BAND = (32, 74, 120)  # bandeau victoire bleu profond, liseré vert
LOSS = (237, 66, 69)
LOSS_BAND = (110, 32, 38)
NEUTRAL_BAND = (52, 60, 76)
GAIN = (87, 199, 133)


@lru_cache(maxsize=32)
def _font(size: int, bold: bool = False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype(FONT_DIR + name, size)
    except OSError:
        try:
            return ImageFont.load_default(size=size)
        except TypeError:  # Pillow ancien
            return ImageFont.load_default()


def _tw(draw: ImageDraw.ImageDraw, text: str, font) -> int:
    left, _, right, _ = draw.textbbox((0, 0), str(text), font=font)
    return right - left


def _fit(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> str:
    if _tw(draw, text, font) <= max_width:
        return text
    while text and _tw(draw, text + "…", font) > max_width:
        text = text[:-1]
    return text + "…"


def _open(data: bytes | None, size: int) -> Image.Image | None:
    if not data:
        return None
    try:
        img = Image.open(io.BytesIO(data)).convert("RGBA")
        return ImageOps.fit(img, (size, size), method=Image.LANCZOS)
    except Exception:  # noqa: BLE001 — icône corrompue : repli
        return None


def _rounded_paste(base: Image.Image, img: Image.Image, xy: tuple[int, int], radius: int) -> None:
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.size[0] - 1, img.size[1] - 1), radius=radius, fill=255)
    base.paste(img, xy, mask)


def _portrait(base: Image.Image, draw: ImageDraw.ImageDraw, data: bytes | None, letter: str,
              xy: tuple[int, int], size: int, edge: tuple[int, int, int]) -> None:
    x, y = xy
    draw.rounded_rectangle((x - 3, y - 3, x + size + 2, y + size + 2), radius=14, fill=edge)
    img = _open(data, size)
    if img is not None:
        _rounded_paste(base, img, (x, y), 12)
        return
    draw.rounded_rectangle((x, y, x + size - 1, y + size - 1), radius=12, fill=SLOT)
    font = _font(int(size * 0.5), True)
    letter = (letter or "?")[:1].upper()
    w = _tw(draw, letter, font)
    top = draw.textbbox((0, 0), letter, font=font)[1]
    h = draw.textbbox((0, 0), letter, font=font)[3] - top
    draw.text((x + (size - w) / 2, y + (size - h) / 2 - top), letter, font=font, fill=TEXT)


def _slot(base: Image.Image, draw: ImageDraw.ImageDraw, data: bytes | None, x: int, y: int, size: int,
          round_: bool = False) -> None:
    img = _open(data, size)
    radius = size // 2 if round_ else 6
    if img is not None:
        _rounded_paste(base, img, (x, y), radius)
    else:
        draw.rounded_rectangle((x, y, x + size - 1, y + size - 1), radius=radius, fill=SLOT, outline=SLOT_EDGE)


def _band_colors(data: dict[str, Any]) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    win = data.get("win")
    if win is True:
        return WIN_BAND, WIN
    if win is False:
        return LOSS_BAND, LOSS
    return NEUTRAL_BAND, ACCENT


def _stat(draw, x: int, y: int, label: str, value: str, size: int = 24) -> None:
    draw.text((x, y), label, font=_font(14), fill=MUTED)
    draw.text((x, y + 20), value, font=_font(size, True), fill=TEXT)


def _lp_color(text: str) -> tuple[int, int, int]:
    return GAIN if "+" in text else (LOSS if "-" in text or "−" in text else MUTED)


def _single_row(base, draw, r: dict[str, Any], top: int) -> None:
    edge = WIN if r.get("win") else (LOSS if r.get("win") is False else SLOT_EDGE)
    _portrait(base, draw, r.get("champ_icon"), r.get("champion") or "?", (36, top + 30), 128, edge)
    # sorts d'invocateur sous le portrait
    spells = r.get("spells") or []
    for i, sp in enumerate(spells[:2]):
        _slot(base, draw, sp, 36 + i * 44, top + 172, 38)
    x = 196
    draw.text((x, top + 26), _fit(draw, r.get("name") or "?", _font(30, True), 520), font=_font(30, True), fill=TEXT)
    sub = r.get("champion") or "?"
    if r.get("position"):
        sub += f" · {logic.position_name(r['position'])}"
    draw.text((x, top + 66), _fit(draw, sub, _font(18), 520), font=_font(18), fill=MUTED)
    draw.text((x, top + 104), r.get("kda") or "0/0/0", font=_font(40, True), fill=TEXT)
    kw = _tw(draw, r.get("kda") or "0/0/0", _font(40, True))
    draw.text((x + kw + 16, top + 120), r.get('ratio') or '', font=_font(20), fill=ACCENT)
    stats = [("CS", f"{r.get('cs', 0)} · {r.get('cs_min', '0')}/min"), (_("Dégâts"), r.get("damage") or "0"),
             ("Vision", str(r.get("vision", 0))), ("Participation", f"{r.get('kp', 0)} %")]
    sx = x
    for label, value in stats:
        _stat(draw, sx, top + 172, label, value, 22)
        sx += max(150, _tw(draw, value, _font(22, True)) + 34)
    # objets
    items = list(r.get("items") or [])[:7] + [None] * max(0, 7 - len(r.get("items") or []))
    ix, iy = x, top + 248
    for i, it in enumerate(items):
        if i == 6:
            ix += 12  # trinket séparé
        _slot(base, draw, it, ix, iy, 52)
        ix += 58
    lp = r.get("lp")
    if lp:
        font = _font(22, True)
        w = _tw(draw, lp["delta"], font)
        draw.text((WIDTH - 40 - w, top + 30), lp["delta"], font=font, fill=_lp_color(lp["delta"]))
        rank = _fit(draw, lp.get("rank") or "", _font(16), 260)
        draw.text((WIDTH - 40 - _tw(draw, rank, _font(16)), top + 62), rank, font=_font(16), fill=MUTED)


def _multi_row(base, draw, r: dict[str, Any], top: int) -> None:
    draw.rounded_rectangle((20, top + 6, WIDTH - 20, top + MULTI_ROW_H - 6), radius=12, fill=PANEL)
    edge = WIN if r.get("win") else (LOSS if r.get("win") is False else SLOT_EDGE)
    _portrait(base, draw, r.get("champ_icon"), r.get("champion") or "?", (36, top + 20), 72, edge)
    x = 126
    draw.text((x, top + 18), _fit(draw, r.get("name") or "?", _font(20, True), 230), font=_font(20, True), fill=TEXT)
    draw.text((x, top + 46), _fit(draw, r.get("champion") or "?", _font(15), 230), font=_font(15), fill=MUTED)
    lp = r.get("lp")
    if lp:
        draw.text((x, top + 70), lp["delta"], font=_font(15, True), fill=_lp_color(lp["delta"]))
    draw.text((370, top + 22), r.get("kda") or "0/0/0", font=_font(24, True), fill=TEXT)
    draw.text((370, top + 56), f"{r.get('ratio') or ''} · {r.get('kp', 0)} %", font=_font(15), fill=ACCENT)
    draw.text((370, top + 78), _("%(get)s CS/min · %(v)s dég. · vision %(get_2)s", get=r.get('cs_min', '0'), v=r.get('damage') or '0', get_2=r.get('vision', 0)), font=_font(13), fill=MUTED)
    items = list(r.get("items") or [])[:7] + [None] * max(0, 7 - len(r.get("items") or []))
    ix = 640
    for i, it in enumerate(items):
        if i == 6:
            ix += 6
        _slot(base, draw, it, ix, top + 36, 40)
        ix += 44


def render_match_card(data: dict[str, Any]) -> bytes:
    """Données préparées (build_card_data) -> PNG. Pure, sans réseau."""
    rows = list(data.get("rows") or [])[:MAX_ROWS] or [{}]
    single = len(rows) == 1
    height = HEADER_H + (SINGLE_ROW_H if single else MULTI_ROW_H * len(rows) + 12)
    img = Image.new("RGB", (WIDTH, height), BG)
    draw = ImageDraw.Draw(img)
    band, edge = _band_colors(data)
    draw.rectangle((0, 0, WIDTH, HEADER_H), fill=band)
    draw.rectangle((0, HEADER_H - 4, WIDTH, HEADER_H), fill=edge)
    title = data.get("outcome") or _("Partie")
    draw.text((32, 18), title, font=_font(32, True), fill=TEXT)
    sub = _fit(draw, data.get("subtitle") or "", _font(18), WIDTH - 340)
    draw.text((WIDTH - 32 - _tw(draw, sub, _font(18)), 30), sub, font=_font(18), fill=TEXT)
    if single:
        _single_row(img, draw, rows[0], HEADER_H)
    else:
        for i, r in enumerate(rows):
            _multi_row(img, draw, r, HEADER_H + 6 + i * MULTI_ROW_H)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# --- préparation des données ---------------------------------------------------------------------
def lp_change(before: dict[str, Any] | None, after: dict[str, Any] | None) -> dict[str, str] | None:
    """Variation de LP solo entre deux rangs enregistrés ({solo_tier, solo_division, solo_lp}) ; None si inconnue."""
    if not before or not after:
        return None
    b = logic.rank_points(before.get("solo_tier"), before.get("solo_division"), before.get("solo_lp"))
    a = logic.rank_points(after.get("solo_tier"), after.get("solo_division"), after.get("solo_lp"))
    if a is None or b is None:
        return None
    delta = a - b
    sign = "+" if delta > 0 else ("−" if delta < 0 else "±")
    before_txt = logic.format_rank(before.get("solo_tier"), before.get("solo_division"), before.get("solo_lp"))
    after_txt = logic.format_rank(after.get("solo_tier"), after.get("solo_division"), after.get("solo_lp"))
    return {"delta": f"{sign}{abs(delta)} LP", "rank": f"{before_txt} → {after_txt}"}


def _display(row: dict[str, Any] | None) -> str:
    if not row:
        return "?"
    return row.get("display_name") or row.get("game_name") or "?"


ITEM_KEYS = tuple(f"item{i}" for i in range(7))


def icon_keys(match: dict[str, Any], friends: list[dict[str, Any]], dd: Any) -> list[tuple[str, str]]:
    """Icônes nécessaires (genre, nom) : champion, objets, sorts."""
    out: list[tuple[str, str]] = []
    for f in friends[:MAX_ROWS]:
        p = logic.participant(match, f["puuid"]) or {}
        cid = _champ_key(dd, p)
        if cid:
            out.append(("champion", cid))
        out += [("item", str(p[k])) for k in ITEM_KEYS if p.get(k)]
        for k in ("summoner1Id", "summoner2Id"):
            sid = _spell_key(dd, p.get(k))
            if sid:
                out.append(("spell", sid))
    return list(dict.fromkeys(out))


def _champ_key(dd: Any, p: dict[str, Any]) -> str:
    champs = getattr(dd, "champions", None) or {}
    c = champs.get(str(p.get("championId")))
    return (c or {}).get("id") or p.get("championName") or ""


def _spell_key(dd: Any, spell_id: Any) -> str:
    if not spell_id:
        return ""
    s = (getattr(dd, "spells", None) or {}).get(str(spell_id))
    return (s or {}).get("id") or ""


def build_card_data(match: dict[str, Any], friends: list[dict[str, Any]], dd: Any,
                    icons: dict[tuple[str, str], bytes] | None = None,
                    lp: dict[str, dict[str, str] | None] | None = None) -> dict[str, Any]:
    """Match + membres -> données de render_match_card (icônes déjà téléchargées, variation LP par user_id)."""
    icons, lp = icons or {}, lp or {}
    sums = [(f, logic.summarize(match, f["puuid"])) for f in friends[:MAX_ROWS]]
    sums = [(f, s) for f, s in sums if s]
    if not sums:
        raise ValueError(_("aucun membre dans la partie"))
    first = sums[0][1]
    teams = {s["team_id"] for _, s in sums}
    if first["remake"]:
        outcome, win = _("Remake"), None
    elif len(teams) > 1:
        outcome, win = _("Duel entre amis"), None
    else:
        outcome, win = (_("Victoire") if first["win"] else _("Défaite")), bool(first["win"])
    if len(sums) > 1:
        outcome = _("Partie entre amis · %(outcome)s", outcome=outcome)
    rows = []
    for f, s in sums:
        p = logic.participant(match, f["puuid"]) or {}
        items = [icons.get(("item", str(p[k]))) if p.get(k) else None for k in ITEM_KEYS]
        spells = [icons.get(("spell", _spell_key(dd, p.get(k)))) for k in ("summoner1Id", "summoner2Id")]
        rows.append({
            "name": _display(f), "champion": dd.champion_name(s["champion_id"], s["champion"]),
            "champ_icon": icons.get(("champion", _champ_key(dd, p))), "position": logic.position_name(s["position"]),
            "win": None if s["remake"] else s["win"],
            "kda": f"{s['kills']}/{s['deaths']}/{s['assists']}", "ratio": s["kda_text"],
            "cs": s["cs"], "cs_min": logic.fmt_num(s["cs_per_min"], 1), "damage": logic.fmt_num(s["damage"]),
            "vision": s["vision"], "kp": s["kill_participation"], "items": items, "spells": spells,
            "lp": lp.get(str(f.get("user_id"))),
        })
    return {"outcome": outcome, "win": win, "subtitle": f"{first['queue']} · {first['duration_text']}",
            "rows": rows}


# --- cache disque des icônes ---------------------------------------------------------------------
ICON_TIMEOUT = 4.0
ICON_BUDGET = 8.0
_failed: set[tuple[str, str]] = set()


def _icon_path(directory: Path, kind: str, name: str) -> Path:
    safe = "".join(c for c in name if c.isalnum() or c in "-_")
    return Path(directory) / "img" / kind / f"{safe}.png"


async def _one_icon(dd: Any, kind: str, name: str) -> bytes | None:
    directory = getattr(dd, "directory", None)
    if directory is None or not name:
        return None
    path = _icon_path(directory, kind, name)
    try:
        if path.exists():
            return path.read_bytes()
    except OSError:
        return None
    version = getattr(dd, "version", "")
    http = getattr(dd, "http", None)
    if not version or http is None or (kind, name) in _failed:
        return None
    from .riot import DDRAGON
    url = f"{DDRAGON}/cdn/{version}/img/{kind}/{name}.png"
    try:
        status, _, body = await asyncio.wait_for(http.get(url, {"Accept": "image/png"}), ICON_TIMEOUT)
        if status != 200 or not body:
            raise ValueError(f"HTTP {status}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return body
    except Exception as exc:  # noqa: BLE001 — jamais bloquant : case vide
        _failed.add((kind, name))
        log.info("lol : icône %s/%s indisponible (%s)", kind, name, exc)
        return None


async def fetch_icons(dd: Any, keys: list[tuple[str, str]]) -> dict[tuple[str, str], bytes]:
    """Icônes depuis le cache disque (data/ddragon/img/), téléchargées une seule fois ; budget de temps global."""
    if not keys:
        return {}
    tasks = [asyncio.ensure_future(_one_icon(dd, k, n)) for k, n in keys]
    done, pending = await asyncio.wait(tasks, timeout=ICON_BUDGET)
    for t in pending:
        t.cancel()
    out = {}
    for key, t in zip(keys, tasks):
        if t in done and not t.cancelled() and t.exception() is None and t.result():
            out[key] = t.result()
    return out


# --- carte « Analyse » à partager (1200 x 630, thème Hextech : or et bleu, jamais de violet) ---------------
A_W, A_H = 1200, 630
A_BG, A_PANEL, A_LINE = (11, 18, 29), (19, 29, 45), (33, 48, 73)
A_GOLD, A_GOLD_HI, A_BLUE = (200, 170, 110), (238, 241, 246), (79, 168, 255)
A_OK, A_KO, A_MUTED, A_TEXT = (47, 196, 122), (255, 107, 122), (147, 160, 182), (213, 220, 232)
SS = 2  # sur-échantillonnage : tout est dessiné à 2x puis réduit (bords lissés)


def _a(v: float) -> int:
    return int(round(v * SS))


def _atext(draw, xy, text, size, fill, bold=False, anchor="la") -> None:
    draw.text((_a(xy[0]), _a(xy[1])), str(text), font=_font(_a(size), bold), fill=fill, anchor=anchor)


def _afit(draw, text: str, size: int, width: float, bold: bool = False) -> str:
    return _fit(draw, text, _font(_a(size), bold), _a(width))


def _radar_points(cx: float, cy: float, r: float, scores: list[float | None], n: int) -> list[tuple[float, float]]:
    import math
    out = []
    for i, v in enumerate(scores):
        ang = -math.pi / 2 + 2 * math.pi * i / n
        rr = r * max(0.0, min(v if v is not None else 0.0, 100.0)) / 100.0
        out.append((_a(cx + rr * math.cos(ang)), _a(cy + rr * math.sin(ang))))
    return out


def render_analysis_card(data: dict[str, Any]) -> bytes:
    """Carte d'analyse d'un joueur : nom, rang, radar à 8 axes, style, point fort / axe à travailler, 3 champions.
    ``data`` = ``analysis.card_data`` (aucun identifiant interne). Pure : Pillow seulement."""
    import math
    img = Image.new("RGB", (_a(A_W), _a(A_H)), A_BG)
    d = ImageDraw.Draw(img)
    # fond : bandeau doré en haut, halo bleu derrière le radar
    d.rectangle((0, 0, _a(A_W), _a(5)), fill=A_GOLD)
    halo = Image.new("RGB", img.size, A_BG)
    hd = ImageDraw.Draw(halo)
    for k in range(14, 0, -1):
        rr = 24 * k
        c = tuple(int(A_BG[i] + (A_BLUE[i] - A_BG[i]) * (1 - k / 14) * 0.13) for i in range(3))
        hd.ellipse((_a(860 - rr * 1.6), _a(330 - rr * 1.6), _a(860 + rr * 1.6), _a(330 + rr * 1.6)), fill=c)
    img.paste(halo, (0, 0))
    d = ImageDraw.Draw(img)
    # en-tête
    _atext(d, (48, 40), _("ANALYSE DU JOUEUR"), 15, A_GOLD, True)
    _atext(d, (48, 66), _afit(d, data.get("name") or "?", 46, 520, True), 46, A_GOLD_HI, True)
    rank = data.get("rank") or _("Non classé")
    d.polygon([(_a(56), _a(140)), (_a(68), _a(152)), (_a(56), _a(164)), (_a(44), _a(152))], fill=A_GOLD)
    _atext(d, (80, 138), _afit(d, rank, 24, 440, True), 24, A_TEXT, True)
    sub = _("%(v)s parties", v=data.get('games') or 0) + (f" · {data['queue']}" if data.get("queue") and data["queue"] != _("Toutes les files") else "")
    _atext(d, (48, 178), _afit(d, sub, 17, 470), 17, A_MUTED)
    wr, kda = data.get("winrate"), data.get("kda")
    for i, (lab, val) in enumerate(((_("VICTOIRES"), f"{wr} %" if wr is not None else "n/d"),
                                    ("KDA", _("parfait") if (kda is None and data.get("games")) else (localize_number(f"{kda:.2f}") if kda is not None else "n/d")))):
        x = 48 + i * 170
        d.rounded_rectangle((_a(x), _a(214), _a(x + 156), _a(282)), radius=_a(12), fill=A_PANEL, outline=A_LINE, width=SS)
        _atext(d, (x + 14, 224), lab, 12, A_MUTED, True)
        _atext(d, (x + 14, 242), val, 28, A_GOLD_HI, True)
    # style, point fort, axe à travailler
    y = 302
    if data.get("style"):
        _atext(d, (48, y), _("STYLE DE JEU"), 12, A_MUTED, True)
        _atext(d, (48, y + 16), _afit(d, data["style"], 22, 470, True), 22, A_GOLD, True)
        y += 56
    for tag, key, col in ((_("POINT FORT"), "strong", A_OK), (_("À TRAVAILLER"), "weak", A_KO)):
        v = data.get(key)
        if not v:
            continue
        d.rounded_rectangle((_a(48), _a(y), _a(52), _a(y + 40)), radius=_a(2), fill=col)
        _atext(d, (64, y - 2), tag, 12, A_MUTED, True)
        _atext(d, (64, y + 14), _afit(d, f"{v['label']} · {v['score']}/100", 20, 400, True), 20, A_TEXT, True)
        y += 56
    # champions
    champs = data.get("champions") or []
    if champs:
        _atext(d, (48, 502), "CHAMPIONS", 12, A_MUTED, True)
        for i, c in enumerate(champs[:3]):
            x = 48 + i * 160
            ic = _open(c.get("icon"), _a(44))
            if ic is not None:
                _rounded_paste(img, ic, (_a(x), _a(522)), _a(22))
            else:
                d.ellipse((_a(x), _a(522), _a(x + 44), _a(566)), fill=SLOT, outline=SLOT_EDGE)
                _atext(d, (x + 22, 544), (c["name"] or "?")[:1].upper(), 20, A_TEXT, True, "mm")
            _atext(d, (x + 52, 524), _afit(d, c["name"], 15, 98, True), 15, A_TEXT, True)
            _atext(d, (x + 52, 546), f"{c['games']} p. · {c['winrate']} %", 13, A_MUTED)
    # radar
    cx, cy, r = 860.0, 330.0, 150.0
    axes = data.get("axes") or []
    n = len(axes) or 8
    for lvl in (25, 50, 75, 100):
        ring = _radar_points(cx, cy, r, [lvl] * n, n)
        d.polygon(ring, outline=(90, 105, 133) if lvl == 50 else (43, 59, 88), width=SS)
    for i in range(n):
        ang = -math.pi / 2 + 2 * math.pi * i / n
        d.line((_a(cx), _a(cy), _a(cx + r * math.cos(ang)), _a(cy + r * math.sin(ang))), fill=(37, 52, 77), width=SS)
    scores = [a["score"] for a in axes]
    if data.get("insufficient") or sum(1 for s in scores if s is not None) < 3:
        _atext(d, (cx, cy - 8), _("Pas assez de parties"), 22, A_GOLD_HI, True, "mm")
        _atext(d, (cx, cy + 20), _("minimum %(v)s pour le radar", v=data.get('min_games') or 5), 15, A_MUTED, False, "mm")
    else:
        pts = _radar_points(cx, cy, r, scores, n)
        layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        ld.polygon(pts, fill=(217, 187, 124, 92))
        img.paste(layer, (0, 0), layer)
        d = ImageDraw.Draw(img)
        d.line(pts + [pts[0]], fill=A_GOLD, width=_a(3), joint="curve")
        for (px, py), v in zip(pts, scores):
            if v is not None:
                d.ellipse((px - _a(5), py - _a(5), px + _a(5), py + _a(5)), fill=A_GOLD_HI, outline=A_BG, width=SS)
    for i, a in enumerate(axes):
        ang = -math.pi / 2 + 2 * math.pi * i / n
        c, s = math.cos(ang), math.sin(ang)
        lx, ly = cx + (r + 34) * c, cy + (r + 30) * s
        anchor = "lm" if c > 0.3 else ("rm" if c < -0.3 else "mm")
        _atext(d, (lx, ly - 9), a["label"], 15, A_TEXT, True, anchor)
        _atext(d, (lx, ly + 10), "n/d" if a["score"] is None else str(a["score"]), 15,
               A_MUTED if a["score"] is None else (A_OK if a["score"] >= 50 else A_KO), True, anchor)
    # pied
    _atext(d, (48, 596), _("DiscordiaBot · analyse calculée sur les parties suivies, 50 = adversaires des mêmes parties"), 13, A_MUTED)
    out = img.resize((A_W, A_H), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# --- cartes d'aperçu de lien (1200 x 630 : Discord, Twitter, Slack, iMessage) ----------------------------------------
def _og_base(halo_at: tuple[int, int] = (900, 300)) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    """Fond commun : nuit bleutée, bandeau doré, halo bleu discret. Dessiné à SS x."""
    img = Image.new("RGB", (_a(A_W), _a(A_H)), A_BG)
    halo = Image.new("RGB", img.size, A_BG)
    hd = ImageDraw.Draw(halo)
    for k in range(14, 0, -1):
        rr = 26 * k
        c = tuple(int(A_BG[i] + (A_BLUE[i] - A_BG[i]) * (1 - k / 14) * 0.15) for i in range(3))
        hd.ellipse((_a(halo_at[0] - rr * 1.6), _a(halo_at[1] - rr * 1.6), _a(halo_at[0] + rr * 1.6), _a(halo_at[1] + rr * 1.6)), fill=c)
    img.paste(halo, (0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, _a(A_W), _a(6)), fill=A_GOLD)
    return img, d


def _og_png(img: Image.Image) -> bytes:
    out = img.resize((A_W, A_H), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _diamond(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill=None, outline=None, width: int = SS) -> None:
    d.polygon([(_a(cx), _a(cy - r)), (_a(cx + r), _a(cy)), (_a(cx), _a(cy + r)), (_a(cx - r), _a(cy))], fill=fill, outline=outline, width=width)


def render_site_card(guild: str) -> bytes:
    """Image d'aperçu du site (accueil et pages sans image propre) : nom de la communauté, or et bleu. Pure : Pillow."""
    img, d = _og_base()
    for i, r in enumerate((250, 190, 130, 70)):  # losanges concentriques
        _diamond(d, 930, 315, r, outline=A_GOLD if i == 3 else (43, 59, 88), width=SS * (2 if i == 3 else 1))
    _diamond(d, 930, 315, 28, fill=A_GOLD)
    _atext(d, (72, 150), "LEAGUE OF LEGENDS", 22, A_GOLD, True)
    _atext(d, (72, 200), _afit(d, guild or "DiscordiaBot", 66, 780, True), 66, A_GOLD_HI, True)
    d.rectangle((_a(72), _a(310), _a(212), _a(314)), fill=A_GOLD)
    _atext(d, (72, 340), _("Classement, analyses, soirées et statistiques"), 28, A_TEXT)
    _atext(d, (72, 380), _("de champions de la communauté"), 28, A_TEXT)
    for i, label in enumerate((_("Classement"), _("Analyses"), _("Soirées"), "Champions")):
        x = 72 + i * 170
        d.rounded_rectangle((_a(x), _a(470), _a(x + 156), _a(512)), radius=_a(10), fill=A_PANEL, outline=A_LINE, width=SS)
        _atext(d, (x + 78, 491), label, 17, A_GOLD_HI, True, "mm")
    _atext(d, (72, 580), _("Site communautaire · données issues des parties suivies"), 15, A_MUTED)
    return _og_png(img)


def render_evening_card(data: dict[str, Any]) -> bytes:
    """Carte d'une soirée : titre, date, bilan victoires/défaites, résultats, participants (initiales ou avatars en cache).
    ``data`` = ``og.evening_card_data`` : aucun identifiant interne (ni puuid, ni identifiant Discord)."""
    img, d = _og_base((940, 280))
    _atext(d, (64, 52), _("SOIRÉE LEAGUE OF LEGENDS"), 20, A_GOLD, True)
    _atext(d, (64, 86), _afit(d, data.get("title") or _("Soirée"), 64, 1070, True), 64, A_GOLD_HI, True)
    _atext(d, (64, 168), _afit(d, data.get("when") or "", 26, 1070), 26, A_TEXT)
    wins, losses = int(data.get("wins") or 0), int(data.get("losses") or 0)
    won, lost = _("%(wins)s V", wins=wins), _("%(losses)s D", losses=losses)
    # bilan
    d.rounded_rectangle((_a(64), _a(232), _a(484), _a(372)), radius=_a(16), fill=A_PANEL, outline=A_LINE, width=SS)
    _atext(d, (88, 246), _("BILAN"), 14, A_MUTED, True)
    _atext(d, (88, 270), won, 60, A_BLUE, True)
    w1 = d.textlength(won, font=_font(_a(60), True)) / SS
    _atext(d, (88 + w1 + 22, 270), lost, 60, A_KO, True)
    wr = data.get("winrate")
    _atext(d, (88, 338), _("%(v)s parties", v=data.get('n') or 0) + (_(" · %(wr)s %% de victoires", wr=wr) if wr is not None else ""), 17, A_MUTED)
    # série de résultats
    res = [r for r in (data.get("results") or []) if r in ("W", "L")][:24]
    for i, r in enumerate(res):
        x = 540 + (i % 12) * 52
        y = 252 + (i // 12) * 56
        d.rounded_rectangle((_a(x), _a(y), _a(x + 40), _a(y + 40)), radius=_a(10), fill=(24, 47, 82) if r == "W" else (70, 28, 36),
                            outline=A_BLUE if r == "W" else A_KO, width=SS)
        _atext(d, (x + 20, y + 20), "V" if r == "W" else "D", 19, A_GOLD_HI, True, "mm")
    # participants
    people = list(data.get("players") or [])[:6]
    if people:
        _atext(d, (64, 410), "PARTICIPANTS", 14, A_MUTED, True)
        step = min(180, 1070 // max(len(people), 1))
        for i, p in enumerate(people):
            x = 64 + i * step
            ic = _open(p.get("icon"), _a(64))
            if ic is not None:
                _rounded_paste(img, ic, (_a(x), _a(436)), _a(32))
                d = ImageDraw.Draw(img)
            else:
                d.ellipse((_a(x), _a(436), _a(x + 64), _a(500)), fill=SLOT, outline=A_GOLD, width=SS)
                _atext(d, (x + 32, 468), (p.get("name") or "?")[:1].upper(), 28, A_GOLD_HI, True, "mm")
            _atext(d, (x + 32, 514), _afit(d, p.get("name") or "?", 16, step - 12, True), 16, A_TEXT, True, "mm")
    _atext(d, (64, 590), _("DiscordiaBot · soirée calculée sur les parties suivies"), 14, A_MUTED)
    return _og_png(img)


def render_week_card(data: dict[str, Any]) -> bytes:
    """Carte du résumé de la semaine 1200x630 : titre, période, bilan V/D, chiffres clés, MVP et membres les plus actifs.
    ``data`` = ``og.week_card_data`` : aucun identifiant interne (ni puuid, ni identifiant Discord)."""
    img, d = _og_base((940, 280))
    _atext(d, (64, 52), _("SEMAINE LEAGUE OF LEGENDS"), 20, A_GOLD, True)
    _atext(d, (64, 86), _afit(d, data.get("title") or _("Semaine"), 64, 1070, True), 64, A_GOLD_HI, True)
    _atext(d, (64, 168), _afit(d, data.get("when") or "", 26, 1070), 26, A_TEXT)
    wins, losses = int(data.get("wins") or 0), int(data.get("losses") or 0)
    won, lost = _("%(wins)s V", wins=wins), _("%(losses)s D", losses=losses)
    d.rounded_rectangle((_a(64), _a(232), _a(484), _a(372)), radius=_a(16), fill=A_PANEL, outline=A_LINE, width=SS)
    _atext(d, (88, 246), _("BILAN"), 14, A_MUTED, True)
    _atext(d, (88, 270), won, 60, A_BLUE, True)
    w1 = d.textlength(won, font=_font(_a(60), True)) / SS
    _atext(d, (88 + w1 + 22, 270), lost, 60, A_KO, True)
    wr = data.get("winrate")
    _atext(d, (88, 338), _("%(v)s parties", v=data.get('n') or 0) + (_(" · %(wr)s %% de victoires", wr=wr) if wr is not None else ""), 17, A_MUTED)
    facts = [(_("TEMPS DE JEU"), data.get("play") or "—"), (_("SOIRÉES"), str(data.get("evenings") or 0)),
             ("MVP", data.get("mvp") or "—"), (_("VS SEMAINE PRÉCÉDENTE"), data.get("cmp") or "—")]
    for i, (lab, val) in enumerate(facts):
        x, y = 520 + (i % 2) * 310, 232 + (i // 2) * 76
        d.rounded_rectangle((_a(x), _a(y), _a(x + 296), _a(y + 64)), radius=_a(12), fill=A_PANEL, outline=A_LINE, width=SS)
        _atext(d, (x + 16, y + 9), lab, 12, A_MUTED, True)
        _atext(d, (x + 16, y + 29), _afit(d, str(val), 22, 266, True), 22, A_GOLD_HI, True)
    people = list(data.get("players") or [])[:6]
    if people:
        _atext(d, (64, 410), _("MEMBRES LES PLUS ACTIFS"), 14, A_MUTED, True)
        step = min(180, 1070 // max(len(people), 1))
        for i, p in enumerate(people):
            x = 64 + i * step
            ic = _open(p.get("icon"), _a(64))
            if ic is not None:
                _rounded_paste(img, ic, (_a(x), _a(436)), _a(32))
                d = ImageDraw.Draw(img)
            else:
                d.ellipse((_a(x), _a(436), _a(x + 64), _a(500)), fill=SLOT, outline=A_GOLD, width=SS)
                _atext(d, (x + 32, 468), (p.get("name") or "?")[:1].upper(), 28, A_GOLD_HI, True, "mm")
            _atext(d, (x + 32, 514), _afit(d, p.get("name") or "?", 16, step - 12, True), 16, A_TEXT, True, "mm")
    _atext(d, (64, 590), _("DiscordiaBot · semaine calculée sur les parties suivies"), 14, A_MUTED)
    return _og_png(img)


def render_match_og(match_png: bytes) -> bytes:
    """Carte de partie (``render_match_card``, 1000 px de large) centrée dans un cadre d'aperçu 1200 x 630."""
    src = Image.open(io.BytesIO(match_png)).convert("RGB")
    scale = min((A_W - 80) / src.width, (A_H - 70) / src.height, 1.25)
    src = src.resize((max(1, int(src.width * scale)), max(1, int(src.height * scale))), Image.LANCZOS)
    canvas = Image.new("RGB", (A_W, A_H), A_BG)
    ImageDraw.Draw(canvas).rectangle((0, 0, A_W, 6), fill=A_GOLD)
    canvas.paste(src, ((A_W - src.width) // 2, 6 + (A_H - 6 - src.height) // 2))
    buf = io.BytesIO()
    canvas.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def local_icons(directory: Any, keys: list[tuple[str, str]]) -> dict[tuple[str, str], bytes]:
    """Icônes déjà en cache disque seulement (aucun téléchargement : à utiliser à l'affichage d'une page)."""
    out: dict[tuple[str, str], bytes] = {}
    if directory is None:
        return out
    for kind, name in keys:
        try:
            out[(kind, name)] = _icon_path(directory, kind, name).read_bytes()
        except OSError:
            continue
    return out
