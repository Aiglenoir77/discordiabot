"""Tests LoL : défis Riot par joueur (lol-challenges-v1) et page Collection."""
from __future__ import annotations

import asyncio

from lol_support import *  # noqa: F401,F403


def test_riot_challenges_compaction_and_view_model():
    from discordiabot.modules.lol import riot_challenges as rc

    cfg_raw = [
        {"id": 101101, "state": "ENABLED", "leaderboard": True,
         "localizedNames": {"fr_FR": {"name": "Tueur solo", "shortDescription": "Kills en solo"},
                            "en_US": {"name": "Solo Killer", "shortDescription": "Solo kills"}},
         "thresholds": {"IRON": 5, "BRONZE": 15, "GOLD": 50, "PLATINUM": 80, "MASTER": 120}},
        {"id": 201101, "state": "DISABLED", "localizedNames": {"fr_FR": {"name": "Désactivé"}}},
    ]
    cfgs = rc.compact_configs(cfg_raw)
    assert "101101" in cfgs and "201101" not in cfgs
    assert cfgs["101101"]["cat"] == "EXPERTISE"

    player_raw = {
        "totalPoints": {"current": 4200, "max": 12000, "level": "DIAMOND", "percentile": 0.08},
        "categoryPoints": {
            "EXPERTISE": {"current": 1500, "max": 3000, "level": "MASTER", "percentile": 0.04},
        },
        "preferences": {"challengeIds": [101101]},
        "challenges": [
            {"challengeId": 101101, "level": "GOLD", "value": 65, "percentile": 0.12, "achievedTime": 1765000000000, "position": 88},
            {"challengeId": 501201, "level": "NONE", "value": 0},
        ],
    }
    comp = rc.compact_player(player_raw)
    assert comp["total"]["cur"] == 4200 and comp["prefs"] == [101101]
    assert len(comp["items"]) == 1 and comp["items"][0]["id"] == 101101

    vm_fr = rc.view_model({"data": comp}, {"configs": cfgs}, lang="fr")
    assert vm_fr["loaded"] is True and vm_fr["total"]["level_label"] == "Diamant"
    assert vm_fr["featured"][0]["name"] == "Tueur solo"
    assert vm_fr["list"][0]["next_label"] == "Platine" and vm_fr["list"][0]["next_val_txt"] == "80"
    assert vm_fr["list"][0]["pos"] == 88

    vm_en = rc.view_model({"data": comp}, {"configs": cfgs}, lang="en", cat="EXPERTISE", q="Solo")
    assert vm_en["list"][0]["name"] == "Solo Killer"
    assert rc.view_model({"data": comp}, {"configs": cfgs}, cat="TEAMWORK")["list"] == []


def test_collection_loader_background_cache_and_privacy(client_factory, monkeypatch):
    from discordiabot.modules.lol import riot_challenges as rc
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _analysis_seed(c, 12)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        base = "/public/lol/joueur/exampleplayer-euw"
        # Onglet Collection présent sur profil, analyse, saison
        assert f'href="{base}/collection' in c.get(base).text
        assert f'href="{base}/collection' in c.get(base + "/analyse").text

        calls = []

        async def fake_cfg(plat, **kw):
            calls.append(("cfg", plat))
            return [{"id": 101101, "state": "ENABLED",
                     "localizedNames": {"fr_FR": {"name": "Tueur solo", "shortDescription": "Kills solo"},
                                        "en_US": {"name": "Solo Killer", "shortDescription": "Solo kills"}},
                     "thresholds": {"GOLD": 30, "PLATINUM": 60}}]

        async def fake_player(puuid, plat, **kw):
            calls.append(("player", puuid))
            return {
                "totalPoints": {"current": 3100, "max": 10000, "level": "PLATINUM", "percentile": 0.15},
                "categoryPoints": {"EXPERTISE": {"current": 1200, "max": 3000, "level": "DIAMOND", "percentile": 0.1}},
                "preferences": {"challengeIds": [101101]},
                "challenges": [{"challengeId": 101101, "level": "GOLD", "value": 45, "percentile": 0.2}],
            }

        monkeypatch.setattr(mod.riot, "challenge_configs", fake_cfg)
        monkeypatch.setattr(mod.riot, "player_challenges", fake_player)

        # Première visite : affiche l'état en attente et déclenche le chargement en fond
        r1 = c.get(base + "/collection")
        assert r1.status_code == 200 and "Défis Riot en cours de chargement" in r1.text
        assert PUUID_A not in r1.text and "puuid" not in r1.text.lower()

        async def drain():
            ld = rc.loader(mod)
            if ld.tasks:
                await asyncio.gather(*list(ld.tasks))
        c.portal.call(drain)
        assert len(calls) == 2

        # Seconde visite : lit le cache en base, aucun nouvel appel Riot
        r2 = c.get(base + "/collection")
        assert r2.status_code == 200 and "Tueur solo" in r2.text and "3 100" in r2.text
        assert len(calls) == 2
        assert PUUID_A not in r2.text and "puuid" not in r2.text.lower()

        # Filtres
        r3 = c.get(base + "/collection?cat=EXPERTISE&q=Tueur")
        assert r3.status_code == 200 and "Tueur solo" in r3.text
        r4 = c.get(base + "/collection?cat=TEAMWORK")
        assert r4.status_code == 200 and "Aucun défi ne correspond" in r4.text

        # Membre masqué (/lol prive) -> 404 et aucun chargement
        assert c.portal.call(lambda: mod.toggle_private(111)) is True
        assert c.get(base + "/collection").status_code == 404
        assert c.portal.call(lambda: rc.loader(mod).load(PUUID_A)) == "hidden"
