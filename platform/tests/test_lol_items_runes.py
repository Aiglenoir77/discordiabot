"""Tests LoL : pages publiques Objets (/objets, /objet/{id}) et Runes (/runes, /rune/{id})."""
from __future__ import annotations

import html

from lol_support import *  # noqa: F401,F403
from discordiabot.modules.lol import codex as lol_codex

ITEMS_SAMPLE = {
    "data": {
        "1038": {"name": "BF Glaive", "description": "<stats>+40 Dégâts d'attaque</stats>",
                 "plaintext": "Augmente fortement les dégâts", "gold": {"total": 1300, "base": 1300, "sell": 910, "purchasable": True},
                 "into": ["3031"], "tags": ["Damage"], "maps": {"11": True, "12": True}, "depth": 1,
                 "stats": {"FlatPhysicalDamageMod": 40}},
        "1018": {"name": "Cape d'agilité", "description": "<stats>+15 % Chances de coup critique</stats>",
                 "plaintext": "Coups critiques", "gold": {"total": 600, "base": 600, "sell": 420, "purchasable": True},
                 "into": ["3031"], "tags": ["CriticalStrike"], "maps": {"11": True, "12": True}, "depth": 1,
                 "stats": {"FlatCritChanceMod": 0.15}},
        "3031": {"name": "Lame d'infini", "description": "<stats>+80 Dégâts d'attaque</stats><passive>Critique renforcé</passive><script>alert(1)</script>",
                 "plaintext": "Dégâts critiques massifs", "gold": {"total": 3450, "base": 1550, "sell": 2415, "purchasable": True},
                 "from": ["1038", "1018"], "tags": ["Damage", "CriticalStrike"], "maps": {"11": True, "12": True}, "depth": 3,
                 "stats": {"FlatPhysicalDamageMod": 80, "FlatCritChanceMod": 0.25}},
        "3089": {"name": "Coiffe de Rabadon", "description": "<stats>+130 Puissance</stats>",
                 "plaintext": "Puissance pure", "gold": {"total": 3600, "base": 1200, "sell": 2520, "purchasable": True},
                 "tags": ["SpellDamage"], "maps": {"11": True, "12": True}, "depth": 3,
                 "stats": {"FlatMagicDamageMod": 130}},
        "22000": {"name": "Objet ARAM", "description": "Spécial ARAM",
                  "plaintext": "Seulement ARAM", "gold": {"total": 2500, "base": 2500, "sell": 1750, "purchasable": True},
                  "tags": ["Health"], "maps": {"11": False, "12": True}, "depth": 2,
                  "stats": {"FlatHPPoolMod": 400}},
        "99001": {"name": "Objet secret Ornn", "description": "Chef-d'œuvre",
                  "plaintext": "Réservé", "gold": {"total": 0, "base": 0, "sell": 0, "purchasable": False},
                  "requiredChampion": "Ornn", "maps": {"11": True, "12": False}},
    }
}

RUNES_SAMPLE = [
    {"id": 8000, "key": "Precision", "name": "Précision", "slots": [
        {"runes": [
            {"id": 8005, "name": "Attaque soutenue", "shortDesc": "3 attaques consécutives.", "longDesc": "<b>3 attaques</b> infligent des dégâts.<script>x</script>"},
            {"id": 8010, "name": "Conquérant", "shortDesc": "Force adaptative.", "longDesc": "Accumule des effets."},
        ]},
        {"runes": [{"id": 9111, "name": "Triomphe", "shortDesc": "Rend des PV.", "longDesc": "Rend 5 % des PV."}]},
        {"runes": [{"id": 9104, "name": "Légende : alacrité", "shortDesc": "Vitesse d'attaque.", "longDesc": "Vitesse d'attaque permanente."}]},
        {"runes": [{"id": 8014, "name": "Coup de grâce", "shortDesc": "Dégâts aux faibles PV.", "longDesc": "+8 % de dégâts."}]},
    ]},
    {"id": 8100, "key": "Domination", "name": "Domination", "slots": [
        {"runes": [{"id": 8112, "name": "Électrocution", "shortDesc": "Burst rapide.", "longDesc": "Inflige des dégâts adaptatifs."}]},
    ]},
]


def _seed_items_runes_env(mod):
    td = lol_tips.of(mod.dd)
    td.items = lol_tips.parse_items(ITEMS_SAMPLE)
    td.runes = lol_tips.parse_runes(RUNES_SAMPLE)
    td.loaded = True
    td.schema = lol_tips.TIPS_SCHEMA
    td.fetched_at = 10 ** 12
    td.tried_at = 10 ** 12
    mod.dd._tipdata = td
    mod.dd.champions = {"103": {"id": "Ahri", "name": "Ahri"}, "222": {"id": "Jinx", "name": "Jinx"}}
    mod.dd.runes = {k: {"name": v["n"], "icon": ""} for k, v in td.runes.items()}


