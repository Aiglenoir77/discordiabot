"""Construction et enregistrement dynamiques des commandes slash personnalisées."""
import logging
from typing import TYPE_CHECKING, Any, Awaitable, Callable

import discord
from discord import app_commands
from discord.app_commands import locale_str

from discordiabot.i18n import _

from . import logic

if TYPE_CHECKING:
    from .module import CustomCommandsModule

log = logging.getLogger("discordiabot.customcmds")

#: handler(interaction, nom_de_commande, texte)
Handler = Callable[[discord.Interaction, str, str], Awaitable[None]]


def build_slash_command(name: str, description: str, handler: Handler) -> app_commands.Command:
    """Commande slash générique : option texte facultative « texte » (→ {args}) ; délègue à ``handler``."""

    async def callback(interaction: discord.Interaction, texte: str | None = None) -> None:
        await handler(interaction, name, texte or "")

    app_commands.rename(texte=locale_str("texte"))(callback)
    app_commands.describe(texte=locale_str("Texte transmis à la commande (variable {args})"))(callback)
    desc = (description or logic.DEFAULT_DESCRIPTION).strip()[: logic.DESCRIPTION_MAX] or logic.DEFAULT_DESCRIPTION
    cmd = app_commands.Command(name=name, description=desc, callback=callback)
    cmd.extras["customcmds"] = True
    return cmd


class SlashRegistry:
    """Garde la liste des commandes slash personnalisées présentes dans bot.tree (pour le serveur)."""

    def __init__(self, module: "CustomCommandsModule"):
        self.module = module
        #: nom -> description enregistrée
        self.registered: dict[str, str] = {}
        #: vrai si l'arbre a changé sans avoir été synchronisé avec Discord
        self.dirty = False
        self.skipped: list[str] = []

    @property
    def core(self):
        return self.module.core

    def _guild(self) -> discord.Object:
        return discord.Object(id=self.core.settings.guild_id)

    def bot_command_names(self, tree: Any | None = None) -> set[str]:
        """Commandes slash du bot (globales + serveur) qui ne sont pas gérées par ce module."""
        if tree is None:
            bot = self.core.bot
            if bot is None:
                return set()
            tree = bot.tree
        names = {c.name for c in tree.get_commands()}
        names |= {c.name for c in tree.get_commands(guild=self._guild()) if c.name not in self.registered}
        return names

    async def reconcile(self, tree: Any | None = None) -> bool:
        """Met bot.tree en accord avec la base. Renvoie True si l'arbre a changé."""
        if tree is None:
            if self.core.bot is None:
                return False
            tree = self.core.bot.tree
        guild = self._guild()
        others = self.bot_command_names(tree)
        capacity = max(0, logic.SLASH_LIMIT - len(others))
        desired: dict[str, str] = {}
        self.skipped = []
        for row in await self.module.repo.slash_commands():
            name = row["name"].lower()
            if not logic.is_valid_name(name) or name in others or name in logic.RESERVED_NAMES:
                self.skipped.append(name)
                continue
            if len(desired) >= capacity:
                self.skipped.append(name)
                continue
            desired[name] = (row["description"] or logic.DEFAULT_DESCRIPTION)[: logic.DESCRIPTION_MAX]
        if self.skipped:
            log.warning("Commandes slash personnalisées ignorées (conflit ou limite) : %s", ", ".join(self.skipped))
        changed = False
        for name in list(self.registered):
            if name not in desired:
                tree.remove_command(name, guild=guild)
                del self.registered[name]
                changed = True
        for name, desc in desired.items():
            if self.registered.get(name) == desc:
                continue
            tree.add_command(build_slash_command(name, desc, self.module.handle_slash), guild=guild, override=True)
            self.registered[name] = desc
            changed = True
        if changed:
            self.dirty = True
        return changed

    def unregister_all(self) -> None:
        bot = self.core.bot
        if bot is None:
            return
        for name in list(self.registered):
            bot.tree.remove_command(name, guild=self._guild())
        self.registered.clear()

    async def apply(self) -> tuple[str, str] | None:
        """Après une modification web : enregistre et synchronise si nécessaire.

        Renvoie (type de flash, message) ou None si les commandes slash ne sont pas concernées."""
        try:
            await self.reconcile()
        except Exception:
            log.exception("Enregistrement des commandes slash")
            return "error", _("Erreur lors de l'enregistrement des commandes slash (voir les journaux).")
        if not self.dirty:
            return None
        if not self.core.connected:
            return "info", _("Commandes slash : modification appliquée au prochain démarrage du bot.")
        return await self.sync()

    async def sync(self) -> tuple[str, str]:
        try:
            n = await self.core.sync_commands()
        except discord.HTTPException as e:
            log.warning("Synchronisation des commandes slash : %s", e)
            return "error", _("Synchronisation des commandes slash refusée par Discord (%(status)s).", status=e.status)
        except Exception:
            log.exception("Synchronisation des commandes slash")
            return "error", _("Échec de la synchronisation des commandes slash (voir les journaux).")
        self.dirty = False
        msg = _("Commandes slash synchronisées avec Discord (%(n)s au total).", n=n)
        if self.skipped:
            msg += " " + _("Ignorées (conflit ou limite) : %(names)s.", names=", ".join(self.skipped))
        return "ok", msg
