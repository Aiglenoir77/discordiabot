"""Logique pure du module Anniversaires : validation, âge, date du jour, prochains anniversaires, formatage.

Aucune dépendance à la base ni au bot : tout est testable directement.

Règle du 29 février : les années non bissextiles, l'anniversaire est fêté (et l'âge incrémenté) le 28 février.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, time
from typing import Any, Iterable, Mapping

from discordiabot.i18n import _, lazy_gettext, ngettext

MONTHS = [
    lazy_gettext("janvier"),
    lazy_gettext("février"),
    lazy_gettext("mars"),
    lazy_gettext("avril"),
    lazy_gettext("mai"),
    lazy_gettext("juin"),
    lazy_gettext("juillet"),
    lazy_gettext("août"),
    lazy_gettext("septembre"),
    lazy_gettext("octobre"),
    lazy_gettext("novembre"),
    lazy_gettext("décembre"),
]
MIN_YEAR = 1900
MIN_AGE = 13
DEFAULT_COLOR = "#F47FFF"

_VAR = re.compile(r"\{(\w+)\}")
_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")

#: variables disponibles dans les modèles (affichées sur la page web)
VARIABLES = {
    "user": lazy_gettext("mention du membre (@pseudo)"),
    "username": lazy_gettext("nom du membre, sans mention"),
    "age": lazy_gettext("âge atteint (modèle « âge connu » uniquement)"),
    "server": lazy_gettext("nom du serveur"),
}


# --- validation et calculs ------------------------------------------------------------------
def validate_birthday(day: Any, month: Any, year: Any, today: date) -> list[str]:
    """Liste des erreurs (vide si la date est valide). ``year`` peut être None (non communiquée)."""
    errors: list[str] = []
    try:
        d, m = int(day), int(month)
    except (TypeError, ValueError):
        return [_("Jour et mois doivent être des nombres.")]
    y = None
    if year not in (None, ""):
        try:
            y = int(year)
        except (TypeError, ValueError):
            return [_("L'année doit être un nombre.")]
    if not 1 <= m <= 12:
        return [_("Le mois doit être compris entre 1 et 12.")]
    max_year = today.year - MIN_AGE
    if y is not None and not MIN_YEAR <= y <= max_year:
        errors.append(_("L'année doit être comprise entre %(min)s et %(max)s.", min=MIN_YEAR, max=max_year))
    # sans année (ou année hors bornes), on valide sur une année bissextile : le 29 février est accepté
    check_year = y if y is not None and not errors else 2000
    if not 1 <= d <= calendar.monthrange(check_year, m)[1]:
        if y is not None and (d, m) == (29, 2):
            errors.append(_("Le 29 février n'existe pas en %(year)s.", year=y))
        else:
            errors.append(_("Le %(day)s %(month)s n'existe pas.", day=d, month=MONTHS[m - 1]))
    return errors


def observed_date(day: int, month: int, year: int) -> date:
    """Date à laquelle l'anniversaire est fêté l'année ``year`` (29/02 → 28/02 hors année bissextile)."""
    if (day, month) == (29, 2) and not calendar.isleap(year):
        return date(year, 2, 28)
    return date(year, month, day)


def is_birthday_today(day: int, month: int, today: date) -> bool:
    return observed_date(int(day), int(month), today.year) == today


def compute_age(day: int, month: int, year: int | None, today: date) -> int | None:
    """Âge à la date ``today`` (None si l'année est inconnue)."""
    if not year:
        return None
    age = today.year - int(year)
    if today < observed_date(int(day), int(month), today.year):
        age -= 1
    return age


def next_occurrence(day: int, month: int, today: date) -> date:
    """Prochaine date fêtée (aujourd'hui compris)."""
    d = observed_date(int(day), int(month), today.year)
    if d < today:
        d = observed_date(int(day), int(month), today.year + 1)
    return d


def upcoming(birthdays: Iterable[Mapping[str, Any]], today: date, n: int | None = 10) -> list[dict[str, Any]]:
    """Anniversaires triés par prochaine date (aujourd'hui en premier), enrichis de
    ``next_date``, ``days_until`` et ``age_next`` (âge atteint ce jour-là, ou None)."""
    out = []
    for b in birthdays:
        nxt = next_occurrence(b["day"], b["month"], today)
        out.append({
            **b,
            "next_date": nxt,
            "days_until": (nxt - today).days,
            "age_next": compute_age(b["day"], b["month"], b.get("year"), nxt),
        })
    out.sort(key=lambda r: (r["days_until"], str(r.get("username") or "").lower()))
    return out if n is None else out[:n]


def parse_hhmm(value: Any) -> time | None:
    m = _TIME_RE.match(str(value or "").strip())
    return time(int(m.group(1)), int(m.group(2))) if m else None


def should_announce(now_local: datetime, announce_time: time | str, already_announced: bool) -> bool:
    """Vrai si l'heure d'annonce du jour est atteinte et que rien n'a encore été annoncé aujourd'hui.

    Rattrapage : après l'heure prévue (bot hors ligne à ce moment-là), reste vrai jusqu'à minuit."""
    if already_announced:
        return False
    t = parse_hhmm(announce_time) if isinstance(announce_time, str) else announce_time
    if t is None:
        t = time(9, 0)
    return (now_local.hour, now_local.minute) >= (t.hour, t.minute)


# --- formatage -----------------------------------------------------------------------------
def format_date(day: int, month: int, year: int | None = None) -> str:
    day_text = _("1er") if int(day) == 1 else str(int(day))
    text = _("%(day)s %(month)s", day=day_text, month=MONTHS[int(month) - 1])
    return _("%(date)s %(year)s", date=text, year=year) if year else text


def days_text(days: int) -> str:
    if days == 0:
        return _("aujourd'hui 🎉")
    if days == 1:
        return _("demain")
    return ngettext("dans %(n)s jour", "dans %(n)s jours", days)


def render_template(text: str, values: Mapping[str, Any]) -> str:
    """Remplace {nom} par values[nom] ; les accolades inconnues sont laissées telles quelles."""

    def repl(match: re.Match) -> str:
        key = match.group(1)
        return str(values[key]) if key in values else match.group(0)

    return _VAR.sub(repl, text or "")


def announcement_text(cfg: Mapping[str, Any], values: Mapping[str, Any], age: int | None) -> str:
    """Texte de l'annonce : modèle « âge connu » si l'âge est connu et affiché, sinon variante."""
    if age is not None and cfg.get("show_age", True):
        return render_template(cfg.get("message_template") or "", {**values, "age": age})[:2000]
    return render_template(cfg.get("message_template_no_age") or "", values)[:2000]


def parse_color(value: Any, default: str = DEFAULT_COLOR) -> int:
    m = _COLOR_RE.match(str(value or "").strip())
    return int(m.group(1) if m else default.lstrip("#"), 16)


def clean_id(value: Any) -> str:
    text = str(value or "").strip()
    return text if text.isdigit() and len(text) <= 22 else ""


def validate_config(form: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Formulaire de réglages → (config partielle, erreurs)."""
    errors: list[str] = []
    get = lambda k: str(form.get(k) or "").strip()  # noqa: E731
    channel = get("channel_id")
    if channel and not clean_id(channel):
        errors.append(_("Identifiant de salon invalide."))
    role = get("role_id")
    if role and not clean_id(role):
        errors.append(_("Identifiant de rôle invalide."))
    t = parse_hhmm(get("announce_time"))
    if t is None:
        errors.append(_("Heure d'annonce invalide (format HH:MM)."))
    color = get("embed_color") or DEFAULT_COLOR
    if not _COLOR_RE.match(color):
        errors.append(_("Couleur invalide (format #RRGGBB)."))
    tpl, tpl_no_age = get("message_template"), get("message_template_no_age")
    if not tpl or not tpl_no_age:
        errors.append(_("Les deux modèles de message sont obligatoires."))
    on = lambda k: form.get(k) in ("on", "true", "1", "yes")  # noqa: E731
    data = {
        "channel_id": clean_id(channel),
        "announce_time": f"{t.hour:02d}:{t.minute:02d}" if t else "09:00",
        "message_template": tpl[:1500],
        "message_template_no_age": tpl_no_age[:1500],
        "embed_enabled": on("embed_enabled"),
        "embed_title": get("embed_title")[:256],
        "embed_color": "#" + _COLOR_RE.match(color).group(1).upper() if _COLOR_RE.match(color) else DEFAULT_COLOR,
        "role_id": clean_id(role),
        "dm_enabled": on("dm_enabled"),
        "dm_template": get("dm_template")[:1500],
        "show_age": on("show_age"),
    }
    return data, errors
