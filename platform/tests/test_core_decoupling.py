"""L3b : le cœur ne connaît plus « lol » (accueil public, robots.txt, CSP, navigation) ; tout passe par le contrat Module."""
from __future__ import annotations

import re

import pytest

from discordiabot.core import discover_modules
from discordiabot.modules.base import Module
from discordiabot.web import security
from conftest import _make_client


def test_csp_de_base_sans_hote_de_module():
    csp = security.build_csp()
    assert "ddragon" not in csp and "https://cdn.discordapp.com" in csp and "script-src 'self'" in csp


def test_csp_ajoute_les_hotes_des_modules():
    assert "img-src 'self' data: https://cdn.discordapp.com https://img.example.org;" in security.build_csp(("https://img.example.org",))


def test_lol_declare_ses_besoins_au_lieu_du_coeur():
    lol = next(c for c in discover_modules() if c.name == "lol")
    assert lol.public_home is True
    assert lol.csp_img_hosts == ("https://ddragon.leagueoflegends.com",)


@pytest.mark.parametrize("host,ok", [
    ("https://cdn.example.org", True), ("https://cdn.example.org:8443", True),
    ("http://cdn.example.org", False), ("https://*.example.org", False),
    ("https://a.org; script-src *", False), ("https://a.org b.org", False), ("'unsafe-eval'", False),
])
def test_validation_des_hotes_csp(host, ok):
    class M(Module):
        name = "csp_demo"
        title = "Demo"
        csp_img_hosts = (host,)
    assert (M.validate() == []) is ok


def test_en_tete_csp_issu_des_modules(client):
    csp = client.get("/login").headers["content-security-policy"]
    assert "https://ddragon.leagueoflegends.com" in csp
    assert "https://cdn.discordapp.com" in csp


def test_csp_sans_lol_ne_contient_plus_ddragon(client_factory):
    with client_factory(["levels"]) as c:
        csp = c.get("/login").headers["content-security-policy"]
    assert "ddragon" not in csp and "https://cdn.discordapp.com" in csp


def test_navigation_par_groupe(client):
    home = client.get("/").text
    for name in client.core.modules:
        if f'href="/modules/{name}"' not in home:
            client.post(f"/modules/{name}/toggle")
    html = client.get("/").text.split("</nav>")[0]
    labels = re.findall(r'<div class="nav-label">([^<]+)</div>', html)
    assert labels == ["Serveur", "Communauté", "Jeux", "Contenu", "Vocal &amp; support", "Analyse", "Administration"]
    assert html.index("/modules/rules") < html.index("/modules/welcome") < html.index("/modules/moderation") < html.index("/modules/logs")
    assert html.index("/modules/rolemenus") < html.index("/modules/lol") < html.index("groupe=jeux")


def test_groupe_tiers_affiche_a_la_fin(tmp_path, monkeypatch):
    class Zed(Module):
        name = "zed"
        title = "Zed"
        group = "Mon groupe"
    import asyncio
    from discordiabot.core import Core
    from discordiabot.db import Database
    from conftest import make_settings
    from discordiabot.web.app import create_app
    from fastapi.testclient import TestClient
    classes = [c for c in discover_modules() if c.name == "levels"] + [Zed]
    core = Core(make_settings(tmp_path), Database(tmp_path / "z.db"))
    asyncio.run(core.start(classes, with_bot=False))
    asyncio.run(core.db.close())
    core.db = Database(tmp_path / "z.db")
    app = create_app(core)

    @app.on_event("startup")
    async def _c():
        await core.db.connect()

    @app.on_event("shutdown")
    async def _d():
        await core.db.close()
    with TestClient(app) as tc:
        assert tc.post("/login", data={"password": "test"}, follow_redirects=False).status_code == 303
        tc.post("/modules/levels/toggle")
        tc.post("/modules/zed/toggle")
        html = tc.get("/").text
    labels = re.findall(r'<div class="nav-label">([^<]+)</div>', html)
    assert labels == ["Communauté", "Jeux", "Mon groupe", "Administration"]


def test_accueil_public_via_public_home(tmp_path):
    from test_security import make_client
    with make_client(tmp_path, login=False, public_only=True) as c:
        assert c.get("/", follow_redirects=False).headers["location"] == "/public/lol"


def test_accueil_public_sans_module_public_home(tmp_path, monkeypatch):
    from test_security import make_client
    from discordiabot.modules.lol.module import LolModule
    monkeypatch.setattr(LolModule, "public_home", False)
    with make_client(tmp_path, login=False, public_only=True) as c:
        assert c.get("/", follow_redirects=False).headers["location"] == "/public/levels"


def test_robots_txt_fourni_par_le_module(tmp_path):
    from test_security import make_client
    with make_client(tmp_path, login=False, public_only=True) as c:
        r = c.get("/robots.txt")
    assert r.status_code == 200 and "Disallow:" in r.text and "Allow: /" in r.text


def test_robots_txt_par_defaut_sans_module(tmp_path, monkeypatch):
    from test_security import make_client
    from discordiabot.modules.lol.module import LolModule

    async def none(self):
        return None
    monkeypatch.setattr(LolModule, "robots_txt", none)
    with make_client(tmp_path, login=False, public_only=True) as c:
        assert c.get("/robots.txt").text == "User-agent: *\nAllow: /\n"


def test_coeur_sans_reference_a_lol():
    from pathlib import Path
    import discordiabot
    root = Path(discordiabot.__file__).parent
    for rel in ("web/app.py", "web/security.py", "web/templates/base.html", "core.py"):
        assert not re.search(r"\blol\b|ddragon", (root / rel).read_text(), re.I), rel
