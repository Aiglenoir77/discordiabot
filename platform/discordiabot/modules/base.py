"""Interface commune à tous les modules.

Un module vit dans ``discordiabot/modules/<nom>/__init__.py`` et expose ``MODULE = MaClasse``.
"""
from __future__ import annotations

import inspect
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from discord.ext import commands
from fastapi import APIRouter
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

import discordiabot
from discordiabot import i18n
from discordiabot.home import HomeEvent, HomePanel, HomeTask

if TYPE_CHECKING:
    from discordiabot.core import Core

HOST_RE = re.compile(r"^https://[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]{1,5})?$")
NAME_RE = re.compile(r"^[a-z0-9_]{2,32}$")
_CREATE_TABLE_RE = re.compile(
    r"(?:CREATE\s+(?:VIRTUAL\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?|ALTER\s+TABLE\s+|DROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?)"
    r"[\"`\[]?(\w+)", re.IGNORECASE)


_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _member_where(table: str, columns: tuple[str, ...]) -> str:
    """Clause WHERE des colonnes d'identifiant membre ; refuse tout nom qui ne soit pas un identifiant SQL simple."""
    if not columns or not _IDENT_RE.match(table) or not all(_IDENT_RE.match(c) for c in columns):
        raise ValueError(f"member_data invalide : {table!r} {columns!r}")
    return " OR ".join(f"{c} = ?" for c in columns)


