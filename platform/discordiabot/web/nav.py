"""Rubriques du tableau de bord : rangement des modules dans le menu et sur la page Extensions."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from discordiabot.i18n import lazy_gettext

GAMES = "Jeux"  # i18n: ok (nom de groupe interne)
#: valeur de ``Module.group`` → libellé affiché, dans l'ordre du menu. Un groupe inconnu (module tiers) suit, par ordre alphabétique.
GROUPS: dict[str, Any] = {
    "Serveur": lazy_gettext("Serveur"),
    "Communauté": lazy_gettext("Communauté"),
    GAMES: lazy_gettext("Jeux"),
    "Contenu": lazy_gettext("Contenu"),
    "Vocal & support": lazy_gettext("Vocal & support"),
    "Analyse": lazy_gettext("Analyse"),
}


@dataclass
class Section:
    slug: str
    label: Any
    modules: list[Any] = field(default_factory=list)


def slugify(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-") or "autres"


GAMES_SLUG = slugify(GAMES)


def sections(modules: Iterable[Any], keep: str | None = None, first: str | None = None) -> list[Section]:
    """Modules rangés par rubrique, sans rubrique vide sauf ``keep`` ; ``first`` passe en tête."""
    by_group: dict[str, list[Any]] = {}
    for module in sorted(modules, key=lambda m: m.nav_order):
        by_group.setdefault(module.group, []).append(module)
    names = [*GROUPS, *sorted(g for g in by_group if g not in GROUPS)]
    if first in names:
        names.sort(key=lambda g: g != first)
    return [Section(slugify(g), GROUPS.get(g, g), by_group.get(g, [])) for g in names if g in by_group or g == keep]
