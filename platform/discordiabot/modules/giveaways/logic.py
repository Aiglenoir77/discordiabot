"""Logique pure du module giveaways (aucun appel Discord ni base) : tirage, éligibilité, textes, dates."""
from __future__ import annotations

import json
import random
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from discordiabot.i18n import _, lazy_gettext, ngettext
from discordiabot.modules.moderation.logic import DurationError, parse_duration

UTC = timezone.utc

MAX_WINNERS = 50
MAX_DURATION_SECONDS = 60 * 86400   # 60 jours
MIN_DURATION_SECONDS = 60
MAX_PRIZE = 200
MAX_DESCRIPTION = 2000

STATUS_LABELS = {"running": lazy_gettext("En cours"), "ended": lazy_gettext("Terminé"),
                 "cancelled": lazy_gettext("Annulé")}

__all__ = [
    "DurationError", "pick_winners", "check_eligibility", "entry_weight", "parse_end", "to_iso", "parse_utc",
    "unix", "conditions_lines", "winners_text", "announce_text", "load_ids", "validate_form",
]


# --- dates ----------------------------------------------------------------------------------------
def to_iso(dt: datetime) -> str:
    """ISO UTC à décalage fixe (+00:00) : l'ordre lexical = l'ordre chronologique."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).replace(microsecond=0).isoformat()


def parse_utc(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def unix(value: Any) -> int:
    dt = parse_utc(value)
    return int(dt.timestamp()) if dt else 0


def parse_end(duration: str | None, local_dt: str | None, now: datetime, tz_name: str,
              max_seconds: int = MAX_DURATION_SECONDS) -> datetime:
    """Fin du giveaway : durée (« 1h30m ») prioritaire, sinon date/heure locale (« 2026-12-24T18:00 »).

    Lève DurationError (message en français) si rien d'exploitable, passé ou trop lointain."""
    duration = (duration or "").strip()
    local_dt = (local_dt or "").strip()
    if duration:
        seconds = parse_duration(duration, max_seconds)
        if seconds < MIN_DURATION_SECONDS:
            raise DurationError(_("Durée trop courte : minimum 1 minute."))
        return now + timedelta(seconds=seconds)
    if local_dt:
        try:
            dt = datetime.fromisoformat(local_dt)
        except ValueError:
            raise DurationError(_("Date de fin invalide : « %(value)s ».", value=local_dt)) from None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo(tz_name))
        dt = dt.astimezone(UTC)
        if dt <= now + timedelta(seconds=MIN_DURATION_SECONDS - 1):
            raise DurationError(_("La date de fin doit être dans le futur (au moins 1 minute)."))
        if dt - now > timedelta(seconds=max_seconds):
            raise DurationError(_("Date de fin trop lointaine : maximum %(days)s jours.", days=max_seconds // 86400))
        return dt
    raise DurationError(_("Indique une durée (ex. 1h30m, 2d) ou une date de fin."))


# --- tirage ---------------------------------------------------------------------------------------
def pick_winners(entries: Iterable[tuple[Any, float]], count: int,
                 rng: random.Random | None = None, exclude: Iterable[Any] = ()) -> list[Any]:
    """Tirage pondéré sans remise : ``entries`` = [(user_id, poids)], poids ≥ 1 conseillé.

    Chaque participant gagne au plus une fois ; si ``count`` dépasse le nombre de participants,
    tout le monde gagne (dans un ordre aléatoire). ``exclude`` : identifiants déjà gagnants (relance)."""
    rng = rng or random.SystemRandom()
    excluded = set(exclude)
    pool: dict[Any, float] = {}
    for user_id, weight in entries:
        if user_id in excluded or user_id in pool:
            continue
        w = float(weight or 0)
        if w > 0:
            pool[user_id] = w
    # ordre déterministe pour une rng donnée
    candidates = sorted(pool.items(), key=lambda kv: str(kv[0]))
    winners: list[Any] = []
    for _n in range(max(0, min(count, len(candidates)))):
        total = sum(w for _uid, w in candidates)
        r = rng.random() * total
        acc = 0.0
        idx = len(candidates) - 1
        for i, (_uid, w) in enumerate(candidates):
            acc += w
            if r < acc:
                idx = i
                break
        winners.append(candidates.pop(idx)[0])
    return winners


def entry_weight(member_role_ids: Iterable[Any], bonus_role_ids: Iterable[Any]) -> int:
    """1 entrée + 1 par rôle bonus détenu (ex. booster → 2 entrées)."""
    have = {str(r) for r in member_role_ids}
    return 1 + sum(1 for r in dict.fromkeys(str(b) for b in bonus_role_ids if str(b)) if r in have)


def check_eligibility(
    *,
    member_role_ids: Iterable[Any],
    required_role_id: Any = None,
    required_role_name: str | None = None,
    min_level: int = 0,
    member_level: int | None = None,
    min_account_age_days: int = 0,
    account_created_at: datetime | None = None,
    now: datetime | None = None,
) -> tuple[bool, str]:
    """(éligible, raison en français). ``member_level`` None = module Niveaux absent : condition ignorée."""
    if required_role_id and str(required_role_id) not in {str(r) for r in member_role_ids}:
        name = f"**{required_role_name}**" if required_role_name else f"<@&{required_role_id}>"
        return False, _("🔒 Il te faut le rôle %(role)s pour participer à ce giveaway.", role=name)
    if min_level and member_level is not None and member_level < min_level:
        return False, _("📈 Il faut être au moins niveau **%(min)s** pour participer "
                        "(tu es niveau %(level)s). Continue à discuter sur le serveur !",
                        min=min_level, level=member_level)
    if min_account_age_days and account_created_at is not None:
        now = now or datetime.now(UTC)
        created = account_created_at if account_created_at.tzinfo else account_created_at.replace(tzinfo=UTC)
        age_days = (now - created).total_seconds() / 86400
        if age_days < min_account_age_days:
            return False, _("⏳ Ton compte Discord doit avoir au moins **%(min)s** pour participer "
                            "(il a %(age)s).",
                            min=ngettext("%(n)s jour", "%(n)s jours", min_account_age_days),
                            age=ngettext("%(n)s jour", "%(n)s jours", int(age_days)))
    return True, ""


# --- textes ---------------------------------------------------------------------------------------
def load_ids(value: Any) -> list[str]:
    """Liste JSON (ou liste Python) d'identifiants → liste de chaînes numériques."""
    if isinstance(value, str):
        try:
            value = json.loads(value or "[]")
        except ValueError:
            return []
    if not isinstance(value, (list, tuple)):
        return []
    return [str(v) for v in value if str(v).isdigit()]


def conditions_lines(gw: dict[str, Any], levels_available: bool = True) -> list[str]:
    lines = []
    if gw.get("required_role_id"):
        lines.append(_("🔒 Rôle requis : <@&%(id)s>", id=gw["required_role_id"]))
    if int(gw.get("min_level") or 0) and levels_available:
        lines.append(_("📈 Niveau minimum : %(n)s", n=int(gw["min_level"])))
    if int(gw.get("min_account_age_days") or 0):
        n = int(gw["min_account_age_days"])
        lines.append(ngettext("⏳ Compte de plus de %(n)s jour", "⏳ Compte de plus de %(n)s jours", n))
    for rid in load_ids(gw.get("bonus_role_ids")):
        lines.append(_("✨ Bonus : <@&%(id)s> = +1 entrée", id=rid))
    return lines


def winners_text(winner_ids: Sequence[Any]) -> str:
    return ", ".join(f"<@{w}>" for w in winner_ids) if winner_ids else _("Aucun gagnant")


def announce_text(prize: str, winner_ids: Sequence[Any], *, reroll: bool = False) -> str:
    if not winner_ids:
        if reroll:
            return _("😕 Plus aucun participant disponible pour relancer le tirage de **%(prize)s**.", prize=prize)
        return _("😕 Le giveaway **%(prize)s** est terminé, mais personne n'a participé : "
                 "aucun gagnant cette fois-ci.", prize=prize)
    plural = len(winner_ids) > 1
    mentions = winners_text(winner_ids)
    if reroll:
        if plural:
            return _("🔁 Nouveau tirage pour **%(prize)s** ! Félicitations %(mentions)s, vous êtes les nouveaux gagnants ! 🎉",
                     prize=prize, mentions=mentions)
        return _("🔁 Nouveau tirage pour **%(prize)s** ! Félicitations %(mentions)s, tu es le nouveau gagnant ! 🎉",
                 prize=prize, mentions=mentions)
    if plural:
        return _("🎉 Félicitations %(mentions)s ! Vous remportez **%(prize)s** !", prize=prize, mentions=mentions)
    return _("🎉 Félicitations %(mentions)s ! Tu remportes **%(prize)s** !", prize=prize, mentions=mentions)


def validate_form(form: Any) -> tuple[dict[str, Any], list[str]]:
    """Champs du formulaire web (hors fin) → (données, erreurs)."""
    errors: list[str] = []
    prize = str(form.get("prize") or "").strip()
    description = str(form.get("description") or "").strip()
    if not prize:
        errors.append(_("Le prix est obligatoire."))
    elif len(prize) > MAX_PRIZE:
        errors.append(_("Le prix dépasse %(max)s caractères.", max=MAX_PRIZE))
    if len(description) > MAX_DESCRIPTION:
        errors.append(_("La description dépasse %(max)s caractères.", max=MAX_DESCRIPTION))

    def as_int(key: str, default: int, lo: int, hi: int, label: str) -> int:
        raw = str(form.get(key) or "").strip()
        if not raw:
            return default
        try:
            v = int(raw)
        except ValueError:
            errors.append(_("%(label)s : nombre invalide.", label=label))
            return default
        if not lo <= v <= hi:
            errors.append(_("%(label)s : doit être compris entre %(lo)s et %(hi)s.", label=label, lo=lo, hi=hi))
        return v

    winners = as_int("winners_count", 1, 1, MAX_WINNERS, _("Nombre de gagnants"))
    min_level = as_int("min_level", 0, 0, 1000, _("Niveau minimum"))
    min_age = as_int("min_account_age_days", 0, 0, 3650, _("Âge minimum du compte"))
    channel_id = str(form.get("channel_id") or "").strip()
    if not channel_id.isdigit():
        errors.append(_("Choisis un salon."))
    required = str(form.get("required_role_id") or "").strip()
    if required and not required.isdigit():
        errors.append(_("Rôle requis invalide."))
    getlist = getattr(form, "getlist", None)
    bonus_raw = getlist("bonus_role_ids") if getlist else form.get("bonus_role_ids") or []
    if isinstance(bonus_raw, str):
        bonus_raw = bonus_raw.replace(",", " ").split()
    bonus = [str(b).strip() for b in bonus_raw if str(b).strip().isdigit()]
    data = {
        "prize": prize, "description": description, "winners_count": winners, "channel_id": channel_id,
        "required_role_id": required, "min_level": min_level, "min_account_age_days": min_age,
        "bonus_role_ids": list(dict.fromkeys(bonus)),
    }
    return data, errors
