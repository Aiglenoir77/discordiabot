"""Fonctions pures des commandes personnalisées (sans Discord) : parsing, variables, validation, accès."""
from __future__ import annotations

import random as _random
import re
import time
from typing import Any, Callable, Iterable, Mapping

from discordiabot.i18n import _, lazy_gettext

TRIGGER_TYPES = {"prefix": lazy_gettext("Préfixe"), "slash": lazy_gettext("Slash"),
                 "both": lazy_gettext("Préfixe + slash")}
RESPONSE_TYPES = {"text": lazy_gettext("Texte"), "embed": lazy_gettext("Embed")}

#: commandes du bot déjà prises (modération, niveaux…) : interdites comme noms
RESERVED_NAMES = frozenset({
    "warn", "timeout", "untimeout", "kick", "ban", "unban", "clear", "infractions", "slowmode",
    "rank", "leaderboard", "xp",
})

#: limite Discord de commandes slash (chat input) par serveur
SLASH_LIMIT = 100
NAME_MAX = 32
DESCRIPTION_MAX = 100
CONTENT_MAX = 2000
EMBED_DESCRIPTION_MAX = 4096
MAX_ALIASES = 10
DEFAULT_DESCRIPTION = "Commande personnalisée"  # i18n: ok (description Discord par défaut, donnée stockée)
DEFAULT_COLOR = "#5865F2"

VARIABLES = {
    "user": lazy_gettext("mention de l'auteur"),
    "username": lazy_gettext("nom de l'auteur, sans mention"),
    "user_id": lazy_gettext("identifiant de l'auteur"),
    "server": lazy_gettext("nom du serveur"),
    "channel": lazy_gettext("salon où la commande est utilisée"),
    "count": lazy_gettext("nombre de membres"),
    "args": lazy_gettext("tout le texte après la commande (option « texte » en slash)"),
    "arg1": lazy_gettext("1er mot des arguments ({arg1} … {arg9})"),
    "random:a|b|c": lazy_gettext("un choix au hasard parmi a, b, c"),
    "uses": lazy_gettext("nombre d'utilisations de la commande"),
}

SAMPLE_VALUES = {
    "user": "@Raymond", "username": "Raymond", "user_id": "123456789012345678",
    "server": "Mon Serveur", "channel": "#général", "count": "17", "uses": "42",  # i18n: ok
}

# {nom} ou {random:a|b|c} ; une seule passe → les valeurs insérées ne sont jamais réinterprétées
_VAR = re.compile(r"\{(\w+)(?::([^{}]*))?\}")


# --- noms ------------------------------------------------------------------------------
def normalize_name(value: Any) -> str:
    return str(value or "").strip().lower()


def is_valid_name(name: str) -> bool:
    """Règle Discord ^[-_\\p{L}\\p{N}]{1,32}$, en minuscules."""
    if not name or len(name) > NAME_MAX or name != name.lower():
        return False
    return all(ch.isalnum() or ch in "-_" for ch in name)


def parse_aliases(value: Any) -> list[str]:
    """Alias saisis séparés par virgules/espaces → liste normalisée, dédoublonnée."""
    if isinstance(value, str):
        value = re.split(r"[\s,;]+", value)
    out: list[str] = []
    for v in value or []:
        a = normalize_name(v)
        if a and a not in out:
            out.append(a)
    return out


