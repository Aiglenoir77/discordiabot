"""Logique pure du module Niveaux & XP (aucune dépendance à Discord, testable isolément)."""
from __future__ import annotations

import random
from typing import Any, Iterable

from babel.numbers import format_decimal

from discordiabot.i18n import _, current_locale, lazy_gettext
from discordiabot.instance import instance_id

DEFAULT_LEVELUP_MESSAGE = "🎉 Bravo {user}, tu passes au **niveau {level}** !"  # i18n: ok (valeur par défaut enregistrée)
LEVELUP_TARGETS = {
    "current": lazy_gettext("Salon courant"),
    "channel": lazy_gettext("Salon fixe"),
    "dm": lazy_gettext("Message privé"),
    "none": lazy_gettext("Désactivé"),
}


def default_levelup_message() -> str:
    """Message de montée de niveau par défaut, dans la langue courante."""
    return _("🎉 Bravo {user}, tu passes au **niveau {level}** !")


def _decimal(value: float, pattern: str) -> str:
    """Nombre décimal avec le séparateur de la langue courante."""
    try:
        return format_decimal(value, format=pattern, locale=current_locale().replace("-", "_"))
    except Exception:
        return format(value, "g")
MAX_LEVEL = 1000
MAX_MULTIPLIER = 10.0


# --- courbe de niveaux ----------------------------------------------------------------------------
def xp_for_level(level: int) -> int:
    """XP nécessaire pour passer du niveau ``level`` au niveau ``level + 1`` (courbe quadratique classique)."""
    if level < 0:
        raise ValueError("Le niveau doit être positif.")  # i18n: ok
    return 5 * level * level + 50 * level + 100


def total_xp_for_level(level: int) -> int:
    """XP total cumulé nécessaire pour atteindre ``level`` depuis 0."""
    if level < 0:
        raise ValueError("Le niveau doit être positif.")  # i18n: ok
    # Somme fermée de 5k² + 50k + 100 pour k = 0..level-1
    n = level
    return 5 * (n - 1) * n * (2 * n - 1) // 6 + 50 * (n - 1) * n // 2 + 100 * n


def level_from_total_xp(total_xp: int) -> tuple[int, int, int]:
    """Renvoie (niveau, xp dans le niveau, xp requis pour le niveau suivant)."""
    xp = max(0, int(total_xp))
    level = 0
    while level < MAX_LEVEL and xp >= xp_for_level(level):
        xp -= xp_for_level(level)
        level += 1
    return level, xp, xp_for_level(level)


def progress(total_xp: int) -> float:
    """Progression dans le niveau courant, entre 0 et 1."""
    _, cur, req = level_from_total_xp(total_xp)
    return cur / req if req else 0.0


# --- gain d'XP ------------------------------------------------------------------------------
def roll_xp(xp_min: int, xp_max: int, rng: random.Random | None = None) -> int:
    """Gain aléatoire entre xp_min et xp_max inclus (bornes remises dans l'ordre)."""
    lo, hi = sorted((max(0, int(xp_min)), max(0, int(xp_max))))
    return (rng or random).randint(lo, hi)


def is_on_cooldown(last_ts: float | None, now: float, cooldown: int | float) -> bool:
    """Vrai si le dernier message rapportant de l'XP date de moins de ``cooldown`` secondes."""
    if not last_ts or cooldown <= 0:
        return False
    return now - float(last_ts) < float(cooldown)


def _as_id_set(ids: Iterable[Any] | None) -> set[str]:
    return {str(i) for i in (ids or []) if str(i).strip()}


def multiplier(role_ids: Iterable[Any], channel_id: Any, role_multipliers: dict[str, Any] | None,
               channel_multipliers: dict[str, Any] | None) -> float:
    """Multiplicateur total = (plus grand multiplicateur parmi les rôles du membre) × (multiplicateur du salon).

    Sans rôle concerné, le facteur rôle vaut 1 ; idem pour le salon."""
    roles = _as_id_set(role_ids)
    role_factor = None
    for rid, mult in (role_multipliers or {}).items():
        if str(rid) in roles:
            m = safe_multiplier(mult)
            role_factor = m if role_factor is None else max(role_factor, m)
    chan_factor = safe_multiplier((channel_multipliers or {}).get(str(channel_id), 1.0))
    return (role_factor if role_factor is not None else 1.0) * chan_factor


