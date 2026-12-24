"""Accueil du tableau de bord : ce qui attend l'équipe, ce qui arrive, l'activité et les derniers changements.

Chaque module alimente l'accueil par ses méthodes ``home_tasks``, ``home_events`` et ``home_panel`` (voir
``discordiabot.modules.base.Module``). Seuls les modules actifs et ouverts à la personne connectée sont interrogés ; un module
qui échoue ou qui tarde est ignoré, l'accueil s'affiche sans lui.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from discordiabot.i18n import _

if TYPE_CHECKING:
    from discordiabot.core import Core

log = logging.getLogger("discordiabot.home")

#: niveaux d'une tâche, du plus au moins urgent
LEVELS = ("bad", "warn", "info")
#: horizon de la carte « À venir »
HORIZON = timedelta(days=7)
#: lignes visibles avant le bloc « Afficher les N autres »
MAX_TASKS, MAX_EVENTS, MAX_CHANGES = 6, 8, 6
#: durée accordée à chaque module (secondes)
TIMEOUT = 3.0
#: durée de vie des compteurs du menu (secondes) ; ils sont recalculés après chaque action
COUNTS_TTL = 30.0


@dataclass(frozen=True)
class HomeTask:
    """Une ligne de « À traiter » : un fait, sa conséquence et le bouton qui y répond."""
    title: str
    detail: str = ""
    href: str = ""
    #: texte du bouton (verbe + objet) ; sans lui, pas de bouton
    action: str = ""
    #: ``bad`` (en panne), ``warn`` (à traiter vite) ou ``info``
    level: str = "info"
    #: icône (``discordiabot.web.icons``) ; à défaut celle du module
    glyph: str = ""


@dataclass(frozen=True)
class HomeEvent:
    """Une ligne de « À venir ». ``when`` porte un fuseau horaire."""
    when: datetime
    title: str
    detail: str = ""
    #: complément court à droite (places, salon…)
    right: str = ""
    href: str = ""
    #: déjà commencé : reste affiché après l'heure de début
    live: bool = False


@dataclass(frozen=True)
class HomePanel:
    """Une carte pleine largeur, dessinée par un gabarit du module (variable ``p`` = ``context``)."""
    title: str
    template: str
    context: dict[str, Any] = field(default_factory=dict)
    href: str = ""
    action: str = ""


@dataclass
class Home:
    tasks: list[tuple[Any, HomeTask]] = field(default_factory=list)
    days: list[tuple[str, list[tuple[Any, HomeEvent]]]] = field(default_factory=list)
    more_events: int = 0
    panels: list[HomePanel] = field(default_factory=list)
    facts: list[str] = field(default_factory=list)
    actions: list[tuple[str, str]] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        return _count(self.tasks)


def _count(tasks: Iterable[tuple[Any, HomeTask]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for module, _task in tasks:
        out[module.name] = out.get(module.name, 0) + 1
    return out


async def _ask(module: Any, hook: Callable[[], Awaitable[Any]], default: Any) -> Any:
    try:
        async with asyncio.timeout(TIMEOUT):
            return await hook() or default
    except Exception:  # noqa: BLE001 : un module en panne ne doit jamais empêcher l'accueil de s'afficher
        log.exception("accueil : module %s", module.name)
        return default


async def _tasks(modules: Iterable[Any]) -> list[tuple[Any, HomeTask]]:
    found = [(m, t) for m in modules for t in await _ask(m, m.home_tasks, [])]
    rank = {level: i for i, level in enumerate(LEVELS)}
    return sorted(found, key=lambda pair: rank.get(pair[1].level, len(LEVELS)))


def _day_label(when: datetime, now: datetime) -> str:
    from discordiabot import i18n

    days = (when.date() - now.date()).days
    if days <= 0:
        return _("Aujourd'hui")
    return _("Demain") if days == 1 else i18n.format_day(when)


async def collect(core: "Core", modules: Iterable[Any], now: datetime | None = None) -> Home:
    """Contenu de l'accueil pour ces modules (déjà filtrés : actifs et autorisés)."""
    modules = list(modules)
    tz = ZoneInfo(core.settings.timezone)
    now = (now or datetime.now(timezone.utc)).astimezone(tz)
    home = Home(tasks=await _tasks(modules))
    events: list[tuple[Any, HomeEvent]] = []
    for m in modules:
        events += [(m, e) for e in await _ask(m, m.home_events, [])
                   if (e.live or e.when >= now) and e.when <= now + HORIZON]
        panel = await _ask(m, m.home_panel, None)
        if panel is not None:
            home.panels.append(panel)
        home.facts += [str(f) for f in await _ask(m, m.home_facts, [])]
        if m.home_action:
            home.actions.append((str(m.home_action[0]), m.home_action[1]))
    events.sort(key=lambda pair: (not pair[1].live, pair[1].when))
    home.more_events = max(0, len(events) - MAX_EVENTS)
    for m, event in events[:MAX_EVENTS]:
        label = _("En ce moment") if event.live else _day_label(event.when.astimezone(tz), now)
        if not home.days or home.days[-1][0] != label:
            home.days.append((label, []))
        home.days[-1][1].append((m, event))
    home.actions = home.actions[-2:]
    return home


