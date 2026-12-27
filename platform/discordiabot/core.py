"""Noyau : relie la base, le bot Discord, les modules et l'interface web."""
from __future__ import annotations

import logging
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from discordiabot import i18n, loader
from discordiabot.config import Settings
from discordiabot.db import Database
from discordiabot.migrations import migrate
from discordiabot.modules.base import Module

log = logging.getLogger("discordiabot")


def discover_modules(settings: Settings | None = None) -> list[type[Module]]:
    """Modules internes ; avec ``settings``, ajoute les modules tiers (voir ``discordiabot.loader``)."""
    return loader.discover(settings)


class RTree(app_commands.CommandTree):
    """Arbre de commandes slash : chaque interaction démarre dans la langue du serveur.

    Une commande peut répondre au membre dans sa propre langue (réponses éphémères) avec
    ``with i18n.using(i18n.locale_from_discord(interaction.locale) or core.locale): …``."""

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        core = getattr(self.client, "core", None)
        i18n.set_locale(core.locale if core is not None else None)
        return True


class RBot(commands.Bot):
    def __init__(self, core: "Core"):
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        intents.presences = bool(core.settings.presence_intent)
        super().__init__(command_prefix=commands.when_mentioned, intents=intents, tree_cls=RTree)
        self.core = core

    async def setup_hook(self) -> None:
        for module in self.core.modules.values():
            try:
                cog = module.cog()
                if cog is not None:
                    await self.add_cog(cog)
            except Exception:  # un module en échec ne doit pas empêcher le bot de démarrer
                log.exception("cog du module %s ignoré", module.name)
        try:
            from discordiabot.privacy import PrivacyCog
            await self.add_cog(PrivacyCog(self.core))
        except Exception:
            log.exception("cog confidentialité ignoré")
        try:
            from discordiabot.profile_cog import ProfileCog
            await self.add_cog(ProfileCog(self.core))
        except Exception:
            log.exception("commande /profil ignorée")
        await self.tree.set_translator(i18n.make_command_translator())
        guild = discord.Object(id=self.core.settings.guild_id)
        self.tree.copy_global_to(guild=guild)
        synced = await self.tree.sync(guild=guild)
        log.info("%d commandes slash synchronisées", len(synced))

    async def on_ready(self) -> None:
        log.info("Connecté en tant que %s", self.user)
        for module in self.core.modules.values():
            try:
                await module.on_ready()
            except Exception:  # un module en échec ne doit pas bloquer les autres
                log.exception("on_ready du module %s", module.name)


COMMUNITY_NAME_MAX = 60


