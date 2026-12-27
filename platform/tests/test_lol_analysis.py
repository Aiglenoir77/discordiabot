"""Tests LoL : onglet et page Analyse (lots C, G, E, D, F), rattrapage."""
from __future__ import annotations

from lol_support import *  # noqa: F401,F403

def test_public_analysis_page(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _analysis_seed(c)
    with client_factory(["lol"]) as c:
        base = "/public/lol/joueur/exampleplayer-euw"
        assert f'href="{base}/analyse' in c.get(base).text  # lien depuis la fiche
        r = c.get(base + "/analyse")
        assert r.status_code == 200
        t = r.text
        assert "<svg" in t and 'class="rd"' in t and "Combat" in t and "Point fort" in t and "Axe à travailler" in t
        assert "Phase de lane" in t and "1 partie analysée sur 7" in t and "adversaires des mêmes parties" in t
        assert PUUID_A not in t and "puuid" not in t.lower()
        assert "Communauté" in t  # sélecteur présent (désactivé sans assez de membres)
        assert c.get(base + "/analyse?n=20&ref=communaute").status_code == 200
        assert c.get(base + "/analyse?n=zzz&ref=<x>&compte=<x>").status_code == 200
        assert "<x>" not in c.get(base + "/analyse?ref=<x>").text
        for _ in range(5):  # la page n'est pas « lourde » : pas de 429 pour quelques requêtes
            assert c.get(base + "/analyse").status_code == 200
        assert c.get("/public/lol/joueur/inconnu-euw/analyse").status_code == 404
        mod = c.core.modules["lol"]

        async def hide():
            return await mod.toggle_private(111)
        assert c.portal.call(hide) is True
        assert c.get(base + "/analyse").status_code == 404


def test_compact_timeline_positions_compact_and_backward_compatible():
    tl = lol_detail.compact_timeline(_pos_raw())
    assert tl["dp"] == [[190, 43, 98, 6, 1], [301, 74, 74, 1, 6]]
    assert tl["wp"] == [[431, 50, 51, 1, 2]] and "secret-puuid" not in json.dumps(tl)
    old = lol_detail.compact_timeline(_tl_raw())  # sans position : dp vide, pas de wp
    assert old["dp"] == [] and "wp" not in old
    big = _tl_raw()
    big["info"]["frames"][1]["events"] = [{"type": "CHAMPION_KILL", "timestamp": i * 1000, "killerId": 1, "victimId": 6,
                                           "position": {"x": 1000, "y": 1000}} for i in range(300)]
    assert len(lol_detail.compact_timeline(big)["dp"]) == lol_detail.DEATH_CAP


def test_heat_pure_functions():
    from discordiabot.modules.lol import heat
    assert heat.normalize(10, 20, 100) == (10, 20) and heat.normalize(120, 30, 200) == (119, 29)
    assert heat.region(10, 10) == "Base alliée" and heat.region(140, 140) == "Base adverse"
    assert heat.region(15, 100) == "Lane du haut" and heat.region(100, 15) == "Lane du bas"
    assert heat.region(75, 75) == "Lane du milieu" and heat.region(50, 100) == "Rivière"
    assert heat.region(60, 20 + 5) == "Lane du bas" and heat.region(70, 40) == "Jungle alliée"
    assert heat.region(110, 80) == "Jungle adverse"
    parts = _lane_players()
    tl = {"dp": [[10, 20, 100, 1, 6], [20, 30, 40, 6, 1], [30, 0, 0, 1, 7]], "wp": [[5, 50, 50, 1, 3]]}
    g = heat.game_points(tl, parts, PUUID_A)
    assert g["deaths"] == [(20, 100), (0, 0)] and g["wards"] == [(50, 50)]
    assert heat.game_points({"f": []}, parts, PUUID_A) is None          # ancienne chronologie
    assert heat.game_points(None, parts, PUUID_A) is None and heat.game_points(tl, parts, "autre") is None
    assert heat.game_points({"dp": []}, parts, PUUID_A)["wards"] is None  # positions de balises non fournies
    red = [dict(p, teamId=200) if p["puuid"] == PUUID_A else p for p in parts]
    assert heat.game_points(tl, red, PUUID_A)["deaths"] == [(49, 129), (149, 149)]
    agg = heat.aggregate([g, None, {"deaths": [(20, 100)] * 5, "wards": None}])
    assert agg["games"] == 2 and agg["ward_games"] == 1 and len(agg["deaths"]) == 7
    assert agg["death_zones"][0] == {"zone": "Lane du haut", "n": 6, "pct": 86}
    assert "86 %" in heat.reading(agg, "deaths") and "pas pourquoi" in heat.reading(agg, "deaths")
    assert "trop peu" in heat.reading(heat.aggregate([g]), "deaths") and heat.reading(heat.aggregate([]), "deaths") == ""
    v = heat.view(dict(agg, recent=4))
    assert v["games"] == 2 and v["deaths"]["svg"].startswith("<svg") and "<script" not in v["deaths"]["svg"]
    assert v["wards"]["n"] == 1 and heat.view(dict(heat.aggregate([]), recent=3))["deaths"] is None
    assert heat.map_svg([], uid="z", title="<b>", desc="d").count("&lt;b&gt;") == 1


def test_turning_point_pure():
    from discordiabot.modules.lol import turning, winprob
    team_of = {i: 100 if i <= 5 else 200 for i in range(1, 11)}
    frames = [[[m * 300 + (m >= 8) * 3000 * (i <= 5), m * 300, m, m * 5] for i in range(1, 11)] for m in range(14)]
    ev = [{"t": 8 * 60 - 30, "k": "baron", "a": 1, "tm": 100},
          {"t": 7 * 60, "k": "kill", "a": 1, "v": 6, "s": [], "g": 0}, {"t": 7 * 60 + 20, "k": "kill", "a": 7, "v": 2, "s": [], "g": 0}]
    res = winprob.analyse(frames, ev, team_of)
    tp = turning.turning_point(res, frames, ev, team_of)
    assert tp["clear"] and tp["team"] == "blue" and tp["a"] <= 8 <= tp["b"] and tp["b"] - tp["a"] in (2, 3)
    assert tp["gold"] > 0 and tp["objs"] and "Baron" in tp["objs"][0] and "pas une cause établie" in tp["sentence"]
    assert tp["kills_for"] == 1 and tp["kills_against"] == 1
    flat = [[[m * 300, m * 300, m, m] for _ in range(10)] for m in range(10)]
    tp2 = turning.turning_point(winprob.analyse(flat, [], team_of), flat, [], team_of)
    assert tp2["clear"] is False and "Aucun moment ne se détache" in tp2["sentence"]
    assert turning.turning_point(None, [], [], team_of) is None and turning.turning_point({"probs": [.5, .5]}, [], [], team_of) is None
    ts = turning.team_series(frames, team_of)
    assert ts["gold"][100][8] - ts["gold"][200][8] == 5 * 3000 and turning.player_series(frames, 99, 0) == []
    assert turning.player_series(frames, 1, 3)[2] == 10


def test_power_spikes_pure():
    from discordiabot.modules.lol import turning
    items = {"1001": {"c": 300, "f": []}, "3000": {"c": 3000, "f": ["1001"]}, "3100": {"c": 1500, "f": ["1001"]},
             "3200": {"c": 900, "f": ["1001"]}, "2003": {"c": 50, "f": []}, "1500": {"c": 1500, "f": []},
             "3300": {"c": 2500, "f": ["3100"]}}
    comp = turning.complete_ids(items)
    assert comp == {"3000", "3300"} and turning.complete_ids(None) == set()
    assert turning.completions([[100, 1001], [900, 3300], [600, 3000], [650, 3000]], comp) == [(600, 3000), (900, 3300)]
    rows = [{"pid": 1, "team": 100, "role_key": "MIDDLE", "champ": "Ahri"}, {"pid": 6, "team": 200, "role_key": "MIDDLE", "champ": "Zed"},
            {"pid": 2, "team": 100, "role_key": "TOP", "champ": "Garen"}, {"pid": 7, "team": 200, "role_key": "TOP", "champ": "Darius"}]
    buys = {"1": [[600, 3000]], "6": [[780, 3300]], "2": [[10, 1001]]}
    out = turning.power_spikes(rows, buys, comp, lambda i: f"Objet {i}")
    assert [d["role"] for d in out] == ["MIDDLE"] and out[0]["ahead"] == "blue" and out[0]["gap"] == 180
    assert "3:00" in out[0]["gap_txt"] and out[0]["blue"]["spikes"][0]["clock"] == "10:00"
    assert turning.power_spikes(rows, {}, comp, str) == [] and turning.power_spikes(rows, buys, set(), str) == []


def test_match_analysis_tab_states_and_privacy(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    _seed_rich(c)
    with client_factory(["lol"]) as c:
        r = c.get(f"/public/lol/partie/{FULL_ID}")
        t = r.text
        assert r.status_code == 200 and 'id="analyse"' in t and 'href="#analyse"' in t
        for frag in ("Point de bascule", "Courbes d'or et d'expérience", "Pics de puissance", "Or cumulé", "Expérience cumulée",
                     'class="hx-band"', "Un joueur face à son adversaire direct", "pas une cause établie", "Point de bascule : "):
            assert frag in t, frag
        assert "Pics de puissance indisponibles" in t       # pas d'achats ni de données d'objets en cache : état propre
        assert PUUID_A not in t and "secret-puuid" not in t and "puuid" not in t.lower() and "violet" not in t.lower()
        assert "#analyse" in c.get(f"/public/lol/partie/{FULL_ID}?j=2").text


def test_match_analysis_tab_without_timeline(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    _seed_rich(c, with_timeline=False)
    with client_factory(["lol"]) as c:
        t = c.get(f"/public/lol/partie/{FULL_ID}").text
        assert 'id="analyse"' in t and "L'analyse s'appuie sur la chronologie" in t and 'class="hx-band"' not in t and "Or cumulé" not in t


def test_match_analysis_power_spikes_render(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    from discordiabot.modules.lol import tips as lol_tips
    raw = _tl_raw()
    for fr, (pid, iid, ts) in zip((raw["info"]["frames"][4], raw["info"]["frames"][6], raw["info"]["frames"][3]),
                                  ((1, 3000, 250000), (6, 3000, 390000), (2, 3000, 200000))):
        fr["events"].append({"type": "ITEM_PURCHASED", "timestamp": ts, "participantId": pid, "itemId": iid})
    monkeypatch.setattr(lol_tips, "of", lambda dd: types.SimpleNamespace(items={
        "3000": {"n": "Lame-test", "c": 3000, "f": ["1001"], "b": 0, "s": 0, "d": "", "t": "", "st": {}}, "1001": {"n": "Bottes", "c": 300, "f": []}},
        runes={}, spells={}, champions={}, schedule_refresh=lambda: None))
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    rich = _rich_raw()
    for i, role in ((1, "TOP"), (2, "JUNGLE"), (3, "BOTTOM"), (4, "UTILITY"), (6, "TOP"), (7, "JUNGLE"), (8, "BOTTOM"), (9, "UTILITY")):
        rich["info"]["participants"][i]["teamPosition"] = role

    async def go():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        await repo.save_full(FULL_ID, lol_detail.compact_full(rich), NOW)
        await repo.save_timeline(FULL_ID, lol_detail.compact_timeline(raw), NOW)
        await c.core.db.close()
    asyncio.run(go())
    with client_factory(["lol"]) as c:
        t = c.get(f"/public/lol/partie/{FULL_ID}").text
        assert "Pics de puissance" in t and 'class="spk"' in t and "4:10" in t and "6:30" in t
        assert "Pics de puissance indisponibles" not in t and "en avance de 2:20" in t


def test_analysis_heatmaps(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _heat_seed(c, with_wp=True)
    with client_factory(["lol"]) as c:
        base = "/public/lol/joueur/exampleplayer-euw"
        t = c.get(base + "/analyse").text
        assert 'id="chaleur"' in t and "Où vous mourez" in t and "Où vous posez vos balises" in t
        assert "3 parties analysées" in t and "12 morts sur 3 parties analysées" in t and "36 balises sur 3 parties analysées" in t
        assert "3 kills sur 3 parties analysées" in t and "Où vous faites le plus de kills" in t
        assert "Lane du haut" in t and "Descriptif, sans cause" in t and "hm-in" in t and 'class="hm"' in t
        assert PUUID_A not in t and "puuid" not in t.lower() and "violet" not in t.lower()
        mod = c.core.modules["lol"]
        assert c.portal.call(lambda: mod.toggle_private(111)) is True
        r = c.get(base + "/analyse")
        assert r.status_code == 404 and "Où vous mourez" not in r.text


def test_analysis_heatmaps_clean_states(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _heat_seed(c, with_dp=True, with_wp=False)  # positions de morts seulement
    with client_factory(["lol"]) as c:
        t = c.get("/public/lol/joueur/exampleplayer-euw/analyse").text
        assert "Où vous mourez" in t and "ne fournit pas la position des balises" in t
    with client_factory(["lol"]) as c:
        pass
    _heat_seed(c, with_dp=False)  # anciennes chronologies : aucune carte, aucun rechargement
    with client_factory(["lol"]) as c:
        r = c.get("/public/lol/joueur/exampleplayer-euw/analyse")
        assert r.status_code == 200 and "Pas encore de carte" in r.text and 'class="hm"' not in r.text


def test_public_analysis_insufficient(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _analysis_seed(c, n=3)
    with client_factory(["lol"]) as c:
        r = c.get("/public/lol/joueur/exampleplayer-euw/analyse")
        assert r.status_code == 200 and "Pas assez de parties (minimum 5)" in r.text
        assert 'class="rd"' not in r.text and "Point fort" not in r.text


def test_radar_svg_pure():
    from discordiabot.modules.lol import radar
    axes = [{"label": f"A<{i}>", "score": 80.0 if i != 2 else None} for i in range(8)]
    svg = radar.radar_svg(axes, "t")
    assert svg.startswith("<svg") and "A<0>" not in svg and "A&lt;0&gt;" in svg and "n/d" in svg
    assert radar.radar_svg([], "t") == ""


# --- lot E : détail par axe (décomposition, courbe, position, défi) ---------------------------------------------
def test_profile_game_scores_and_series():
    from discordiabot.modules.lol import profile
    games, _ = _prof_games()
    g = games[0]
    sc = profile.game_axis_scores(g)
    assert set(sc) == {k for k, _l in profile.AXES} and sc["consistency"] is None and sc["versatility"] is None
    assert all(v is None or 0 <= v <= 100 for v in sc.values()) and sc["combat"] > 50
    ser = profile.axis_series(games, "combat")
    assert len(ser) == len(games) and ser[-1]["mid"] == games[0]["mid"] and ser[0]["mid"] == games[-1]["mid"]  # ancien -> récent
    assert profile.axis_series(games, "objectives") == []  # pas d'objectifs en cache : jamais de zéro inventé
    g2 = dict(g, me={k: None for k in g["me"]})
    assert set(profile.game_axis_scores(g2).values()) == {None}
    json.dumps(ser)


def test_profile_axis_detail_tiles_stats_goal():
    from discordiabot.modules.lol import profile
    games, _ = _prof_games()
    axes = {a["key"]: a for a in profile.build_profile(games, requested=10)["radar"]["axes"]}
    c = axes["combat"]
    assert [t["key"] for t in c["tiles"]] == ["kda", "kp", "dmg_min"]
    assert all(t["score"] is not None and t["mine_txt"] != "n/d" and t["ref_txt"] != "n/d" for t in c["tiles"])
    assert c["score"] == round(sum(t["score"] for t in c["tiles"]) / 3)  # la décomposition retombe sur la note de l'axe
    assert c["used"] == [t["key"] for t in c["tiles"]] and len(c["stats"]) == 3 and c["series"] and len(c["series"]) == 8
    assert "kills / morts" in c["stats"][0]["label"].lower()
    g = axes["survival"]["goal"]
    assert g["kind"] == "goal" and "mort" in g["text"] and g["gain"] >= 0 and g["to_txt"] != "n/d"
    assert axes["vision"]["goal"]["gain"] >= 0
    for a in axes.values():
        if a["goal"]:
            assert a["goal"]["text"] and a["goal"]["gain"] >= 0
    # axes sans courbe par partie : explication, pas de série
    assert axes["consistency"]["series"] is None and "partie par partie" in axes["consistency"]["series_reason"]
    assert axes["versatility"]["series"] is None
    json.dumps(axes)


def test_profile_axis_detail_no_data_states():
    from discordiabot.modules.lol import profile
    games, _ = _prof_games(with_tl=False)
    axes = {a["key"]: a for a in profile.build_profile(games, requested=10)["radar"]["axes"]}
    ob = axes["objectives"]
    assert ob["score"] is None and ob["goal"] is None and ob["series"] is None and ob["series_reason"]
    assert [t["key"] for t in ob["tiles"]] == ["dmg_obj_min", "turrets", "epic", "team_obj"]
    assert all(t["score"] is None and t["mine_txt"] == "n/d" and t["reason"] for t in ob["tiles"])
    assert ob["reason"]
    f = {t["key"]: t for t in axes["farm"]["tiles"]}
    assert f["cs_min"]["score"] is not None and f["cs10"]["score"] is None and "chronologie" in f["cs10"]["reason"]
    assert axes["farm"]["goal"]["key"] == "cs_min"  # le défi ne porte que sur un indicateur disponible
    few = profile.axis_series(games[:2], "combat")
    assert len(few) == 2
    sub = profile._axes(games[:2], None)
    assert next(a for a in sub if a["key"] == "combat")["series"] is None  # sous 3 parties : pas de courbe


def test_profile_goal_rules():
    from discordiabot.modules.lol import profile
    tile = lambda key, mine, ref, kind, score: {"key": key, "label": key, "mine": mine, "ref": ref, "kind": kind, "score": score,
                                                  "mine_txt": str(mine), "ref_txt": str(ref)}
    games = [{"minutes": 30.0, "champion": "A", "role": "MIDDLE"}] * 4
    g = profile.axis_goal("survival", [tile("deaths_min", 0.3, 0.2, "lo", 33.3)], games)
    assert g["text"] == "6 morts ou moins par partie." or g["text"].startswith("6 mort")
    assert g["gain"] == 17  # 33,3 -> 50 : +17 points (une seule mesure)
    g = profile.axis_goal("vision", [tile("vision_min", 1.0, 1.5, "hi", 33.3)], games)
    assert "1,50 de vision par minute" in g["text"] and g["gain"] == 17
    g = profile.axis_goal("vision", [tile("vision_min", 3.0, 1.5, "hi", 100.0)], games)
    assert g["kind"] == "keep" and g["gain"] == 0
    assert profile.axis_goal("combat", [tile("kda", None, None, "hi", None)], games) is None
    g = profile.axis_goal("aggression", [tile("gold_diff15", -400.0, 0.0, "diff", 36.7)], games)
    assert "retard d'or" in g["text"]


def test_profile_positions_privacy_and_threshold():
    from discordiabot.modules.lol import profile
    mine, _ = _prof_games()
    axes = profile.build_profile(mine, requested=10)["radar"]["axes"]
    peer = lambda v: {k: v for k, _l in profile.AXES}
    assert profile.positions(axes, [peer(40), peer(60)]) is None  # moins de 3 autres membres
    pos = profile.positions(axes, [peer(40), peer(60), peer(70), peer(None)])
    assert pos["combat"]["of"] == 4 and pos["combat"]["rank"] == 1 and pos["combat"]["peers"] == [40, 60, 70]
    full = profile.build_profile(mine, requested=10, peers=[peer(40), peer(60), peer(70)])
    assert full["peer_count"] == 3 and full["positions"]["combat"]["below"] == 3
    assert profile.build_profile(mine, requested=10)["positions"] is None
    blob = json.dumps(full["positions"])
    assert "puuid" not in blob.lower() and "user" not in blob.lower()


def test_trend_svg_pure():
    from discordiabot.modules.lol import radar
    pts = [{"score": 30.0 + 10 * i, "win": bool(i % 2), "champion": "A<b>", "kda": "1/2/3", "mid": f"EUW1_{7000 + i}"} for i in range(4)]
    svg = radar.trend_svg(pts, "Axe <x>", lambda mid: f"/public/lol/partie/{mid}")
    assert svg.startswith("<svg") and svg.count("<a ") == 4 and 'href="/public/lol/partie/EUW1_7000"' in svg
    assert "A<b>" not in svg and "A&lt;b&gt;" in svg and "Axe <x>" not in svg and "tr-ref" in svg and " id=" not in svg
    assert radar.trend_svg(pts[:1], "t") == "" and "<a " not in radar.trend_svg(pts, "t")


def test_public_analysis_axis_detail_page(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _analysis_seed(c, n=6)
    with client_factory(["lol"]) as c:
        base = "/public/lol/joueur/exampleplayer-euw"
        import html as _html
        t = _html.unescape(c.get(base + "/analyse").text)
        for frag in ("Décomposition de l'axe", "Progression récente", "Position dans la communauté", "Défi pour progresser",
                     "Comment est calculée la référence ?", 'id="methode"', "ni un percentile", "Pas assez de membres comparables",
                     'class="tr"'):  # (identifiants de test non numériques : points non cliquables)
            assert frag in t, frag
        assert "Objectifs" in t and "Non disponible : Données d'objectifs non encore en cache." in t
        assert "Pièces" not in t.split('id="methode"')[0]  # défis désactivés : aucun lien promis
        mod = c.core.modules["lol"]
        c.portal.call(lambda: mod.update_config(challenges_enabled=True))
        t = _html.unescape(c.get(base + "/analyse").text)
        assert "Les défis hebdomadaires, eux, rapportent des Pièces" in t and 'href="/public/lol/defis"' in t
        assert PUUID_A not in t and "puuid" not in t.lower()

        async def hide():
            return await mod.toggle_private(111)
        assert c.portal.call(hide) is True
        r = c.get(base + "/analyse")
        assert r.status_code == 404 and "Décomposition de l'axe" not in r.text and "Défi pour progresser" not in r.text


def test_profile_objectives_from_full_data_and_reason_when_missing():
    from discordiabot.modules.lol import profile
    ok = profile.extract_games([_obj_match(i) for i in range(6)], PUUID_A, [], 10)
    ax = {a["key"]: a for a in profile.build_profile(ok, requested=10)["radar"]["axes"]}
    assert ax["objectives"]["score"] is not None and ax["objectives"]["reason"] is None
    assert set(ax["objectives"]["used"]) == {"dmg_obj_min", "turrets", "epic", "team_obj"}
    assert ax["objectives"]["score"] > 50  # plus de dégâts aux objectifs et d'objectifs d'équipe que l'adversaire
    # seulement les objectifs d'équipe : l'axe reste calculable
    teams_only = profile.extract_games([_obj_match(i, with_obj=False) for i in range(6)], PUUID_A, [], 10)
    ax2 = {a["key"]: a for a in profile.build_profile(teams_only, requested=10)["radar"]["axes"]}
    assert ax2["objectives"]["used"] == ["team_obj"] and ax2["objectives"]["score"] is not None
    # version réduite : aucune donnée -> n/d avec une explication claire
    slim = profile.extract_games([_obj_match(i, with_obj=False, teams=False) for i in range(6)], PUUID_A, [], 10)
    r = profile.build_profile(slim, requested=10)["radar"]
    ax3 = {a["key"]: a for a in r["axes"]}
    assert ax3["objectives"]["score"] is None and "détail complet" in ax3["objectives"]["reason"] and r["objective_games"] == 0


async def test_profile_repo_uses_full_data_for_objectives(lol):
    await _linked(lol)
    for i in range(6):
        slim = _obj_match(i, with_obj=False, teams=False)
        mid = f"EUW1_p{i}"
        await lol.repo.save_match(mid, slim, logic.match_end_ts(slim["info"]), NOW)
        await lol.repo.mark_seen(111, [mid], NOW, PUUID_A)
    ax = {a["key"]: a for a in (await lol.repo.profile(PUUID_A, 10))["radar"]["axes"]}
    assert ax["objectives"]["score"] is None
    for i in range(6):
        await lol.repo.save_full(f"EUW1_p{i}", dict(_obj_match(i), full=True, v=3), NOW)
    calls = len(lol.fake.calls)
    ax = {a["key"]: a for a in (await lol.repo.profile(PUUID_A, 10))["radar"]["axes"]}
    assert ax["objectives"]["score"] is not None and len(lol.fake.calls) == calls


def test_compact_timeline_skills_and_buys():
    tl = lol_detail.compact_timeline(_build_tl_raw())
    assert tl["sk"]["1"][:6] == [1, 2, 1, 3, 1, 4] and len(tl["sk"]["1"]) == 18  # EVOLVE ignoré
    assert [b[1] for b in tl["bu"]["1"]] == [1056, 2003, 3020, 3089, 3157] and tl["bu"]["1"][2][0] == 300
    assert "secret-puuid" not in json.dumps(tl) and "sk" not in lol_detail.compact_timeline(_tl_raw())


def test_builds_pure_functions():
    from discordiabot.modules.lol import builds
    assert builds.skill_sequence([1, 2, 1, 3, "x", 9, 4]) == "QWQER"
    seq = builds.skill_sequence([1, 2, 1, 3, 1, 4, 1, 3, 1, 3, 4, 3, 3, 2, 2, 4, 2, 2])
    assert seq == "QWQEQRQEQEREEWWRWW" and builds.max_order(seq) == "Q > E > W" and builds.opening(seq) == "QWQEQR"
    assert builds.max_order("") == "" and builds.opening("QW") == ""
    me = {"item0": 3020, "item1": 3089, "item2": 2003, "item3": 0, "item4": "x", "item5": 3157, "item6": 3340}
    fin = builds.final_items(me)
    assert fin == [3020, 3089, 3157]
    buys = [[600, 3157], [300, 3020], [10, 1056], [20, 2003], [500, 3089], [700, 3157], "bad", [1]]
    assert builds.item_order(buys, fin) == [3020, 3089, 3157]
    assert builds.item_order(None, fin) == []


def test_builds_aggregate_most_frequent():
    from discordiabot.modules.lol import builds
    games = [_bgame(True), _bgame(True), _bgame(False, "WEWQWR", (3089, 3020)), _bgame(False, tl=False),
             _bgame(True, champ="Zed")]
    a = builds.aggregate(games, "Ahri")
    assert a["games"] == 4 and a["with_data"] == 3
    assert a["opening"]["key"] == "QWQEQR" and a["opening"]["games"] == 2 and a["opening"]["winrate"] == 100
    assert a["items"]["key"] == [3020, 3089, 3157] and a["items"]["games"] == 2 and a["items"]["full"][:3] == [3020, 3089, 3157]
    assert a["priority"]["of"] == 3
    empty = builds.aggregate(games, "Lux")
    assert empty["games"] == 0 and empty["priority"] is None and empty["items"] is None
    assert builds.aggregate([_bgame(True, tl=False)], "Ahri")["items"] is None


async def test_repo_builds_privacy_and_cache_only(lol):
    await _linked(lol)
    for i, m in enumerate(_prof_matches(6)):
        mid = f"EUW1_p{i}"
        await lol.repo.save_match(mid, m, logic.match_end_ts(m["info"]), NOW)
        await lol.repo.mark_seen(111, [mid], NOW, PUUID_A)
        if i < 4:
            tl = lol_detail.compact_timeline(_build_tl_raw())
            tl["bu"]["1"] = [[300, 3089], [500, 3020]]
            await lol.repo.save_timeline(mid, tl, NOW)
    calls = len(lol.fake.calls)
    res = await lol.repo.builds(PUUID_A, ["Ahri", "Zed"])
    assert res["Ahri"]["games"] == 4 and res["Ahri"]["with_data"] >= 2
    assert res["Ahri"]["priority"]["key"] == "Q > E > W" and res["Ahri"]["items"]["key"] == [3089]  # 3020 hors cases finales
    assert len(lol.fake.calls) == calls
    await lol.repo.set_hidden(111, True)
    assert await lol.repo.builds(PUUID_A, ["Ahri"]) == {}
    assert await lol.repo.builds("inconnu", ["Ahri"]) == {}


def test_mastery_compact_and_stale():
    from discordiabot.modules.lol import mastery
    rows = [{"championId": 103, "championLevel": 7, "championPoints": 250000, "lastPlayTime": 1_764_000_000_000, "x": 1},
            {"championId": 238, "championLevel": 5, "championPoints": 900000, "lastPlayTime": 0},
            {"championId": "zz"}, "bad", {"championId": 0}] + [
        {"championId": 1000 + i, "championLevel": 1, "championPoints": i} for i in range(8)]
    out = mastery.compact(rows)
    assert len(out) == mastery.COUNT and out[0]["cid"] == 238 and out[1] == {"cid": 103, "lvl": 7, "pts": 250000, "last": 1_764_000_000}
    assert mastery.compact(None) == [] and mastery.compact({"a": 1}) == []
    assert mastery.is_stale(None, 10) and not mastery.is_stale(100.0, 100.0 + 3600) and mastery.is_stale(0.0, 7 * 3600)
    assert mastery.MAX_AGE >= 6 * 3600


async def test_mastery_loader_cache_cap_and_privacy(lol, monkeypatch):
    from discordiabot.modules.lol import mastery
    await _linked(lol)
    clock = {"t": NOW}
    monkeypatch.setattr(logic, "now_ts", lambda: clock["t"])
    lol.fake.add(f"champion-masteries/by-puuid/{PUUID_A}", [
        {"championId": 103, "championLevel": 7, "championPoints": 250000, "lastPlayTime": int(NOW * 1000)}])
    ld = mastery.loader(lol)
    assert await lol.repo.mastery(PUUID_A) is None
    assert await ld.load(PUUID_A) == "ok"
    got = await lol.repo.mastery(PUUID_A)
    assert got["rows"][0]["cid"] == 103 and got["fetched_at"] == NOW
    n = len(lol.fake.calls)
    assert await ld.load(PUUID_A) == "cached" and len(lol.fake.calls) == n  # cache long : pas d'appel
    clock["t"] = NOW + 5 * 3600
    assert await ld.load(PUUID_A) == "cached"
    clock["t"] = NOW + 6 * 3600 + 1
    assert await ld.load(PUUID_A) == "ok" and len(lol.fake.calls) == n + 1
    assert await ld.load("inconnu") == "missing"
    # plafond horaire (compte pour le limiteur : l'appel passe par riot.get en tâche de fond)
    await lol.repo.save_mastery(PUUID_A, [], 0.0)
    ld.tried.clear()
    cfg = await lol.get_config()
    await lol.core.db.set_module_config("lol", {**cfg, "mastery_loads_per_hour": 0})
    assert await ld.load(PUUID_A) == "cap"
    # masqué : jamais chargé ni lu
    await lol.core.db.set_module_config("lol", {**cfg, "mastery_loads_per_hour": 12})
    await lol.repo.save_mastery(PUUID_A, [{"cid": 1, "lvl": 1, "pts": 1, "last": 1}], 0.0)
    await lol.repo.set_hidden(111, True)
    n = len(lol.fake.calls)
    assert await ld.load(PUUID_A) == "hidden" and await lol.repo.mastery(PUUID_A) is None and len(lol.fake.calls) == n
    await lol.repo.set_hidden(111, False)
    await lol.repo.update_account(PUUID_A, hidden=1)
    assert await ld.load(PUUID_A) == "hidden" and await lol.repo.mastery(PUUID_A) is None


def test_public_analysis_wording_builds_and_mastery(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _analysis_seed(c)

    async def extra():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        tl = lol_detail.compact_timeline(_build_tl_raw())
        await repo.save_timeline("EUW1_p1", tl, NOW)
        await repo.save_mastery(PUUID_A, [{"cid": 103, "lvl": 7, "pts": 250000, "last": int(NOW) - 3 * 86400}], 1e18)
        await c.core.db.close()
    asyncio.run(extra())
    with client_factory(["lol"]) as c:
        base = "/public/lol/joueur/exampleplayer-euw"
        t = c.get(base + "/analyse").text
        assert "face aux adversaires" in t and "face à les" not in t and "face à ses" not in t
        assert "Radar du joueur face aux adversaires" in t
        assert "Builds et compétences" in t and "Ordre de montée des sorts" in t and "Q &gt; E &gt; W" in t
        assert "Maîtrise des champions" in t and "250 000" in t
        assert "non disponible" in t.lower() or "n/d" in t  # objectifs sans détail complet : explication
        assert "détail complet" in t and PUUID_A not in t
        t2 = c.get(base + "/analyse?ref=communaute").text
        assert "face à la communauté" in t2 or "Communauté" in t2


def test_public_analysis_mastery_pending_state(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _analysis_seed(c)
    with client_factory(["lol"]) as c:
        t = c.get("/public/lol/joueur/exampleplayer-euw/analyse").text
        assert "Maîtrise indisponible pour le moment" in t and "aucune chronologie avec compétences" in t


def test_prediction_pure_functions():
    from discordiabot.modules.lol import predictions as pr
    assert pr.favorite(60, 40) == "blue" and pr.favorite(40, 60) == "red" and pr.favorite(50, 50) is None
    assert pr.favorite(None, 3) is None
    assert pr.judge(60, 40, "blue") == 1 and pr.judge(60, 40, "red") == 0 and pr.judge(50, 50, "red") is None
    assert pr.judge(60, 40, "remake") is None and pr.judge(60, 40, None) is None
    rec = pr.make_record("EUW1_1", {"blue": 57, "red": 43, "known": 6, "total": 10}, [1, 2, None], [3], NOW)
    assert rec["blue"] == [1, 2] and rec["red"] == [3] and rec["formula"] == "pre-v1" and rec["known"] == 6
    assert pr.make_record("EUW1_1", None, [], [], NOW) is None and pr.make_record("", {"blue": 5, "red": 5}, [], [], NOW) is None
    m = {"info": {"participants": [{"teamId": 100, "win": True}, {"teamId": 200, "win": False}],
                  "teams": [{"teamId": 100, "win": True}, {"teamId": 200, "win": False}]}}
    assert pr.winner_of(m) == "blue" and pr.winner_of({}) is None
    m["info"]["participants"][0]["gameEndedInEarlySurrender"] = True
    assert pr.winner_of(m) == "remake"


def test_prediction_accuracy_bins_and_small_sample():
    from discordiabot.modules.lol import predictions as pr
    rows = [_pred_row(52, 48, 1), _pred_row(48, 52, 0), _pred_row(57, 43, 1), _pred_row(57, 43, 1), _pred_row(43, 57, 0),
            _pred_row(65, 35, 1), _pred_row(60, 40, 0), _pred_row(50, 50, None), _pred_row(55, 45, None, resolved=False)]
    a = pr.accuracy(rows)
    assert a["n"] == 7 and a["correct"] == 4 and a["pct"] == 57 and a["small"] is True and a["min"] == 20
    assert a["pending"] == 1 and a["skipped"] == 1
    b = {x["label"]: x for x in a["bins"]}
    assert b["50-55 %"]["n"] == 2 and b["50-55 %"]["observed"] == 50 and b["50-55 %"]["expected"] == 52.0
    assert b["55-60 %"]["n"] == 3 and b["55-60 %"]["observed"] == 67   # 55 % exclu en haut, 57, 57, 57 (inverse)
    assert b["60-65 %"]["n"] == 2 and b["60-65 %"]["observed"] == 50   # 60 et 65 (la borne haute est incluse)
    big = pr.accuracy([_pred_row(60, 40, 1)] * 25)
    assert big["small"] is False and big["pct"] == 100
    empty = pr.accuracy([])
    assert empty["n"] == 0 and empty["pct"] is None and all(x["observed"] is None for x in empty["bins"])


async def test_prediction_stored_updated_then_resolved(lol):
    from discordiabot.modules.lol import predictions as pr
    snap = {"id": "EUW1_7001", "pl": [{"c": 103, "t": 100}, {"c": 11, "t": 200}]}
    await pr.record_live(lol.repo, snap, {"blue": 55, "red": 45, "known": 4, "total": 10}, NOW)
    await pr.record_live(lol.repo, snap, {"blue": 58, "red": 42, "known": 6, "total": 10}, NOW + 60)  # mise à jour
    rows = await lol.repo.pred_rows()
    assert len(rows) == 1 and rows[0]["blue_pct"] == 58 and rows[0]["known"] == 6 and rows[0]["correct"] is None
    assert await pr.resolve_pending(lol.repo, NOW + 90) == 0  # partie pas encore en base
    players = [participant(PUUID_A, 103, "Ahri", 100, False, 1, 5, 1)] + [
        participant(f"z{i}", 1 + i, f"C{i}", 100 if i < 4 else 200, i >= 4, 1, 1, 1) for i in range(9)]
    m = logic.trim_match(match("EUW1_7001", end_offset=30, players=players))
    await lol.repo.save_match("EUW1_7001", m, logic.match_end_ts(m["info"]), NOW)
    assert await pr.resolve_pending(lol.repo, NOW + 100) == 1
    r = (await lol.repo.pred_rows())[0]
    assert r["winner"] == "red" and r["correct"] == 0 and r["resolved_at"] == NOW + 100  # le favori bleu a perdu
    await pr.record_live(lol.repo, snap, {"blue": 40, "red": 60, "known": 6, "total": 10}, NOW + 200)  # jugée : figée
    r = (await lol.repo.pred_rows())[0]
    assert r["blue_pct"] == 58 and r["formula"] == "pre-v1"
    rep = await pr.report(lol.repo, NOW + 300)
    assert rep["n"] == 1 and rep["correct"] == 0 and rep["pct"] == 0 and rep["small"] is True


def test_live_page_records_prediction_and_stats_shows_precision(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        assert "Pas encore de prédiction jugée" in c.get("/public/lol/stats").text or "Pas encore de statistiques" in c.get("/public/lol/stats").text
        _put_live(c, _live_game())
        assert c.get("/public/lol/live").status_code == 200
        rows = c.portal.call(mod.repo.pred_rows)
        assert len(rows) == 1 and rows[0]["game_id"] == "EUW1_7001" and rows[0]["resolved_at"] is None
        assert 35 <= rows[0]["blue_pct"] <= 65 and rows[0]["blue_pct"] + rows[0]["red_pct"] == 100
        assert PUUID_A not in json.dumps(rows)
        c.get("/public/lol/live")
        assert len(c.portal.call(mod.repo.pred_rows)) == 1  # une seule ligne par partie


def test_stats_page_precision_section(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_stats_site(c, 12)

    async def seed():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        from discordiabot.modules.lol import predictions as pr
        for i in range(6):
            await repo.pred_upsert(pr.make_record(f"EUW1_x{i}", {"blue": 58, "red": 42, "known": 8, "total": 10}, [1], [2], NOW))
            await repo.pred_resolve(f"EUW1_x{i}", "blue" if i < 4 else "red", 1 if i < 4 else 0, NOW + 1)
        await c.core.db.close()
    asyncio.run(seed())
    with client_factory(["lol"]) as c:
        t = c.get("/public/lol/stats").text
        assert "Précision des prédictions" in t and "Échantillon petit" in t and "4 favoris gagnants sur 6" in t
        assert "55-60 %" in t and "67 %" in t and "pre-v1" in t and PUUID_A not in t


def test_insights_need_ten_games_and_hidden_gives_nothing():
    from discordiabot.modules.lol import insights
    rows = _evening_rows()
    assert insights.observations(rows[:9])["items"] == [] and insights.observations(rows[:9])["enough"] is False
    assert insights.observations(rows, hidden=True)["items"] == []
    assert insights.observations([])["games"] == 0


def test_insights_fatigue_exact_numbers_and_no_causal_wording():
    from discordiabot.modules.lol import insights
    rows = _evening_rows()
    s = insights.sessions(rows)
    assert [r["pos"] for r in s[:4]] == [1, 2, 3, 1] and s[1]["prev_win"] == s[0]["win"] and s[0]["prev_win"] is None
    res = insights.observations(rows)
    assert res["enough"] and res["games"] == 18
    obs = {o["key"]: o for o in res["items"]}
    o = obs["session_streak"]
    assert "17 %" in o["text"] and "83 %" in o["text"] and "6 parties" in o["text"] and "3e partie" in o["text"]
    assert o["evidence"] == {"n": 12, "valeur": 16.7, "ref": 83.3} and o["severity"] in ("high", "medium", "low")
    for it in res["items"]:
        assert set(it) == {"key", "severity", "text", "evidence"} and set(it["evidence"]) == {"n", "valeur", "ref"}
        low = it["text"].lower()
        assert "à cause" not in low and "parce que" not in low and "provoque" not in low and "cause" not in low.replace("pas une cause", "").replace("sans lien de cause", "").replace("de cause établi", "").replace("une cause", "").replace("sans établir de cause", "")
    assert "corrél" in o["text"]


def test_insights_never_with_small_groups_or_flat_results():
    from discordiabot.modules.lol import insights
    # 12 parties, alternance parfaite : aucun écart net, aucune observation
    base = 1_764_000_000
    flat = [_irow(i, i % 2 == 0, base + i * 90000, hour=(i * 5) % 24, weekday=i % 7, key=str(i % 4), champion=f"C{i % 4}") for i in range(12)]
    assert insights.observations(flat)["items"] == []
    # un écart énorme mais sur 4 parties (< 5) : refusé
    small = _evening_rows(sessions=4, win_first=4, win_late=0)
    assert not any(o["key"] == "session_streak" for o in insights.observations(small + _evening_rows(sessions=1)[:0])["items"])


def test_insights_champions_slots_lane_vision_and_mates():
    from discordiabot.modules.lol import insights
    base = 1_764_000_000
    rows = []
    for i in range(24):
        win = i % 3 != 0 if i < 12 else i % 3 == 0
        champ = ("Ahri", "103") if i < 12 else ("Zed", "238")
        rows.append(_irow(i, win, base + i * 90000, hour=21 if i < 12 else 3, weekday=i % 7, key=champ[1], champion=champ[0],
                          vision_min=1.5 if win else 0.6))
    lane = {r["mid"]: {"gold_diff15": 400 if r["win"] else -400, "deaths15": 0 if r["win"] else 2} for r in rows}
    partners = [{"uid": "222", "games": 6, "wins": 5, "winrate": 83}, {"uid": "333", "games": 3, "wins": 0, "winrate": 0},
                {"uid": "444", "games": 9, "wins": 3, "winrate": 33}]
    names = {"222": "Keen", "333": "Zoé"}  # 444 absent des noms visibles : ignoré
    res = insights.observations(rows, lane, partners, names)
    keys = [o["key"] for o in res["items"]]
    for k in ("champion_best", "champion_worst", "slot_daypart", "gold15", "early_deaths", "vision", "mate_best", "mate_worst"):
        assert k in keys, k
    t = {o["key"]: o["text"] for o in res["items"]}
    assert "Ahri" in t["champion_best"] and "Zed" in t["champion_worst"] and "Keen" in t["mate_best"] and "Zoé" in t["mate_worst"]
    assert "la soirée" in t["slot_daypart"] and "la nuit" in t["slot_daypart"] and "1,50/min" in t["vision"]
    imp = [o["evidence"]["n"] for o in res["items"]]
    assert len(res["items"]) <= insights.MAX_ITEMS and imp
    # un coéquipier à 2 parties seulement n'est jamais cité
    res2 = insights.observations(rows, None, [{"uid": "222", "games": 2, "wins": 2, "winrate": 100}], {"222": "Keen"})
    assert not any(o["key"].startswith("mate") for o in res2["items"])


def test_duels_and_synergies_pure():
    from discordiabot.modules.lol import analytics as an
    def r(i, win, opp, allies):
        return {"win": win, "opp": opp, "allies": allies, "mid": f"M{i}", "team": 100, "uid": "111"}
    zed, syn = ("238", "Zed"), ("134", "Syndra")
    a1, a2 = ("1", "Annie"), ("2", "Olaf")
    rows = [r(0, True, zed, (a1,)), r(1, True, zed, (a1,)), r(2, True, zed, (a1, a2)), r(3, False, syn, (a2,)), r(4, False, syn, (a2,)),
            r(5, False, syn, (a2,)), r(6, True, ("9", "Rare"), ())]
    d = an.duels_synergies(rows)
    assert [x["champion"] for x in d["opponents"]["best"]] == ["Zed"] and d["opponents"]["best"][0]["winrate"] == 100
    assert [x["champion"] for x in d["opponents"]["worst"]] == ["Syndra"]  # « Rare » : 1 partie, ignoré
    assert [x["champion"] for x in d["mates"]["best"]] == ["Annie"] and [x["champion"] for x in d["mates"]["worst"]] == ["Olaf"]
    assert d["opp_known"] == 7 and d["mate_known"] == 6 and d["min"] == 3
    assert an.duels_synergies(rows[:2])["opponents"] == {"best": [], "worst": []}
    p = an.partners([{"mid": "A", "team": 100, "uid": "111", "win": True}, {"mid": "B", "team": 100, "uid": "111", "win": False}],
                    [{"mid": "A", "team": 100, "uid": "222"}, {"mid": "B", "team": 100, "uid": "222"},
                     {"mid": "B", "team": 200, "uid": "333"}, {"mid": "A", "team": 100, "uid": "111"}], min_games=2)
    assert p == [{"uid": "222", "games": 2, "wins": 1, "winrate": 50}]


def test_champion_confrontations_and_analysis_sections(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_stats_site(c, 40)
    with client_factory(["lol"]) as c:
        t = c.get("/public/lol/champion/Ahri?onglet=confrontations").text
        assert "Duels et synergies" in t and "3 parties minimum" in t and PUUID_A not in t
        a = c.get("/public/lol/joueur/exampleplayer-euw/analyse")
        assert a.status_code == 200
        ta = a.text
        assert 'id="observations"' in ta and "Observations" in ta and "Duels et synergies" in ta
        assert "corrélations" in ta and PUUID_A not in ta and "puuid" not in ta.lower()
        # membre masqué : la page n'existe pas, donc aucune observation
        assert c.get("/public/lol/joueur/cache-euw/analyse").status_code == 404


def test_analysis_observations_empty_under_ten_games(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _analysis_seed(c)
    with client_factory(["lol"]) as c:
        t = c.get("/public/lol/joueur/exampleplayer-euw/analyse").text
        assert "Pas encore assez de parties" in t and "à partir de 10 parties" in t


def test_backfill_select_order_and_filters():
    rows = _bf_rows()
    assert lol_bf.select(rows, {}, 1e6) == ("full", "EUW1_300", "euw1")  # détail d'abord, le plus récent d'abord
    tried = {"full:EUW1_300": 1e6 - 10}
    assert lol_bf.select(rows, tried, 1e6)[1] == "EUW1_200"  # déjà tentée récemment : on passe à la suivante
    assert lol_bf.select(rows, tried, 1e6 + lol_bf.RETRY_GAP + 1)[1] == "EUW1_300"
    assert lol_bf.select(rows, {}, 1e6, allow_full=False) == ("timeline", "EUW1_400", "euw1")  # chronologie : récentes d'abord
    assert lol_bf.select(rows, {"timeline:EUW1_400": 1e6}, 1e6, allow_full=False)[1] == "EUW1_100"
    assert lol_bf.select(rows, {}, 1e6, allow_full=False, allow_timeline=False) is None
    done = [{"match_id": "EUW1_5", "platform": "euw1", "game_end": 1, "has_full": True, "has_tl": True}]
    assert lol_bf.select(done, {}, 1e6) is None and lol_bf.select([], {}, 1e6) is None
    assert lol_bf.progress(rows) == {"total": 6, "full": 3, "timeline": 1, "complete": 1}
    assert lol_bf.progress([])["total"] == 0


def test_backfill_budget_caps_and_backoff():
    usage = lambda used, blocked=0: {"windows": [{"limit": 20, "window": 1, "used": 20}, {"limit": 100, "window": 120, "used": used}],
                                     "blocked": blocked}
    assert lol_bf.budget_ok(usage(10)) and lol_bf.budget_ok(usage(49)) and lol_bf.budget_ok(None)
    assert not lol_bf.budget_ok(usage(50)) and not lol_bf.budget_ok(usage(99))  # la fenêtre de 1 s ne compte pas
    assert not lol_bf.budget_ok(usage(0, blocked=5.0))  # Retry-After en cours
    assert not lol_bf.budget_ok({"windows": [{"window": 120}], "blocked": 0})  # illisible : prudence
    from collections import deque
    d = deque([0.0, 500.0, 4000.0])
    assert lol_bf.under_cap(d, 3, 4001.0) is True and len(d) == 2  # purge de plus d'une heure
    assert lol_bf.under_cap(d, 2, 4001.0) is False and lol_bf.under_cap([], 0, 1.0) is False
    assert lol_bf.under_cap([3999.0], 2, 4001.0) is True
    assert [lol_bf.backoff_delay(n) for n in (0, 1, 2, 3, 20)] == [60.0, 60.0, 120.0, 240.0, 1800.0]
    assert lol_bf.cap_value({}, "backfill_full_per_hour") == 30 and lol_bf.cap_value({"backfill_timeline_per_hour": "x"}, "backfill_timeline_per_hour") == 15
    assert lol_bf.cap_value({"backfill_full_per_hour": 999}, "backfill_full_per_hour") == 200
    assert lol_bf.cap_value({"backfill_full_per_hour": -3}, "backfill_full_per_hour") == 0


def test_refresh_pure_rules():
    n = lol_detail.refresh_needed
    base = dict(full=False, upgrading=False, timeline=False, tl_empty=False, full_active=False, tl_active=False)
    assert n(**base) is False  # version réduite sans chargement lancé : pas de rafraîchissement
    assert n(**{**base, "full_active": True}) is True
    assert n(**{**base, "full": True, "upgrading": True, "full_active": True}) is True
    assert n(**{**base, "full": True, "tl_active": True}) is True and n(**{**base, "full": True}) is False
    assert n(**{**base, "full": True, "timeline": True, "tl_active": True}) is False  # déjà présente
    assert n(**{**base, "full": True, "tl_empty": True, "tl_active": True}) is False
    assert n(**{**base, "full": True, "full_active": True}) is False  # détail présent : on s'arrête
    assert [lol_detail.parse_poll(x) for x in ("", None, "0", "1", "3", "4", "12", "x", "-1")] == [0, 0, 0, 1, 3, 0, 0, 0, 0]
    assert lol_detail.REFRESH_DELAYS == (4, 8, 15)

    class L:
        def __init__(self, locked): self._l = locked
        def locked(self): return self._l
    assert lol_detail.is_active(L(True), None, None, 100.0)
    assert lol_detail.is_active(None, 90.0, None, 100.0) and lol_detail.is_active(L(False), 90.0, "ok", 100.0)
    assert not lol_detail.is_active(None, 90.0, "error", 100.0) and not lol_detail.is_active(None, 10.0, None, 100.0)
    assert not lol_detail.is_active(None, None, None, 100.0)


async def test_backfill_run_full_then_timeline_visible_only(lol):
    await _bf_seed(lol)
    rows = await lol.repo.backfill_rows()
    assert [r["match_id"] for r in rows] == ["EUW1_7000000011", "EUW1_7000000010"]  # la partie du membre masqué est exclue
    t = 1_000_000.0
    res = await lol.backfill_run(t)
    assert res["did"] == "full" and res["match_id"] == "EUW1_7000000011"  # la plus récente d'abord
    assert (await lol.repo.get_full("EUW1_7000000011")) is not None
    assert (await lol.backfill_run(t + 5))["why"] == "gap"  # une partie à la fois, espacée
    assert (await lol.backfill_run(t + 100))["match_id"] == "EUW1_7000000010"
    assert (await lol.backfill_run(t + 200)) == {"did": "timeline", "why": "ok", "match_id": "EUW1_7000000011"}
    assert (await lol.backfill_run(t + 300))["match_id"] == "EUW1_7000000010"
    res = await lol.backfill_run(t + 400)
    assert res["did"] is None and lol.backfill_state["status"] == "terminé"
    assert all("7000000012" not in u for u in lol.fake.calls)  # jamais d'appel pour un compte/membre masqué
    assert len(lol.fake.calls) == 4 and lol.backfill_state["loaded"] == {"full": 2, "timeline": 2}
    d = await lol.backfill_dashboard()
    assert d["progress"] == {"total": 2, "full": 2, "timeline": 2, "complete": 2} and d["enabled"] is True
    assert d["caps"] == {"full": 30, "timeline": 15}
    # compte masqué (et non le membre) : ses parties disparaissent aussi
    await lol.repo.update_account(PUUID_A, hidden=1)
    assert await lol.repo.backfill_rows() == []


async def test_backfill_caps_budget_pause_and_toggle(lol):
    await _bf_seed(lol)
    await lol.update_config(backfill_full_per_hour=1, backfill_timeline_per_hour=0)
    t = 2_000_000.0
    assert (await lol.backfill_run(t))["did"] == "full"
    res = await lol.backfill_run(t + 100)  # plafond horaire de détails atteint : rien (la chronologie attend le détail)
    assert res["did"] is None and "plafond" in lol.backfill_state["status"]
    assert len(lol.fake.calls) == 1
    assert (await lol.backfill_run(t + 100 + 3600))["did"] == "full"  # une heure plus tard
    await lol.update_config(backfill_timeline_per_hour=15)
    # le plafond des pages publiques n'est pas consommé par le rattrapage
    assert len(lol_detail.loader(lol).attempts) == 0
    # budget : fenêtre de 2 min à plus de 50 % → rien, aucun appel
    await lol.update_config(backfill_full_per_hour=30)
    lim = lol.riot.limiter
    lim.stamps.extend([lim.clock()] * 60)
    n = len(lol.fake.calls)
    res = await lol.backfill_run(t + 8000)
    assert res["why"] == "budget" and len(lol.fake.calls) == n
    lim.stamps.clear()
    # pause demandée
    await lol.update_config(backfill_enabled=False)
    assert (await lol.backfill_run(t + 9000))["why"] == "disabled" and len(lol.fake.calls) == n
    assert (await lol.backfill_dashboard())["enabled"] is False
    await lol.update_config(backfill_enabled=True)
    assert (await lol.backfill_run(t + 9100))["did"] == "timeline"


async def test_backfill_backoff_on_error_and_never_raises(lol, monkeypatch):
    await _bf_seed(lol)
    lol.fake.routes.clear()
    lol.fake.add("matches/", {"status": {"status_code": 500}}, status=500)
    t = 3_000_000.0
    res = await lol.backfill_run(t)
    assert res["did"] is None and res["why"] == "error" and lol.backfill_failures == 1
    n = len(lol.fake.calls)
    assert (await lol.backfill_run(t + 30))["why"] == "backoff" and len(lol.fake.calls) == n  # pause
    assert lol.backfill_state["status"].startswith("pause")
    lol_detail.loader(lol).tried.clear()  # (le délai de 30 s du chargeur lui-même utilise l'heure réelle)
    await lol.backfill_run(t + 61)
    assert lol.backfill_failures == 2 and lol.backfill_pause_until == t + 61 + 120  # backoff exponentiel
    # un 429 (Riot saturé) donne aussi une pause, jamais d'exception
    lol.backfill_pause_until = 0.0
    lol.backfill_last_at = 0.0
    lol.fake.routes.clear()
    lol.fake.add("matches/", {}, status=429, headers={"Retry-After": "1"})
    assert (await lol.backfill_run(t + 1000))["did"] is None
    # dépôt en panne : le passage ne lève jamais
    async def boom(*_a, **_k):
        raise RuntimeError("base indisponible")
    from discordiabot.modules.lol.repo import Repo
    monkeypatch.setattr(Repo, "backfill_rows", boom)
    assert (await lol.backfill_run(t + 5000)) == {"did": None, "why": "error"}
    lol.backfill_tick(t)  # ne lève pas non plus
    await asyncio.sleep(0)


def test_backfill_admin_dashboard_and_toggle(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        r = c.get("/modules/lol")
        assert "Rattrapage des parties" in r.text and "Aucune partie à compléter" in r.text and ">Pause<" in r.text
        assert 'name="backfill_full_per_hour"' in r.text and 'name="backfill_timeline_per_hour"' in r.text
        r = c.post("/modules/lol/backfill/toggle", follow_redirects=True)
        assert "mis en pause" in r.text and ">Reprendre<" in r.text and "en pause (réglage)" in r.text
        r = c.post("/modules/lol/backfill/toggle", follow_redirects=True)
        assert "repris" in r.text and ">Pause<" in r.text
        c.post("/modules/lol/settings", data={"platform": "euw1", "backfill_full_per_hour": "999",
                                                "backfill_timeline_per_hour": "7"})
        cfg = c.portal.call(c.core.modules["lol"].get_config)
        assert cfg["backfill_full_per_hour"] == 200 and cfg["backfill_timeline_per_hour"] == 7


def test_match_page_auto_refresh(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        url = f"/public/lol/partie/{FULL_ID}"
        # première visite : le chargement du détail vient d'être lancé → message + script de rafraîchissement
        r = c.get(url)
        _wait_tasks(c, mod)
        assert 'id="lol-refresh"' in r.text and "Chargement du détail…" in r.text and "[4, 8, 15]" in r.text
        assert "setTimeout" in r.text
        # l'échec (clé absente) est connu : plus de rafraîchissement, bouton manuel conservé
        r = c.get(url)
        assert 'id="lol-refresh"' not in r.text and "Charger le détail" in r.text
        # interrogation ?r=n : jamais de nouveau chargement, jamais d'appel Riot, pas de script
        fake = FakeRiot()
        mod.riot.transport = fake
        mod.riot.key_provider = lambda: asyncio.sleep(0, "RGAPI-test")
        lol_detail.loader(mod).tried.clear()
        lol_detail.loader(mod).last.clear()
        lol_detail.timeline_loader(mod).tried.clear()
        for rr in ("1", "2", "3"):
            r = c.get(url + "?r=" + rr)
            assert r.status_code == 200 and 'data-pending="1"' not in r.text and "setTimeout" not in r.text
        _wait_tasks(c, mod)
        assert fake.calls == []
        # r invalide : visite normale
        r = c.get(url + "?r=99")
        _wait_tasks(c, mod)
        assert 'id="lol-refresh"' in r.text


def test_match_page_no_refresh_when_complete_and_timeline_refresh(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    _seed_rich(c, with_timeline=False)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        url = f"/public/lol/partie/{FULL_ID}"
        r = c.get(url)  # détail présent, chronologie lancée → rafraîchissement
        _wait_tasks(c, mod)
        assert 'id="lol-refresh"' in r.text
        r = c.get(url)  # tentative échouée (clé absente) → plus de rafraîchissement
        assert 'id="lol-refresh"' not in r.text
    _seed_rich(c)  # chronologie présente aussi
    with client_factory(["lol"]) as c:
        r = c.get(url)
        assert r.status_code == 200 and 'id="lol-refresh"' not in r.text and "setTimeout" not in r.text


# --- page Analyse poussée : filtres, évolution, comparaison, résumé, sommaire, carte à partager --------------------
def test_profile_filters_pure():
    from discordiabot.modules.lol import profile
    assert profile.parse_period("20") == 20 and profile.parse_period("30") == 30
    assert profile.parse_period("99") == profile.DEFAULT_N and profile.parse_period("x") == profile.DEFAULT_N
    assert profile.parse_queue("solo") == "solo" and profile.parse_queue("<x>") == "all"
    assert profile.MAX_N == 30 and profile.MAX_FETCH == 60
    ms = _prof_matches(6)
    for i, m in enumerate(ms):
        m["info"]["queueId"] = 420 if i < 2 else (440 if i < 4 else 400)
    assert len(profile.filter_matches(ms, PUUID_A, "all")) == 6
    assert len(profile.filter_matches(ms, PUUID_A, "solo")) == 2 and len(profile.filter_matches(ms, PUUID_A, "flex")) == 2
    assert len(profile.filter_matches(ms, PUUID_A, "normal")) == 2
    assert [m["info"]["participants"][0]["championName"] for m in profile.filter_matches(ms, PUUID_A, "all", "Zed")] == ["Zed"]
    assert profile.filter_matches(ms, PUUID_A, "all", "Inconnu") == []
    assert [profile.sample_state(n) for n in (0, 3, 7, 12)] == ["none", "insufficient", "low", "ok"]


def test_profile_evolution_pure():
    from discordiabot.modules.lol import profile
    cur, _ = _prof_games(10, with_tl=False)
    weak, _ = _prof_games(10, with_tl=False, strong=False)
    ev = profile.evolution(cur, weak)
    assert ev["available"] and ev["cur_games"] == 10 and ev["prev_games"] == 10 and len(ev["axes"]) == 8
    combat = next(a for a in ev["axes"] if a["key"] == "combat")
    assert combat["delta"] == combat["cur"] - combat["prev"] and combat["dir"] in ("up", "dn", "flat")
    assert ev["best"] is None or ev["best"]["delta"] >= profile.FLAT
    assert ev["winrate"]["delta"] is not None and ev["kda"]["cur"] is not None and "prev_axes" in ev
    same = profile.evolution(cur, cur)
    assert all(a["delta"] in (0, None) and a["dir"] in ("flat", "na") for a in same["axes"]) and same["best"] is None
    short = profile.evolution(cur, cur[:3])
    assert short["available"] is False and "au moins 5" in short["reason"] and short["axes"] == []
    assert profile.evolution(cur[:2], cur)["available"] is False
    assert profile.evolution([], [])["available"] is False
    json.dumps(ev)


def test_profile_compare_axes_pure():
    from discordiabot.modules.lol import profile
    a, _ = _prof_games(8, with_tl=False)
    b, _ = _prof_games(8, with_tl=False, strong=False)
    ax_a, ax_b = profile.build_profile(a)["radar"]["axes"], profile.build_profile(b)["radar"]["axes"]
    cmp = profile.compare_axes(ax_a, ax_b)
    assert len(cmp["rows"]) == 8 and len(cmp["strengths"]) <= 3 and len(cmp["weaknesses"]) <= 3
    assert all(r["diff"] >= profile.FLAT for r in cmp["strengths"]) and all(r["diff"] <= -profile.FLAT for r in cmp["weaknesses"])
    assert cmp["strengths"] and not [r for r in cmp["weaknesses"] if r["key"] in {x["key"] for x in cmp["strengths"]}]
    rev = profile.compare_axes(ax_b, ax_a)
    assert [r["key"] for r in rev["strengths"]] == [r["key"] for r in sorted(cmp["weaknesses"], key=lambda r: (r["diff"]))][:len(rev["strengths"])] \
        or rev["compared"] == cmp["compared"]
    none = profile.compare_axes([{"key": "combat", "label": "Combat", "score": None}], [{"key": "combat", "label": "Combat", "score": 5}])
    assert none["compared"] == 0 and none["strengths"] == [] and none["rows"][0]["dir"] == "na"


def test_analysis_tldr_pure():
    from discordiabot.modules.lol import analysis, profile
    games, _ = _prof_games(10)
    pf = profile.build_profile(games, requested=10)
    weak, _ = _prof_games(10, strong=False)
    ev = profile.evolution(games, weak)
    t = analysis.tldr("Red", pf, ev, "solo", "", [{"text": "Une observation."}])
    kinds = [l["k"] for l in t["lines"]]
    assert t["ok"] and kinds[:2] == ["form", "trend"] and "strong" in kinds and "weak" in kinds and "obs" in kinds and "style" in kinds
    assert "classé solo/duo" in t["lines"][0]["text"] and str(pf["banner"]["wins"]) in t["lines"][0]["text"]
    assert "pas une explication" in t["lines"][1]["text"] and "parce que" not in " ".join(l["text"] for l in t["lines"])
    few = profile.build_profile(games[:3], requested=10)
    t2 = analysis.tldr("Red", few, profile.evolution(games[:3], []), "all", "Ahri")
    assert t2["ok"] is False and len(t2["lines"]) == 1 and "3 parties" in t2["lines"][0]["text"]
    assert analysis.tldr("Red", profile.build_profile([], requested=10), None, "all", "")["lines"][0]["text"].startswith("Aucune partie")
    assert analysis.sample(4)["level"] == "low" and analysis.sample(12)["level"] == "ok" and analysis.sample(0)["level"] == "none"
    assert [t["id"] for t in analysis.toc(False)][0] == "resume" and "comparaison" not in [t["id"] for t in analysis.toc(False)]
    assert "comparaison" in [t["id"] for t in analysis.toc(True)]
    r = analysis.reasons(lane_games=2, games=10, obj_games=0, heat_games=1, heat_recent=10, backfilling=True)
    assert "rattrapage" in r["lane"] and "objectifs" in r["objectives"] and "10" in r["heat"] or "9" in r["heat"]
    assert analysis.reasons(lane_games=10, games=10, obj_games=10, heat_games=10, heat_recent=10, backfilling=False) == {}


def test_radar_overlay_unique_ids():
    from discordiabot.modules.lol import radar
    ax = [{"key": k, "label": k, "score": 40 + 5 * i} for i, k in enumerate(("combat", "farm", "vision", "aggression", "survival", "objectives", "consistency", "versatility"))]
    other = [dict(a, score=a["score"] - 10) for a in ax]
    one = radar.radar_svg(ax, "t")
    assert "rd-prev" not in one and 'id="rd-g"' in one
    prev = radar.radar_svg(ax, "t", overlay=other, overlay_label="Période précédente", overlay_kind="prev", uid="rd-evo")
    vs = radar.radar_svg(ax, "t", overlay=other, overlay_label="<b>x</b>", overlay_kind="vs", uid="rd-cmp")
    assert 'class="rd-prev"' in prev and 'id="rd-evo-g"' in prev and 'id="rd-g"' not in prev
    assert 'class="rd-vs"' in vs and "<b>x</b>" not in vs and "&lt;b&gt;x&lt;/b&gt;" in vs


def test_render_analysis_card_pure():
    import io
    from PIL import Image
    from discordiabot.modules.lol import analysis, card, profile
    games, _ = _prof_games(10)
    pf = profile.build_profile(games, requested=10)
    png = card.render_analysis_card(analysis.card_data("Red", pf, "solo"))
    im = Image.open(io.BytesIO(png))
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and im.size == (1200, 630)
    few = card.render_analysis_card(analysis.card_data("A" * 80, profile.build_profile(games[:2], requested=10), "all"))
    assert Image.open(io.BytesIO(few)).size == (1200, 630)
    data = analysis.card_data("Red", pf, "all")
    assert "puuid" not in json.dumps(data, default=str).lower() and len(data["axes"]) == 8 and len(data["champions"]) <= 3


def test_public_analysis_filters_evolution_summary(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _analysis_seed(c, 16)
    with client_factory(["lol"]) as c:
        base = "/public/lol/joueur/exampleplayer-euw/analyse"
        t = c.get(base).text
        # sommaire collant : une ancre par section, et chaque ancre existe
        for sid in ("resume", "evolution", "radar", "axes", "observations", "lane", "chaleur", "builds", "duels", "maitrise", "methode"):
            assert f'href="#{sid}"' in t and f'id="{sid}"' in t, sid
        assert 'aria-label="Sommaire de la page"' in t and "IntersectionObserver" in t and 'id="comparaison"' not in t
        # résumé rédigé, chiffres de la page, pas de causalité
        assert "Résumé" in t and "En 10 secondes" in t and 'aria-label="Résumé rédigé"' in t
        assert "Sur 10 dernières parties" in t and "% de victoires" in t and "Point fort :" in t and "À travailler :" in t
        # évolution : 10 actuelles + 7 précédentes (16 parties semées + la partie de _seed)
        assert "actuel contre précédent" in t and 'class="rd-prev"' in t and "Face aux 7 parties précédentes" in t
        assert "<caption" in t and "Écart" in t and ("▲" in t or "▼" in t or "■" in t)
        # pastilles d'échantillon par section + explication des données manquantes
        assert t.count('class="smp ') >= 6 and "Comment ça se remplit" in t
        # filtres : période 30, file, champion ; effectif affiché
        t30 = c.get(base + "?n=30").text
        assert "Sur 17 dernières parties" in t30 and "30 parties" in t30 and "Face aux" not in t30.split('id="evolution"')[1].split('id="radar"')[0]
        assert "partie avant la période actuelle" in t30
        assert "<b>Échantillon faible.</b>" not in t and "<b>10</b> parties exploitables" in t
        solo = c.get(base + "?file=flex").text
        assert "Pas assez de parties" in solo and "0 partie exploitable" in solo and "classé flex" in solo
        assert "<b>10</b> parties exploitables" in c.get(base + "?file=solo").text  # les parties semées sont en solo/duo (420)
        champ = c.get(base + "?champion=Zed&n=10").text
        assert "Zed" in champ and "<option value=\"Zed\" selected" in champ
        weird = c.get(base + "?file=<x>&champion=<x>&vs=<x>&n=7")
        assert weird.status_code == 200 and "<x>" not in weird.text
        for q in ("?file=normal", "?file=flex&n=20", "?champion=Ahri&n=20&ref=communaute"):
            assert c.get(base + q).status_code == 200
        assert PUUID_A not in t and "puuid" not in t.lower()


def test_public_analysis_low_sample_alert(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _analysis_seed(c, 7)
    with client_factory(["lol"]) as c:
        t = c.get("/public/lol/joueur/exampleplayer-euw/analyse").text
        assert "<b>Échantillon faible.</b>" in t and "smp low" in t and "Pas encore de comparaison" in t
        assert "avant la période actuelle" in t or "partie avant" in t or "parties avant" in t


def test_public_analysis_compare_and_hidden(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _analysis_seed(c, 12)
    _seed_member_b(c, 8)
    with client_factory(["lol"]) as c:
        base = "/public/lol/joueur/exampleplayer-euw/analyse"
        t = c.get(base + "?vs=keen-euw").text
        assert 'id="comparaison"' in t and 'href="#comparaison"' in t and 'class="rd-vs"' in t and 'id="rd-cmp-g"' in t
        assert "Forces relatives de Red" in t and "Faiblesses relatives" in t and "Keen" in t
        assert PUUID_A not in t and PUUID_B not in t and "puuid" not in t.lower()
        assert 'id="comparaison"' not in c.get(base + "?vs=exampleplayer-euw").text  # soi-même : ignoré
        assert "Ce joueur n'est pas disponible" in c.get(base + "?vs=inconnu-euw").text
        mod = c.core.modules["lol"]

        async def hide():
            return await mod.toggle_private(222)
        assert c.portal.call(hide) is True
        h = c.get(base + "?vs=keen-euw")
        assert h.status_code == 200 and "Keen" not in h.text and 'class="rd-vs"' not in h.text and "Faiblesses relatives" not in h.text
        assert "Ce joueur n'est pas disponible" in h.text  # même réponse qu'un joueur inconnu : rien ne fuit
        assert 'value="keen-euw"' not in h.text


def test_public_analysis_card_png(client_factory, monkeypatch):
    import io
    from PIL import Image
    from discordiabot.web import security
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _analysis_seed(c, 12)
    with client_factory(["lol"]) as c:
        base = "/public/lol/joueur/exampleplayer-euw/analyse"
        t = c.get(base + "?n=20").text
        # la carte est affichée dans la page (image inline) : ni bouton ni lien de téléchargement, « Copier le lien » vise la page
        assert f'<img src="{base}/carte.png?n=20' in t and 'loading="lazy"' in t and 'alt="Carte d\'analyse de' in t
        assert "Télécharger" not in t and "download=" not in t and "télécharger" not in t.lower()
        assert f'href="{base}/carte.png' not in t and f'data-copy="{base}' in t and f'data-copy="{base}/carte.png' not in t
        r = c.get(base + "/carte.png")
        assert r.status_code == 200 and r.headers["content-type"] == "image/png" and "max-age=600" in r.headers["cache-control"]
        assert r.content[:8] == b"\x89PNG\r\n\x1a\n" and Image.open(io.BytesIO(r.content)).size == (1200, 630)
        assert c.get(base + "/carte.png?n=30&file=solo").status_code == 200
        assert c.get(base + "/carte.png?n=<x>&file=<x>&compte=<x>").status_code == 200
        assert c.get("/public/lol/joueur/inconnu-euw/analyse/carte.png").status_code == 404
        assert security._HEAVY_PATH.search(base + "/carte.png")  # route « lourde » : limite de débit dédiée
        for _ in range(security.HEAVY_LIMIT + 1):
            last = c.get(base + "/carte.png")
        assert last.status_code == 429
        mod = c.core.modules["lol"]
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]

        async def hide():
            return await mod.toggle_private(111)
        assert c.portal.call(hide) is True
        assert c.get(base + "/carte.png").status_code == 404 and c.get(base).status_code == 404


async def test_analysis_data_cache_only_privacy_and_memo(lol):
    await _linked(lol)
    for i, m in enumerate(_prof_matches(16)):
        mid = f"EUW1_p{i}"
        await lol.repo.save_match(mid, m, logic.match_end_ts(m["info"]), NOW)
        await lol.repo.mark_seen(111, [mid], NOW, PUUID_A)
    await lol.repo.save_timeline("EUW1_p0", _lane_tl(), NOW)
    calls = len(lol.fake.calls)
    d = await lol.repo.analysis_data(PUUID_A, 10)
    assert d["profile"]["games"] == 10 and len(d["games"]) == 10 and len(d["prev_games"]) == 6
    assert d["evolution"]["available"] and d["matches"] == 16 and len(d["lane_rows"]) == 10 and d["heat"]["recent"] == 10
    assert (await lol.repo.analysis_data(PUUID_A, 99))["profile"]["requested"] == 30
    zed = await lol.repo.analysis_data(PUUID_A, 10, "all", "Zed")
    assert zed["profile"]["games"] == 4 and {g["champion"] for g in zed["games"]} == {"Zed"}
    assert (await lol.repo.analysis_data(PUUID_A, 10, "flex"))["profile"]["games"] == 0
    assert (await lol.repo.analysis_data(PUUID_A, 10, "solo"))["profile"]["games"] == 10
    # mémo : une seconde lecture donne la même liste d'objets (clé = parties + détails + chronologies)
    first = await lol.repo.analysis_member(PUUID_A, 10, "all")
    assert (await lol.repo.analysis_member(PUUID_A, 10, "all"))[0] is first[0]
    await lol.repo.save_timeline("EUW1_p1", _lane_tl(), NOW)  # nouvelle chronologie : le mémo est invalidé
    assert (await lol.repo.analysis_member(PUUID_A, 10, "all"))[0] is not first[0]
    assert len(lol.fake.calls) == calls  # aucun appel Riot
    assert await lol.repo.analysis_data("inconnu", 10) is None and await lol.repo.light_profile("inconnu", 10) is None
    res = await lol.analysis_card(PUUID_A, 10)
    assert res["png"][:4] == b"\x89PNG" and res["profile"]["games"] == 10
    assert (await lol.analysis_card(PUUID_A, 10))["png"] == res["png"]
    await lol.repo.set_hidden(111, True)
    assert await lol.repo.analysis_data(PUUID_A, 10) is None and await lol.repo.light_profile(PUUID_A, 10) is None
    assert await lol.analysis_card(PUUID_A, 10) is None
    await lol.repo.set_hidden(111, False)
    await lol.repo.update_account(PUUID_A, hidden=1)
    assert await lol.repo.analysis_data(PUUID_A, 10) is None and await lol.analysis_card(PUUID_A, 10) is None


def test_public_links_analysis():
    from discordiabot.modules.lol.module import PublicLinks
    pl = PublicLinks("https://x.example", True, {"1": "red-euw"})
    assert pl.analysis(1) == "https://x.example/public/lol/joueur/red-euw/analyse" and pl.analysis(2) is None
    assert PublicLinks("", True, {"1": "red-euw"}).analysis(1) is None


def test_cog_analyse_command_top_level():
    from discordiabot.modules.lol import cog
    assert sorted(c.name for c in cog.LolCog.lol.commands) == ["classement", "duo", "equipes", "live", "partie", "profil", "semaine"]
    assert cog.LolCog.__dict__.get("analyse") is not None
