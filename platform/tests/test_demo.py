"""Mode démo : données fictives déterministes, fausse API Riot hors-ligne, site public complet sans réseau."""
from __future__ import annotations

import asyncio
import re
import time

from fastapi.testclient import TestClient

from discordiabot import demo
from discordiabot.web.app import create_app


def test_generation_deterministe_et_coherente():
    now = 1_800_000_000.0
    a, b = demo.generate_matches(now), demo.generate_matches(now)
    assert a == b and len(a) > 100
    ids = [m["metadata"]["matchId"] for m in a]
    assert len(ids) == len(set(ids))
    for m in a:
        info = m["info"]
        assert info["gameEndTimestamp"] / 1000 < now and len(info["participants"]) == 10
        assert [p["teamId"] for p in info["participants"]].count(100) == 5
        assert {t["win"] for t in info["teams"]} == {True, False}
        for p in info["participants"]:  # aucun identifiant réel : uniquement des puuids fictifs
            assert p["puuid"].startswith(("demo-puuid-", "demo-other-"))


def test_fausse_api_riot_hors_ligne():
    now = time.time()
    riot = demo.DemoRiot(demo.generate_matches(now))
    uid = demo.MEMBERS[0][0]
    puuid = demo.puuid_of(uid)
    host = "https://euw1.api.riotgames.com"

    def call(url):
        status, headers, body = asyncio.run(riot(url, {"X-Riot-Token": "x"}))
        return status, __import__("json").loads(body)

    assert call(f"https://europe.api.riotgames.com/riot/account/v1/accounts/by-riot-id/Aurore/DEMO")[1]["puuid"] == puuid
    assert call(f"{host}/lol/league/v4/entries/by-puuid/{puuid}")[1][0]["tier"] == "GOLD"
    ids = call(f"https://europe.api.riotgames.com/lol/match/v5/matches/by-puuid/{puuid}/ids?start=0&count=5")[1]
    assert ids and call(f"https://europe.api.riotgames.com/lol/match/v5/matches/{ids[0]}")[1]["metadata"]["matchId"] == ids[0]
    assert call(f"{host}/lol/spectator/v5/active-games/by-summoner/{puuid}")[0] == 404
    assert call(f"{host}/riot/inconnu")[0] == 404


def test_demo_complete_site_public(tmp_path):
    core = asyncio.run(demo.build_core(tmp_path / "demo"))
    assert (tmp_path / "demo" / "demo.db").is_file()
    lol = core.modules["lol"]
    assert lol.demo_counts["membres"] == 6 and lol.demo_counts["parties"] > 100 and lol.demo_counts["ligue"] > 0
    with TestClient(create_app(core), base_url="http://127.0.0.1:8790") as c:
        home = c.get("/public/lol")
        assert home.status_code == 200 and "Aurore" in home.text
        links = sorted(set(re.findall(r'href="(/public/lol/(?:joueur|partie|champion)/[^"#?]+)', home.text)))
        assert any("/joueur/" in p for p in links) and any("/partie/" in p for p in links)
        for path in ["/public/lol/ligue", "/public/lol/stats", "/public/lol/badges", "/public/lol/semaine", "/public/lol/objets", "/public/lol/objet/3089", "/public/lol/runes", "/public/lol/rune/8005", "/public/lol/joueur/aurore-demo/collection", *links[:12]]:
            assert c.get(path).status_code == 200, path
        assert c.post("/login", data={"password": demo.DEMO_PASSWORD}, follow_redirects=False).status_code == 303
        assert c.get("/", follow_redirects=True).status_code == 200
    assert lol.riot.transport.calls == []  # le site n'a déclenché aucune requête « Riot », même simulée
    asyncio.run(core.db.close())


def test_demo_ne_touche_pas_a_data(tmp_path):
    from pathlib import Path
    import discordiabot
    data = Path(discordiabot.__file__).resolve().parent.parent / "data"
    before = sorted(p.name for p in data.glob("*")) if data.exists() else None
    core = asyncio.run(demo.build_core(tmp_path / "d"))
    asyncio.run(core.db.close())
    assert (sorted(p.name for p in data.glob("*")) if data.exists() else None) == before

def test_demo_tous_les_modules_actifs_et_accessibles(tmp_path):
    core = asyncio.run(demo.build_core(tmp_path / "demo", lang="en"))
    try:
        assert core.connected is True
        guild = core.guild()
        assert guild is not None and len(guild.members) == 25
        enabled = asyncio.run(core.db.enabled_modules())
        assert set(core.modules).issubset(enabled) and len(core.modules) >= 21
        with TestClient(create_app(core), base_url="http://127.0.0.1:8790") as c:
            assert c.post("/login", data={"password": demo.DEMO_PASSWORD}, follow_redirects=False).status_code == 303
            for path in ["/", "/extensions", "/members", "/setup", "/access", "/logins", "/search.json", "/public/levels", "/public/lol"]:
                assert c.get(path).status_code == 200, path
            assert "items" in c.get("/search.json").text
            for name in sorted(core.modules):
                resp = c.get(f"/modules/{name}")
                assert resp.status_code == 200, name
    finally:
        asyncio.run(core.db.close())
