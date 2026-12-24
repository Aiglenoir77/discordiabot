"""Analyse des dates en français pour les sessions de jeu (fonctions pures, sans Discord ni base).

Formats reconnus (insensibles à la casse et aux accents) :
- « ce soir 21h », « ce soir » (21:00), « aujourd'hui 18h30 », « 21h » (aujourd'hui, sinon demain) ;
- « demain 20:30 », « demain soir », « après-demain 14h » ;
- « samedi 21h », « samedi prochain 21h », « samedi soir » (prochain samedi, aujourd'hui si l'heure est à venir) ;
- « 05/12 21h », « 5/12/2026 à 21h30 », « le 5 décembre 21h », « samedi 05/12 21h » ;
- « dans 2h », « dans 30 min », « dans 1h30 », « dans une heure », « dans 2 jours » ;
- récurrence hebdomadaire : « tous les vendredis 21h », « chaque vendredi à 21h » ;
- ISO / champ datetime-local : « 2026-12-05T21:00 ».

Conventions : heure locale du fuseau donné (Europe/Paris) convertie en UTC. Heure inexistante (passage à l'heure
d'été) : décalée d'une heure ; heure ambiguë (passage à l'heure d'hiver) : première occurrence. « dans … » est une
durée absolue (ajoutée en UTC). Les dates passées sont refusées.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from discordiabot.i18n import _, ngettext, pgettext

UTC = timezone.utc

WEEKDAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
WEEKDAYS_LABEL = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]  # i18n: ok (noms à reconnaître, pas à afficher)
MONTHS = {
    "janvier": 1, "janv": 1, "jan": 1, "fevrier": 2, "fevr": 2, "fev": 2, "mars": 3, "avril": 4, "avr": 4,
    "mai": 5, "juin": 6, "juillet": 7, "juil": 7, "aout": 8, "septembre": 9, "sept": 9, "sep": 9,
    "octobre": 10, "oct": 10, "novembre": 11, "nov": 11, "decembre": 12, "dec": 12,
}


def weekday_short(i: int) -> str:
    """Jour abrégé (0 = lundi) dans la langue courante."""
    return [
        pgettext("session : jour abrégé", "lun."), pgettext("session : jour abrégé", "mar."),
        pgettext("session : jour abrégé", "mer."), pgettext("session : jour abrégé", "jeu."),
        pgettext("session : jour abrégé", "ven."), pgettext("session : jour abrégé", "sam."),
        pgettext("session : jour abrégé", "dim."),
    ][i]


def month_short(m: int) -> str:
    """Mois abrégé (1 = janvier) dans la langue courante."""
    return [
        pgettext("session : mois abrégé", "janv."), pgettext("session : mois abrégé", "févr."),
        pgettext("session : mois abrégé", "mars"), pgettext("session : mois abrégé", "avr."),
        pgettext("session : mois abrégé", "mai"), pgettext("session : mois abrégé", "juin"),
        pgettext("session : mois abrégé", "juil."), pgettext("session : mois abrégé", "août"),
        pgettext("session : mois abrégé", "sept."), pgettext("session : mois abrégé", "oct."),
        pgettext("session : mois abrégé", "nov."), pgettext("session : mois abrégé", "déc."),
    ][m - 1]

EVENING_DEFAULT = time(21, 0)
MAX_AHEAD = timedelta(days=366)
#: une date sans année passée depuis moins longtemps que ceci est refusée (sinon : l'an prochain)
RECENT_PAST = timedelta(days=31)


class DateError(ValueError):
    """Date non comprise ou refusée ; message en français prêt à afficher."""


@dataclass(frozen=True)
class When:
    start: datetime          # UTC aware
    weekly: bool = False     # « tous les vendredis … »

    @property
    def weekday(self) -> int:
        return self.start.weekday()


# --- outils ------------------------------------------------------------------------------------------
def normalize(text: str) -> str:
    s = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    s = s.lower().replace("’", "'").replace(" ", " ")
    s = re.sub(r"[,;!?]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def as_tz(tz: ZoneInfo | str) -> ZoneInfo:
    return ZoneInfo(tz) if isinstance(tz, str) else tz


def local_to_utc(d: date, t: time, tz: ZoneInfo | str) -> datetime:
    """Date + heure locales → UTC (heure inexistante : +1 h ; ambiguë : 1re occurrence)."""
    return datetime.combine(d, t).replace(tzinfo=as_tz(tz), fold=0).astimezone(UTC)


def format_local(dt: datetime | None, tz: ZoneInfo | str, empty: str = "—") -> str:
    """UTC → « sam. 5 déc. à 21:00 »."""
    if dt is None:
        return empty
    loc = dt.astimezone(as_tz(tz))
    return _("%(wd)s %(day)s %(month)s à %(time)s", wd=weekday_short(loc.weekday()), day=loc.day,
             month=month_short(loc.month), time=f"{loc:%H:%M}")


_UNIT_RE = re.compile(r"(\d+)\s*(semaines?|sem|jours?|j|heures?|hrs?|h|minutes?|mins?|mn|m)?(?![a-z])")


def parse_duration(text: str, *, default_unit: str = "min") -> timedelta:
    """« 2h », « 1h30 », « 90 », « 90 min », « une heure », « demi-heure », « 2 jours » → timedelta."""
    s = normalize(text)
    s = re.sub(r"\bune? demi[- ]heure\b|\bdemi[- ]heure\b", "30 min", s)
    s = re.sub(r"\bune?\b", "1", s)
    s = s.replace(" et ", " ")
    if not s or not re.search(r"\d", s):
        raise DateError(_("Durée non comprise (ex. 2h, 1h30, 45 min)."))
    total = timedelta()
    pos = 0
    last_unit = None
    for m in _UNIT_RE.finditer(s):
        if s[pos:m.start()].strip():
            raise DateError(_("Durée non comprise (ex. 2h, 1h30, 45 min)."))
        pos = m.end()
        n, unit = int(m.group(1)), (m.group(2) or "")
        if not unit:
            unit = "m" if last_unit == "h" else default_unit
        if unit.startswith("se"):
            u = "w"
        else:
            u = unit[0]
        delta = {"w": timedelta(weeks=n), "j": timedelta(days=n), "h": timedelta(hours=n),
                 "m": timedelta(minutes=n)}.get(u)
        if delta is None:
            raise DateError(_("Durée non comprise (ex. 2h, 1h30, 45 min)."))
        total += delta
        last_unit = u
    if s[pos:].strip():
        raise DateError(_("Durée non comprise (ex. 2h, 1h30, 45 min)."))
    return total


_TIME_RE = re.compile(r"(?<![\d/.\-])(\d{1,2})\s*(?:heures?|h|:)\s*(\d{2})?(?![\d/])")
_DATE_NUM_RE = re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})(?:[/.\-](\d{2,4}))?\b")
_DATE_TXT_RE = re.compile(r"\b(\d{1,2})(?:er)?\s+(" + "|".join(sorted(MONTHS, key=len, reverse=True))
                          + r")\.?(?:\s+(\d{4}))?\b")
_FILLERS = {"a", "le", "la", "vers", "de", "du", "pour", "l'", "prochain", "prochaine", "soir", "matin", "aprem",
            "apres-midi", "midi", "ce", "cet", "cette", "aujourd'hui", "aujourdhui", "demain", "apres-demain",
            "apres", "heure", "heures"}


def _weekday_index(word: str) -> int | None:
    w = word.rstrip("s") if word not in ("mardis",) else "mardi"
    if w in WEEKDAYS:
        return WEEKDAYS.index(w)
    return None


def _check_range(dt: datetime, now: datetime) -> datetime:
    if dt <= now:
        raise DateError(_("Cette date est déjà passée : choisis un moment à venir."))
    if dt - now > MAX_AHEAD:
        raise DateError(_("Date trop lointaine : une session se planifie au plus un an à l'avance."))
    return dt


def parse_when(text: str, now: datetime, tz: ZoneInfo | str = "Europe/Paris") -> When:
    """Analyse une date FR. ``now`` est un datetime aware (UTC conseillé). Lève DateError."""
    tz = as_tz(tz)
    now = now.astimezone(UTC)
    raw = str(text or "").strip()
    s = normalize(raw)
    if not s:
        raise DateError(_("Indique une date, par exemple « samedi 21h » ou « dans 2h »."))

    # 1) ISO / datetime-local
    if re.match(r"^\d{4}-\d{2}-\d{2}", s):
        try:
            dt = datetime.fromisoformat(s.replace(" ", "T").upper().replace("Z", "+00:00"))
        except ValueError as exc:
            raise DateError(_("Date non comprise.")) from exc
        if dt.tzinfo is None:
            dt = local_to_utc(dt.date(), dt.time().replace(second=0, microsecond=0), tz)
        return When(_check_range(dt.astimezone(UTC), now))

    # 2) relatif : « dans 2h »
    m = re.fullmatch(r"dans (.+)", s)  # i18n: ok
    if m:
        delta = parse_duration(m.group(1), default_unit="min")
        if delta < timedelta(minutes=1):
            raise DateError(_("Durée trop courte : au moins une minute."))
        dt = (now + delta).replace(second=0, microsecond=0)
        if dt <= now:
            dt += timedelta(minutes=1)
        return When(_check_range(dt, now))

    # 3) récurrence hebdomadaire
    weekly = False
    m = re.match(r"^(?:tous les|toutes les|chaque) (\w+)\b(.*)$", s)  # i18n: ok
    if m:
        wd = _weekday_index(m.group(1))
        if wd is None:
            raise DateError(_("Récurrence non comprise : écris par exemple « tous les vendredis 21h »."))
        weekly = True
        s = f"{WEEKDAYS[wd]} {m.group(2)}".strip()

    words_all = s.split()
    evening = "soir" in words_all
    # 4) heure
    t: time | None = None
    tm = _TIME_RE.search(s)
    if tm:
        hour, minute = int(tm.group(1)), int(tm.group(2) or 0)
        if hour > 23 or minute > 59:
            raise DateError(_("Heure invalide."))
        if evening and hour < 12:
            hour += 12
        t = time(hour, minute)
        s = (s[:tm.start()] + " " + s[tm.end():]).strip()
    elif re.search(r"\bmidi\b", s) and "apres-midi" not in s:
        t = time(12, 0)
    elif evening:
        t = EVENING_DEFAULT

    today = now.astimezone(tz).date()
    day: date | None = None
    explicit_year = False
    rule = "fixed"  # fixed | bare | weekday

    # 5) jour
    dm = _DATE_NUM_RE.search(s)
    dtm = _DATE_TXT_RE.search(s)
    if dm or dtm:
        if dm:
            d, mo, y = int(dm.group(1)), int(dm.group(2)), dm.group(3)
            s = (s[:dm.start()] + " " + s[dm.end():]).strip()
        else:
            d, mo, y = int(dtm.group(1)), MONTHS[dtm.group(2)], dtm.group(3)
            s = (s[:dtm.start()] + " " + s[dtm.end():]).strip()
        year = today.year
        if y:
            explicit_year = True
            year = int(y) + (2000 if len(y) == 2 else 0)
        try:
            day = date(year, mo, d)
        except ValueError as exc:
            raise DateError(_("Date invalide (jour ou mois inexistant).")) from exc
    words = s.replace("apres demain", "apres-demain").replace("cet apres-midi", "aprem").split()  # i18n: ok
    wd_words = [w for w in words if _weekday_index(w) is not None]
    if day is None:
        if "apres-demain" in words:
            day = today + timedelta(days=2)
        elif "demain" in words:
            day = today + timedelta(days=1)
        elif wd_words:
            wd = _weekday_index(wd_words[0])
            ahead = (wd - today.weekday()) % 7
            if ahead == 0 and "prochain" in words:
                ahead = 7
            day = today + timedelta(days=ahead)
            rule = "weekday"
        elif any(w in words for w in ("aujourd'hui", "aujourdhui", "ce", "cet", "cette", "aprem")):
            day = today
        else:
            day = today
            rule = "bare"
    elif wd_words and _weekday_index(wd_words[0]) != day.weekday():
        date_text, day_text = f"{day:%d/%m/%Y}", wd_words[0].rstrip("s")
        raise DateError(_("Le %(date)s n'est pas un %(day)s.", date=date_text, day=day_text))

    leftovers = [w for w in words if w not in _FILLERS and _weekday_index(w) is None]
    if leftovers:
        raise DateError(_("Date non comprise (« %(raw)s »). Exemples : « ce soir 21h », « samedi 21h », "
                          "« 05/12 21h », « dans 2h », « tous les vendredis 21h ».", raw=raw))
    if t is None:
        raise DateError(_("Précise l'heure, par exemple « samedi 21h »."))

    dt = local_to_utc(day, t, tz)
    if dt <= now:
        if rule == "bare":
            dt = local_to_utc(day + timedelta(days=1), t, tz)
        elif rule == "weekday":
            dt = local_to_utc(day + timedelta(days=7), t, tz)
        elif (dm or dtm) and not explicit_year and now - dt >= RECENT_PAST:
            dt = local_to_utc(day.replace(year=day.year + 1), t, tz)
    return When(_check_range(dt, now), weekly)


def next_weekly(start: datetime, tz: ZoneInfo | str, after: datetime) -> datetime:
    """Prochaine occurrence hebdomadaire (même heure locale, changement d'heure compris) strictement après ``after``."""
    tz = as_tz(tz)
    loc = start.astimezone(tz)
    d, t = loc.date(), loc.time().replace(tzinfo=None)
    dt = local_to_utc(d + timedelta(days=7), t, tz)
    while dt <= after:
        d += timedelta(days=7)
        dt = local_to_utc(d + timedelta(days=7), t, tz)
    return dt


def describe_recurrence(start: datetime, tz: ZoneInfo | str) -> str:
    loc = start.astimezone(as_tz(tz))
    time_text = f"{loc:%H:%M}"
    return [
        _("tous les lundis à %(time)s", time=time_text), _("tous les mardis à %(time)s", time=time_text),
        _("tous les mercredis à %(time)s", time=time_text), _("tous les jeudis à %(time)s", time=time_text),
        _("tous les vendredis à %(time)s", time=time_text), _("tous les samedis à %(time)s", time=time_text),
        _("tous les dimanches à %(time)s", time=time_text),
    ][loc.weekday()]


def format_minutes(minutes: int) -> str:
    """135 → « 2 h 15 »."""
    minutes = int(minutes or 0)
    h, m = divmod(minutes, 60)
    if not h:
        return f"{m} min"
    return f"{h} h" + (f" {m:02d}" if m else "")
