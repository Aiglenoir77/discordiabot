"""Tests Lot 2 : exploitation enrichie de l'API Riot (shard, status, maîtrise, seuils Apex, percentiles, pings/Arena)."""
from __future__ import annotations

import asyncio
import html

from lol_support import *  # noqa: F401,F403
from discordiabot.modules.lol import detail as lol_detail
from discordiabot.modules.lol import fine as lol_fine
from discordiabot.modules.lol import mastery as lol_mastery
from discordiabot.modules.lol import ranks as lol_ranks
from discordiabot.modules.lol import riot_challenges as lol_rchal
from discordiabot.modules.lol import status as lol_status


async def test_link_autodetects_active_shard(lol):
    lol.fake.add("by-riot-id/NorthStar/NA1", {"puuid": PUUID_B, "gameName": "NorthStar", "tagLine": "NA1"})
    lol.fake.add(f"active-shards/by-game/lol/by-puuid/{PUUID_B}", {"puuid": PUUID_B, "game": "lol", "activeShard": "na1"})
    lol.fake.add(f"summoners/by-puuid/{PUUID_B}", summoner(PUUID_B))
    lol.fake.add(f"entries/by-puuid/{PUUID_B}", entries("GOLD", "I", 75))

    row = await lol.link(222, "NorthStar#NA1", display_name="NorthStar")
    assert row["platform"] == "na1"
    assert any("na1.api.riotgames.com/lol/summoner/v4/" in u for u in lol.fake.calls)

    # Plateforme explicite conservée même si activeShard diffère
    lol.fake.calls.clear()
    row2 = await lol.link(222, "NorthStar#NA1", platform="euw1", display_name="NorthStar")
    assert row2["platform"] == "euw1"
    assert any("euw1.api.riotgames.com/lol/summoner/v4/" in u for u in lol.fake.calls)


async def test_status_loader_extracts_and_displays_notices(lol):
    raw = {
        "incidents": [{"incident_severity": "critical", "titles": [
            {"locale": "en_US", "content": "Ranked queues disabled"},
            {"locale": "fr_FR", "content": "Files classées désactivées"},
        ]}],
        "maintenances": [{"maintenance_status": "scheduled", "titles": [
            {"locale": "fr_FR", "content": "Maintenance prévue à 03h00"},
        ]}],
    }
    fr = lol_status.extract_notices(raw, "fr")
    en = lol_status.extract_notices(raw, "en")
    assert len(fr) == 2 and fr[0]["severity"] == "critical" and fr[0]["title"] == "Files classées désactivées"
    assert en[0]["title"] == "Ranked queues disabled"

    lol.fake.add("status/v4/platform-data", raw)
    ld = lol_status.loader(lol)
    assert await ld.load("euw1") == "ok"
    assert len(ld.notices("euw1", "fr", spawn=False)) == 2


