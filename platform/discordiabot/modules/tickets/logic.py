"""Logique pure du module tickets (aucun appel Discord) : nommage, permissions, validation, limites."""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone
from typing import Any, Iterable

from discordiabot.i18n import _, lazy_gettext, ngettext

STYLES = {"buttons": lazy_gettext("Boutons"), "select": lazy_gettext("Menu déroulant")}
CLOSE_MODES = {"delete": lazy_gettext("Supprimer le salon"),
               "archive": lazy_gettext("Archiver (retirer l'accès de l'auteur, renommer)")}
DEFAULT_COLOR = "#5865F2"
DEFAULT_NAME_TEMPLATE = "ticket-{number}-{username}"
DEFAULT_WELCOME = lazy_gettext(
    "Bonjour {user} 👋\n"
    "Merci d'avoir ouvert un ticket **{category}**. Explique ta demande : un membre du staff va te répondre "
    "rapidement."
)
NAME_VARIABLES = ("number", "username", "user_id", "category")

MAX_CATEGORIES = 25        # 5 rangées de 5 boutons, ou 25 options de menu déroulant
MAX_QUESTIONS = 5          # Discord : 5 champs par fenêtre modale
MAX_LABEL = 80             # libellé de bouton / d'option
MAX_OPTION_DESCRIPTION = 100
MAX_QUESTION_LABEL = 45    # libellé d'un champ de fenêtre modale
MAX_PLACEHOLDER = 100
MAX_TITLE = 256
MAX_DESCRIPTION = 4000
MAX_WELCOME = 2000
MAX_CHANNEL_NAME = 100
ANSWER_MAX_SHORT = 200
ANSWER_MAX_LONG = 1000

# Permissions (noms d'attributs de discord.Permissions) des surcharges d'un salon de ticket.
MEMBER_PERMS = ("view_channel", "send_messages", "read_message_history", "attach_files", "embed_links")
STAFF_PERMS = MEMBER_PERMS + ("manage_messages",)
BOT_PERMS = ("view_channel", "send_messages", "read_message_history", "attach_files", "embed_links",
             "manage_channels", "manage_messages")

_VAR_RE = re.compile(r"\{(\w+)\}")


# --- petits utilitaires --------------------------------------------------------------------------
def clean_id(value: Any) -> str:
    text = str(value if value is not None else "").strip()
    return text if text.isdigit() and len(text) <= 25 else ""


def parse_color(value: Any, default: str = DEFAULT_COLOR) -> int:
    text = str(value or "").strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", text):
        text = default.lstrip("#")
    return int(text, 16)


def normalize_color(value: Any, default: str = DEFAULT_COLOR) -> str:
    return f"#{parse_color(value, default):06X}"


def id_list(value: Any) -> list[str]:
    """Liste d'ids (JSON, liste ou texte séparé par des virgules) → liste de chaînes de chiffres, sans doublon."""
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            try:
                value = json.loads(text)
            except ValueError:
                value = []
        else:
            value = re.split(r"[\s,;]+", text)
    if not isinstance(value, (list, tuple, set)):
        return []
    return list(dict.fromkeys(c for c in (clean_id(v) for v in value) if c))


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def db_time(dt: datetime | None = None) -> str:
    """Horodatage au format SQLite (UTC) : compatible avec le filtre Jinja ``localtime``."""
    return (dt or now_utc()).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def parse_db_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def format_number(number: Any) -> str:
    try:
        return f"{int(number):04d}"
    except (TypeError, ValueError):
        return "0000"


# --- nommage des salons ------------------------------------------------------------------------
def normalize_channel_name(raw: Any, fallback: str = "ticket") -> str:
    """Nom de salon textuel valide pour Discord : minuscules, sans espaces ni ponctuation, ≤ 100."""
    text = unicodedata.normalize("NFKC", str(raw or "")).lower().strip()
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"[^\w\-]", "", text)
    text = re.sub(r"[-_]{2,}", lambda m: m.group(0)[0], text).strip("-_")
    text = text[:MAX_CHANNEL_NAME].strip("-_")
    return text or fallback


def render_ticket_name(template: Any, *, number: int, username: str = "", user_id: Any = "",
                       category: str = "") -> str:
    """Applique le modèle (variables {number}, {username}, {user_id}, {category}) puis normalise.

    Les valeurs ne sont jamais réinterprétées (un pseudo « {number} » reste littéral)."""
    values = {"number": format_number(number), "username": str(username or ""), "user_id": str(user_id or ""),
              "category": str(category or "")}
    tpl = str(template or "").strip() or DEFAULT_NAME_TEMPLATE
    rendered = _VAR_RE.sub(lambda m: values.get(m.group(1), m.group(0)), tpl)
    return normalize_channel_name(rendered, fallback=f"ticket-{values['number']}")