class Core:
    async def export_member(self, user_id: int) -> dict[str, Any]:
        """Données d'un membre dans tous les modules : ``{module: {table: [lignes]}}`` (modules sans donnée omis)."""
        out: dict[str, Any] = {}
        for name, module in self.modules.items():
            try:
                data = await module.export_member(user_id)
            except Exception:  # un module en échec ne doit pas bloquer les autres
                log.exception("export_member du module %s", name)
                continue
            if data:
                out[name] = data
        from discordiabot.web import logins
        # Gardées après un effacement (sécurité du tableau de bord), mais jamais plus de 30 jours.
        if rows := await logins.export_member(self, user_id):
            out["connexions"] = {"web_logins": rows}
        return out

    async def erase_member(self, user_id: int) -> dict[str, dict[str, int]]:
        """Efface les données d'un membre dans tous les modules ; renvoie ``{module: {table: lignes supprimées}}``."""
        report: dict[str, dict[str, int]] = {}
        for name, module in self.modules.items():
            try:
                done = await module.erase_member(user_id)
            except Exception:
                log.exception("erase_member du module %s", name)
                continue
            if done:
                report[name] = done
        total = sum(sum(t.values()) for t in report.values())
        await self.db.audit("rgpd.effacement", f"membre {user_id} : {total} ligne(s) dans {len(report)} module(s)")
        return report

    def __init__(self, settings: Settings, db: Database | None = None):
        self.settings = settings
        self.db = db or Database(settings.db_path)
        self.modules: dict[str, Module] = {}
        self.bot: RBot | None = None
        #: repères du menu : (instant du calcul, {module: points à traiter}) ; voir ``discordiabot.home.counts``
        self.home_counts: tuple[float, dict[str, int]] | None = None
        #: démarrage du bot refusé par Discord : « token » ou « intents » (expliqué sur la page Configuration)
        self.bot_error: str = ""
        #: langue du serveur (tableau de bord, site public, bot) : réglage enregistré, sinon DEFAULT_LOCALE
        self.locale: str = i18n.SOURCE_LOCALE
        self._community_name = ""

    async def start(self, module_classes: list[type[Module]] | None = None, with_bot: bool = True) -> None:
        if self.db.conn is None:
            await self.db.connect()
        await self._load_locale()
        self._community_name = await self.db.get_setting("community_name") or ""
        try:
            n = await self.db.purge_audit(self.settings.audit_retention_days)
            if n:
                log.info("Journal d'audit : %s ligne(s) expirée(s) supprimée(s)", n)
        except Exception:
            log.exception("Purge du journal d'audit impossible")
        for cls in module_classes if module_classes is not None else discover_modules(self.settings):
            try:
                module = cls(self)
                try:
                    if module.locales_dir.is_dir():
                        i18n.register_domain(module.name, module.locales_dir)
                except Exception:
                    log.exception("Catalogues du module %s ignorés", module.name)
                if module.schema:
                    await self.db.executescript(module.schema)
                await migrate(self.db, module)
                await self.db.ensure_module(module.name, module.resolved_default_config(), module.enabled_by_default)
                await module.setup()
            except Exception:  # un module en échec est ignoré, il ne bloque pas le démarrage
                log.exception("Module %s désactivé : échec au démarrage", getattr(cls, "name", cls))
                continue
            self.modules[module.name] = module
        if with_bot:
            self.bot = RBot(self)

    # --- langue ---------------------------------------------------------------------------
    async def _load_locale(self) -> None:
        stored = await self.db.get_setting("locale")
        self.locale = i18n.set_default_locale(stored or self.settings.default_locale)

    @property
    def community_name(self) -> str:
        """Nom affiché aux membres : celui choisi dans Configuration, sinon celui du serveur Discord."""
        guild = None if self._community_name else self.guild()
        return self._community_name or (guild.name if guild else self.settings.brand_name)

    @property
    def custom_community_name(self) -> str:
        return self._community_name

    async def set_community_name(self, name: str) -> str:
        """Enregistre le nom (60 caractères au plus, une seule ligne) ; vide : nom du serveur Discord."""
        self._community_name = " ".join("".join(c if c.isprintable() else " " for c in name).split())[:COMMUNITY_NAME_MAX].strip()
        await self.db.set_setting("community_name", self._community_name)
        return self._community_name

    async def set_locale(self, code: str) -> str | None:
        """Change la langue du serveur ; renvoie le code retenu, ou None si aucun catalogue ne correspond."""
        chosen = i18n.normalize(code)
        if chosen is None:
            return None
        await self.db.set_setting("locale", chosen)
        self.locale = i18n.set_default_locale(chosen)
        return chosen

    # --- accès Discord ----------------------------------------------------------------
    @property
    def connected(self) -> bool:
        return self.bot is not None and self.bot.is_ready()

    def guild(self) -> discord.Guild | None:
        if not self.bot:
            return None
        return self.bot.get_guild(self.settings.guild_id)

    def text_channels(self) -> list[dict[str, Any]]:
        """Salons textuels/annonces pour les listes déroulantes du web : id, name, category."""
        g = self.guild()
        if not g:
            return []
        return [
            {"id": str(c.id), "name": c.name, "category": c.category.name if c.category else ""}
            for c in sorted(g.channels, key=lambda c: (c.category.position if c.category else -1, c.position))
            if isinstance(c, discord.TextChannel)
        ]

    def all_channels(self) -> list[dict[str, Any]]:
        """Tous les salons (texte, vocal, forum…) hors catégories : id, name, category, type."""
        g = self.guild()
        if not g:
            return []
        return [
            {"id": str(c.id), "name": c.name, "category": c.category.name if c.category else "", "type": str(c.type)}
            for c in sorted(g.channels, key=lambda c: (c.category.position if c.category else -1, c.position))
            if not isinstance(c, discord.CategoryChannel)
        ]

    def roles(self) -> list[dict[str, Any]]:
        """Rôles attribuables (hors @everyone et rôles gérés par une intégration)."""
        g = self.guild()
        if not g:
            return []
        return [
            {"id": str(r.id), "name": r.name, "color": str(r.color)}
            for r in sorted(g.roles, key=lambda r: -r.position)
            if not r.is_default() and not r.managed
        ]

    def channel(self, channel_id: int | str | None) -> discord.abc.Messageable | None:
        if not channel_id or not self.bot:
            return None
        return self.bot.get_channel(int(channel_id))

    async def sync_commands(self) -> int:
        """Resynchronise les commandes slash du serveur (après ajout/retrait dynamique). Renvoie le nombre."""
        if not self.connected:
            return 0
        guild = discord.Object(id=self.settings.guild_id)
        self.bot.tree.copy_global_to(guild=guild)
        return len(await self.bot.tree.sync(guild=guild))

    async def emit_log(self, embed: discord.Embed, category: str = "general") -> None:
        """Envoie un embed dans le salon de logs (délégué au module logs, no-op s'il est inactif)."""
        logs = self.modules.get("logs")
        if logs is None or not hasattr(logs, "send_log"):
            return
        try:
            if await logs.is_enabled():
                await logs.send_log(embed, category)
        except Exception:
            log.exception("emit_log")
