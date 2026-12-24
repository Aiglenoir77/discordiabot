"""Logique pure du module scheduler : calcul des échéances, contenu à envoyer, validation.

Aucune dépendance à la base ni au bot connecté : tout est testable directement.

Conventions :
- les heures saisies (``run_at``, ``time_of_day``) sont des heures *locales* (fuseau des réglages) ;
- les échéances calculées (``next_run_utc``…) sont des datetimes UTC « aware », stockées en ISO 8601.
- Heure inexistante (passage à l'heure d'été, ex. 02:30 le dernier dimanche de mars) : l'envoi a lieu
  une heure plus tard (03:30). Heure ambiguë (passage à l'heure d'hiver) : première occurrence (heure d'été).
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Mapping
from zoneinfo import ZoneInfo

import discord

from discordiabot import i18n
from discordiabot.i18n import _, lazy_gettext

UTC = timezone.utc

SCHEDULE_TYPES = {
    "once": lazy_gettext("Une seule fois"),
    "daily": lazy_gettext("Tous les jours"),
    "weekly": lazy_gettext("Chaque semaine"),
    "monthly": lazy_gettext("Chaque mois"),
    "interval": lazy_gettext("À intervalle régulier"),
}
WEEKDAYS = [lazy_gettext("Lundi"), lazy_gettext("Mardi"), lazy_gettext("Mercredi"), lazy_gettext("Jeudi"),
            lazy_gettext("Vendredi"), lazy_gettext("Samedi"), lazy_gettext("Dimanche")]
# Abréviations françaises ; dans les autres langues, la date est mise en forme par Babel (voir format_local)
WEEKDAYS_SHORT = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]  # i18n: ok
MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]  # i18n: ok

MIN_INTERVAL = 5  # minutes
MAX_INTERVAL = 60 * 24 * 366
DEFAULT_COLOR = "#5865f2"

_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_COLOR_RE = re.compile(r"^#?[0-9a-fA-F]{6}$")
_SNOWFLAKE_RE = re.compile(r"^\d{15,22}$")


# --- dates et fuseaux ----------------------------------------------------------------------
def as_tz(tz: ZoneInfo | str) -> ZoneInfo:
    return ZoneInfo(tz) if isinstance(tz, str) else tz


def parse_utc(value: str | datetime | None) -> datetime | None:
    """ISO → datetime UTC aware (None si vide ou invalide)."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def to_iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat(timespec="seconds") if dt else None