def closed_name(name: str) -> str:
    base = str(name or "ticket")
    if base.startswith("closed-"):
        return base[:MAX_CHANNEL_NAME]
    return normalize_channel_name(f"closed-{base}", fallback="closed-ticket")


def render_welcome(template: Any, *, user_mention: str, username: str, category: str, number: int) -> str:
    values = {"user": user_mention, "username": username, "category": category, "number": format_number(number)}
    tpl = str(template or "").strip() or str(DEFAULT_WELCOME)
    return _VAR_RE.sub(lambda m: values.get(m.group(1), m.group(0)), tpl)[:MAX_WELCOME]


# --- permissions -------------------------------------------------------------------------------
def build_overwrites_spec(*, everyone_id: Any, author_id: Any, staff_role_ids: Iterable[Any],
                          bot_id: Any = None) -> list[dict[str, Any]]:
    """Surcharges d'un salon de ticket, indépendantes de discord.py.

    Chaque entrée : {"kind": "role"|"member", "id": int, "allow": [perm…], "deny": [perm…]}."""
    spec: list[dict[str, Any]] = [
        {"kind": "role", "id": int(everyone_id), "allow": [], "deny": ["view_channel"]},
    ]
    seen = {("role", int(everyone_id))}
    for rid in id_list(list(staff_role_ids or [])):
        key = ("role", int(rid))
        if key not in seen:
            seen.add(key)
            spec.append({"kind": "role", "id": int(rid), "allow": list(STAFF_PERMS), "deny": []})
    spec.append({"kind": "member", "id": int(author_id), "allow": list(MEMBER_PERMS), "deny": []})
    if bot_id is not None and int(bot_id) != int(author_id):
        spec.append({"kind": "member", "id": int(bot_id), "allow": list(BOT_PERMS), "deny": []})
    return spec


def is_staff(role_ids: Iterable[Any], staff_role_ids: Iterable[Any], *, is_admin: bool = False) -> bool:
    if is_admin:
        return True
    staff = set(id_list(list(staff_role_ids or [])))
    return any(str(r) in staff for r in role_ids or [])


def can_close(user_id: Any, roles: Iterable[Any], ticket: dict[str, Any], staff_roles: Iterable[Any],
              *, is_admin: bool = False) -> bool:
    """L'auteur du ticket, un membre du staff de la catégorie ou un administrateur peut fermer."""
    if not ticket or ticket.get("status") != "open":
        return False
    if str(user_id) == str(ticket.get("author_id")):
        return True
    return is_staff(roles, staff_roles, is_admin=is_admin)


# --- limites -----------------------------------------------------------------------------------
def check_can_open(*, open_count: int, max_open: int, last_opened_at: datetime | None, now: datetime,
                   cooldown: int) -> str | None:
    """Message d'erreur si le membre ne peut pas ouvrir de ticket maintenant ; None sinon."""
    if max_open > 0 and open_count >= max_open:
        if max_open == 1:
            return _("Tu as déjà un ticket ouvert dans cette catégorie : utilise-le ou ferme-le d'abord.")
        return _("Tu as déjà %(open)s tickets ouverts dans cette catégorie (maximum %(max)s).",
                 open=open_count, max=max_open)
    if cooldown > 0 and last_opened_at is not None:
        remaining = cooldown - int((now - last_opened_at).total_seconds())
        if remaining > 0:
            return _("Patiente encore %(n)s s avant d'ouvrir un nouveau ticket.", n=remaining)
    return None


# --- questions et catégories -------------------------------------------------------------------
def normalize_questions(raw: Any) -> list[dict[str, Any]]:
    """Questions (JSON ou liste) → au plus 5 questions {label, placeholder, required, long} valides."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "[]")
        except ValueError:
            raw = []
    if not isinstance(raw, list):
        return []
    out = []
    for q in raw:
        if isinstance(q, str):
            q = {"label": q}
        if not isinstance(q, dict):
            continue
        label = str(q.get("label") or "").strip()
        if not label:
            continue
        out.append({
            "label": label,
            "placeholder": str(q.get("placeholder") or "").strip()[:MAX_PLACEHOLDER],
            "required": bool(q.get("required", True)),
            "long": bool(q.get("long", False)),
        })
    return out


def _as_int(value: Any) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def parse_categories(raw: Any) -> list[dict[str, Any]]:
    """JSON du formulaire web → catégories nettoyées (lignes entièrement vides ignorées)."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "[]")
        except ValueError:
            raw = []
    if not isinstance(raw, list):
        return []
    cats = []
    for c in raw:
        if not isinstance(c, dict):
            continue
        cat = {
            "id": _as_int(c.get("id")),
            "label": str(c.get("label") or "").strip(),
            "emoji": str(c.get("emoji") or "").strip(),
            "description": str(c.get("description") or "").strip(),
            "staff_role_ids": id_list(c.get("staff_role_ids") or []),
            "discord_category_id": clean_id(c.get("discord_category_id")),
            "name_template": str(c.get("name_template") or "").strip() or DEFAULT_NAME_TEMPLATE,
            "welcome_message": str(c.get("welcome_message") or "").replace("\r\n", "\n").strip(),
            "questions": normalize_questions(c.get("questions") or []),
        }
        if not (cat["label"] or cat["emoji"] or cat["description"] or cat["questions"]):
            continue
        cats.append(cat)
    return cats


