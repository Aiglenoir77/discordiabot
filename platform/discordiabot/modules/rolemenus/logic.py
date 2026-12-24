"""Logique pure du module rolemenus (aucun appel Discord) : modes, validation, emojis, textes."""
from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import Any

import discord

from discordiabot.i18n import _, lazy_gettext, ngettext

STYLES = {"buttons": lazy_gettext("Boutons"), "select": lazy_gettext("Menu déroulant"),
          "reactions": lazy_gettext("Réactions")}
MODES = {
    "normal": lazy_gettext("Normal (ajout et retrait libres)"),
    "unique": lazy_gettext("Unique (un seul rôle du menu à la fois)"),
    "verify": lazy_gettext("Vérification (ajout seulement)"),
    "drop": lazy_gettext("Retrait (retrait seulement)"),
}
BUTTON_STYLES = {
    "primary": lazy_gettext("Bleu"),
    "secondary": lazy_gettext("Gris"),
    "success": lazy_gettext("Vert"),
    "danger": lazy_gettext("Rouge"),
}

MAX_OPTIONS = 25          # boutons (5 rangées de 5) et options d'un menu déroulant
MAX_REACTIONS = 20        # Discord : 20 réactions différentes par message
MAX_LABEL = 80
MAX_DESCRIPTION = 100     # description d'une option de menu déroulant
MAX_NAME = 100
MAX_TITLE = 256
MAX_EMBED_DESCRIPTION = 4096
DEFAULT_COLOR = "#5865F2"

CUSTOM_EMOJI_RE = re.compile(r"<(a?):([A-Za-z0-9_]{2,32}):(\d{15,25})>")


# --- calcul des changements de rôles ---------------------------------------------------------
def _ordered(ids: Iterable[Any], order: Sequence[Any]) -> list[Any]:
    """Liste triée selon l'ordre du menu (résultat déterministe)."""
    wanted = set(ids)
    return [r for r in dict.fromkeys(order) if r in wanted]


def compute_role_changes(
    mode: str,
    current_role_ids: Iterable[Any],
    menu_role_ids: Sequence[Any],
    selected_ids: Iterable[Any],
    *,
    toggle: bool = False,
) -> tuple[list[Any], list[Any]]:
    """Renvoie (à_ajouter, à_retirer), restreints aux rôles du menu, dans l'ordre du menu.

    - ``toggle=False`` (menu déroulant) : ``selected_ids`` est l'ensemble voulu, on synchronise.
    - ``toggle=True`` (bouton) : ``selected_ids`` contient le(s) rôle(s) cliqué(s), à basculer.

    Modes : normal, unique (un seul rôle du menu), verify (ajout seulement), drop (retrait seulement).
    """
    menu = list(dict.fromkeys(menu_role_ids))
    menu_set = set(menu)
    current = set(current_role_ids) & menu_set
    selected_seq = [s for s in dict.fromkeys(selected_ids) if s in menu_set]
    selected = set(selected_seq)
    if mode not in MODES:
        mode = "normal"

    if toggle:
        if mode == "normal":
            add = selected - current
            remove = selected & current
        elif mode == "unique":
            if not selected_seq:
                return [], []
            clicked = selected_seq[0]
            if clicked in current:
                add, remove = set(), {clicked}
            else:
                add, remove = {clicked}, current - {clicked}
        elif mode == "verify":
            add, remove = selected - current, set()
        else:  # drop
            add, remove = set(), selected & current
    else:
        if mode == "normal":
            add, remove = selected - current, current - selected
        elif mode == "unique":
            desired = {selected_seq[0]} if selected_seq else set()
            add, remove = desired - current, current - desired
        elif mode == "verify":
            add, remove = selected - current, set()
        else:  # drop
            add, remove = set(), selected & current
    return _ordered(add, menu), _ordered(remove, menu)