def safe_multiplier(value: Any) -> float:
    try:
        m = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return 1.0
    if m != m or m < 0:  # NaN ou négatif
        return 1.0
    return min(m, MAX_MULTIPLIER)


def apply_multiplier(amount: int, mult: float) -> int:
    return max(0, int(round(amount * mult)))


def can_gain_xp(*, is_bot: bool, channel_id: Any, role_ids: Iterable[Any], cfg: dict[str, Any]) -> bool:
    """Le membre peut-il gagner de l'XP ici ? (bots, salons et rôles exclus)."""
    if is_bot and cfg.get("ignore_bots", True):
        return False
    if channel_id is not None and str(channel_id) in _as_id_set(cfg.get("no_xp_channels")):
        return False
    if _as_id_set(role_ids) & _as_id_set(cfg.get("no_xp_roles")):
        return False
    return True


def voice_eligible(*, channel_id: Any, afk_channel_id: Any, self_deaf: bool, deaf: bool,
                   other_humans: int) -> bool:
    """XP vocal : pas seul (au moins un autre humain), pas en sourdine totale, pas dans le salon AFK."""
    if afk_channel_id is not None and channel_id is not None and str(channel_id) == str(afk_channel_id):
        return False
    if self_deaf or deaf:
        return False
    return other_humans >= 1


