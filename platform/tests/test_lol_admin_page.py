"""Page d'administration LoL : cinq onglets communs, anciennes adresses, formulaires sans effet de bord."""
from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

TABS = ["apercu", "membres", "suivi", "competition", "reglages"]
RBOT = Path(__file__).resolve().parents[1] / "discordiabot"


@pytest.fixture
def web(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        yield c, c.core.modules["lol"]


def _panels(html: str) -> dict[str, str]:
    parts = re.split(r'<div data-tab-panel="(\w+)">', html)
    return dict(zip(parts[1::2], parts[2::2]))


def _form(panel: str, action: str) -> str:
    """HTML du formulaire (les champs d'un formulaire voisin ne comptent pas)."""
    return re.search(rf'<form method="post" action="{re.escape(action)}"[^>]*>(.*?)</form>', panel, re.S)[1]


def test_cinq_onglets_et_anciennes_adresses(web):
    c, _ = web
    html = c.get("/modules/lol").text
    assert re.findall(r'data-tab="(\w+)"', html) == TABS and list(_panels(html)) == TABS
    panels = _panels(html)
    for old, tab in {"roles": "suivi", "actus": "suivi", "equilibreur": "competition", "ligue": "competition",
                     "defis": "competition", "coach-ia": "reglages", "historique": "reglages", "masques": "membres",
                     "maintenance": "reglages", "lier": "membres"}.items():
        assert f'id="{old}"' in panels[tab], old
    ids = re.findall(r'\sid="([^"]+)"', html)
    assert len(ids) == len(set(ids))
    # chaque lien interne mène à un onglet ou à un bloc présent
    for target in re.findall(r'href="#([\w-]+)"', "".join(panels.values())):
        assert target in TABS or target in ids, target


def test_champs_dans_le_formulaire_qui_les_enregistre(web):
    c, _ = web
    panels = _panels(c.get("/modules/lol").text)
    settings = _form(panels["reglages"], "/modules/lol/settings")
    for name in ("full_loads_per_hour", "timeline_loads_per_hour", "rank_loads_per_hour", "backfill_full_per_hour",
                 "backfill_timeline_per_hour", "public_url", "platform", "ollama_url"):
        assert f'name="{name}"' in settings, name
    tracking = _form(panels["suivi"], "/modules/lol/tracking")
    for name in ("recap_channel", "news_channel", "member_interval_seconds", "rotation_enabled", "rank_roles_enabled",
                 "role_GOLD", "bets_enabled", "duo_channel", "roles_form", "news_form"):
        assert f'name="{name}"' in tracking, name
    assert 'name="unranked_value"' in _form(panels["competition"], "/modules/lol/league/settings")


def test_un_enregistrement_ne_touche_pas_les_autres_reglages(web):
    c, mod = web

    def cfg():
        return c.portal.call(mod.get_config)
    c.post("/modules/lol/league/settings", data={"balance_form": "1", "unranked_value": "1300", "role_weight": "90",
                                                 "use_roles": "on", "team_voice_blue": "42", "league_k": "32"})
    c.post("/modules/lol/settings", data={"platform": "kr", "public_url": "https://stats.exemple.test",
                                          "full_loads_per_hour": "33"})
    c.post("/modules/lol/tracking", data={
        "news_form": "1", "roles_form": "1", "news_channel": "77", "patch_enabled": "on", "recap_channel": "78",
        "rank_roles_enabled": "on", "role_GOLD": "123", "member_interval_seconds": "120"})
    keep = cfg()
    assert (keep["unranked_value"], keep["role_weight"], keep["use_roles"], keep["team_voice_blue"]) == (1300, 90, True, "42")
    assert keep["public_url"] == "https://stats.exemple.test" and keep["full_loads_per_hour"] == 33
    assert keep["news_channel"] == "77" and keep["patch_enabled"] and not keep["clash_enabled"]
    assert keep["rank_roles"] == {"GOLD": "123"} and keep["member_interval_seconds"] == 120
    # chaque formulaire partiel laisse le reste intact
    c.post("/modules/lol/settings", data={"platform": "kr"})
    c.post("/modules/lol/league/settings", data={"league_k": "32"})
    c.post("/modules/lol/tracking", data={"patch_enabled": "", "recap_channel": "78"})
    after = cfg()
    for key in ("unranked_value", "role_weight", "use_roles", "team_voice_blue", "public_url", "full_loads_per_hour",
                "news_channel", "patch_enabled", "rank_roles", "rank_roles_enabled", "member_interval_seconds"):
        assert after[key] == keep[key], key


def test_erreur_de_saisie_rien_n_est_enregistre(web):
    c, mod = web
    before = c.portal.call(mod.get_config)
    r = c.post("/modules/lol/tracking", data={"roles_form": "1", "news_form": "1", "news_channel": "77",
               "recaps_enabled": "on", "recap_channel": "78", "role_GOLD": "1", "role_IRON": "1"}, follow_redirects=False)
    assert r.headers["location"].endswith("#roles")
    r = c.post("/modules/lol/settings", data={"platform": "kr", "public_url": "javascript:alert(1)"}, follow_redirects=True)
    assert "Adresse du site invalide" in r.text
    assert c.portal.call(mod.get_config) == before


def test_nom_de_membre_jamais_dans_du_javascript(web):
    c, mod = web
    evil = "x'); alert(1); ('"
    c.portal.call(lambda: mod.repo.upsert(
        "111", puuid="puuid-1", game_name="Ev'il", tag_line="EUW", platform="euw1", display_name=evil, linked_at=time.time()))
    for page in ("/modules/lol", "/modules/lol/member/111"):
        html = c.get(page).text
        assert "alert(1)" in html
        handlers = re.findall(r'onsubmit="([^"]*)"', html)
        if page.endswith("/111"):
            assert handlers and set(handlers) == {"return confirm(this.dataset.confirm);"}
        else:
            assert not handlers


def test_meilleurs_champions_non_rognes():
    """Les lignes de la colonne latérale n'ont pas la marge négative prévue pour les grands panneaux."""
    css = (RBOT / "modules/lol/templates/lol/public_stats.html").read_text(encoding="utf-8")
    assert ".lx-rc .bz-rows { margin: 0; }" in css

def test_membres_alleges_vers_fiche_dediee(web):
    c, _ = web
    panels = _panels(c.get("/modules/lol").text)
    assert "lol-more" not in panels["membres"]
    assert '/label"' not in panels["membres"]
    assert c.get("/modules/lol/member/999999", follow_redirects=False).status_code == 303