def _resolve(value: Any) -> Any:
    """Remplace récursivement les ``LazyString`` par leur texte dans la langue courante."""
    if isinstance(value, i18n.LazyString):
        return str(value)
    if isinstance(value, dict):
        return {k: _resolve(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_resolve(v) for v in value]
    return value


class Module:
    #: identifiant court, = nom du dossier (ex. "moderation")
    name: str = ""
    #: titre affiché dans l'interface
    title: str = ""
    #: une phrase de description pour la page Extensions
    description: str = ""
    #: emoji affiché dans le menu
    icon: str = "🧩"
    #: icône au trait du menu et de l'accueil (nom de ``discordiabot.web.icons.ICONS``) ; vide : l'emoji ``icon``
    glyph: str = ""
    #: bouton proposé en haut de l'accueil : ``(texte, adresse)``
    home_action: tuple[Any, str] | None = None
    #: activé à la première installation ?
    enabled_by_default: bool = False
    #: configuration par défaut (fusionnée avec la config stockée : les nouvelles clés apparaissent)
    default_config: dict[str, Any] = {}
    #: permissions Discord dont le module a besoin (noms de ``discord.Permissions``), vérifiées par la page Configuration
    bot_permissions: tuple[str, ...] = ()
    #: SQL "CREATE TABLE IF NOT EXISTS ..." pour les tables propres au module (préfixées par son nom)
    schema: str = ""
    #: métadonnées (semver pour ``version``) ; ``group`` classe le module dans le menu du
    #: tableau de bord et la page Extensions (rubriques connues : ``discordiabot.web.nav.GROUPS``, dont « Jeux »)
    version: str = "0.0.0"
    author: str = ""
    license: str = ""
    homepage: str = ""
    group: str = "Autres"
    #: rang dans son groupe de navigation (croissant)
    nav_order: int = 100
    #: ce module fournit la page d'accueil du site public (redirection de ``/``) ; à défaut, le premier module public
    public_home: bool = False
    #: hôtes https supplémentaires autorisés pour les images (CSP ``img-src``), ex. ``("https://cdn.example.org",)``
    csp_img_hosts: tuple[str, ...] = ()
    #: plage de versions du cœur (PEP 440) comparée à ``discordiabot.__version__``
    requires_core: str = ">=1,<2"
    #: modules devant être présents (sinon ce module est désactivé) / utilisés s'ils sont présents
    requires_modules: tuple[str, ...] = ()
    optional_modules: tuple[str, ...] = ()
    #: migrations de schéma ordonnées (SQL ou ``async def (conn)``), appliquées après ``schema`` ; voir ``discordiabot.migrations``
    migrations: tuple[Any, ...] = ()
    #: posé par le chargeur : True pour un module tiers (dossier ou entry point)
    external: bool = False
    #: données personnelles par membre (RGPD) : ``{table: (colonne_id_membre, …)}``. Les lignes de ces tables dont une
    #: colonne vaut l'id du membre sont exportées (``/donnees exporter``) puis effacées (``/donnees effacer``)
    member_data: dict[str, tuple[str, ...]] = {}
    #: tables de ``member_data`` exportées mais **conservées** à l'effacement (intérêt légitime, ex. modération)
    member_keep: tuple[str, ...] = ()

    def __init__(self, core: "Core"):
        self.core = core

    # --- points d'extension -------------------------------------------------------
    def cog(self) -> commands.Cog | None:
        """Cog discord.py (événements, commandes slash). None si aucun."""
        return None

    def router(self) -> APIRouter | None:
        """Routeur FastAPI, monté sous /modules/<nom>. La route "" (GET) est la page de réglages."""
        return None

    def public_router(self) -> APIRouter | None:
        """Routeur FastAPI public (sans connexion), monté sous /public/<nom>. None si aucun."""
        return None

    async def robots_txt(self) -> str | None:
        """Contenu de /robots.txt du site public si ce module le fournit (le premier qui répond l'emporte)."""
        return None

    # Accueil du tableau de bord : appelé seulement si le module est actif et ouvert à la personne connectée.
    async def home_tasks(self) -> list[HomeTask]:
        """Ce qui attend l'équipe (« À traiter », et repère du menu). Rapide : au plus quelques requêtes SQL."""
        return []

    async def home_events(self) -> list[HomeEvent]:
        """Ce qui arrive dans les sept jours (« À venir »)."""
        return []

    async def home_panel(self) -> HomePanel | None:
        """Une carte pleine largeur dessinée par un gabarit du module."""
        return None

    async def home_facts(self) -> list[str]:
        """Faits courts affichés sous le nom de la communauté (ex. « 63 en ligne »)."""
        return []

    async def setup(self) -> None:
        """Appelé après la création des tables, avant la connexion du bot."""

    async def on_ready(self) -> None:
        """Appelé quand le bot est connecté (ex. réenregistrer des vues persistantes)."""

    async def on_shutdown(self) -> None:
        """Appelé à l'arrêt du service, avant la fermeture de la base."""

    @classmethod
    def validate(cls, external: bool = False) -> list[str]:
        """Contrôle le contrat du module ; renvoie la liste des erreurs (vide = valide).

        Pour un module tiers (``external``), les tables créées par ``schema`` doivent être préfixées par ``<nom>_``."""
        errors: list[str] = []
        if not NAME_RE.match(cls.name or ""):
            errors.append("name doit correspondre à [a-z0-9_]{2,32}")
        if not cls.title:
            errors.append("title est obligatoire")
        try:
            Version(cls.version)
        except InvalidVersion:
            errors.append(f"version invalide ({cls.version!r})")
        try:
            if discordiabot.__version__ not in SpecifierSet(cls.requires_core):
                errors.append(f"incompatible avec le cœur {discordiabot.__version__} (requires_core={cls.requires_core})")
        except InvalidSpecifier:
            errors.append(f"requires_core invalide ({cls.requires_core!r})")
        for host in cls.csp_img_hosts:
            if not HOST_RE.match(host):
                errors.append(f"csp_img_hosts : hôte invalide ({host!r}), attendu https://hôte[:port]")
        for i, step in enumerate(cls.migrations, 1):
            if not isinstance(step, str) and not callable(step):
                errors.append(f"migration {i} : une chaîne SQL ou une fonction async est attendue")
        if external and cls.name:
            sql = [cls.schema or "", *(s for s in cls.migrations if isinstance(s, str))]
            for table in (t for chunk in sql for t in _CREATE_TABLE_RE.findall(chunk)):
                if not table.startswith(f"{cls.name}_"):
                    errors.append(f"la table {table!r} doit être préfixée par {cls.name}_")
        return errors

    # --- données personnelles (RGPD) -------------------------------------------------
    async def export_member(self, user_id: int) -> dict[str, list[dict[str, Any]]]:
        """Données du membre, par table. Les identifiants de compte Riot (``puuid``) ne sont jamais exportés."""
        out: dict[str, list[dict[str, Any]]] = {}
        for table, columns in self.member_data.items():
            where = _member_where(table, columns)
            rows = await self.core.db.fetchall(f"SELECT * FROM {table} WHERE {where}", (user_id,) * len(columns))
            if rows:
                out[table] = [{k: v for k, v in row.items() if k != "puuid"} for row in rows]
        return out

    async def erase_member(self, user_id: int) -> dict[str, int]:
        """Efface les données du membre (hors ``member_keep``) ; renvoie le nombre de lignes supprimées par table."""
        done: dict[str, int] = {}
        for table, columns in self.member_data.items():
            if table in self.member_keep:
                continue
            where = _member_where(table, columns)
            count = await self.core.db.execute_count(f"DELETE FROM {table} WHERE {where}", (user_id,) * len(columns))
            if count:
                done[table] = count
        return done

    # --- helpers ------------------------------------------------------------------
    @property
    def templates_dir(self) -> Path:
        """Dossier ``templates`` à côté du fichier qui définit la classe (surchargeable)."""
        return Path(inspect.getfile(type(self))).resolve().parent / "templates"

    @property
    def locales_dir(self) -> Path:
        """Dossier ``locales`` (catalogues gettext, domaine = nom du module) à côté du fichier de la classe."""
        return Path(inspect.getfile(type(self))).resolve().parent / "locales"

    def server_locale(self):
        """``with self.server_locale(): …`` : texte dans la langue du serveur (journaux du staff, messages publiés)."""
        return i18n.using(getattr(self.core, "locale", None))

    def member_locale(self, interaction: Any):
        """``with self.member_locale(interaction): …`` : réponse dans la langue du client Discord du membre,
        à défaut celle du serveur."""
        return i18n.using(i18n.locale_from_discord(str(getattr(interaction, "locale", "") or "")) or
                          getattr(self.core, "locale", None))

    def resolved_default_config(self) -> dict[str, Any]:
        """``default_config`` avec les textes ``lazy_gettext`` résolus dans la langue du serveur."""
        with self.server_locale():
            return _resolve(self.default_config)

    async def get_config(self) -> dict[str, Any]:
        row = await self.core.db.get_module_row(self.name)
        stored = row["config"] if row else {}
        defaults = self.resolved_default_config()
        merged = {**defaults, **stored}
        # Fusion d'un niveau pour les dictionnaires imbriqués : les nouvelles sous-clés par défaut apparaissent.
        for key, default in defaults.items():
            if isinstance(default, dict) and isinstance(stored.get(key), dict):
                merged[key] = {**default, **stored[key]}
        return merged

    async def set_config(self, config: dict[str, Any]) -> None:
        await self.core.db.set_module_config(self.name, config)

    async def update_config(self, **changes: Any) -> dict[str, Any]:
        cfg = await self.get_config()
        cfg.update(changes)
        await self.set_config(cfg)
        return cfg

    async def is_enabled(self) -> bool:
        row = await self.core.db.get_module_row(self.name)
        return bool(row and row["enabled"])
