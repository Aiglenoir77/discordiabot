"""Logique pure des sessions de jeu : inscriptions, liste d'attente, échéances de la boucle, validation."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping

from discordiabot.i18n import _, lazy_gettext, ngettext

from .dates import DateError, parse_duration

UTC = timezone.utc

STATUSES = {"planned": lazy_gettext("Prévue"), "live": lazy_gettext("En cours"), "done": lazy_gettext("Terminée"),
            "cancelled": lazy_gettext("Annulée")}
RSVP_LABELS = {"going": lazy_gettext("Inscrit"), "maybe": lazy_gettext("Peut-être"),
               "declined": lazy_gettext("Ne vient pas"), "waitlist": lazy_gettext("Liste d'attente")}
MIN_SLOTS, MAX_SLOTS = 2, 50
MIN_DURATION, MAX_DURATION = 15, 12 * 60
DEFAULT_DURATION = 120
REMINDER_CHOICES = (60, 15)
#: au-delà de ce retard (bot hors ligne à l'heure prévue), la session démarre sans vocal ni mentions
LATE_START = timedelta(minutes=30)
#: un vocal jamais rejoint est considéré vide (fin de session) après ce délai
VOICE_GRACE = timedelta(minutes=20)

DEFAULT_GAMES: list[tuple[str, str]] = [  # i18n: ok (noms de jeux)
    ("Valorant", "#FF4655"), ("League of Legends", "#C89B3C"), ("Fortnite", "#00B4F0"),
    ("Call of Duty", "#4C7A34"), ("Rocket League", "#0C6FEA"), ("Minecraft", "#62B47A"),
    ("Apex Legends", "#DA292A"), ("Counter-Strike 2", "#F5A623"), ("Overwatch 2", "#F99E1A"),
    ("EA FC", "#2BD574"), ("GTA Online", "#57A64A"), ("Helldivers 2", "#FFE100"),
]

_COLOR_RE = re.compile(r"^#?[0-9a-fA-F]{6}$")
_URL_RE = re.compile(r"^https?://\S+$")


# --- dates ------------------------------------------------------------------------------------------
def parse_utc(value: Any) -> datetime | None:
    if not value:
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


def ts_iso(dt: datetime) -> str:
    """Horodatage d'inscription (microsecondes : ordre stable de la liste d'attente)."""
    return dt.astimezone(UTC).isoformat(timespec="microseconds")


def unix(value: Any) -> int:
    dt = parse_utc(value)
    return int(dt.timestamp()) if dt else 0


def load_list(value: Any) -> list:
    if isinstance(value, list):
        return value
    try:
        out = json.loads(value or "[]")
    except (TypeError, ValueError):
        return []
    return out if isinstance(out, list) else []


# --- inscriptions -----------------------------------------------------------------------------------
@dataclass
class RsvpResult:
    status: str | None                     # statut final de l'utilisateur (None = refus)
    message: str
    changes: dict[str, tuple[str, str]] = field(default_factory=dict)  # user_id -> (status, ts)
    promoted: list[str] = field(default_factory=list)
    changed: bool = False


def counts(parts: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    out = {k: 0 for k in RSVP_LABELS}
    for p in parts:
        if p["status"] in out:
            out[p["status"]] += 1
    return out


def ordered(parts: Iterable[Mapping[str, Any]], status: str) -> list[str]:
    return [str(p["user_id"]) for p in sorted((p for p in parts if p["status"] == status),
                                               key=lambda p: (str(p["ts"]), str(p["user_id"])))]


def promotions(parts: Iterable[Mapping[str, Any]], slots: int) -> list[str]:
    """Membres de la liste d'attente à promouvoir (premiers arrivés) selon les places libres."""
    parts = list(parts)
    free = int(slots) - counts(parts)["going"]
    return ordered(parts, "waitlist")[:max(0, free)]


def apply_rsvp(parts: list[Mapping[str, Any]], user_id: Any, choice: str, slots: int, now: datetime,
               locked: bool = False) -> RsvpResult:
    """Calcule l'effet d'un clic (going | maybe | declined) sans rien écrire."""
    uid = str(user_id)
    state = {str(p["user_id"]): (p["status"], str(p["ts"])) for p in parts}
    current = state.get(uid, (None, ""))[0]
    stamp = ts_iso(now)

    if choice == "going":
        if current == "going":
            return RsvpResult("going", _("Tu es déjà inscrit à cette session."))
        if current == "waitlist":
            return RsvpResult("waitlist", _("Tu es déjà sur la liste d'attente : tu seras prévenu si une place se libère."))
        if locked:
            return RsvpResult(None, _("🔒 Les inscriptions sont fermées pour cette session."))
        going = sum(1 for st, _ts in state.values() if st == "going")
        if going < int(slots):
            return RsvpResult("going", _("✅ Inscription confirmée, à tout à l'heure."),
                              {uid: ("going", stamp)}, changed=True)
        return RsvpResult("waitlist", _("⏳ C'est complet : tu es sur la liste d'attente. Tu passeras inscrit "
                                 "automatiquement (en MP) si une place se libère."), {uid: ("waitlist", stamp)}, changed=True)

    if choice not in ("maybe", "declined"):
        return RsvpResult(None, _("Choix inconnu."))
    if choice == current:
        msg = _("Tu es déjà noté « peut-être ».") if choice == "maybe" else _("C'est noté : tu ne viens pas.")
        return RsvpResult(choice, msg)
    if choice == "maybe" and locked and current is None:
        return RsvpResult(None, _("🔒 Les inscriptions sont fermées pour cette session."))
    changes = {uid: (choice, stamp)}
    state[uid] = (choice, stamp)
    promoted: list[str] = []
    if current == "going":
        rows = [{"user_id": k, "status": v[0], "ts": v[1]} for k, v in state.items()]
        promoted = promotions(rows, slots)
        for p in promoted:
            changes[p] = ("going", state[p][1])
    msg = _("❔ Noté : peut-être.") if choice == "maybe" else _("❌ Noté : tu ne viens pas.")
    if current == "going":
        msg += " " + _("Ta place est libérée.")
    return RsvpResult(choice, msg, changes, promoted, changed=True)