def test_parse_items_and_runes_enriched():
    items = lol_tips.parse_items(ITEMS_SAMPLE)
    assert items["1038"]["i"] == ["3031"] and items["3031"]["tg"] == ["Damage", "CriticalStrike"]
    assert items["22000"]["m"] == ["12"] and items["99001"]["buy"] is False and items["99001"]["rq"] == "Ornn"
    imap = lol_codex.into_map(items)
    assert imap["1038"] == ["3031"] and imap["1018"] == ["3031"]

    runes = lol_tips.parse_runes(RUNES_SAMPLE)
    assert runes["8000"]["slots"] == [["8005", "8010"], ["9111"], ["9104"], ["8014"]]
    assert runes["8005"]["tr_id"] == "8000" and runes["8005"]["sl"] == 0
    assert runes["9111"]["sl"] == 1


def test_public_items_and_runes_pages_and_privacy(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        # 1. Avant chargement Data Dragon : les deux pages répondent 200 sans erreur
        r_empty = c.get("/public/lol/objets")
        assert r_empty.status_code == 200 and "en cours de préparation" in r_empty.text
        r_runes_empty = c.get("/public/lol/runes")
        assert r_runes_empty.status_code == 200 and "en cours de préparation" in r_runes_empty.text

    # 2. Seed de parties : un joueur visible (1001) + un joueur masqué (/lol prive, 1002)
    async def setup_data():
        await c.core.db.connect()
        lol = c.core.modules["lol"]
        await lol.repo.upsert("1001", puuid="p1-visible", game_name="Alice", tag_line="EUW",
                              platform="euw1", linked_at=NOW, display_name="Alice")
        await lol.repo.upsert("1002", puuid="p2-hidden", game_name="Fantome", tag_line="EUW",
                              platform="euw1", linked_at=NOW, display_name="Fantome")
        await lol.repo.set_hidden("1002", True)

        m1 = logic.trim_match(match("EUW1_9001", players=[
            participant("p1-visible", 103, "Ahri", 100, True, 8, 2, 6, item0=3089, item1=3031),
            participant("p2-hidden", 222, "Jinx", 100, True, 1, 9, 0, item0=3031, item1=1038),
        ] + [participant(f"other-{i}", 1 + i, f"Champ{i}", 100 if i < 3 else 200, i < 3, 3, 4, 5) for i in range(8)]))
        await lol.repo.save_match("EUW1_9001", m1, logic.match_end_ts(m1["info"]), NOW)
        await lol.repo.mark_seen("1001", ["EUW1_9001"], NOW, puuid="p1-visible")
        await lol.repo.mark_seen("1002", ["EUW1_9001"], NOW, puuid="p2-hidden")

        m1_full = {
            "full": True,
            "metadata": {"matchId": "EUW1_9001"},
            "info": {
                "gameDuration": 1800,
                "gameVersion": "16.23.1",
                "participants": [
                    {
                        "puuid": "p1-visible", "championId": 103, "championName": "Ahri",
                        "individualPosition": "MIDDLE", "totalDamageDealtToChampions": 20000,
                        "perks": {"p": [8000, 8005, 9111, 9104, 8014], "s": [8100, 8126, 8138]},
                    },
                    {
                        "puuid": "p2-hidden", "championId": 222, "championName": "Jinx",
                        "individualPosition": "BOTTOM", "totalDamageDealtToChampions": 5000,
                        "perks": {"p": [8100, 8112], "s": [8000, 9111]},
                    },
                ],
                "teams": [{"teamId": 100, "objectives": {}}],
            },
        }
        await lol.repo.save_full("EUW1_9001", m1_full, NOW)
        await c.core.db.close()

    asyncio.run(setup_data())

    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        _seed_items_runes_env(mod)

        # 3. Catalogue /objets + filtres + recherche + confidentialité
        cat_page = c.get("/public/lol/objets")
        assert cat_page.status_code == 200
        assert "lx-rc" in cat_page.text and "lx-c it-ch" in cat_page.text and "lx-chip " not in cat_page.text
        assert "Lame d'infini" in html.unescape(cat_page.text) and "Coiffe de Rabadon" in html.unescape(cat_page.text)
        assert "Objet ARAM" not in html.unescape(cat_page.text)
        assert "Objet secret Ornn" not in html.unescape(cat_page.text)
        assert "p1-visible" not in html.unescape(cat_page.text) and "p2-hidden" not in html.unescape(cat_page.text)

        aram = c.get("/public/lol/objets?carte=12")
        assert aram.status_code == 200 and "Objet ARAM" in html.unescape(aram.text)

        search = c.get("/public/lol/objets?q=rabadon")
        assert search.status_code == 200 and "Coiffe de Rabadon" in html.unescape(search.text) and "Lame d'infini" not in html.unescape(search.text)

        ap_only = c.get("/public/lol/objets?cat=ap")
        assert ap_only.status_code == 200 and "Coiffe de Rabadon" in html.unescape(ap_only.text) and "Lame d'infini" not in html.unescape(ap_only.text)

        # 4. Fiche /objet/{id} : recette, améliorations, stats visibles uniquement
        det_3031 = c.get("/public/lol/objet/3031")
        assert det_3031.status_code == 200
        assert "Lame d'infini" in html.unescape(det_3031.text)
        assert "BF Glaive" in html.unescape(det_3031.text) and "Cape d'agilité" in html.unescape(det_3031.text)
        assert "<script>alert" not in det_3031.text
        assert "Alice" in html.unescape(det_3031.text) and "Fantome" not in html.unescape(det_3031.text)
        assert "Jinx" not in html.unescape(det_3031.text)
        assert "p1-visible" not in html.unescape(det_3031.text) and "p2-hidden" not in html.unescape(det_3031.text)

        det_1038 = c.get("/public/lol/objet/1038")
        assert det_1038.status_code == 200 and "Lame d'infini" in html.unescape(det_1038.text)
        assert c.get("/public/lol/objet/999999").status_code == 404
        assert c.get("/public/lol/objet/abc").status_code == 404

        # 5. Page /runes : 4 paliers, stats visibles uniquement
        runes_page = c.get("/public/lol/runes")
        assert runes_page.status_code == 200
        assert "Précision" in runes_page.text and "Attaque soutenue" in runes_page.text and "Triomphe" in runes_page.text
        assert "Domination" in runes_page.text and "Électrocution" in runes_page.text
        rk_section = runes_page.text.split("Runes clés les plus jouées")[1].split("rn-trees")[0]
        assert "Attaque soutenue" in rk_section and "Électrocution" not in rk_section

        only_prec = c.get("/public/lol/runes?arbre=8000")
        assert only_prec.status_code == 200
        assert 'id="arbre-8000"' in only_prec.text and 'id="arbre-8100"' not in only_prec.text

        # 6. Fiche /rune/{id} + redirection arbre + 404
        rune_det = c.get("/public/lol/rune/8005")
        assert rune_det.status_code == 200
        assert "Attaque soutenue" in rune_det.text and "Conquérant" in rune_det.text
        assert "Alice" in rune_det.text and "Fantome" not in rune_det.text and "<script>x" not in rune_det.text
        assert "p1-visible" not in rune_det.text

        rune_hidden = c.get("/public/lol/rune/8112")
        assert rune_hidden.status_code == 200 and "Fantome" not in rune_hidden.text

        redir = c.get("/public/lol/rune/8000", follow_redirects=False)
        assert redir.status_code == 302 and redir.headers["location"].endswith("/public/lol/runes?arbre=8000")
        assert c.get("/public/lol/rune/999999").status_code == 404
        assert c.get("/public/lol/rune/xyz").status_code == 404

        # 7. Liens depuis la fiche champion & sitemap
        champ_builds = c.get("/public/lol/champion/Ahri?onglet=builds")
        assert champ_builds.status_code == 200 and "/public/lol/objet/3089" in champ_builds.text
        champ_runes = c.get("/public/lol/champion/Ahri?onglet=runes")
        assert champ_runes.status_code == 200 and "/public/lol/rune/8005" in champ_runes.text

        c.portal.call(lambda: mod.update_config(public_url="https://lol.example.org"))
        sm = c.get("/public/lol/sitemap.xml")
        assert sm.status_code == 200 and "/public/lol/objets" in sm.text and "/public/lol/runes" in sm.text


def test_items_tips_json_and_external_public_css(client_factory):
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        _seed_items_runes_env(mod)

        page = c.get("/public/lol/objets", headers={"Accept-Encoding": "gzip"})
        assert page.status_code == 200
        assert page.headers.get("content-encoding") == "gzip"
        assert "/public/lol/static/public.css" in page.text
        assert "/static/style.css" not in page.text
        assert 'data-src="/public/lol/objets/tips.json' in page.text
        assert 'data-k="i3031"' not in page.text

        css = c.get("/public/lol/static/public.css?v=1", headers={"Accept-Encoding": "gzip"})
        assert css.status_code == 200
        assert "immutable" in css.headers.get("cache-control", "")
        assert "Cinzel.woff2" in css.text

        tips_r = c.get("/public/lol/objets/tips.json", headers={"Accept-Encoding": "gzip"})
        assert tips_r.status_code == 200
        data = tips_r.json()
        assert "i3031" in data and "Lame d'infini" in html.unescape(data["i3031"])
        assert "<script" not in data["i3031"]