def reaction_role_changes(
    mode: str,
    current_role_ids: Iterable[Any],
    menu_role_ids: Sequence[Any],
    role_id: Any,
    added: bool,
) -> tuple[list[Any], list[Any]]:
    """Changements pour une réaction ajoutée (``added=True``) ou retirée sur un menu à réactions."""
    menu = list(dict.fromkeys(menu_role_ids))
    if role_id not in menu:
        return [], []
    current = set(current_role_ids) & set(menu)
    if mode not in MODES:
        mode = "normal"
    if added:
        if mode == "drop":
            return [], ([role_id] if role_id in current else [])
        add = [] if role_id in current else [role_id]
        remove = _ordered(current - {role_id}, menu) if mode == "unique" else []
        return add, remove
    if mode in ("normal", "unique") and role_id in current:
        return [], [role_id]
    return [], []


# --- emojis ----------------------------------------------------------------------------------
def parse_emoji(text: Any) -> discord.PartialEmoji | None:
    """Emoji Unicode (😀) ou personnalisé (<:nom:id>, <a:nom:id>) → PartialEmoji ; None si vide ou invalide."""
    value = str(text or "").strip()
    if not value:
        return None
    m = CUSTOM_EMOJI_RE.fullmatch(value)
    if m:
        return discord.PartialEmoji(name=m.group(2), id=int(m.group(3)), animated=bool(m.group(1)))
    if len(value) > 16 or any(ch.isspace() for ch in value):
        return None
    if any(ord(ch) < 128 and ch not in "#*" and not ch.isdigit() for ch in value):
        return None
    # « 1 » seul ou « # » seul ne sont pas des emojis (mais 1️⃣ et #️⃣ le sont).
    if all(ord(ch) < 128 for ch in value):
        return None
    return discord.PartialEmoji(name=value)


def emoji_key(emoji: Any) -> str:
    """Clé de comparaison d'un emoji (id pour un emoji personnalisé, texte sans sélecteur de variante sinon)."""
    if isinstance(emoji, (discord.PartialEmoji, discord.Emoji)):
        if emoji.id:
            return str(emoji.id)
        return (emoji.name or "").replace("️", "")
    if isinstance(emoji, str):
        parsed = parse_emoji(emoji)
        if parsed is not None:
            return emoji_key(parsed)
        return emoji.strip().replace("️", "")
    return str(emoji)


# --- couleurs et identifiants ----------------------------------------------------------------
def parse_color(value: Any, default: str = DEFAULT_COLOR) -> int:
    text = str(value or "").strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", text):
        text = default.lstrip("#")
    return int(text, 16)


def normalize_color(value: Any, default: str = DEFAULT_COLOR) -> str:
    return f"#{parse_color(value, default):06X}"


def clean_id(value: Any) -> str:
    text = str(value or "").strip()
    return text if text.isdigit() else ""