# --- boucle -----------------------------------------------------------------------------------------
@dataclass
class Action:
    kind: str                       # remind | start | late_start | expire | finish
    minutes: int = 0                # rappel : délai annoncé
    mark: list[int] = field(default_factory=list)  # rappels à marquer comme envoyés


def plan_action(s: Mapping[str, Any], now: datetime, reminders: Iterable[int]) -> Action | None:
    """Ce que la boucle doit faire pour cette session maintenant (au plus une action par passage)."""
    start = parse_utc(s.get("starts_at_utc"))
    if start is None:
        return None
    end = start + timedelta(minutes=int(s.get("duration_min") or DEFAULT_DURATION))
    status = s.get("status")
    if status == "planned":
        if now >= end:
            return Action("expire")
        if now >= start:
            return Action("late_start" if now - start > LATE_START else "start")
        sent = {int(x) for x in load_list(s.get("reminders_sent"))}
        due = [m for m in sorted({int(r) for r in reminders}) if m not in sent and now >= start - timedelta(minutes=m)]
        if due:
            return Action("remind", minutes=min(due), mark=due)
        return None
    if status == "live" and now >= end:
        return Action("finish")
    return None


def voice_finished(has_humans: bool, voice_used: bool, start: datetime | None, now: datetime) -> bool:
    """Session en cours : le vocal créé est-il « vidé » (fin anticipée) ?"""
    if has_humans:
        return False
    if voice_used:
        return True
    return start is not None and now >= start + VOICE_GRACE


# --- textes -----------------------------------------------------------------------------------------
def voice_name(game: str, organizer: str | None) -> str:
    name = "🎮│" + (game or _("Session")).strip()
    if organizer:
        name += f" · {organizer.strip()}"
    return name[:100]


def thread_name(game: str, start_label: str) -> str:
    return f"🎮 {game} · {start_label}"[:100]


def places_text(going: int, slots: int) -> str:
    left = max(0, int(slots) - going)
    if left == 0:
        return _("%(going)s/%(slots)s · complet", going=going, slots=slots)
    return ngettext("%(going)s/%(slots)s · %(left)s place libre", "%(going)s/%(slots)s · %(left)s places libres",
                    left, going=going, slots=slots, left=left)


def mention_list(ids: list[str], limit: int = 1000) -> str:
    text = ""
    for i, uid in enumerate(ids):
        piece = f"<@{uid}>"
        if len(text) + len(piece) + 30 > limit:
            text += "\n" + _("… et %(n)s autre(s)", n=len(ids) - i)
            break
        text += ("\n" if text else "") + piece
    return text


def normalize_color(value: Any, default: str = "#6B97FF") -> str:
    v = str(value or "").strip()
    if not _COLOR_RE.match(v):
        return default
    return ("#" + v.lstrip("#")).upper()


def color_int(value: Any, default: int = 0x6B97FF) -> int:
    v = str(value or "").strip().lstrip("#")
    try:
        return int(v, 16) if _COLOR_RE.match(v) else default
    except ValueError:
        return default


# --- validation -------------------------------------------------------------------------------------
def parse_duration_minutes(value: Any, default: int = DEFAULT_DURATION) -> int:
    """« 2h », « 1h30 », « 90 » → minutes (15 min – 12 h). Lève DateError."""
    text = str(value or "").strip()
    if not text:
        return default
    minutes = int(parse_duration(text, default_unit="min").total_seconds() // 60)
    if not MIN_DURATION <= minutes <= MAX_DURATION:
        raise DateError(_("Durée estimée entre 15 min et 12 h."))
    return minutes


def validate_session(data: Mapping[str, Any]) -> list[str]:
    errors = []
    game = str(data.get("game") or "").strip()
    if not game:
        errors.append(_("Indique le jeu."))
    elif len(game) > 80:
        errors.append(_("Nom du jeu trop long (80 caractères maximum)."))
    try:
        slots = int(data.get("slots") or 0)
    except (TypeError, ValueError):
        slots = 0
    if not MIN_SLOTS <= slots <= MAX_SLOTS:
        errors.append(_("Nombre de places entre %(min)s et %(max)s.", min=MIN_SLOTS, max=MAX_SLOTS))
    if len(str(data.get("description") or "")) > 1000:
        errors.append(_("Description trop longue (1000 caractères maximum)."))
    for key in ("channel_id", "role_id"):
        v = str(data.get(key) or "").strip()
        if v and not v.isdigit():
            errors.append(_("Salon invalide.") if key == "channel_id" else _("Rôle invalide."))
    return errors


def validate_game(name: Any, color: Any, image: Any) -> tuple[dict[str, str], list[str]]:
    errors = []
    name = str(name or "").strip()
    image = str(image or "").strip()
    if not name:
        errors.append(_("Nom du jeu manquant."))
    elif len(name) > 80:
        errors.append(_("Nom du jeu trop long (80 caractères maximum)."))
    if image and not _URL_RE.match(image):
        errors.append(_("La vignette doit être une adresse http(s)."))
    if color and not _COLOR_RE.match(str(color).strip()):
        errors.append(_("Couleur invalide (format #RRGGBB)."))
    return {"name": name, "color": normalize_color(color), "image_url": image}, errors