def validate_panel(panel: dict[str, Any], categories: list[dict[str, Any]], *,
                   for_publish: bool = False) -> list[str]:
    """Liste des erreurs (en français) ; vide si le panneau est valide."""
    errors: list[str] = []
    title = str(panel.get("title") or "").strip()
    if not title:
        errors.append(_("Le titre du panneau est obligatoire."))
    elif len(title) > MAX_TITLE:
        errors.append(_("Le titre dépasse %(n)s caractères.", n=MAX_TITLE))
    if len(str(panel.get("description") or "")) > MAX_DESCRIPTION:
        errors.append(_("La description dépasse %(n)s caractères.", n=MAX_DESCRIPTION))
    if panel.get("style") not in STYLES:
        errors.append(_("Style de panneau inconnu."))
    if panel.get("channel_id") and not clean_id(panel.get("channel_id")):
        errors.append(_("Salon de publication invalide."))
    if for_publish and not clean_id(panel.get("channel_id")):
        errors.append(_("Choisis le salon où publier le panneau."))
    if not categories:
        errors.append(_("Ajoute au moins une catégorie de ticket."))
    if len(categories) > MAX_CATEGORIES:
        errors.append(_("%(n)s catégories au maximum.", n=MAX_CATEGORIES))
    labels_seen: set[str] = set()
    for i, cat in enumerate(categories, start=1):
        label = str(cat.get("label") or "").strip()
        name = _("Catégorie %(i)s", i=i) + (" " + _("« %(label)s »", label=label) if label else "")
        if not label:
            errors.append(_("%(name)s : le libellé est obligatoire.", name=name))
        elif len(label) > MAX_LABEL:
            errors.append(_("%(name)s : libellé trop long (%(n)s caractères max).", name=name, n=MAX_LABEL))
        elif label.lower() in labels_seen:
            errors.append(_("%(name)s : libellé en double.", name=name))
        labels_seen.add(label.lower())
        if len(str(cat.get("description") or "")) > MAX_OPTION_DESCRIPTION:
            errors.append(_("%(name)s : description trop longue (%(n)s caractères max).", name=name,
                                 n=MAX_OPTION_DESCRIPTION))
        if not clean_id(cat.get("discord_category_id")):
            errors.append(_("%(name)s : choisis la catégorie Discord où créer les tickets.", name=name))
        if not id_list(cat.get("staff_role_ids") or []):
            errors.append(_("%(name)s : choisis au moins un rôle staff.", name=name))
        template = str(cat.get("name_template") or "")
        if len(template) > MAX_CHANNEL_NAME:
            errors.append(_("%(name)s : modèle de nom trop long (%(n)s caractères max).", name=name,
                                 n=MAX_CHANNEL_NAME))
        unknown = sorted({v for v in _VAR_RE.findall(template) if v not in NAME_VARIABLES})
        if unknown:
            errors.append(_("%(name)s : variable(s) inconnue(s) dans le modèle de nom : %(vars)s.", name=name,
                            vars=", ".join("{" + v + "}" for v in unknown)))
        if len(str(cat.get("welcome_message") or "")) > MAX_WELCOME:
            errors.append(_("%(name)s : message d'accueil trop long (%(n)s caractères max).", name=name,
                                 n=MAX_WELCOME))
        questions = cat.get("questions") or []
        if len(questions) > MAX_QUESTIONS:
            errors.append(_("%(name)s : %(n)s questions au maximum.", name=name, n=MAX_QUESTIONS))
        for j, q in enumerate(questions, start=1):
            if len(str(q.get("label") or "")) > MAX_QUESTION_LABEL:
                errors.append(_("%(name)s, question %(j)s : intitulé trop long (%(n)s caractères max).", name=name, j=j,
                                 n=MAX_QUESTION_LABEL))
    return errors


# --- statistiques ------------------------------------------------------------------------------
def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    seconds = int(round(seconds))
    if seconds < 60:
        return _("%(n)s s", n=seconds)
    minutes = seconds // 60
    if minutes < 60:
        return _("%(n)s min", n=minutes)
    hours, minutes = divmod(minutes, 60)
    if hours < 48:
        padded = f"{minutes:02d}"
        return _("%(h)s h %(m)s", h=hours, m=padded)
    days, hours = divmod(hours, 24)
    return _("%(d)s j %(h)s h", d=days, h=hours)