# --- validation ------------------------------------------------------------------------------
def validate_menu(menu: dict[str, Any], options: list[dict[str, Any]], *, for_publish: bool = False) -> list[str]:
    """Liste des erreurs (déjà traduites) ; vide si le menu est valide."""
    errors: list[str] = []
    name = (menu.get("name") or "").strip()
    style = menu.get("style")
    mode = menu.get("mode")
    if not name:
        errors.append(_("Le nom du menu est obligatoire."))
    elif len(name) > MAX_NAME:
        errors.append(_("Le nom du menu dépasse %(max)s caractères.", max=MAX_NAME))
    if style not in STYLES:
        errors.append(_("Style d'affichage inconnu."))
    if mode not in MODES:
        errors.append(_("Mode inconnu."))
    if len(menu.get("title") or "") > MAX_TITLE:
        errors.append(_("Le titre dépasse %(max)s caractères.", max=MAX_TITLE))
    if len(menu.get("description") or "") > MAX_EMBED_DESCRIPTION:
        errors.append(_("La description dépasse %(max)s caractères.", max=MAX_EMBED_DESCRIPTION))
    if menu.get("required_role_id") and not clean_id(menu.get("required_role_id")):
        errors.append(_("Rôle requis invalide."))
    max_roles = menu.get("max_roles") or 0
    if not isinstance(max_roles, int) or max_roles < 0 or max_roles > MAX_OPTIONS:
        errors.append(_("Le nombre maximum de rôles doit être compris entre 0 (illimité) et %(max)s.", max=MAX_OPTIONS))

    limit = MAX_REACTIONS if style == "reactions" else MAX_OPTIONS
    if not options:
        errors.append(_("Ajoute au moins une option (un rôle)."))
    elif len(options) > limit:
        errors.append(_("Trop d'options : %(n)s (maximum %(max)s pour ce style).", n=len(options), max=limit))

    seen_roles: set[str] = set()
    seen_emojis: set[str] = set()
    for i, opt in enumerate(options, start=1):
        where = _("Option %(i)s", i=i)
        role_id = clean_id(opt.get("role_id"))
        label = (opt.get("label") or "").strip()
        emoji_text = (opt.get("emoji") or "").strip()
        if not role_id:
            errors.append(_("%(where)s : choisis un rôle.", where=where))
        elif role_id in seen_roles:
            errors.append(_("%(where)s : ce rôle est déjà utilisé dans le menu.", where=where))
        else:
            seen_roles.add(role_id)
        if len(label) > MAX_LABEL:
            errors.append(_("%(where)s : le libellé dépasse %(max)s caractères.", where=where, max=MAX_LABEL))
        if len((opt.get("description") or "").strip()) > MAX_DESCRIPTION:
            errors.append(_("%(where)s : la description dépasse %(max)s caractères.", where=where, max=MAX_DESCRIPTION))
        emoji = parse_emoji(emoji_text)
        if emoji_text and emoji is None:
            errors.append(_(
                "%(where)s : emoji invalide « %(emoji)s » (emoji Unicode comme 🎮, ou <:nom:id> pour un emoji du serveur).",
                where=where, emoji=emoji_text))
        if (opt.get("button_style") or "secondary") not in BUTTON_STYLES:
            errors.append(_("%(where)s : couleur de bouton inconnue.", where=where))
        if style == "buttons" and not label and not emoji_text:
            errors.append(_("%(where)s : un bouton doit avoir un libellé ou un emoji.", where=where))
        if style == "select" and not label:
            errors.append(_("%(where)s : le libellé est obligatoire dans un menu déroulant.", where=where))
        if style == "reactions":
            if not emoji_text:
                errors.append(_("%(where)s : un emoji est obligatoire pour le style réactions.", where=where))
            elif emoji is not None:
                key = emoji_key(emoji)
                if key in seen_emojis:
                    errors.append(_("%(where)s : cet emoji est déjà utilisé dans le menu.", where=where))
                seen_emojis.add(key)

    if for_publish and not clean_id(menu.get("channel_id")):
        errors.append(_("Choisis un salon de publication."))
    return errors


# --- textes ----------------------------------------------------------------------------------
def summary_message(added: list[str], removed: list[str], mode: str = "normal") -> str:
    """Réponse éphémère après un clic."""
    lines = []
    if added:
        lines.append(ngettext("✅ Rôle ajouté : %(roles)s", "✅ Rôles ajoutés : %(roles)s", len(added),
                              roles=", ".join(added)))
    if removed:
        lines.append(ngettext("➖ Rôle retiré : %(roles)s", "➖ Rôles retirés : %(roles)s", len(removed),
                              roles=", ".join(removed)))
    if lines:
        return "\n".join(lines)
    if mode == "verify":
        return _("Tu as déjà ce rôle 👍 (ce menu permet seulement d'ajouter des rôles).")
    if mode == "drop":
        return _("Tu n'as pas ce rôle : rien à retirer (ce menu permet seulement de retirer des rôles).")
    return _("Aucun changement : tes rôles sont déjà à jour.")


def options_lines(options: list[dict[str, Any]]) -> str:
    """Liste « emoji @rôle — libellé » pour l'embed."""
    lines = []
    for opt in options:
        parts = []
        if (opt.get("emoji") or "").strip():
            parts.append(opt["emoji"].strip())
        parts.append(f"<@&{opt['role_id']}>")
        line = " ".join(parts)
        if (opt.get("label") or "").strip():
            line += f" — {opt['label'].strip()}"
        lines.append(line)
    return "\n".join(lines)
