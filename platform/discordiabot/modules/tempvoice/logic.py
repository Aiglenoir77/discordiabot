"""Logique pure (sans Discord) du module Vocaux temporaires : testable isolément."""
from __future__ import annotations

import re
import time
from typing import Any, Callable, Iterable

from discordiabot.i18n import _

DEFAULT_HUB_NAME = "➕ Créer une Squad"  # i18n: ok (nom de salon par défaut, donnée)
DEFAULT_TEMPLATE = "🎮│Squad de {username}"  # i18n: ok
DEFAULT_GAME = "Squad"
NAME_MAX = 100
USER_LIMIT_MAX = 99
BITRATE_MIN_KBPS = 8
BITRATE_MAX_KBPS = 384

_VAR_RE = re.compile(r"\{(username|count|game)\}")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]+")


def clean_text(value: Any, max_len: int) -> str:
    """Supprime les caractères de contrôle, compacte les espaces, tronque."""
    text = _CTRL_RE.sub(" ", str(value if value is not None else ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_len].strip()


def render_channel_name(template: str | None, *, username: str = "", count: int = 1,
                        game: str | None = None) -> str:
    """Remplit le modèle de nom ({username}, {count}, {game}).

    Remplacement sûr : une seule passe par expression régulière (aucun ``str.format``), les valeurs
    insérées ne sont jamais réinterprétées et les accolades inconnues sont laissées telles quelles.
    Le résultat fait au plus 100 caractères et n'est jamais vide.
    """
    template = clean_text(template, 300) or DEFAULT_TEMPLATE
    values = {
        "username": clean_text(username, 64) or _("membre"),
        "count": str(int(count) if isinstance(count, int) or str(count).isdigit() else 1),
        "game": clean_text(game, 64) or DEFAULT_GAME,
    }
    name = _VAR_RE.sub(lambda m: values[m.group(1)], template)
    name = clean_text(name, NAME_MAX)
    return name or clean_text(_VAR_RE.sub(lambda m: values[m.group(1)], DEFAULT_TEMPLATE), NAME_MAX)


def choose_new_owner(members_join_order: Iterable[int], leaving_id: int | None) -> int | None:
    """Nouveau propriétaire : le plus ancien présent (ordre d'arrivée) autre que celui qui part."""
    for member_id in members_join_order:
        if member_id != leaving_id:
            return member_id
    return None


def _perm(perms: Any, name: str) -> bool:
    if perms is None:
        return False
    if isinstance(perms, dict):
        return bool(perms.get(name))
    return bool(getattr(perms, name, False))


def can_control(user_id: int | None, owner_id: int | None, perms: Any = None) -> bool:
    """Le propriétaire, ou un membre ayant Gérer les salons / Administrateur, peut agir."""
    if user_id is not None and owner_id is not None and int(user_id) == int(owner_id):
        return True
    return _perm(perms, "administrator") or _perm(perms, "manage_channels")


def next_number(existing_numbers: Iterable[int | None]) -> int:
    """Plus petit entier ≥ 1 non utilisé (les numéros libérés sont réutilisés)."""
    used = {int(n) for n in existing_numbers if n is not None}
    n = 1
    while n in used:
        n += 1
    return n


def clamp_user_limit(value: Any) -> int:
    """0 (illimité) à 99 ; valeur invalide → 0."""
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return 0
    return max(0, min(USER_LIMIT_MAX, n))


def clamp_bitrate_kbps(value: Any, max_kbps: int = BITRATE_MAX_KBPS) -> int:
    """0 = débit par défaut du serveur ; sinon borné à [8, max_kbps]."""
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return 0
    if n <= 0:
        return 0
    return max(BITRATE_MIN_KBPS, min(max_kbps, n))


def parse_int(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


# --- anti-abus ----------------------------------------------------------------------------
class Cooldowns:
    """Délai entre deux créations par membre. L'horloge est injectable (tests)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self._last: dict[int, float] = {}

    def remaining(self, key: int, seconds: float) -> float:
        last = self._last.get(key)
        if last is None or seconds <= 0:
            return 0.0
        return max(0.0, seconds - (self.clock() - last))

    def hit(self, key: int) -> None:
        self._last[key] = self.clock()

    def reset(self, key: int) -> None:
        self._last.pop(key, None)


def check_creation(*, cooldown_remaining: float, owned: int, max_owned: int, total: int,
                   max_total: int) -> str | None:
    """Raison du refus (texte français) ou None si la création est autorisée.

    ``max_owned`` / ``max_total`` à 0 = pas de limite.
    """
    if cooldown_remaining > 0:
        secs = int(cooldown_remaining + 0.999)
        return _("Patiente encore %(secs)s s avant de créer un nouveau salon.", secs=secs)
    if max_owned > 0 and owned >= max_owned:
        return _("Tu possèdes déjà un salon vocal temporaire.")
    if max_total > 0 and total >= max_total:
        return _("Le nombre maximal de salons temporaires est atteint, réessaie plus tard.")
    return None


def lock_targets(entries: Iterable[dict[str, Any]]) -> list[int]:
    """Rôles visés par Verrouiller/Masquer, à partir des droits de la catégorie.

    ``entries`` : dicts {id, is_default, allows (view/connect autorisé explicitement), staff}.
    On vise les rôles non-staff explicitement autorisés (ex. 🎮 ・ Membre) ; à défaut @everyone.
    """
    entries = list(entries)
    explicit = [e["id"] for e in entries if e.get("allows") and not e.get("staff") and not e.get("is_default")]
    if explicit:
        return explicit
    default = [e["id"] for e in entries if e.get("is_default")]
    return default
