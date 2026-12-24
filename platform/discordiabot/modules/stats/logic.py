"""Logique pure du module stats : dates locales, agrégations, compteurs, export CSV (sans Discord ni base)."""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from babel.numbers import format_percent

from discordiabot import i18n
from discordiabot.i18n import _, lazy_gettext, localize_number, pgettext

UTC = timezone.utc

#: périodes proposées sur le tableau de bord (jours -> libellé)
PERIODS = {7: lazy_gettext("7 jours"), 30: lazy_gettext("30 jours"), 90: lazy_gettext("90 jours"), 365: lazy_gettext("1 an")}
DEFAULT_PERIOD = 30

def weekday_short(index: int) -> str:
    """Abréviation du jour (0 = lundi) dans la langue courante."""
    names = [pgettext("jour de la semaine", "Lun"), pgettext("jour de la semaine", "Mar"),
             pgettext("jour de la semaine", "Mer"), pgettext("jour de la semaine", "Jeu"),
             pgettext("jour de la semaine", "Ven"), pgettext("jour de la semaine", "Sam"),
             pgettext("jour de la semaine", "Dim")]
    return names[index]


#: variables disponibles dans le modèle de nom d'un salon compteur
COUNTER_VARS = ("members", "humans", "bots", "online", "boosts", "voice")
DEFAULT_COUNTER_TEMPLATE = "👥 Membres : {members}"  # i18n: ok
#: limite Discord : 2 renommages par 10 min et par salon -> au plus un toutes les 10 min ici
MIN_COUNTER_INTERVAL = 10
CHANNEL_NAME_MAX = 100

RETENTION_MIN, RETENTION_MAX = 7, 3650


# --- dates ---------------------------------------------------------------------------------------
def as_tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001
        return ZoneInfo("Europe/Paris")


def local_dt(moment: datetime | None, tz: ZoneInfo) -> datetime:
    """datetime (naïf = UTC) -> datetime en heure locale."""
    moment = moment or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(tz)


def local_day(moment: datetime | None, tz: ZoneInfo) -> str:
    """Jour local « AAAA-MM-JJ » d'un instant."""
    return local_dt(moment, tz).date().isoformat()


def parse_period(value: Any) -> int:
    try:
        days = int(value)
    except (TypeError, ValueError):
        return DEFAULT_PERIOD
    return days if days in PERIODS else DEFAULT_PERIOD


def period_range(days: int, today: date) -> tuple[date, date]:
    """Période de `days` jours se terminant aujourd'hui (inclus)."""
    return today - timedelta(days=days - 1), today


def day_list(start: date, end: date) -> list[str]:
    out, d = [], start
    while d <= end:
        out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def retention_cutoff(today: date, retention_days: int) -> str:
    """Les jours strictement antérieurs à cette date sont purgés."""
    return (today - timedelta(days=max(int(retention_days), 1) - 1)).isoformat()


# --- agrégations -----------------------------------------------------------------------------------
def series_by_day(values: dict[str, Any] | Iterable[tuple[str, Any]], start: date, end: date,
                  fill: str = "zero") -> list[tuple[str, float | None]]:
    """Série jour par jour de start à end inclus.

    fill="zero" : jours sans données à 0 ; fill="previous" : on reprend la dernière valeur connue
    (y compris une valeur antérieure à start) ; avant toute donnée -> None."""
    data = dict(values) if not isinstance(values, dict) else values
    days = day_list(start, end)
    out: list[tuple[str, float | None]] = []
    last: Any = None
    if fill == "previous":
        before = [k for k in data if k < days[0]] if days else []
        if before:
            last = data[max(before)]
    for d in days:
        if d in data and data[d] is not None:
            last = data[d]
            out.append((d, data[d]))
        elif fill == "previous":
            out.append((d, last))
        else:
            out.append((d, 0))
    return out


def heatmap(rows: Iterable[tuple[str, int, int]]) -> list[list[int]]:
    """(jour « AAAA-MM-JJ », heure 0-23, nombre) -> matrice 7 (lundi..dimanche) × 24."""
    grid = [[0] * 24 for _ in range(7)]
    for day, hour, count in rows:
        try:
            wd = date.fromisoformat(str(day)).weekday()
            h = int(hour)
        except (TypeError, ValueError):
            continue
        if 0 <= h < 24:
            grid[wd][h] += int(count or 0)
    return grid


