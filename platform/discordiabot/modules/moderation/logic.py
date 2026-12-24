"""Logique métier pure du module Modération (aucune dépendance à Discord ni à la base)."""
from __future__ import annotations

import re
from typing import Any, Iterable

from discordiabot.i18n import _, lazy_gettext

#: Durée maximale d'une exclusion temporaire imposée par Discord.
MAX_TIMEOUT_SECONDS = 28 * 24 * 3600
#: Mode lent maximal autorisé par Discord (6 h).
MAX_SLOWMODE_SECONDS = 6 * 3600

ACTION_LABELS: dict[str, Any] = {
    "warn": lazy_gettext("Avertissement"),
    "timeout": lazy_gettext("Exclusion temporaire"),
    "untimeout": lazy_gettext("Fin d'exclusion"),
    "kick": lazy_gettext("Expulsion"),
    "ban": lazy_gettext("Bannissement"),
    "unban": lazy_gettext("Débannissement"),
    "clear": lazy_gettext("Nettoyage de messages"),
    "slowmode": lazy_gettext("Mode lent"),
    "note": lazy_gettext("Note"),
}
SOURCE_LABELS: dict[str, Any] = {"discord": "Discord", "web": "Web", "auto": lazy_gettext("Automatique")}

#: Actions possibles pour un palier de sanction automatique, de la moins à la plus sévère.
ESCALATION_ACTIONS = ("timeout", "kick", "ban")

DEFAULT_ESCALATION: list[dict[str, Any]] = [
    {"warns": 3, "action": "timeout", "duration": "1h"},
    {"warns": 5, "action": "kick", "duration": ""},
]

DEFAULT_DM_TEMPLATE = lazy_gettext(
    "Tu as reçu une sanction sur **{server}** : **{action}**.\n"
    "Durée : {duration}\n"
    "Raison : {reason}"
)


class DurationError(ValueError):
    """Durée illisible ou hors limites (message prêt à afficher)."""


_UNITS: dict[str, int] = {}
for _names, _secs in (
    (("s", "sec", "seconde", "secondes"), 1),
    (("m", "min", "mn", "minute", "minutes"), 60),
    (("h", "heure", "heures"), 3600),
    (("d", "j", "jour", "jours"), 86400),
    (("w", "sem", "semaine", "semaines"), 7 * 86400),
):
    for _n in _names:
        _UNITS[_n] = _secs

_TOKEN = re.compile(r"(\d+)([a-z]+)")


def _examples() -> str:
    return _("Exemples : 10m, 2h, 1d, 1w, 1h30m.")


def parse_duration(text: str | None, max_seconds: int | None = MAX_TIMEOUT_SECONDS) -> int:
    """« 1h30m » → 5400. Un nombre seul est compris en minutes. Lève DurationError sinon."""
    raw = (text or "").strip().lower()
    if not raw:
        raise DurationError(_("Durée vide. %(examples)s", examples=_examples()))
    compact = re.sub(r"\s+", "", raw)
    if compact.isdigit():
        total = int(compact) * 60
    else:
        tokens = _TOKEN.findall(compact)
        if not tokens or "".join(n + u for n, u in tokens) != compact:
            raise DurationError(_("Durée invalide : « %(text)s ». %(examples)s", text=text.strip(), examples=_examples()))
        total = 0
        for number, unit in tokens:
            if unit not in _UNITS:
                raise DurationError(_("Unité inconnue : « %(unit)s ». %(examples)s", unit=unit, examples=_examples()))
            total += int(number) * _UNITS[unit]
    if total <= 0:
        raise DurationError(_("La durée doit être supérieure à zéro."))
    if max_seconds is not None and total > max_seconds:
        raise DurationError(_("Durée trop longue : maximum %(max)s.", max=format_duration(max_seconds)))
    return total


def format_duration(seconds: int | float | None) -> str:
    """5400 → « 1 h 30 min » ; 0 ou None → « — »."""
    if not seconds or seconds <= 0:
        return "—"
    s = int(seconds)
    parts = []
    for size, unit in ((86400, "j"), (3600, "h"), (60, "min"), (1, "s")):
        n, s = divmod(s, size)
        if n:
            parts.append(_unit_label(unit, n))
    return " ".join(parts)


def _unit_label(unit: str, n: int) -> str:
    if unit == "j":
        return _("%(n)s j", n=n)
    if unit == "h":
        return _("%(n)s h", n=n)
    if unit == "min":
        return _("%(n)s min", n=n)
    return _("%(n)s s", n=n)


def check_target(
    *,
    actor_id: int,
    target_id: int,
    owner_id: int | None,
    target_is_bot: bool = False,
    actor_top: int | None = None,
    target_top: int | None = None,
    bot_top: int | None = None,
) -> str | None:
    """Renvoie un message d'erreur si l'action est interdite, None sinon.

    ``*_top`` = position du rôle le plus haut (None si la cible n'est pas membre du serveur).
    Le propriétaire du serveur n'est pas soumis à la hiérarchie des rôles côté modérateur ;
    le bot, lui, l'est toujours.
    """
    if target_id == actor_id:
        return _("Tu ne peux pas te sanctionner toi-même.")
    if owner_id is not None and target_id == owner_id:
        return _("Impossible d'agir sur le propriétaire du serveur.")
    if target_is_bot:
        return _("Impossible d'agir sur un bot.")
    if target_top is None:  # pas membre du serveur : pas de hiérarchie à vérifier
        return None
    actor_is_owner = owner_id is not None and actor_id == owner_id
    if not actor_is_owner and actor_top is not None and target_top >= actor_top:
        return _("Ce membre a un rôle supérieur ou égal au tien.")
    if bot_top is not None and target_top >= bot_top:
        return _("Ce membre a un rôle supérieur ou égal au mien : je ne peux pas agir "
                 "(remonte mon rôle dans les paramètres du serveur).")
    return None