def parse_local(value: str | None) -> datetime | None:
    """« 2026-12-24T18:30 » (champ datetime-local) → datetime naïve locale."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).strip().replace(" ", "T"))
    except ValueError:
        return None
    return dt.replace(tzinfo=None, second=0, microsecond=0)


def parse_hhmm(value: str | None) -> time | None:
    m = _TIME_RE.match((value or "").strip())
    return time(int(m.group(1)), int(m.group(2))) if m else None


def local_to_utc(d: date, t: time, tz: ZoneInfo) -> datetime:
    """Date + heure locales → UTC (heure inexistante : décalée d'une heure ; ambiguë : 1re occurrence)."""
    return datetime.combine(d, t).replace(tzinfo=tz, fold=0).astimezone(UTC)


def parse_weekdays(value: Any) -> list[int]:
    if value is None:
        return []
    items = value if isinstance(value, (list, tuple, set)) else str(value).split(",")
    out = set()
    for item in items:
        try:
            n = int(str(item).strip())
        except ValueError:
            continue
        if 0 <= n <= 6:
            out.add(n)
    return sorted(out)


def format_local(value: str | datetime | None, tz: ZoneInfo | str, empty: str = "—") -> str:
    """UTC → « dim. 29 nov. 2026 à 14:30 » dans le fuseau local."""
    dt = parse_utc(value)
    if dt is None:
        return empty
    loc = dt.astimezone(as_tz(tz))
    if i18n.current_locale() == i18n.SOURCE_LOCALE:
        date_text = f"{WEEKDAYS_SHORT[loc.weekday()]} {loc.day} {MONTHS[loc.month - 1]} {loc.year}"
    else:
        date_text = _babel_date(loc, "EEE d MMM y")
    hhmm_text = loc.strftime("%H:%M")
    return _("%(date)s à %(time)s", date=date_text, time=hhmm_text)


def _babel_date(value: datetime | date, pattern: str) -> str:
    """Date mise en forme par Babel dans la langue courante (repli : format ISO)."""
    from babel.core import UnknownLocaleError
    from babel.dates import format_date

    try:
        return format_date(value, pattern, locale=i18n.current_locale().replace("-", "_"))
    except (UnknownLocaleError, ValueError):
        return value.strftime("%Y-%m-%d")


def _short_date(value: datetime) -> str:
    if i18n.current_locale() == i18n.SOURCE_LOCALE:
        return f"{value:%d/%m/%Y}"
    return _babel_date(value, "medium")


def describe_schedule(msg: Mapping[str, Any]) -> str:
    """Résumé lisible de la récurrence."""
    kind = msg.get("schedule_type")
    hhmm = msg.get("time_of_day") or ""
    if kind == "once":
        loc = parse_local(msg.get("run_at"))
        if not loc:
            return _("Une fois")
        at = loc.strftime("%H:%M")
        return _("Le %(date)s à %(time)s", date=_short_date(loc), time=at)
    if kind == "daily":
        return _("Tous les jours à %(time)s", time=hhmm)
    if kind == "weekly":
        days = ", ".join(str(WEEKDAYS[d]).lower() for d in parse_weekdays(msg.get("weekdays")))
        return _("Chaque %(days)s à %(time)s", days=days, time=hhmm) if days else _("Chaque semaine à %(time)s", time=hhmm)
    if kind == "monthly":
        dom = msg.get("day_of_month") or 1
        if int(dom) > 28:
            return _("Le %(day)s de chaque mois à %(time)s (ou dernier jour du mois)", day=dom, time=hhmm)
        return _("Le %(day)s de chaque mois à %(time)s", day=dom, time=hhmm)
    if kind == "interval":
        n = int(msg.get("interval_minutes") or 0)
        if n and n % 1440 == 0:
            return _("Tous les %(n)s jour(s)", n=n // 1440)
        if n and n % 60 == 0:
            return _("Toutes les %(n)s heure(s)", n=n // 60)
        return _("Toutes les %(n)s minutes", n=n)
    return "?"


# --- calcul de la prochaine échéance --------------------------------------------------------
def compute_next_run(msg: Mapping[str, Any], after_utc: datetime, tz: ZoneInfo | str) -> datetime | None:
    """Première échéance strictement postérieure à ``after_utc`` (UTC aware), ou None s'il n'y en a plus."""
    tz = as_tz(tz)
    after = parse_utc(after_utc)
    assert after is not None
    kind = msg.get("schedule_type")

    if kind == "once":
        loc = parse_local(msg.get("run_at"))
        if loc is None:
            return None
        when = local_to_utc(loc.date(), loc.time(), tz)
        return when if when > after else None

    if kind == "interval":
        minutes = int(msg.get("interval_minutes") or 0)
        if minutes < MIN_INTERVAL:
            return None
        step = timedelta(minutes=minutes)
        start_loc = parse_local(msg.get("run_at"))
        if start_loc is None:
            return after + step
        anchor = local_to_utc(start_loc.date(), start_loc.time(), tz)
        if anchor > after:
            return anchor
        k = (after - anchor) // step + 1
        return anchor + k * step

    t = parse_hhmm(msg.get("time_of_day"))
    if t is None:
        return None
    start = after.astimezone(tz).date() - timedelta(days=1)  # marge : heures autour de minuit / DST

    if kind == "daily":
        for i in range(4):
            cand = local_to_utc(start + timedelta(days=i), t, tz)
            if cand > after:
                return cand
        return None

    if kind == "weekly":
        days = parse_weekdays(msg.get("weekdays"))
        if not days:
            return None
        for i in range(10):
            d = start + timedelta(days=i)
            if d.weekday() in days:
                cand = local_to_utc(d, t, tz)
                if cand > after:
                    return cand
        return None

    if kind == "monthly":
        try:
            dom = int(msg.get("day_of_month") or 0)
        except (TypeError, ValueError):
            return None
        if not 1 <= dom <= 31:
            return None
        y, m = start.year, start.month
        for _i in range(4):
            last = calendar.monthrange(y, m)[1]
            cand = local_to_utc(date(y, m, min(dom, last)), t, tz)
            if cand > after:
                return cand
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return None

    return None


# --- contenu du message ---------------------------------------------------------------------
def parse_color(value: str | None) -> int:
    v = (value or "").strip()
    if not _COLOR_RE.match(v):
        v = DEFAULT_COLOR
    return int(v.lstrip("#"), 16)


def mention_prefix(mention: str | None) -> str:
    m = (mention or "").strip()
    if m == "everyone":
        return "@everyone"
    if m == "here":
        return "@here"
    if m.isdigit():
        return f"<@&{m}>"
    return ""


def build_payload(msg: Mapping[str, Any]) -> tuple[str | None, discord.Embed | None, discord.AllowedMentions]:
    """(contenu, embed ou None, mentions autorisées) — seule la mention choisie peut notifier."""
    mention = (msg.get("mention") or "").strip()
    text = (msg.get("content") or "").strip()
    prefix = mention_prefix(mention)
    content = "\n".join(p for p in (prefix, text) if p) or None

    allowed = discord.AllowedMentions(
        everyone=mention in ("everyone", "here"),
        users=True,
        roles=[discord.Object(id=int(mention))] if mention.isdigit() else False,
        replied_user=False,
    )

    embed = None
    if msg.get("embed_enabled"):
        embed = discord.Embed(
            title=(msg.get("embed_title") or "").strip() or None,
            description=(msg.get("embed_description") or "").strip() or None,
            color=parse_color(msg.get("embed_color")),
        )
        if (msg.get("embed_image_url") or "").strip():
            embed.set_image(url=msg["embed_image_url"].strip())
        if (msg.get("embed_footer") or "").strip():
            embed.set_footer(text=msg["embed_footer"].strip())
    return content, embed, allowed


# --- validation des formulaires -------------------------------------------------------------
def _s(form: Mapping[str, Any], key: str) -> str:
    v = form.get(key)
    return "" if v is None else str(v).strip()


def validate_message(form: Mapping[str, Any], tz: ZoneInfo | str, now_utc: datetime) -> tuple[dict[str, Any], list[str]]:
    """Formulaire web → (données normalisées pour la table, erreurs déjà traduites).

    ``weekdays`` peut être une liste (cases à cocher) ou « 0,2,4 ». La mention vient de ``mention_kind``
    (none|everyone|here|role) + ``mention_role``, ou directement de ``mention``.
    """
    tz = as_tz(tz)
    errors: list[str] = []
    truthy = ("on", "true", "1", "yes", True, 1)

    data: dict[str, Any] = {
        "title": _s(form, "title"),
        "channel_id": _s(form, "channel_id"),
        "content": (form.get("content") or "").strip(),
        "embed_enabled": 1 if form.get("embed_enabled") in truthy else 0,
        "embed_title": _s(form, "embed_title"),
        "embed_description": (form.get("embed_description") or "").strip(),
        "embed_color": _s(form, "embed_color") or DEFAULT_COLOR,
        "embed_image_url": _s(form, "embed_image_url"),
        "embed_footer": _s(form, "embed_footer"),
        "schedule_type": _s(form, "schedule_type"),
        "run_at": None,
        "time_of_day": None,
        "weekdays": None,
        "day_of_month": None,
        "interval_minutes": None,
        "enabled": 1 if form.get("enabled") in truthy else 0,
    }

    # Titre et salon
    if not data["title"]:
        errors.append(_("Le titre interne est obligatoire."))
    elif len(data["title"]) > 100:
        errors.append(_("Le titre interne ne doit pas dépasser 100 caractères."))
    if not data["channel_id"]:
        errors.append(_("Choisissez un salon."))
    elif not _SNOWFLAKE_RE.match(data["channel_id"]):
        errors.append(_("L'identifiant du salon est invalide."))

    # Mention
    if "mention_kind" in form:
        kind = _s(form, "mention_kind")
        if kind in ("everyone", "here"):
            mention = kind
        elif kind == "role":
            mention = _s(form, "mention_role")
            if not mention:
                errors.append(_("Choisissez le rôle à mentionner."))
        else:
            mention = ""
    else:
        mention = _s(form, "mention")
    if mention and mention not in ("everyone", "here") and not _SNOWFLAKE_RE.match(mention):
        errors.append(_("Le rôle à mentionner est invalide."))
    data["mention"] = mention

    # Contenu
    if len(data["content"]) > 1900:
        errors.append(_("Le texte du message ne doit pas dépasser 1900 caractères."))
    if data["embed_enabled"]:
        if not (data["embed_title"] or data["embed_description"] or data["embed_image_url"]):
            errors.append(_("L'embed doit avoir au moins un titre, une description ou une image."))
        if len(data["embed_title"]) > 256:
            errors.append(_("Le titre de l'embed ne doit pas dépasser 256 caractères."))
        if len(data["embed_description"]) > 4096:
            errors.append(_("La description de l'embed ne doit pas dépasser 4096 caractères."))
        if len(data["embed_footer"]) > 2048:
            errors.append(_("Le pied de l'embed ne doit pas dépasser 2048 caractères."))
        if sum(len(data[k]) for k in ("embed_title", "embed_description", "embed_footer")) > 6000:
            errors.append(_("L'embed dépasse 6000 caractères au total."))
        if not _COLOR_RE.match(data["embed_color"]):
            errors.append(_("La couleur doit être au format #RRGGBB."))
        elif not data["embed_color"].startswith("#"):
            data["embed_color"] = "#" + data["embed_color"]
        if data["embed_image_url"] and not re.match(r"^https?://\S+$", data["embed_image_url"]):
            errors.append(_("L'URL de l'image doit commencer par http:// ou https://."))
    elif not data["content"]:
        errors.append(_("Le message est vide : saisissez un texte ou activez l'embed."))

    # Planification
    kind = data["schedule_type"]
    if kind not in SCHEDULE_TYPES:
        errors.append(_("Type de planification inconnu."))
    elif kind == "once":
        loc = parse_local(_s(form, "run_at"))
        if loc is None:
            errors.append(_("Indiquez la date et l'heure d'envoi."))
        else:
            data["run_at"] = loc.strftime("%Y-%m-%dT%H:%M")
            if data["enabled"] and local_to_utc(loc.date(), loc.time(), tz) <= now_utc:
                errors.append(_("La date d'envoi est déjà passée."))
    elif kind == "interval":
        try:
            n = int(_s(form, "interval_minutes"))
        except ValueError:
            n = None
        if n is None:
            errors.append(_("Indiquez l'intervalle en minutes."))
        elif n < MIN_INTERVAL:
            errors.append(_("L'intervalle minimal est de %(min)s minutes.", min=MIN_INTERVAL))
        elif n > MAX_INTERVAL:
            errors.append(_("L'intervalle ne doit pas dépasser un an."))
        data["interval_minutes"] = n
        if _s(form, "run_at"):
            loc = parse_local(_s(form, "run_at"))
            if loc is None:
                errors.append(_("La date du premier envoi est invalide."))
            else:
                data["run_at"] = loc.strftime("%Y-%m-%dT%H:%M")
    else:
        t = parse_hhmm(_s(form, "time_of_day"))
        if t is None:
            errors.append(_("Indiquez l'heure d'envoi au format HH:MM."))
        else:
            data["time_of_day"] = f"{t:%H:%M}"
        if kind == "weekly":
            raw = form.getlist("weekdays") if hasattr(form, "getlist") else form.get("weekdays")
            days = parse_weekdays(raw)
            if not days:
                errors.append(_("Cochez au moins un jour de la semaine."))
            data["weekdays"] = ",".join(map(str, days))
        if kind == "monthly":
            try:
                dom = int(_s(form, "day_of_month"))
            except ValueError:
                dom = None
            if dom is None or not 1 <= dom <= 31:
                errors.append(_("Le jour du mois doit être compris entre 1 et 31."))
            data["day_of_month"] = dom
    return data, errors


def validate_config(form: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    try:
        catch_up = int(_s(form, "catch_up_minutes"))
        if not 0 <= catch_up <= 1440:
            raise ValueError
    except ValueError:
        catch_up = 60
        errors.append(_("Le délai de rattrapage doit être un nombre de minutes entre 0 et 1440."))
    channel = _s(form, "default_channel_id")
    if channel and not _SNOWFLAKE_RE.match(channel):
        errors.append(_("L'identifiant du salon par défaut est invalide."))
    return {"catch_up_minutes": catch_up, "default_channel_id": channel}, errors