def top_n(items: dict[str, int] | Iterable[tuple[str, int]], n: int = 10) -> list[tuple[str, int]]:
    """Les n plus grandes valeurs (> 0), tri décroissant puis par clé pour la stabilité."""
    pairs = list(items.items()) if isinstance(items, dict) else list(items)
    pairs = [(k, int(v or 0)) for k, v in pairs if int(v or 0) > 0]
    pairs.sort(key=lambda kv: (-kv[1], str(kv[0])))
    return pairs[:n]


def format_int(n: Any) -> str:
    """12345 -> « 12 345 » (espace fine insécable)."""
    try:
        return localize_number(f"{int(n):,}")
    except (TypeError, ValueError):
        return "—"


def format_minutes(minutes: Any) -> str:
    """125 -> « 2 h 05 » ; 45 -> « 45 min »."""
    try:
        m = int(minutes or 0)
    except (TypeError, ValueError):
        return "—"
    if m < 60:
        return f"{m} min"
    return f"{format_int(m // 60)} h {m % 60:02d}"


def week_trend(now: int, before: int) -> tuple[str, str]:
    """Évolution en pourcentage et son sens (``up``, ``down`` ou vide) ; vide sans semaine de comparaison."""
    if not before:
        return "", ""
    pct = round((now / before - 1) * 100)
    text = format_percent(abs(pct) / 100, locale=i18n.current_locale().replace("-", "_"))
    return (("+" if pct > 0 else "-" if pct < 0 else "") + text, "up" if pct > 0 else "down" if pct < 0 else "")


def format_delta(n: Any) -> str:
    try:
        v = int(n)
    except (TypeError, ValueError):
        return "—"
    return f"+{format_int(v)}" if v > 0 else (f"−{format_int(-v)}" if v < 0 else "0")


# --- salons compteurs ------------------------------------------------------------------------------
_VAR_RE = re.compile(r"\{(\w+)\}")


def render_counter_name(template: str, values: dict[str, Any]) -> str:
    """Remplace {members}, {humans}… ; variables inconnues laissées telles quelles ; 100 caractères max."""
    template = (template or "").strip() or DEFAULT_COUNTER_TEMPLATE

    def repl(m: re.Match) -> str:
        key = m.group(1)
        if key in COUNTER_VARS:
            v = values.get(key)
            return "?" if v is None else format_int(v) if isinstance(v, int) else str(v)
        return m.group(0)

    name = _VAR_RE.sub(repl, template).strip()
    return name[:CHANNEL_NAME_MAX] or _("compteur")


def counter_should_rename(current_name: str | None, new_name: str, last_rename: datetime | None,
                          now: datetime, min_interval_minutes: int = MIN_COUNTER_INTERVAL) -> bool:
    """Vrai seulement si le nom change ET que le dernier renommage date d'au moins l'intervalle."""
    if not new_name or (current_name or "") == new_name:
        return False
    if last_rename is None:
        return True
    interval = max(int(min_interval_minutes or 0), MIN_COUNTER_INTERVAL)
    if last_rename.tzinfo is None:
        last_rename = last_rename.replace(tzinfo=UTC)
    return now - last_rename >= timedelta(minutes=interval)


def validate_template(value: Any) -> tuple[str, str | None]:
    t = str(value or "").strip()
    if not t:
        return "", _("Le modèle de nom est vide.")
    if len(t) > CHANNEL_NAME_MAX:
        return t, _("Le modèle de nom dépasse %(max)s caractères.", max=CHANNEL_NAME_MAX)
    unknown = [v for v in _VAR_RE.findall(t) if v not in COUNTER_VARS]
    if unknown:
        return t, _("Variable inconnue : %(vars)s", vars=", ".join("{" + u + "}" for u in unknown))
    return t, None


# --- export ---------------------------------------------------------------------------------------
CSV_COLUMNS = ["date", "membres", "arrivees", "departs", "messages", "minutes_vocal", "membres_actifs", "en_ligne"]


def build_csv(rows: list[dict[str, Any]]) -> str:
    """Lignes jour par jour -> CSV (séparateur « ; », BOM UTF-8 pour Excel)."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(CSV_COLUMNS)
    for r in rows:
        w.writerow(["" if r.get(c) is None else r.get(c) for c in CSV_COLUMNS])
    return "﻿" + buf.getvalue()


def parse_utc(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def to_iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