def validate_command(
    data: Mapping[str, Any],
    *,
    taken_names: Iterable[str] = (),
    bot_commands: Iterable[str] = (),
    slash_count_other: int = 0,
) -> list[str]:
    """Erreurs (en français) pour une commande à enregistrer.

    ``taken_names`` : noms et alias des AUTRES commandes personnalisées ;
    ``bot_commands`` : commandes slash du bot non gérées par ce module ;
    ``slash_count_other`` : nombre de commandes slash déjà occupées hors celle-ci (toutes origines).
    """
    errors: list[str] = []
    name = data.get("name") or ""
    taken = {normalize_name(n) for n in taken_names}
    reserved = set(RESERVED_NAMES) | {normalize_name(n) for n in bot_commands}
    if not is_valid_name(name):
        errors.append(_("Nom invalide : 1 à 32 caractères, lettres minuscules, chiffres, « - » ou « _ », sans espace."))
    elif name in reserved:
        errors.append(_("Le nom « %(name)s » est déjà utilisé par une commande du bot.", name=name))
    elif name in taken:
        errors.append(_("Le nom « %(name)s » est déjà utilisé par une autre commande personnalisée.", name=name))
    aliases = data.get("aliases") or []
    if len(aliases) > MAX_ALIASES:
        errors.append(_("%(n)s alias au maximum.", n=MAX_ALIASES))
    for a in aliases:
        if not is_valid_name(a):
            errors.append(_("Alias « %(alias)s » invalide.", alias=a))
        elif a == name:
            errors.append(_("L'alias « %(alias)s » est identique au nom.", alias=a))
        elif a in reserved or a in taken:
            errors.append(_("L'alias « %(alias)s » est déjà utilisé.", alias=a))
    if data.get("trigger_type") not in TRIGGER_TYPES:
        errors.append(_("Type de déclencheur invalide."))
    if data.get("response_type") not in RESPONSE_TYPES:
        errors.append(_("Type de réponse invalide."))
    if data.get("trigger_type") in ("slash", "both") and data.get("enabled", True) \
            and slash_count_other >= SLASH_LIMIT:
        errors.append(_("Limite Discord atteinte : %(n)s commandes slash au maximum sur le serveur.", n=SLASH_LIMIT))
    if len(data.get("description") or "") > DESCRIPTION_MAX:
        errors.append(_("Description : %(n)s caractères au maximum.", n=DESCRIPTION_MAX))
    img = data.get("embed_image_url") or ""
    if img and not re.match(r"^https?://\S+$", img):
        errors.append(_("L'URL de l'image doit commencer par http:// ou https://."))
    has_roles = any(data.get(k) for k in ("add_role_ids", "remove_role_ids", "toggle_role_ids"))
    if data.get("response_type") == "embed":
        if not (data.get("embed_title") or data.get("embed_description") or img):
            errors.append(_("L'embed est vide : renseigne au moins un titre, une description ou une image."))
    elif not (data.get("content") or "").strip() and not has_roles:
        errors.append(_("La réponse est vide (et aucune action de rôle n'est définie)."))
    if int(data.get("cooldown_seconds") or 0) < 0:
        errors.append(_("Le délai de réutilisation ne peut pas être négatif."))
    return errors


# --- invocation par préfixe -----------------------------------------------------------
def parse_invocation(content: str, prefix: str) -> tuple[str, str] | None:
    """« !Nom arg1 arg2 » → ("nom", "arg1 arg2") ; None si le message n'est pas une commande."""
    if not prefix or not content:
        return None
    if not content.lower().startswith(prefix.lower()):
        return None
    rest = content[len(prefix):]
    if not rest or rest[0].isspace():
        return None
    parts = rest.split(None, 1)
    name = parts[0].lower()
    args = parts[1].strip() if len(parts) > 1 else ""
    return name, args


def split_args(args: str) -> list[str]:
    return (args or "").split()


# --- variables -----------------------------------------------------------------------
def render(text: str, values: Mapping[str, Any], rng: Callable[[list[str]], str] | None = None) -> str:
    """Remplacement sûr : {nom} connus, {argN}, {random:a|b|c} ; le reste est laissé tel quel."""
    choose = rng or _random.choice
    args = split_args(str(values.get("args") or ""))

    def repl(match: re.Match) -> str:
        key, opt = match.group(1), match.group(2)
        if key == "random" and opt is not None:
            choices = [c for c in opt.split("|")]
            return choose(choices) if choices else ""
        if opt is not None:
            return match.group(0)
        if key in values:
            return str(values[key])
        m = re.fullmatch(r"arg([1-9])", key)
        if m:
            i = int(m.group(1)) - 1
            return args[i] if i < len(args) else ""
        return match.group(0)

    return _VAR.sub(repl, text or "")


