"""Découverte des modules : internes (``discordiabot.modules.*``) puis externes (dossiers et entry points).

Un module externe est du code Python exécuté dans le processus du bot, avec tous ses droits (jeton, base,
fichiers, réseau) : aucun bac à sable n'est possible. Il n'est donc chargé qu'à la demande explicite de
l'administrateur (``DISCORDIABOT_EXTRA_MODULES`` ou installation pip), peut être restreint par liste blanche
(``DISCORDIABOT_ALLOWED_MODULES``), est journalisé avec l'empreinte SHA-256 de son fichier et reste désactivé tant que
l'administrateur ne l'active pas.
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import inspect
import logging
import pkgutil
import sys
import types
from importlib.metadata import entry_points
from pathlib import Path
from typing import TYPE_CHECKING

from discordiabot.modules.base import Module

if TYPE_CHECKING:
    from discordiabot.config import Settings

log = logging.getLogger("discordiabot.loader")

ENTRY_POINT_GROUP = "discordiabot.modules"
EXT_PACKAGE = "discordiabot_ext"


def discover_internal() -> list[type[Module]]:
    """Trouve chaque sous-paquet de discordiabot.modules qui expose MODULE."""
    import discordiabot.modules as pkg

    found: list[type[Module]] = []
    for info in sorted(pkgutil.iter_modules(pkg.__path__), key=lambda i: i.name):
        if not info.ispkg:
            continue
        mod = importlib.import_module(f"discordiabot.modules.{info.name}")
        cls = getattr(mod, "MODULE", None)
        if cls is None:
            log.warning("Module %s ignoré : pas de MODULE", info.name)
            continue
        found.append(cls)
    return found


def _sha256(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return "inconnu"


def _load_dir_module(folder: Path) -> type[Module]:
    """Charge ``<folder>/__init__.py`` sous l'espace ``discordiabot_ext.<nom>`` (hors de sys.path) et renvoie MODULE."""
    if EXT_PACKAGE not in sys.modules:
        sys.modules[EXT_PACKAGE] = types.ModuleType(EXT_PACKAGE)
    qualified = f"{EXT_PACKAGE}.{folder.name}"
    spec = importlib.util.spec_from_file_location(
        qualified, folder / "__init__.py", submodule_search_locations=[str(folder)])
    if spec is None or spec.loader is None:
        raise ImportError(f"impossible de charger {folder}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[qualified] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(qualified, None)
        raise
    cls = getattr(module, "MODULE", None)
    if cls is None:
        raise ImportError("pas de MODULE")
    return cls


def _dir_candidates(roots: tuple[str, ...]) -> list[tuple[str, Path | None, type[Module] | None]]:
    out: list[tuple[str, Path | None, type[Module] | None]] = []
    for root in roots:
        base = Path(root).expanduser()
        if not base.is_dir():
            log.warning("DISCORDIABOT_EXTRA_MODULES : dossier introuvable (%s)", base)
            continue
        for folder in sorted(p for p in base.iterdir() if p.is_dir() and (p / "__init__.py").is_file()):
            if folder.name.startswith(("_", ".")):
                continue
            label = f"dossier {folder}"
            try:
                out.append((label, folder / "__init__.py", _load_dir_module(folder)))
            except Exception:
                log.exception("Module externe ignoré (%s) : échec du chargement", label)
    return out


def _entry_point_candidates() -> list[tuple[str, Path | None, type[Module] | None]]:
    out: list[tuple[str, Path | None, type[Module] | None]] = []
    for ep in sorted(entry_points(group=ENTRY_POINT_GROUP), key=lambda e: e.name):
        label = f"entry point {ep.name}"
        try:
            cls = ep.load()
            src = inspect.getsourcefile(cls) if isinstance(cls, type) else None
            out.append((label, Path(src) if src else None, cls))
        except Exception:
            log.exception("Module externe ignoré (%s) : échec du chargement", label)
    return out


def _accept(label: str, path: Path | None, cls: object, settings: "Settings", modules: dict[str, type[Module]],
            internal_names: set[str]) -> type[Module] | None:
    if not (isinstance(cls, type) and issubclass(cls, Module)):
        log.error("Module externe ignoré (%s) : MODULE n'est pas une sous-classe de Module", label)
        return None
    name = cls.name
    allowed = settings.allowed_modules
    if allowed is not None and name not in allowed:
        log.warning("Module externe %r ignoré (%s) : absent de DISCORDIABOT_ALLOWED_MODULES", name, label)
        return None
    errors = cls.validate(external=True)
    if errors:
        log.error("Module externe %r ignoré (%s) : %s", name, label, " ; ".join(errors))
        return None
    if name in modules:
        if name in internal_names and settings.allow_override:
            log.warning("Module interne %r remplacé par un module externe (%s) : DISCORDIABOT_ALLOW_OVERRIDE=1", name, label)
        else:
            log.error("Module externe %r ignoré (%s) : le nom est déjà pris (le premier gagne)", name, label)
            return None
    cls.external = True
    cls.enabled_by_default = False  # jamais actif sans action de l'administrateur
    log.warning("Module tiers non audité chargé : %s %s (%s) sha256=%s", name, cls.version, label,
                _sha256(path) if path else "inconnu")
    return cls


def _resolve_dependencies(modules: dict[str, type[Module]]) -> list[type[Module]]:
    """Retire les modules dont une dépendance obligatoire manque, puis range les autres après leurs dépendances."""
    changed = True
    while changed:
        changed = False
        for name, cls in list(modules.items()):
            missing = [dep for dep in cls.requires_modules if dep not in modules]
            if missing:
                log.error("Module %r désactivé : modules requis absents (%s)", name, ", ".join(missing))
                del modules[name]
                changed = True
    ordered: list[type[Module]] = []
    placed: set[str] = set()
    pending = list(modules.values())
    while pending:
        progress = False
        for cls in list(pending):
            if all(dep in placed for dep in cls.requires_modules):
                ordered.append(cls)
                placed.add(cls.name)
                pending.remove(cls)
                progress = True
        if not progress:  # dépendance circulaire : on charge dans l'ordre d'arrivée, avec une erreur
            log.error("Dépendances circulaires entre modules : %s", ", ".join(c.name for c in pending))
            ordered.extend(pending)
            break
    return ordered


def discover(settings: "Settings | None" = None) -> list[type[Module]]:
    """Modules internes, puis externes si ``settings`` est fourni (dossiers, puis entry points)."""
    internal = discover_internal()
    if settings is None:
        return internal
    modules: dict[str, type[Module]] = {}
    for cls in internal:
        modules.setdefault(cls.name, cls)
    internal_names = set(modules)
    candidates = _dir_candidates(settings.extra_modules) + _entry_point_candidates()
    for label, path, cls in candidates:
        accepted = _accept(label, path, cls, settings, modules, internal_names)
        if accepted is not None:
            modules[accepted.name] = accepted
    return _resolve_dependencies(modules)
