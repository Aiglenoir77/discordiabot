"""Génération de la carte de rang (Pillow). Fonction pure : données -> octets PNG."""
from __future__ import annotations

import io
from functools import lru_cache
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

from discordiabot.i18n import _

from .logic import CARD_BACKGROUNDS, format_xp, hex_to_rgb, normalize_card_theme

FONT_DIR = "/usr/share/fonts/truetype/dejavu/"
WIDTH, HEIGHT = 934, 282
BG = (24, 25, 38)
PANEL = (35, 37, 56)
ACCENT = (88, 101, 242)  # #5865f2
ACCENT_2 = (121, 131, 245)
TEXT = (240, 241, 250)
MUTED = (150, 156, 180)
TRACK = (58, 60, 74)


@lru_cache(maxsize=16)
def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype(FONT_DIR + name, size)
    except OSError:
        try:
            return ImageFont.load_default(size=size)
        except TypeError:  # Pillow ancien
            return ImageFont.load_default()


def _text_width(draw: ImageDraw.ImageDraw, text: str, font) -> int:
    left, _, right, _ = draw.textbbox((0, 0), text, font=font)
    return right - left


def _fit(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> str:
    if _text_width(draw, text, font) <= max_width:
        return text
    while text and _text_width(draw, text + "…", font) > max_width:
        text = text[:-1]
    return text + "…"


def _avatar(data: bytes | None, size: int, fallback_letter: str,
            color: tuple[int, int, int] = ACCENT) -> Image.Image:
    """Avatar rond ; repli : disque violet avec l'initiale."""
    img = None
    if data:
        try:
            img = Image.open(io.BytesIO(data)).convert("RGBA")
            img = ImageOps.fit(img, (size, size), method=Image.LANCZOS)
        except Exception:
            img = None
    if img is None:
        img = Image.new("RGBA", (size, size), tuple(color) + (255,))
        d = ImageDraw.Draw(img)
        font = _font(size // 2, bold=True)
        letter = (fallback_letter or "?")[:1].upper()
        w = _text_width(d, letter, font)
        _, top, _, bottom = d.textbbox((0, 0), letter, font=font)
        d.text(((size - w) / 2, (size - (bottom - top)) / 2 - top), letter, font=font, fill=TEXT)
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    mask = mask.resize((size, size), Image.LANCZOS)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


def _background(theme: dict[str, Any], image: bytes | None) -> Image.Image:
    """Fond : image fournie (recadrée, assombrie) ou dégradé diagonal du préréglage."""
    if image:
        try:
            img = Image.open(io.BytesIO(image)).convert("RGB")
            img = ImageOps.fit(img, (WIDTH, HEIGHT), method=Image.LANCZOS)
            shade = Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0))
            return Image.blend(img, shade, 0.45).convert("RGBA")
        except Exception:
            pass
    a, b = CARD_BACKGROUNDS[theme["background"]]["colors"]
    # dégradé diagonal calculé sur une petite image puis agrandi (rapide)
    small = Image.new("RGB", (64, 20))
    px = small.load()
    for x in range(64):
        for y in range(20):
            px[x, y] = _mix(a, b, (x / 63) * 0.75 + (y / 19) * 0.25)
    return small.resize((WIDTH, HEIGHT), Image.BILINEAR).convert("RGBA")


def render_rank_card(data: dict[str, Any], theme: dict[str, Any] | None = None,
                     background_image: bytes | None = None) -> bytes:
    """Clés attendues : username, level, rank (int|None), xp (dans le niveau), xp_required,
    total_xp (facultatif), messages (facultatif), avatar (octets d'image ou None).
    ``theme`` : accent, background, show_rank, show_messages (voir logic.normalize_card_theme). Renvoie un PNG."""
    theme = normalize_card_theme(theme)
    accent = hex_to_rgb(theme["accent"])
    accent_2 = _mix(accent, (255, 255, 255), 0.25)
    username = str(data.get("username") or _("Membre"))
    level = int(data.get("level") or 0)
    rank = data.get("rank")
    xp = max(0, int(data.get("xp") or 0))
    required = max(1, int(data.get("xp_required") or 1))
    total = data.get("total_xp")
    messages = data.get("messages")

    img = _background(theme, background_image)
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rounded_rectangle((16, 16, WIDTH - 16, HEIGHT - 16), radius=24, fill=(255, 255, 255, 14),
                         outline=(255, 255, 255, 28), width=1)
    img.alpha_composite(overlay)
    draw = ImageDraw.Draw(img)

    # Avatar avec anneau
    av_size = 180
    ax, ay = 50, (HEIGHT - av_size) // 2
    draw.ellipse((ax - 6, ay - 6, ax + av_size + 6, ay + av_size + 6), fill=accent)
    img.alpha_composite(_avatar(data.get("avatar"), av_size, username, accent), (ax, ay))

    left = ax + av_size + 40
    right = WIDTH - 50

    # Rang et niveau (en haut à droite)
    f_label = _font(24)
    f_big = _font(52, bold=True)
    x = right
    stats = [(_("Niveau"), str(level), accent_2)]
    if theme["show_rank"]:
        stats.append((_("Rang"), f"#{rank}" if rank else "—", TEXT))
    for label, value, color in stats:
        w_val = _text_width(draw, value, f_big)
        draw.text((x - w_val, 38), value, font=f_big, fill=color)
        x -= w_val + 10
        w_lab = _text_width(draw, label, f_label)
        draw.text((x - w_lab, 62), label, font=f_label, fill=MUTED)
        x -= w_lab + 30

    # Pseudo
    f_name = _font(40, bold=True)
    name = _fit(draw, username, f_name, right - left - 230)
    draw.text((left, 128), name, font=f_name, fill=TEXT)

    # XP courant / requis
    f_xp = _font(26)
    xp_text = f"{format_xp(xp)} / {format_xp(required)} XP"
    draw.text((right - _text_width(draw, xp_text, f_xp), 140), xp_text, font=f_xp, fill=MUTED)

    # Barre de progression
    bar_top, bar_h = 190, 38
    draw.rounded_rectangle((left, bar_top, right, bar_top + bar_h), radius=bar_h // 2, fill=TRACK)
    ratio = min(1.0, xp / required)
    fill_w = int((right - left) * ratio)
    if fill_w > 0:
        fill_w = max(fill_w, bar_h)
        draw.rounded_rectangle((left, bar_top, left + fill_w, bar_top + bar_h), radius=bar_h // 2, fill=accent)

    f_small = _font(18)
    footer = []
    if total is not None:
        footer.append(_("Total : %(xp)s XP", xp=format_xp(int(total))))
    if theme["show_messages"] and messages is not None:
        footer.append(_("%(n)s messages", n=format_xp(int(messages))))
    if footer:
        draw.text((left, bar_top + bar_h + 8), "  ·  ".join(footer), font=f_small, fill=MUTED)

    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()
