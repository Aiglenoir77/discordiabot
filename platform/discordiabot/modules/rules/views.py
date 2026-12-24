"""Vue persistante du bouton « J'accepte le règlement »."""
from __future__ import annotations

from typing import TYPE_CHECKING

import discord

from discordiabot.i18n import lazy_gettext

if TYPE_CHECKING:
    from discordiabot.modules.rules import RulesModule

#: identifiant fixe : permet à discord.py de router les clics même après un redémarrage
CUSTOM_ID = "rbot:rules:accept"
DEFAULT_LABEL = lazy_gettext("✅ J'accepte le règlement")


class RulesView(discord.ui.View):
    """Vue sans délai d'expiration ; le clic est délégué à ``RulesModule.handle_accept``."""

    def __init__(self, module: "RulesModule", label: str | None = None):
        super().__init__(timeout=None)
        self.module = module
        button = discord.ui.Button(
            label=(label or module.default_label())[:80],
            style=discord.ButtonStyle.success,
            custom_id=CUSTOM_ID,
        )
        button.callback = self._on_click
        self.add_item(button)

    async def _on_click(self, interaction: discord.Interaction) -> None:
        await self.module.handle_accept(interaction)