async def counts(core: "Core", modules: Iterable[Any]) -> dict[str, int]:
    """Nombre de points à traiter par module actif, pour les repères du menu (gardé ``COUNTS_TTL`` secondes)."""
    cached = getattr(core, "home_counts", None)
    if cached is None or time.monotonic() - cached[0] > COUNTS_TTL:
        cached = (time.monotonic(), _count(await _tasks(modules)))
        core.home_counts = cached
    return cached[1]


# --- derniers changements de l'équipe -------------------------------------------------------------------
_CORE_ACTIONS: dict[str, Callable[[str], str]] = {
    "access_rule_save": lambda who: _("%(who)s a modifié les accès de l'équipe", who=who),
    "access_rule_delete": lambda who: _("%(who)s a retiré un accès", who=who),
    "access_preset": lambda who: _("%(who)s a modifié les accès de l'équipe", who=who),
    "locale": lambda who: _("%(who)s a changé la langue du serveur", who=who),
    "setup_basics": lambda who: _("%(who)s a modifié la configuration", who=who),
    "setup_done": lambda who: _("%(who)s a terminé la première configuration", who=who),
    "community_public": lambda who: _("%(who)s a modifié la page publique de la communauté", who=who),
}


def describe_change(core: "Core", row: dict[str, Any]) -> str | None:
    """Ligne du journal d'audit en une phrase ; ``None`` si elle n'apprend rien à l'équipe (connexions, essais…)."""
    action, who = str(row.get("action") or ""), str(row.get("actor") or "")
    if not who or who == "anonyme":  # i18n: ok (valeur stockée en base)
        return None
    if who == "mot de passe":  # i18n: ok (valeur stockée en base)
        who = _("Propriétaire")
    if action in _CORE_ACTIONS:
        return _CORE_ACTIONS[action](who)
    if action == "module_toggle":
        name, _sep, state = str(row.get("details") or "").partition(" -> ")
        module = core.modules.get(name)
        if module is None:
            return None
        if state == "on":
            return _("%(who)s a activé %(module)s", who=who, module=module.title)
        return _("%(who)s a coupé %(module)s", who=who, module=module.title)
    names = [n for n in core.modules if action.startswith(f"{n}_")]
    if not names:
        return None
    name = max(names, key=len)
    title, verb = core.modules[name].title, action[len(name) + 1:]
    if verb.endswith(("create", "add")):
        return _("%(who)s a fait un ajout dans %(module)s", who=who, module=title)
    if verb.endswith(("delete", "remove")):
        return _("%(who)s a fait une suppression dans %(module)s", who=who, module=title)
    if verb.endswith("publish"):
        return _("%(who)s a publié depuis %(module)s", who=who, module=title)
    return _("%(who)s a fait une modification dans %(module)s", who=who, module=title)


async def team_changes(core: "Core", limit: int = MAX_CHANGES) -> list[tuple[str, str]]:
    """(phrase, horodatage UTC) des dernières actions faites depuis le tableau de bord, sans répétition à la suite."""
    from discordiabot.web import auth

    out: list[tuple[str, str]] = []
    for row in await auth.recent_audit(core, 100):
        text = describe_change(core, row)
        if text and (not out or out[-1][0] != text):
            out.append((text, row["ts"]))
        if len(out) == limit:
            break
    return out
