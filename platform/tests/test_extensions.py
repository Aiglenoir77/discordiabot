"""Menu limité aux modules actifs et page Extensions."""
from __future__ import annotations

import re

import pytest

from discordiabot.web import auth, nav


def menu(client, path="/"):
    html = client.get(path).text
    return html[html.index('data-fluid-hover aria-label="Navigation"'):].split("</nav>")[0]


def test_menu_ne_montre_que_les_modules_actifs(client):
    assert "/modules/polls" not in menu(client)
    client.post("/modules/polls/toggle")
    assert "/modules/polls" in menu(client)
    client.post("/modules/polls/toggle")
    assert "/modules/polls" not in menu(client)


def test_module_inactif_reste_reglable_et_signale_dans_le_menu(client):
    html = menu(client, "/modules/polls")
    assert re.search(r'href="/modules/polls" class="active" aria-current="page"', html)


def test_page_extensions_liste_tous_les_modules_par_rubrique(client):
    html = client.get("/extensions").text
    for name in client.core.modules:
        assert html.count(f'id="ext-{name}"') == 1, name
    titles = re.findall(r'<h2 id="g-([a-z-]+)">', html)
    assert titles == ["jeux", "serveur", "communaute", "contenu", "vocal-support", "analyse"]
    assert "Votre prochain jeu" in html and "/discordiabot/writing-a-module/" in html


def test_filtre_par_rubrique(client):
    html = client.get("/extensions?groupe=jeux").text
    assert re.findall(r'id="ext-([a-z]+)"', html) == ["lol"]
    assert 'href="/extensions?groupe=jeux" aria-current="true"' in html
    assert 'value="/extensions?groupe=jeux#ext-lol"' in html
    # filtre inconnu : tout est affiché, rien n'est recopié dans la page
    html = client.get('/extensions?groupe="><b>x').text
    assert "<b>x" not in html and 'id="ext-polls"' in html


def test_bouton_regler_seulement_si_actif(client):
    client.post("/modules/rules/toggle")
    assert 'aria-label="Régler Règlement' in client.get("/extensions").text
    assert 'aria-label="Régler Sondages' not in client.get("/extensions").text


def test_retour_apres_activation(client):
    def go(data=None, referer=None):
        headers = {"referer": referer} if referer else {}
        return client.post("/modules/polls/toggle", data=data, headers=headers, follow_redirects=False).headers["location"]
    assert go({"next": "/extensions?groupe=communaute#ext-polls"}) == "/extensions?groupe=communaute#ext-polls"
    assert go(referer="http://testserver/modules/polls?x=1") == "/modules/polls?x=1"
    assert go() == "/extensions"
    for bad in ("https://evil.example/", "//evil.example", "/\\evil.example", "/\t/evil.example"):
        assert go({"next": bad}) == "/extensions", bad


@pytest.mark.parametrize("url,ok", [
    ("/", True), ("/modules/lol?a=1#b", True), ("//x", False), ("/\\x", False), ("/\n/x", False), ("/auth/discord", False),
    ("https://x", False), ("", False), (None, False),
])
def test_chemin_de_retour_interne(url, ok):
    assert auth._safe_next(url) is ok


def test_moderateur_ne_voit_que_ses_extensions(client, monkeypatch):
    async def allowed(core, user):
        return {"polls"}
    monkeypatch.setattr(auth, "allowed_modules", allowed)
    monkeypatch.setattr(auth, "is_manager", lambda user: False)
    html = client.get("/extensions").text
    assert re.findall(r'id="ext-([a-z]+)"', html) == ["polls"]
    assert "Votre prochain jeu" not in html and "Ajouter un jeu" not in html and 'href="/access"' not in html
    assert 'href="/extensions"' in html


def test_extensions_exige_une_connexion(client):
    client.post("/logout")
    assert client.get("/extensions", follow_redirects=False).headers["location"] == "/login"


def test_rubriques_modules_tiers():
    class M:
        def __init__(self, group, order=1):
            self.group, self.nav_order = group, order
    got = nav.sections([M("Zoo"), M("Été & co"), M("Jeux")])
    assert [s.slug for s in got] == ["jeux", "zoo", "ete-co"]


def test_page_en_anglais(client):
    client.cookies.set("discordiabot_lang", "en")
    html = client.get("/extensions").text
    assert "Your next game" in html and "Games" in html and "/discordiabot/en/writing-a-module/" in html
    assert "Toutes" not in html and "Régler" not in html
