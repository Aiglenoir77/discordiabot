"""L3d : le module d'exemple « hello » est chargé par les deux voies (dossier, entry point) et fonctionne de bout en bout."""
from __future__ import annotations

import asyncio
import importlib
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from discordiabot import testing
from discordiabot.core import Core, discover_modules
from discordiabot.db import Database
from discordiabot.web.app import create_app

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "hello"


def hello_class(settings):
    return next(c for c in discover_modules(settings) if c.name == "hello")


@pytest.fixture
def folder_cls(tmp_path):
    return hello_class(testing.make_settings(tmp_path, extra_modules=(str(EXAMPLE),)))


@pytest.fixture
def ep_cls(tmp_path, monkeypatch):
    """Entry point réel : un dossier ``*.dist-info`` posé sur sys.path, comme après ``pip install``."""
    site = tmp_path / "site"
    dist = site / "discordiabot_hello-1.0.0.dist-info"
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text("Metadata-Version: 2.1\nName: discordiabot-hello\nVersion: 1.0.0\n")
    (dist / "entry_points.txt").write_text("[discordiabot.modules]\nhello = hello:HelloModule\n")
    monkeypatch.syspath_prepend(str(site))
    monkeypatch.syspath_prepend(str(EXAMPLE))
    importlib.invalidate_caches()
    monkeypatch.delitem(sys.modules, "hello", raising=False)
    cls = hello_class(testing.make_settings(tmp_path))
    yield cls
    sys.modules.pop("hello", None)


def test_charge_par_dossier(folder_cls):
    assert folder_cls.external is True and folder_cls.enabled_by_default is False
    assert folder_cls.__module__ == "discordiabot_ext.hello" and folder_cls.version == "1.0.0"


def test_charge_par_entry_point(ep_cls):
    assert ep_cls.__module__ == "hello" and ep_cls.external is True and ep_cls.enabled_by_default is False


def test_contrat_valide(folder_cls):
    assert folder_cls.validate(external=True) == []


def test_absent_sans_configuration(tmp_path):
    assert "hello" not in {c.name for c in discover_modules(testing.make_settings(tmp_path))}


def test_liste_blanche(tmp_path):
    s = testing.make_settings(tmp_path, extra_modules=(str(EXAMPLE),), allowed_modules=frozenset({"autre"}))
    assert "hello" not in {c.name for c in discover_modules(s)}


async def test_salut_compte_et_migration(tmp_path, folder_cls):
    core = await testing.make_core(tmp_path, [folder_cls])
    try:
        module = core.modules["hello"]
        assert await module.greet(42, "Ana") == ("Bonjour Ana !", 1)
        assert await module.greet(42, "Ana") == ("Bonjour Ana !", 2)
        row = await core.db.fetchone("SELECT n, last_at FROM hello_greetings WHERE user_id = '42'")
        assert row["n"] == 2 and row["last_at"]  # la colonne vient de la migration
        assert (await core.db.fetchone("SELECT version FROM module_schema WHERE module = 'hello'"))["version"] == 1
        await module.update_config(greeting="Salut {user} {0.__class__}")
        assert (await module.greet(1, "Bob"))[0] == "Salut Bob {0.__class__}"  # pas d'évaluation du gabarit
    finally:
        await core.db.close()


async def test_commande_slash(tmp_path, folder_cls):
    core = await testing.make_core(tmp_path, [folder_cls])
    try:
        module = core.modules["hello"]
        cog = module.cog()
        send = AsyncMock()
        inter = SimpleNamespace(user=SimpleNamespace(id=7, display_name="Ana"), response=SimpleNamespace(send_message=send))
        await cog.hello.callback(cog, inter)  # désactivé par défaut (module tiers)
        send.assert_awaited_with("Ce module est désactivé.", ephemeral=True)
        await core.db.set_module_enabled("hello", True)
        await cog.hello.callback(cog, inter)
        send.assert_awaited_with("Bonjour Ana !")
    finally:
        await core.db.close()


def test_page_web_et_enregistrement(tmp_path, folder_cls):
    core = Core(testing.make_settings(tmp_path), Database(tmp_path / "w.db"))
    asyncio.run(core.start([folder_cls], with_bot=False))
    asyncio.run(core.db.close())
    core.db = Database(tmp_path / "w.db")
    app = create_app(core)

    @app.on_event("startup")
    async def _up():
        await core.db.connect()

    @app.on_event("shutdown")
    async def _down():
        await core.db.close()

    with TestClient(app) as c:
        assert c.post("/login", data={"password": "test"}, follow_redirects=False).status_code == 303
        assert "/modules/hello" not in c.get("/").text and "module tiers" in c.get("/extensions").text
        c.post("/modules/hello/toggle")
        home = c.get("/")
        assert '<div class="nav-label">Exemples</div>' in home.text and "/modules/hello" in home.text
        page = c.get("/modules/hello")
        assert page.status_code == 200 and "Module tiers non audité" in page.text and "Bonjour {user} !" in page.text
        assert "Personne n&#39;a encore utilisé /hello" in page.text or "Personne n'a encore utilisé /hello" in page.text
        r = c.post("/modules/hello/save", data={"greeting": "Coucou {user}"}, follow_redirects=True)
        assert "Message enregistré" in r.text and "Coucou {user}" in r.text
        r = c.post("/modules/hello/save", data={"greeting": "x" * 201}, follow_redirects=True)
        assert "entre 1 et 200" in r.text and "Coucou {user}" in r.text
        assert c.get("/modules/hello").headers["content-security-policy"].count("ddragon") == 0


def test_un_module_casse_ne_bloque_pas_hello(tmp_path, folder_cls):
    broken = type("Broken", (folder_cls.__mro__[1],), {"name": "casse", "title": "Casse", "schema": "CREATE TABLE casse_t (",
                                                       "external": True})
    core = asyncio.run(testing.make_core(tmp_path, [broken, folder_cls]))
    try:
        assert list(core.modules) == ["hello"]
    finally:
        asyncio.run(core.db.close())
    c = sqlite3.connect(tmp_path / "test.db")
    assert c.execute("SELECT module FROM module_schema").fetchall() == [("hello",)]
    c.close()
