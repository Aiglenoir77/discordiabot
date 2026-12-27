"""Fixtures communes : un Core sans bot (base en mémoire) et un client web connecté."""
from __future__ import annotations

import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

# Les tests ne doivent JAMAIS écrire dans data/ddragon (images et caches de production) : dossier temporaire,
# défini avant l'import des modules (le chemin est lu à l'import).
os.environ.setdefault("DISCORDIABOT_DDRAGON_DIR", tempfile.mkdtemp(prefix="discordiabot-ddragon-test-"))
os.environ.setdefault("DISCORDIABOT_CLIPS_DIR", tempfile.mkdtemp(prefix="discordiabot-clips-test-"))

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient

from discordiabot.config import Settings
from discordiabot.core import Core, discover_modules
from discordiabot.db import Database
from discordiabot.web.app import create_app


@pytest.fixture(autouse=True)
def _isolate_dotenv(monkeypatch):
    """Empêche les tests de charger platform/.env (isolation et confidentialité)."""
    monkeypatch.setattr("discordiabot.config.load_dotenv", lambda *a, **kw: None)


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        token=None, guild_id=800000000000002000, db_path=tmp_path / "test.db",
        web_host="127.0.0.1", web_port=0, dashboard_password="test", secret_key="x" * 32,
        timezone="Europe/Paris",
    )


@pytest_asyncio.fixture
async def core(tmp_path):
    """Core avec tous les modules découverts, sans connexion Discord."""
    c = Core(make_settings(tmp_path), Database(tmp_path / "test.db"))
    await c.start(discover_modules(), with_bot=False)
    yield c
    await c.db.close()


@contextmanager
def _make_client(tmp_path: Path, names: list[str] | None = None, db_name: str = "web.db"):
    """Construit un TestClient connecté, avec tous les modules ou seulement ceux nommés."""
    import asyncio

    classes = [cls for cls in discover_modules() if names is None or cls.name in names]
    c = Core(make_settings(tmp_path), Database(tmp_path / db_name))
    # Les routeurs de modules sont montés à la création de l'app : on initialise d'abord les modules
    # (tables, config) dans une boucle à part, puis on rouvre la base dans la boucle du TestClient.
    # Ne jamais garder de référence à core.db dans un module : toujours passer par self.core.db.
    asyncio.run(c.start(classes, with_bot=False))
    asyncio.run(c.db.close())
    c.db = Database(tmp_path / db_name)

    app = create_app(c)

    @app.on_event("startup")
    async def _connect():
        await c.db.connect()

    @app.on_event("shutdown")
    async def _close():
        await c.db.close()

    with TestClient(app) as tc:
        r = tc.post("/login", data={"password": "test"}, follow_redirects=False)
        assert r.status_code == 303
        tc.core = c  # accès au Core depuis les tests
        yield tc


@pytest.fixture
def client(tmp_path):
    """Client HTTP connecté au tableau de bord, tous modules chargés."""
    with _make_client(tmp_path) as tc:
        yield tc


@pytest.fixture
def client_factory(tmp_path):
    """Usage : with client_factory(["levels"]) as c: ...  (seulement les modules nommés)."""
    def factory(names: list[str] | None = None, db_name: str = "web.db"):
        return _make_client(tmp_path, names, db_name)
    return factory