def can_moderate(**kwargs: Any) -> bool:
    """Version booléenne de :func:`check_target`."""
    return check_target(**kwargs) is None


def _severity(step: dict[str, Any]) -> tuple[int, int]:
    return ESCALATION_ACTIONS.index(step["action"]), int(step.get("duration_seconds") or 0)


def normalize_steps(raw: Iterable[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Valide et trie les paliers. Lève ValueError (message en français) si un palier est invalide.

    Chaque palier rendu : {"warns": int, "action": str, "duration": str, "duration_seconds": int}.
    """
    steps: list[dict[str, Any]] = []
    seen: set[int] = set()
    for i, step in enumerate(raw or [], start=1):
        try:
            warns = int(step.get("warns"))
        except (TypeError, ValueError):
            raise ValueError(_("Palier %(i)s : nombre d'avertissements invalide.", i=i)) from None
        if warns < 1:
            raise ValueError(_("Palier %(i)s : le nombre d'avertissements doit être au moins 1.", i=i))
        action = str(step.get("action") or "").strip()
        if action not in ESCALATION_ACTIONS:
            raise ValueError(_("Palier %(i)s : action inconnue « %(action)s ».", i=i, action=action))
        duration = str(step.get("duration") or "").strip()
        seconds = 0
        if action == "timeout":
            try:
                seconds = parse_duration(duration)
            except DurationError as e:
                raise ValueError(_("Palier %(i)s : %(err)s", i=i, err=e)) from None
        else:
            duration = ""
        if warns in seen:
            raise ValueError(_("Deux paliers pour %(warns)s avertissements.", warns=warns))
        seen.add(warns)
        steps.append({"warns": warns, "action": action, "duration": duration, "duration_seconds": seconds})
    return sorted(steps, key=lambda s: s["warns"])


def safe_steps(raw: Iterable[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Comme normalize_steps, mais ignore silencieusement les paliers invalides (lecture de config)."""
    out: list[dict[str, Any]] = []
    for step in raw or []:
        try:
            out.extend(normalize_steps([step]))
        except ValueError:
            continue
    best: dict[int, dict[str, Any]] = {}
    for s in out:
        if s["warns"] not in best or _severity(s) > _severity(best[s["warns"]]):
            best[s["warns"]] = s
    return sorted(best.values(), key=lambda s: s["warns"])


def next_escalation(warn_count: int, steps: Iterable[dict[str, Any]] | None) -> dict[str, Any] | None:
    """Palier atteint EXACTEMENT à ``warn_count`` avertissements actifs (le plus sévère s'il y en a plusieurs)."""
    matching = [s for s in safe_steps(steps) if s["warns"] == warn_count]
    return max(matching, key=_severity) if matching else None


def upcoming_step(warn_count: int, steps: Iterable[dict[str, Any]] | None) -> dict[str, Any] | None:
    """Prochain palier au-dessus de ``warn_count`` avertissements actifs, ou None s'il n'y en a plus."""
    return next((s for s in safe_steps(steps) if s["warns"] > warn_count), None)


def render_dm(template: str | None, *, server: str, action: str, reason: str | None,
              duration: int | None = None) -> str:
    """Remplit le modèle de MP ({server}, {action}, {reason}, {duration}). Tolère les accolades libres."""
    text = str(template or DEFAULT_DM_TEMPLATE)
    values = {
        "{server}": server,
        "{action}": str(ACTION_LABELS.get(action, action)),
        "{reason}": reason or _("Aucune raison précisée"),
        "{duration}": format_duration(duration),
    }
    for key, value in values.items():
        text = text.replace(key, value)
    return text[:2000]


def is_exempt(role_ids: Iterable[int | str], exempt_ids: Iterable[int | str] | None) -> bool:
    """Le membre possède-t-il un des rôles exemptés de sanctions automatiques ?"""
    exempt = {str(r) for r in (exempt_ids or []) if str(r).strip()}
    return any(str(r) in exempt for r in role_ids)


def parse_id_list(values: Iterable[str] | str | None) -> list[str]:
    """Liste d'ids Discord depuis un formulaire (valeurs multiples et/ou séparées par virgules/espaces)."""
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    out: list[str] = []
    for v in values:
        for part in re.split(r"[\s,;]+", str(v)):
            if part.isdigit() and part not in out:
                out.append(part)
    return out


def audit_reason(moderator: str, reason: str | None) -> str:
    """Raison inscrite dans le journal d'audit Discord (512 caractères max)."""
    return f"{moderator} : {reason or _('Aucune raison précisée')}"[:512]
