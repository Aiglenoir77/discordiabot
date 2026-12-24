"""API stable pour les modules (internes et tiers).

Tout ce qui n'est pas réexporté ici est interne et peut changer sans préavis. Version du contrat : ``__version__``
(semver ; un module déclare la plage compatible dans ``requires_core``).
"""
from __future__ import annotations

from discordiabot import __version__
from discordiabot.core import Core
from discordiabot.home import HomeEvent, HomePanel, HomeTask
from discordiabot.modules.base import Module

__all__ = ["Core", "HomeEvent", "HomePanel", "HomeTask", "Module", "__version__"]
