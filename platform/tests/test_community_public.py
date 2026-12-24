"""Page publique de la communauté (/public) et réglages (/community)."""
from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from discordiabot import demo
from test_security import make_client
from discordiabot.web.app import create_app


def test_page_publique_desactivee_par_defaut_et_validation_invite(client_factory):
    with client_factory(["sessions", "giveaways", "levels", "economy", "stats"]) as c:
        c.post("/modules/levels/toggle")
        c.post("/modules/economy/toggle")
        assert c.get("/public").status_code == 404
        assert c.get("/public/community", follow_redirects=False).status_code == 302
        r = c.get("/community")
        assert r.status_code == 200 and "Page publique" in r.text

        # lien d'invitation hors Discord refusé
        bad = c.post("/community", data={"enabled": "on", "invite_url": "https://exemple.test/invite"},
                     follow_redirects=True)
        assert "invalide" in bad.text and c.get("/public").status_code == 404

        # activation propre avec sections choisies
        ok = c.post("/community", data={
            "enabled": "on", "tagline": "Tournois et soirées détente",
            "invite_url": "https://discord.gg/exemple-serveur",
            "show_sessions": "on", "show_giveaways": "on", "show_levels": "on",
            "show_stats": "on", "show_links": "on",
        }, follow_redirects=True)
        assert ok.status_code == 200 and "Page publique enregistrée" in ok.text

        pub = c.get("/public")
        assert pub.status_code == 200
        assert "Tournois et soirées détente" in pub.text
        assert "https://discord.gg/exemple-serveur" in pub.text
        assert "/public/levels" in pub.text
        # économie masquée tant que economy.public_enabled est faux
        assert "/public/economy" not in pub.text


def test_page_publique_anonyme_bloque_sur_edition(tmp_path):
    with make_client(tmp_path, login=False) as c:
        assert c.get("/community", follow_redirects=False).status_code == 303
        assert c.post("/community", data={"enabled": "on"}, follow_redirects=False).status_code == 303


def test_page_publique_en_demo_sans_fuite_privee(tmp_path):
    core = asyncio.run(demo.build_core(tmp_path / "demo", lang="fr"))
    try:
        with TestClient(create_app(core), base_url="http://127.0.0.1:8790") as c:
            pub = c.get("/public")
            assert pub.status_code == 200
            assert "Communauté Démo" in pub.text
            assert "Prochaines sessions" in pub.text
            assert "Giveaways en cours" in pub.text
            assert "Classement XP" in pub.text
            assert "/public/levels" in pub.text and "/public/economy" in pub.text and "/public/lol" in pub.text
            # aucun identifiant interne ou lien admin ne fuit
            assert str(demo.BASE_ID) not in pub.text
            assert "/modules/" not in pub.text
    finally:
        asyncio.run(core.db.close())


def test_page_publique_sur_serveur_public_only(tmp_path):
    core = asyncio.run(demo.build_core(tmp_path / "demo", lang="en"))
    try:
        with TestClient(create_app(core, public_only=True), base_url="http://127.0.0.1:8791") as c:
            assert c.get("/public").status_code == 200
            assert c.get("/community").status_code == 404
            assert c.get("/", follow_redirects=False).headers["location"] == "/public/lol"
    finally:
        asyncio.run(core.db.close())