def context_values(*, user: Any, guild: Any, channel: Any, args: str, uses: int) -> dict[str, str]:
    """Valeurs des variables à partir d'objets Discord (ou factices équivalents)."""
    count = getattr(guild, "member_count", None)
    return {
        "user": getattr(user, "mention", ""),
        "username": getattr(user, "display_name", None) or getattr(user, "name", ""),
        "user_id": str(getattr(user, "id", "")),
        "server": getattr(guild, "name", "") if guild is not None else "",
        "channel": getattr(channel, "mention", "") if channel is not None else "",
        "count": str(count if count is not None else ""),
        "args": args or "",
        "uses": str(uses),
    }


# --- accès ---------------------------------------------------------------------------
def check_access(cmd: Mapping[str, Any], role_ids: Iterable[int | str], channel_id: int | str | None) -> str:
    """"ok", "channel" (salon non autorisé) ou "role" (rôle requis manquant)."""
    channels = {str(c) for c in cmd.get("allowed_channel_ids") or []}
    if channels and str(channel_id) not in channels:
        return "channel"
    roles = {str(r) for r in cmd.get("allowed_role_ids") or []}
    if roles and not roles & {str(r) for r in role_ids}:
        return "role"
    return "ok"


def role_changes(member_role_ids: Iterable[int | str], cmd: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """(rôles à ajouter, rôles à retirer) selon ajout / retrait / bascule."""
    have = {str(r) for r in member_role_ids}
    add: list[str] = []
    remove: list[str] = []
    for r in cmd.get("add_role_ids") or []:
        if str(r) not in have and str(r) not in add:
            add.append(str(r))
    for r in cmd.get("remove_role_ids") or []:
        if str(r) in have and str(r) not in remove:
            remove.append(str(r))
    for r in cmd.get("toggle_role_ids") or []:
        r = str(r)
        if r in add or r in remove:
            continue
        (remove if r in have else add).append(r)
    return add, remove


def has_role_actions(cmd: Mapping[str, Any]) -> bool:
    return any(cmd.get(k) for k in ("add_role_ids", "remove_role_ids", "toggle_role_ids"))


class Cooldowns:
    """Délai de réutilisation par (commande, membre), en mémoire."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self._last: dict[tuple[int, int], float] = {}

    def remaining(self, cmd_id: int, user_id: int, seconds: int) -> float:
        if seconds <= 0:
            return 0.0
        last = self._last.get((cmd_id, user_id))
        if last is None:
            return 0.0
        return max(0.0, seconds - (self.clock() - last))

    def hit(self, cmd_id: int, user_id: int, seconds: int) -> float:
        """0 si la commande peut s'exécuter (et démarre le délai), sinon secondes restantes."""
        left = self.remaining(cmd_id, user_id, seconds)
        if left > 0:
            return left
        if seconds > 0:
            self._last[(cmd_id, user_id)] = self.clock()
            if len(self._last) > 5000:  # ménage
                now = self.clock()
                self._last = {k: v for k, v in self._last.items() if now - v < 86400}
        return 0.0

    def reset(self, cmd_id: int | None = None) -> None:
        if cmd_id is None:
            self._last.clear()
        else:
            self._last = {k: v for k, v in self._last.items() if k[0] != cmd_id}


# --- divers --------------------------------------------------------------------------
def parse_color(value: Any, default: str = DEFAULT_COLOR) -> int:
    text = str(value or "").strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", text):
        text = default.lstrip("#")
    return int(text, 16)


def normalize_color(value: Any) -> str:
    return f"#{parse_color(value):06X}"


def parse_id_list(values: Any) -> list[str]:
    if isinstance(values, str):
        values = re.split(r"[\s,;]+", values)
    out: list[str] = []
    for v in values or []:
        t = str(v or "").strip()
        if t.isdigit() and t not in out:
            out.append(t)
    return out


def format_seconds(seconds: float) -> str:
    s = int(seconds + 0.999)
    if s < 60:
        return _("%(n)s s", n=s)
    m, s = divmod(s, 60)
    if m < 60:
        sec = f"{s:02d}"
        return _("%(m)s min %(s)s s", m=m, s=sec) if s else _("%(m)s min", m=m)
    h, m = divmod(m, 60)
    minutes = f"{m:02d}"
    return _("%(h)s h %(m)s min", h=h, m=minutes)