# --- rôles récompenses ------------------------------------------------------------------------
def normalize_rewards(raw: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Nettoie la liste niveau → rôle : niveaux entiers ≥ 1, ids numériques, doublons retirés, tri par niveau."""
    seen: set[tuple[int, str]] = set()
    out: list[dict[str, Any]] = []
    for r in raw or []:
        try:
            level = int(str(r.get("level", "")).strip())
        except ValueError:
            continue
        role = str(r.get("role_id", "")).strip()
        if level < 1 or level > MAX_LEVEL or not role.isdigit():
            continue
        if (level, role) in seen:
            continue
        seen.add((level, role))
        out.append({"level": level, "role_id": role})
    out.sort(key=lambda r: (r["level"], r["role_id"]))
    return out


def reward_roles(rewards: Iterable[dict[str, Any]], level: int, keep_old: bool) -> tuple[set[str], set[str]]:
    """Renvoie (rôles à posséder, rôles récompenses à ne pas posséder) pour un niveau donné.

    - keep_old : tous les rôles des paliers atteints sont conservés ;
    - sinon : seuls les rôles du plus haut palier atteint sont conservés.
    Les rôles des paliers non atteints sont toujours à retirer (cas d'un retrait d'XP)."""
    rewards = normalize_rewards(rewards)
    earned = [r for r in rewards if r["level"] <= level]
    if keep_old:
        target = {r["role_id"] for r in earned}
    elif earned:
        top = max(r["level"] for r in earned)
        target = {r["role_id"] for r in earned if r["level"] == top}
    else:
        target = set()
    all_roles = {r["role_id"] for r in rewards}
    return target, all_roles - target


def role_changes(member_role_ids: Iterable[Any], rewards: Iterable[dict[str, Any]], level: int,
                 keep_old: bool) -> tuple[set[str], set[str]]:
    """(rôles à ajouter, rôles à retirer) compte tenu des rôles actuels du membre."""
    have = _as_id_set(member_role_ids)
    target, forbidden = reward_roles(rewards, level, keep_old)
    return target - have, forbidden & have


# --- messages -------------------------------------------------------------------------------
class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def render_levelup(template: str | None, *, user: str, username: str, level: int, xp: int) -> str:
    """Remplace {user}, {username}, {level}, {xp} ; les autres accolades sont laissées telles quelles."""
    text = template or default_levelup_message()
    try:
        return text.format_map(_SafeDict(user=user, username=username, level=level, xp=xp))
    except (ValueError, IndexError):
        # accolades mal formées : remplacement simple
        for k, v in (("{user}", user), ("{username}", username), ("{level}", level), ("{xp}", xp)):
            text = text.replace(k, str(v))
        return text


def parse_id_list(values: Iterable[Any]) -> list[str]:
    """Accepte une liste de valeurs (select multiple) ou une saisie « 1, 2 3 » ; garde les ids numériques."""
    out: list[str] = []
    for v in values or []:
        for part in str(v).replace(",", " ").split():
            part = part.strip("<@&#!> ")
            if part.isdigit() and part not in out:
                out.append(part)
    return out


def parse_multipliers(ids: Iterable[Any], values: Iterable[Any]) -> dict[str, float]:
    """Lignes (id, multiplicateur) du formulaire web → dict {id: mult}."""
    out: dict[str, float] = {}
    for i, v in zip(ids, values):
        i = str(i).strip().strip("<@&#!>")
        if not i.isdigit() or not str(v).strip():
            continue
        m = safe_multiplier(v)
        if m == 1.0 and str(v).strip() not in ("1", "1.0", "1,0"):
            continue  # valeur invalide
        out[i] = round(m, 2)
    return out


def format_xp(n: int | float) -> str:
    """12345 -> "12,3 k" ; 999 -> "999"."""
    n = int(n)
    if n >= 1_000_000:
        return f"{_decimal(n / 1_000_000, '0.0')} M"
    if n >= 10_000:
        return f"{_decimal(n / 1000, '0.0')} k"
    return str(n)


# --- préréglages de gain ------------------------------------------------------------------------
PRESETS: dict[str, dict[str, Any]] = {
    "classique": {"label": lazy_gettext("Classique"), "xp_min": 15, "xp_max": 25, "cooldown": 60,
                  "hint": "15–25 XP, 60 s"},
    "rapide": {"label": lazy_gettext("Rapide"), "xp_min": 25, "xp_max": 40, "cooldown": 45, "hint": "25–40 XP, 45 s"},
    "detendu": {"label": lazy_gettext("Détendu"), "xp_min": 10, "xp_max": 15, "cooldown": 90, "hint": "10–15 XP, 90 s"},
}


def preset_for(cfg: dict[str, Any]) -> str | None:
    """Clé du préréglage correspondant exactement aux réglages, sinon None."""
    for key, p in PRESETS.items():
        if (int(cfg.get("xp_min", -1)), int(cfg.get("xp_max", -1)), int(cfg.get("cooldown", -1))) == \
                (p["xp_min"], p["xp_max"], p["cooldown"]):
            return key
    return None


# --- événement « XP boostée » ---------------------------------------------------------------------
BOOST_CHOICES = (1.5, 2.0, 3.0)
DEFAULT_BOOST_CHANNEL = instance_id("BOOST_CHANNEL")


def boost_factor(cfg: dict[str, Any], now: float) -> float:
    """Multiplicateur global temporaire (1 si aucun événement en cours)."""
    boost = cfg.get("boost") or {}
    try:
        mult = float(boost.get("multiplier") or 1.0)
        ends = float(boost.get("ends_at") or 0)
    except (TypeError, ValueError):
        return 1.0
    if mult <= 1.0 or ends <= now:
        return 1.0
    return min(mult, MAX_MULTIPLIER)


def boost_active(cfg: dict[str, Any], now: float) -> bool:
    return boost_factor(cfg, now) > 1.0


def format_factor(m: float) -> str:
    """1.5 -> "×1,5" ; 2.0 -> "×2"."""
    return f"×{_decimal(m, '0.##')}"


# --- messages aléatoires ----------------------------------------------------------------------
def levelup_messages(cfg: dict[str, Any]) -> list[str]:
    """Messages candidats : le message principal, plus les variantes si le tirage au hasard est activé."""
    main = str(cfg.get("levelup_message") or "").strip()
    if not main or main == DEFAULT_LEVELUP_MESSAGE:
        main = default_levelup_message()
    out = [main]
    if cfg.get("levelup_random"):
        for v in cfg.get("levelup_variants") or []:
            v = str(v).strip()
            if v and v not in out:
                out.append(v)
    return out


def pick_levelup_message(cfg: dict[str, Any], rng: random.Random | None = None) -> str:
    return (rng or random).choice(levelup_messages(cfg))


def parse_variants(text: str, limit: int = 25) -> list[str]:
    """Une variante par ligne ; lignes vides et doublons ignorés."""
    out: list[str] = []
    for line in str(text or "").splitlines():
        line = line.strip()[:500]
        if line and line not in out:
            out.append(line)
    return out[:limit]


# --- simulateur -------------------------------------------------------------------------------
def average_gain(cfg: dict[str, Any]) -> float:
    lo, hi = sorted((max(0, int(cfg.get("xp_min") or 0)), max(0, int(cfg.get("xp_max") or 0))))
    return (lo + hi) / 2


def simulate(cfg: dict[str, Any], level: int) -> dict[str, Any]:
    """Estimation pour atteindre ``level`` depuis 0 : messages, heures de discussion au rythme maximal, heures de vocal."""
    level = max(1, min(int(level), MAX_LEVEL))
    total = total_xp_for_level(level)
    avg = average_gain(cfg)
    messages = -(-total // avg) if avg > 0 else None
    cooldown = max(0, int(cfg.get("cooldown") or 0))
    chat_hours = round(messages * cooldown / 3600, 1) if messages is not None else None
    per_min = max(0, int(cfg.get("voice_xp_per_minute") or 0))
    voice_hours = round(total / (per_min * 60), 1) if per_min and cfg.get("voice_enabled", True) else None
    return {"level": level, "total_xp": total, "messages": int(messages) if messages is not None else None,
            "chat_hours": chat_hours, "voice_hours": voice_hours}


def estimated_messages(cfg: dict[str, Any], level: int) -> int | None:
    return simulate(cfg, level)["messages"]


def curve_svg_points(max_level: int = 50, width: int = 600, height: int = 160, pad: int = 6) -> dict[str, Any]:
    """Points (x, y) de la courbe d'XP cumulée 0 → max_level, mis à l'échelle d'un SVG."""
    top = total_xp_for_level(max_level)
    pts = []
    for lv in range(0, max_level + 1):
        x = pad + (width - 2 * pad) * lv / max_level
        y = height - pad - (height - 2 * pad) * total_xp_for_level(lv) / top
        pts.append((round(x, 1), round(y, 1)))
    line = " ".join(f"{x},{y}" for x, y in pts)
    area = f"{pts[0][0]},{height - pad} {line} {pts[-1][0]},{height - pad}"
    return {"line": line, "area": area, "width": width, "height": height, "pad": pad, "max_level": max_level,
            "top": top}


# --- carte de rang : thèmes ---------------------------------------------------------------------
CARD_BACKGROUNDS: dict[str, dict[str, Any]] = {
    "nuit": {"label": lazy_gettext("Nuit"), "colors": ((18, 19, 28), (34, 37, 58))},
    "sable": {"label": lazy_gettext("Sable"), "colors": ((26, 22, 16), (62, 50, 30))},
    "foret": {"label": lazy_gettext("Forêt"), "colors": ((12, 24, 20), (30, 52, 40))},
    "braise": {"label": lazy_gettext("Braise"), "colors": ((26, 14, 14), (64, 28, 22))},
    "ocean": {"label": lazy_gettext("Océan"), "colors": ((8, 20, 32), (16, 56, 80))},
    "graphite": {"label": lazy_gettext("Graphite"), "colors": ((16, 16, 16), (44, 44, 44))},
}
DEFAULT_CARD_THEME = {"accent": "#6b97ff", "background": "nuit", "image_url": "", "show_rank": True,
                      "show_messages": False}


def parse_hex_color(value: Any, default: str = "#6b97ff") -> str:
    s = str(value or "").strip().lower()
    if not s.startswith("#"):
        s = "#" + s
    if len(s) == 4:
        s = "#" + "".join(c * 2 for c in s[1:])
    if len(s) == 7 and all(c in "0123456789abcdef" for c in s[1:]):
        return s
    return default


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    s = parse_hex_color(value)
    return int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16)


def normalize_card_theme(raw: dict[str, Any] | None) -> dict[str, Any]:
    raw = raw or {}
    bg = str(raw.get("background") or "nuit")
    url = str(raw.get("image_url") or "").strip()[:500]
    return {
        "accent": parse_hex_color(raw.get("accent"), DEFAULT_CARD_THEME["accent"]),
        "background": bg if bg in CARD_BACKGROUNDS else "nuit",
        "image_url": url if url.startswith("https://") else "",
        "show_rank": bool(raw.get("show_rank", True)),
        "show_messages": bool(raw.get("show_messages", False)),
    }


def css_gradient(key: str) -> str:
    """Dégradé CSS d'un fond de carte (pour la vignette de choix uniquement)."""
    a, b = CARD_BACKGROUNDS.get(key, CARD_BACKGROUNDS["nuit"])["colors"]
    return f"linear-gradient(135deg, rgb{a}, rgb{b})"
