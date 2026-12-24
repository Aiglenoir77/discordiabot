"""Aides de test pour les modules (internes et tiers) : un ``Core`` sans connexion Discord, base temporaire."""
from __future__ import annotations

import dataclasses
from pathlib import Path

from discordiabot.config import Settings
from discordiabot.core import Core
from discordiabot.db import Database
from discordiabot.modules.base import Module


def make_settings(tmp_path: Path, **overrides) -> Settings:
    """Réglages de test : aucun jeton, identifiants fictifs, base dans ``tmp_path``."""
    base = Settings(
        token=None, guild_id=800000000000002000, db_path=tmp_path / "test.db",
        web_host="127.0.0.1", web_port=0, dashboard_password="test", secret_key="x" * 32,
        timezone="Europe/Paris",
    )
    return dataclasses.replace(base, **overrides)


async def make_core(tmp_path: Path, classes: list[type[Module]], **overrides) -> Core:
    """Démarre un ``Core`` avec les modules donnés, sans bot. Fermer ensuite avec ``await core.db.close()``."""
    core = Core(make_settings(tmp_path, **overrides), Database(tmp_path / "test.db"))
    await core.start(classes, with_bot=False)
    return core