def test_public_home_shows_status_banner_and_apex_cutoffs(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        lol_status.loader(mod).cache["euw1"] = (
            logic.now_ts(),
            {"incidents": [{"incident_severity": "warning", "titles": [{"locale": "fr_FR", "content": "Latence EUW"}]}]},
        )
        lol_ranks.apex_loader(mod).cache["euw1"] = (logic.now_ts(), {"gm": 310, "chall": 780})

        home = c.get("/public/lol")
        assert home.status_code == 200
        t = html.unescape(home.text)
        assert "Latence EUW" in t and "GM 310 LP" in t and "Challenger 780 LP" in t

        # Seeded Diamond II 40 LP player -> 160 LP from Master
        pl = c.get("/public/lol/joueur/exampleplayer-euw")
        assert pl.status_code == 200 and "160 LP du Master" in html.unescape(pl.text)


def test_apex_cutoffs_and_progress():
    gm = {"entries": [{"leaguePoints": 350}, {"leaguePoints": 295}]}
    ch = {"entries": [{"leaguePoints": 910}, {"leaguePoints": 740}]}
    cuts = lol_ranks.apex_cutoffs(gm, ch)
    assert cuts == {"gm": 295, "chall": 740}
    assert lol_ranks.apex_progress("DIAMOND", "I", 65, cuts) == {"target": "Master", "lp_needed": 35, "reached": False, "cutoff": None}
    assert lol_ranks.apex_progress("MASTER", "I", 150, cuts) == {"target": "Grandmaster", "lp_needed": 145, "reached": False, "cutoff": 295}
    assert lol_ranks.apex_progress("GRANDMASTER", "I", 800, cuts) == {"target": "Challenger", "lp_needed": 0, "reached": True, "cutoff": 740}
    assert lol_ranks.apex_progress("GOLD", "II", 50, cuts) is None


async def test_full_mastery_summary_and_collection_display(lol, client_factory):
    await _linked(lol)
    lol.fake.add(f"champion-masteries/by-puuid/{PUUID_A}", [
        {"championId": 103, "championLevel": 12, "championPoints": 310000, "championPointsUntilNextLevel": 4200, "lastPlayTime": int(NOW * 1000)},
        {"championId": 64, "championLevel": 7, "championPoints": 120000, "championPointsUntilNextLevel": 0, "lastPlayTime": int(NOW * 1000)},
    ])
    ld = lol_mastery.loader(lol)
    assert await ld.load(PUUID_A) == "ok"
    got = await lol.repo.mastery(PUUID_A)
    assert got["score"] == 19 and got["total_pts"] == 430000 and got["total_champs"] == 2
    assert got["rows"][0]["next"] == 4200


async def test_challenge_percentiles_fallback(lol):
    await _linked(lol)
    lol.fake.add("challenges/v1/challenges/config", [
        {"id": 101101, "state": "ENABLED", "category": "EXPERTISE", "thresholds": {"MASTER": 100},
         "localizedNames": {"fr_FR": {"name": "As du KDA", "shortDescription": "Haut KDA"}}},
    ])
    lol.fake.add("challenges/v1/challenges/percentiles", {"101101": {"MASTER": 0.014}})
    lol.fake.add(f"challenges/v1/player-data/{PUUID_A}", {
        "totalPoints": {"current": 500, "max": 1000, "level": "GOLD"},
        "challenges": [{"challengeId": 101101, "level": "MASTER", "value": 120}],
    })
    ld = lol_rchal.loader(lol)
    assert await ld.load(PUUID_A) == "ok"
    cfgs = await lol.repo.riot_challenge_configs("euw1")
    pdata = await lol.repo.riot_challenges(PUUID_A)
    vm = lol_rchal.view_model(pdata, cfgs, lang="fr")
    assert vm["list"][0]["pct"] == 1.4


def test_compact_full_v5_pings_breakdown_and_arena_fields(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    raw = {
        "metadata": {"matchId": "EUW1_arena9", "participants": [PUUID_A, PUUID_B]},
        "info": {
            "gameCreation": int(NOW * 1000), "gameEndTimestamp": int((NOW + 1200) * 1000),
            "gameDuration": 1200, "queueId": 1700, "gameMode": "CHERRY",
            "teams": [{"teamId": 100, "win": True, "objectives": {}}],
            "participants": [
                {
                    "puuid": PUUID_A, "participantId": 1, "championId": 103, "championName": "Ahri",
                    "teamId": 100, "win": True, "kills": 9, "deaths": 2, "assists": 5,
                    "totalDamageDealtToChampions": 28000, "placement": 1, "subteamPlacement": 1,
                    "playerAugment1": 201, "playerAugment2": 202,
                    "enemyMissingPings": 7, "assistMePings": 3,
                    "challenges": {"soloKills": 2},  # < 10 clés : pas de challenges complets, mais pings conservés
                },
                {
                    "puuid": PUUID_B, "participantId": 2, "championId": 64, "championName": "LeeSin",
                    "teamId": 100, "win": True, "kills": 4, "deaths": 3, "assists": 8,
                    "totalDamageDealtToChampions": 15000, "placement": 1, "subteamPlacement": 1,
                    "dangerPings": 2,
                },
            ],
        },
    }
    full = lol_detail.compact_full(raw)
    assert full["v"] == 5
    p0 = full["info"]["participants"][0]
    assert p0["pg"] == {"enemyMissingPings": 7, "assistMePings": 3}
    assert p0["playerAugment1"] == 201 and p0["subteamPlacement"] == 1
    assert "ch" not in p0
    bd = lol_fine.pings_breakdown(p0["pg"])
    assert bd[0]["n"] == 7 and bd[1]["n"] == 3

    # Partie classique avec challenges + pings : la fiche partie affiche les pings par type
    raw_classic = match("EUW1_7000000099", players=[
        {**participant(PUUID_A, 103, "Ahri", 100, True, 8, 2, 6), "enemyMissingPings": 5, "assistMePings": 2,
         "challenges": {k: 1 for k in lol_fine.CH_KEYS[:12]}},
        *[participant(f"o{i}", 64, "LeeSin", 100 if i < 4 else 200, i < 4, 2, 3, 4) for i in range(9)],
    ])
    full_classic = lol_detail.compact_full(raw_classic)
    with client_factory(["lol"]) as c:
        pass
    _seed(c)
    async def seed_match():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        await repo.save_match("EUW1_7000000099", logic.trim_match(raw_classic), NOW, NOW)
        await repo.save_full("EUW1_7000000099", full_classic, NOW)
        await repo.mark_seen(111, ["EUW1_7000000099"], NOW)
        await c.core.db.close()
    asyncio.run(seed_match())
    with client_factory(["lol"]) as c:
        r = c.get("/public/lol/partie/EUW1_7000000099")
        assert r.status_code == 200
        assert "Pings par type (7 au total)" in html.unescape(r.text)
        assert "Ennemi manquant" in html.unescape(r.text)
