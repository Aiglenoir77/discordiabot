"""Tests LoL : ligue interne, progression, paris en Pièces, duo, fil."""
from __future__ import annotations

from lol_support import *  # noqa: F401,F403

def test_elo_known_cases_and_symmetry():
    assert elo.expected(1000, 1000) == 0.5
    assert round(elo.expected(1200, 1000), 4) == 0.7597
    blue = [(f"b{i}", 1000, 10) for i in range(5)]
    red = [(f"r{i}", 1000, 10) for i in range(5)]
    d = elo.match_deltas(blue, red, "blue")
    assert d["b0"] == 16 and d["r0"] == -16
    assert sum(d.values()) == 0  # somme nulle à K égal
    d2 = elo.match_deltas(blue, red, "red")
    assert d2["b0"] == -16 and d2["r3"] == 16
    # favori qui gagne : peu de points ; outsider qui gagne : beaucoup
    fav = elo.match_deltas([("a", 1200, 10)], [("b", 1000, 10)], "blue")
    upset = elo.match_deltas([("a", 1200, 10)], [("b", 1000, 10)], "red")
    assert fav["a"] == 7.69 and upset["b"] == 24.31 and fav["a"] + upset["b"] == 32
    # écart moyen des équipes, pas individuel
    mixed = elo.match_deltas([("a", 1400, 10), ("b", 600, 10)], [("c", 1000, 10), ("d", 1000, 10)], "blue")
    assert mixed["a"] == mixed["b"] == 16
    with pytest.raises(ValueError):
        elo.match_deltas(blue, red, "vert")


def test_elo_variable_k():
    assert elo.k_factor(0) == 48 and elo.k_factor(4) == 48 and elo.k_factor(5) == 32
    assert elo.k_factor(2, k=20, k_new=40, provisional=3) == 40 and elo.k_factor(3, 20, 40, 3) == 20
    d = elo.match_deltas([("new", 1000, 0)], [("old", 1000, 9)], "blue")
    assert d == {"new": 24.0, "old": -16.0}
    res = elo.replay([{"id": i, "blue": ["a"], "red": ["b"], "winner": "blue"} for i in range(6)], {}, {}, {})
    assert res["per_match"][0]["a"][2] == 24.0 and res["games"]["a"] == 6
    assert res["per_match"][5]["a"][2] < 16  # K normal après 5 parties
    assert res["stats"]["a"] == {"games": 6, "wins": 6, "losses": 0}


def test_elo_helpers():
    assert elo.initial_rating(2000, "fixed", 1200) == 1000
    assert elo.initial_rating(1600, "rank", 1200) == 1100
    assert elo.initial_rating(3500, "rank", 1200) == 1300 and elo.initial_rating(None, "rank", 1200) == 1000
    assert elo.soft_reset(1200) == 1100 and elo.soft_reset(800, 0) == 1000 and elo.soft_reset(1300, 1) == 1300
    assert elo.season_label("2026-12") == "décembre 2026"
    assert elo.balance_value(1200, 1100) == 1600 and elo.balance_value(100, 900) == 0
    rows = elo.standings({"a": 1010, "b": 1030}, {"a": {"games": 2, "wins": 1, "losses": 1},
                                                  "b": {"games": 1, "wins": 1, "losses": 0}})
    assert [r["user_id"] for r in rows] == ["b", "a"] and rows[0]["rank"] == 1 and rows[1]["winrate"] == 50


def test_detect_winner():
    players = [participant("pa", 1, "A", 100, False, 1, 1, 1), participant("pb", 2, "B", 100, False, 1, 1, 1),
               participant("pc", 3, "C", 200, True, 1, 1, 1)]
    m = match(queue=0, players=players)
    assert elo.detect_winner(m, ["pa", "pb"], ["pc"]) == "red"
    assert elo.detect_winner(m, ["pc"], ["pa"]) == "blue"
    assert elo.detect_winner(m, ["pa", "pc"], ["pb"]) is None  # joueurs de part et d'autre
    assert elo.detect_winner(m, ["pa"], ["zz"]) is None  # joueur absent
    assert elo.detect_winner(match(queue=420, players=players), ["pa"], ["pc"]) is None


async def test_league_record_cancel_recalc(lol):
    m1 = await lol.create_custom_match(TEAM_B, TEAM_R, 1, now=NOW)
    m2 = await lol.create_custom_match(TEAM_B, TEAM_R, 1, now=NOW)
    done = await lol.record_result(m1, "blue", by="1", source="bouton", now=NOW)
    assert done["status"] == "done" and done["season"] == "2025-12"
    assert done["blue"][0]["delta"] == 24 and done["red"][0]["rating_after"] == 976
    with pytest.raises(LeagueError):
        await lol.record_result(m1, "red")
    await lol.record_result(m2, "blue", now=NOW + 60)
    rows = await lol.league_standings("2025-12")
    assert rows[0]["wins"] == 2 and rows[0]["name"] in ("Alpha", "Bravo") and rows[-1]["losses"] == 2
    second = (await lol.custom_match(m2))["blue"][0]
    assert second["rating_before"] == 1024 and second["delta"] < 24
    # annulation du premier : recalcul, le second repart de 1000
    await lol.cancel_result(m1, by="modo")
    second = (await lol.custom_match(m2))["blue"][0]
    assert second["rating_before"] == 1000 and second["delta"] == 24
    assert (await lol.custom_match(m1))["blue"][0]["delta"] is None
    with pytest.raises(LeagueError):
        await lol.cancel_result(m1)
    rows = await lol.league_standings("2025-12")
    assert rows[0]["games"] == 1 and rows[0]["rating"] == 1024
    # annulation d'une partie en attente
    m3 = await lol.create_custom_match(TEAM_B, TEAM_R, 1, now=NOW)
    assert (await lol.record_result(m3, "cancel"))["status"] == "void"
    assert not await lol.pending_matches()


async def test_league_rank_start_and_permissions(lol):
    setup_account(lol.fake, tier="PLATINUM", rank="IV", lp=0)
    await lol.link(1, "Exampleplayer#EUW")
    await lol.update_config(league_start="rank")
    mid = await lol.create_custom_match([("1", "A")], [("3", "C")], 1, now=NOW)
    m = await lol.record_result(mid, "red", now=NOW)
    assert m["blue"][0]["rating_before"] == 1100  # Platine IV = 1600 → 1000 + 400/4
    owner = SimpleNamespace(id=1, guild_permissions=SimpleNamespace(manage_messages=False, moderate_members=False,
                                                                    manage_guild=False, administrator=False))
    other = SimpleNamespace(id=9, guild_permissions=owner.guild_permissions)
    modo = SimpleNamespace(id=9, guild_permissions=SimpleNamespace(manage_messages=True, moderate_members=False,
                                                                   manage_guild=False, administrator=False))
    assert lol.can_manage(owner, "1") and not lol.can_manage(other, "1") and lol.can_manage(modo, "1")


async def test_league_auto_detect(lol):
    setup_account(lol.fake)
    await lol.link(1, "Exampleplayer#EUW")
    setup_account(lol.fake, puuid=PUUID_B, name="Bravo")
    await lol.link(3, "Bravo#EUW")
    mid = await lol.create_custom_match([("1", "A"), ("2", "B")], [("3", "C"), ("4", "D")], 1, now=NOW - 7200)
    players = [participant(PUUID_A, 1, "A", 200, True, 1, 1, 1), participant(PUUID_B, 2, "B", 100, False, 1, 1, 1)]
    assert await lol.league_auto_detect(match(queue=420, players=players), NOW) is None
    done = await lol.league_auto_detect(match(mid="EUW1_cust", queue=0, players=players), NOW)
    assert done["id"] == mid and done["winner"] == "blue" and done["source"] == "auto"
    assert done["riot_match_id"] == "EUW1_cust" and lol.channel_out.sent  # résultat annoncé
    assert lol.fake.calls == [c for c in lol.fake.calls if "match" not in c]  # aucun appel Riot en plus


async def test_league_season_close(lol, monkeypatch):
    role = FakeRole(77)
    old_champ = FakeMember(9, [role])
    role.members.append(old_champ)
    members = {1: FakeMember(1), 2: FakeMember(2), 9: old_champ}
    guild = SimpleNamespace(get_role=lambda i: role if i == 77 else None, get_member=lambda i: members.get(i))
    monkeypatch.setattr(lol.core, "guild", lambda: guild)
    await lol.update_config(league_season="2025-11", league_champion_role="77", league_champion_user="9")
    mid = await lol.create_custom_match([("1", "Alpha")], [("2", "Bravo")], 1, now=NOV)
    await lol.record_result(mid, "blue", now=NOV)
    assert not await lol.league_tick(NOV)  # même mois : rien
    assert await lol.league_tick(NOW)
    assert not await lol.league_tick(NOW + 60)  # une seule clôture
    cfg = await lol.get_config()
    assert cfg["league_season"] == "2025-12" and cfg["league_champion_user"] == "1"
    seasons = await lol.seasons()
    assert seasons[0]["season"] == "2025-11" and seasons[0]["champion_id"] == "1"
    assert seasons[0]["standings"][0]["name"] == "Alpha" and seasons[0]["label"] == "novembre 2025"
    assert role in members[1].roles and role not in old_champ.roles
    assert lol.channel_out.sent and "terminée" in lol.channel_out.sent[-1].title
    # réinitialisation douce : 1024 → 1012, 976 → 988
    rating, career = await lol.player_elo(1)
    assert rating == 1012 and career == 1
    assert await lol.league_standings() == []
    # K normal après les parties de la saison passée comptées
    mid = await lol.create_custom_match([("1", "Alpha")], [("2", "Bravo")], 1, now=NOW)
    m = await lol.record_result(mid, "blue", now=NOW)
    assert m["blue"][0]["rating_before"] == 1012


async def test_league_first_tick_sets_season(lol):
    assert not await lol.league_tick(NOW)
    assert (await lol.get_config())["league_season"] == "2025-12" and await lol.seasons() == []


async def test_balancer_with_league_elo(lol):
    for i in range(3):
        mid = await lol.create_custom_match([("1", "A")], [("2", "B")], 1, now=NOW)
        await lol.record_result(mid, "blue", now=NOW + i)
    players = await lol.team_players([("1", "A"), ("2", "B"), ("3", "C")])
    by = {p["id"]: p for p in players}
    rating, games = await lol.player_elo(1)
    assert games == 3 and by["1"]["value"] == elo.balance_value(1200, rating) > 1200
    assert by["2"]["value"] < 1200 and "Elo" in by["1"]["label"]
    assert by["3"]["value"] == 1200 and "elo" not in by["3"]  # moins de 3 matchs internes
    await lol.update_config(league_balance=False)
    assert all(p["value"] == 1200 for p in await lol.team_players([("1", "A"), ("2", "B")]))
    await lol.update_config(league_balance=True, league_min_games=5)
    assert all(p["value"] == 1200 for p in await lol.team_players([("1", "A"), ("2", "B")]))


def test_league_view_items():
    from discordiabot.modules.lol.views import LeagueResultButton, team_pairs
    b = LeagueResultButton(42)
    assert b.item.custom_id == "rbot:lolcm:42" and b.item.label == "Enregistrer le résultat"
    sol = {"blue": [{"id": "1", "name": "A"}, {"id": "x:Bob", "name": "Bob"}], "red": [{"id": "2", "name": "B"}]}
    assert team_pairs(sol) == ([("1", "A")], [("2", "B")])
    e = embeds.league_result({"id": 3, "winner": "red", "blue": [{"user_id": "1", "rating_after": 984, "delta": -16}],
                              "red": [{"user_id": "2", "rating_after": 1016, "delta": 16}]})
    assert "équipe rouge" in e.description and "+16" in e.fields[1].value


def test_league_pages(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]

        async def seed():
            await mod.core.db.connect()
            ids = [await mod.create_custom_match([("1", "Alpha")], [("2", "Bravo")], 1) for _ in range(2)]
            await mod.core.db.close()
            return ids
        r = c.get("/modules/lol")
        assert "Ligue interne" in r.text and "Aucun match de ligue cette saison" in r.text
        r = c.get("/public/lol/ligue")
        assert r.status_code == 200 and "Ligue interne <em>" in r.text and 'aria-current="page"' in r.text
        assert "/public/lol/ligue" in c.get("/public/lol").text
    ids = asyncio.run(seed())
    with client_factory(["lol"]) as c:
        r = c.get("/modules/lol")
        assert "Bleue gagnante" in r.text and "Alpha" in r.text
        r = c.post(f"/modules/lol/league/{ids[0]}/result", data={"winner": "red"}, follow_redirects=True)
        assert "enregistré" in r.text and "Annuler le match" in r.text
        r = c.post(f"/modules/lol/league/{ids[0]}/result", data={"winner": "red"}, follow_redirects=True)
        assert "déjà enregistré" in r.text
        r = c.post(f"/modules/lol/league/{ids[1]}/result", data={"winner": "cancel"}, follow_redirects=True)
        assert "Partie annulée" in r.text
        pub = c.get("/public/lol/ligue").text
        assert "Bravo" in pub and "+24" in pub and "rbot" not in pub
        r = c.post(f"/modules/lol/league/{ids[0]}/cancel", follow_redirects=True)
        assert "classement recalculé" in r.text
        r = c.post("/modules/lol/league/settings", data={"league_enabled": "on", "league_k": "20",
                                                          "league_reset_factor": "0,3", "league_start": "rank"},
                   follow_redirects=True)
        assert "Réglages de la ligue enregistrés" in r.text
        cfg = asyncio.run(_cfg(c, mod))
        assert cfg["league_k"] == 20 and cfg["league_reset_factor"] == 0.3 and not cfg["league_balance"]
        assert cfg["league_start"] == "rank"


def test_rank_value():
    assert progress.rank_value("IRON", "IV", 0) == 0
    assert progress.rank_value("GOLD", "II", 57) == 3 * 400 + 2 * 100 + 57
    assert progress.rank_value("MASTER", None, 250) == 7 * 400 + 250
    assert progress.rank_value(None) is None


async def test_rank_history_one_point_per_day(lol):
    f = logic.rank_fields(entries("GOLD", "II", 10))
    await lol.record_rank_history(111, f, now=NOW)
    await lol.record_rank_history(111, logic.rank_fields(entries("GOLD", "II", 40)), now=NOW + 60)
    await lol.record_rank_history(111, logic.rank_fields(entries("GOLD", "I", 5)), now=NOW + 86400)
    rows = await lol.repo.rank_history(111)
    solo = [r for r in rows if r["queue"] == "solo"]
    assert len(solo) == 2 and solo[0]["lp"] == 40  # le dernier de la journée l'emporte
    assert {r["queue"] for r in rows} == {"solo", "flex"}


def test_rank_curve_svg_and_progressions():
    import xml.etree.ElementTree as ET
    pts = [{"date": "2026-11-20", "tier": "SILVER", "division": "I", "lp": 80, "queue": "solo", "user_id": "1"},
           {"date": "2026-11-27", "tier": "GOLD", "division": "IV", "lp": 20, "queue": "solo", "user_id": "1"},
           {"date": "2026-12-01", "tier": "GOLD", "division": "III", "lp": 50, "queue": "solo", "user_id": "1"}]
    svg = progress.rank_curve_svg(pts)
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg") and "Or" in svg and "Argent" in svg and "polyline" in svg
    assert not any(c in svg.lower() for c in ("purple", "violet", "#e07ad6", "#8b5cf6"))
    assert progress.rank_curve_svg([]) == ""
    ET.fromstring(progress.rank_curve_svg(pts[:1]))
    climbs = progress.progressions(pts, "2026-12-01")
    assert climbs[0]["gain"] == progress.point_value(pts[2]) - progress.point_value(pts[0])


def test_badge_families_and_tiers():
    ev = progress.evaluate(progress.badge_stats(_games(10), {"penta": 3, "quadra": 1, "perfect": 1, "godlike": 1},
                                                []))
    assert ev["pentakiller"] == ["bronze", "argent"] and ev["quadra"] == ["bronze"]
    assert ev["perfect"] and ev["godlike"] and ev["unstoppable"] == [""]
    # assiduité + maîtrise
    ev = progress.evaluate(progress.badge_stats(_games(100, win=lambda i: i % 2 == 0), {}, []))
    assert ev["regular"] == ["bronze", "argent"] and ev["main"] == ["bronze", "argent", "or"]
    assert "unstoppable" not in ev
    # progression
    hist = [{"date": "2026-11-01", "queue": "solo", "tier": "SILVER", "division": "I", "lp": 50},
            {"date": "2026-11-05", "queue": "solo", "tier": "PLATINUM", "division": "IV", "lp": 0}]
    ev = progress.evaluate(progress.badge_stats([], {}, hist, "PLATINUM"))
    assert {"first_promo", "reach_gold", "reach_plat", "rocket"} <= set(ev) and "reach_diamond" not in ev
    # ligue interne
    ev = progress.evaluate(progress.badge_stats([], {}, [], None, {"league_titles": 1, "league_wins": 10,
                                                                   "league_games": 30}))
    assert ev["league_champion"] == ["bronze"] and ev["league_wins"] == ["bronze"]
    assert ev["league_games"] == ["bronze", "argent"]
    # fun : 5 défaites puis une victoire
    ev = progress.evaluate(progress.badge_stats(_games(6, win=lambda i: i == 5, k=0), {}, []))
    assert "survivor" in ev and "pacifist" in ev
    assert len(progress.CATALOG) >= 25 and len(progress.BY_KEY) == len(progress.CATALOG)


async def test_badges_award_dedup_and_announce(lol):
    await lol.repo.upsert(111, puuid=PUUID_A, game_name="Red", tag_line="EUW", platform="euw1", linked_at=NOW,
                          notify=1, display_name="Red")
    await lol.repo.add_feat(111, "M1", "penta", NOW)
    first = await lol.award_badges(111, now=NOW)
    assert ("pentakiller", "bronze") in first and lol.channel_out.sent == []  # rattrapage silencieux
    assert await lol.award_badges(111, now=NOW) == []  # anti-doublon
    await lol.repo.add_feat(111, "M2", "quadra", NOW)
    assert await lol.award_badges(111, now=NOW) == [("quadra", "bronze")]
    assert len(lol.channel_out.sent) == 1 and "Quadra" in lol.channel_out.sent[0].description
    await lol.update_config(badges_announce=False)
    await lol.repo.add_feat(111, "M3", "perfect", NOW)
    assert await lol.award_badges(111, now=NOW) and len(lol.channel_out.sent) == 1
    owned = await lol.owned_badges(111)
    assert owned["pentakiller"] == "bronze" and "_init" not in owned


def test_web_badges_and_curve(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed(c)

    async def more():
        await c.core.db.connect()
        mod = c.core.modules["lol"]
        today = mod.today()
        from datetime import date, timedelta
        d0 = (date.fromisoformat(today) - timedelta(days=3)).isoformat()
        await mod.repo.add_rank_point(111, d0, {"queue": "solo", "tier": "DIAMOND", "division": "III", "lp": 10})
        await mod.repo.add_rank_point(111, today, {"queue": "solo", "tier": "DIAMOND", "division": "II", "lp": 40})
        await mod.repo.add_badge(111, "pentakiller", "or", NOW)
        await c.core.db.close()
    asyncio.run(more())
    with client_factory(["lol"]) as c:
        home = c.get("/public/lol").text
        assert "Plus grosses progressions" in home and "+130" in home
        r = c.get("/public/lol/badges")
        assert r.status_code == 200 and "Pentakiller" in r.text and "Red" in r.text and "111" not in r.text
        r = c.get("/public/lol/joueur/exampleplayer-euw")
        assert r.status_code == 200 and "<svg" in r.text and "Progression de la saison" in r.text
        assert "Verrouillé" in r.text and "Pentakiller" in r.text


async def test_bets_disabled_without_economy(lol):
    await lol.update_config(bets_enabled=True)
    assert not await lol.bets_active()
    lol.core.modules["economy"] = FakeEconomy(lol.core.db, enabled=False)
    assert not await lol.bets_active()


async def test_bets_open_buttons_and_rules(lol):
    eco, sent = await _bets_setup(lol)
    row = await lol.repo.get(111)
    assert await lol.announce_live(row, _game10(), await lol.get_config(), NOW)
    ids = [c.custom_id for c in sent[0].view.children if c.custom_id]  # + bouton-lien « Voir la fiche »
    assert ids == ["rbot:lolbet:w:euw1_7123456789", "rbot:lolbet:l:euw1_7123456789"]
    key = "live:euw1_7123456789"
    with pytest.raises(BetError, match="joues"):
        await lol.place_bet(111, key, "w", 50, now=NOW)  # joueur de la partie
    with pytest.raises(BetError, match="entre 10 et 500"):
        await lol.place_bet(500, key, "w", 501, now=NOW)
    with pytest.raises(BetError, match="entre"):
        await lol.place_bet(500, key, "w", 5, now=NOW)
    with pytest.raises(BetError, match="Solde"):
        await lol.place_bet(999, key, "w", 50, now=NOW)
    assert (await lol.place_bet(500, key, "w", 100, now=NOW + 10))["odds"] == 1.9
    with pytest.raises(BetError, match="déjà"):
        await lol.place_bet(500, key, "l", 100, now=NOW + 20)
    assert eco.repo.bal["500"] == 900  # une seule mise débitée
    with pytest.raises(BetError, match="fermés"):
        await lol.place_bet(501, key, "l", 100, now=NOW + 5 * 60 + 1)  # fenêtre de 5 min dépassée


async def test_bet_atomic_insert_failure_keeps_balance(lol):
    eco, _ = await _bets_setup(lol)
    await lol.announce_live(await lol.repo.get(111), _game10(), await lol.get_config(), NOW)
    key = "live:euw1_7123456789"
    # pari déjà en base (course) : l'INSERT échoue → débit annulé
    await lol.core.db.execute("INSERT INTO lol_bets(game_key, user_id, side, amount, odds, placed_at) "
                              "VALUES (?, '501', 'w', 10, 1.9, 0)", (key,))
    orig = lol.core.db.fetchone

    async def no_precheck(sql, params=()):
        return None if "FROM lol_bets WHERE" in sql else await orig(sql, params)

    lol.core.db.fetchone = no_precheck
    with pytest.raises(BetError, match="déjà"):
        await lol.place_bet(501, key, "w", 100, now=NOW)
    assert eco.repo.bal["501"] == 1000


async def test_bets_paid_at_finish_and_recap(lol):
    eco, sent = await _bets_setup(lol)
    await lol.announce_live(await lol.repo.get(111), _game10(), await lol.get_config(), NOW)
    key = "live:euw1_7123456789"
    await lol.place_bet(500, key, "w", 100, now=NOW)
    await lol.place_bet(501, key, "l", 200, now=NOW)
    assert await lol.finish_live(_end(win=True))
    assert eco.repo.bal["500"] == 900 + 190 and eco.repo.bal["501"] == 800
    field = sent[0].embeds[0].fields[-1]
    assert field.name == "💰 Paris" and "<@500> +190 RC" in field.value and "1 pari perdu" in field.value
    assert await lol.settle_bets(key, "w") == []  # jamais payé deux fois
    assert eco.repo.bal["500"] == 1090


async def test_bets_refund_on_remake_and_timeout(lol):
    eco, _ = await _bets_setup(lol)
    await lol.announce_live(await lol.repo.get(111), _game10(), await lol.get_config(), NOW)
    await lol.place_bet(500, "live:euw1_7123456789", "w", 100, now=NOW)
    assert await lol.finish_live(_end(remake=True))
    assert eco.repo.bal["500"] == 1000
    # partie jamais résolue
    await lol.announce_live(await lol.repo.get(111), _game10(gid=42), await lol.get_config(), NOW)
    await lol.place_bet(501, "live:euw1_42", "l", 50, now=NOW)
    assert await lol.bets_sweep(NOW + 3600) == 0
    assert await lol.bets_sweep(NOW + 2 * 3600 + 1) == 1
    assert eco.repo.bal["501"] == 1000
    assert (await lol.bet_game("live:euw1_42"))["status"] == "settled"


def test_rank_odds():
    assert lolbets.rank_odds(None, 1000, 1.9) == (1.9, 1.9)
    w, lo = lolbets.rank_odds(1200, 1200, 1.9)
    assert w == lo == 1.9
    w, lo = lolbets.rank_odds(2000, 1200, 1.9)  # membres bien mieux classés : victoire peu payée
    assert w < 1.9 < lo


# --- lot C : recherche de duo --------------------------------------------------------------------------
def test_duo_compatibility():
    me = {"solo_tier": "GOLD"}
    assert lolduo.duo_compatible(me, "BOTTOM", {"solo_tier": "PLATINUM", "roles_pref": "UTILITY"}, "solo")
    assert not lolduo.duo_compatible(me, "BOTTOM", {"solo_tier": "EMERALD", "roles_pref": "UTILITY"}, "solo")
    assert not lolduo.duo_compatible(me, "BOTTOM", {"solo_tier": "GOLD", "roles_pref": "BOTTOM"}, "solo")
    assert not lolduo.duo_compatible(me, "BOTTOM", {"solo_tier": "GOLD", "roles_pref": ""}, "solo")
    assert lolduo.duo_compatible({}, "BOTTOM", {"solo_tier": None, "roles_pref": "TOP"}, "normal")


async def test_duo_request_suggestions_accept_expire(lol):
    await _duo_members(lol)
    await lol.set_duo_notify(222, True)
    req, sugg, ping = await lol.create_duo(111, "BOTTOM", "ce soir", "solo", now=NOW)
    assert [r["user_id"] for r in sugg] == ["222"] and ping == {"222"}
    assert "<@222>" in lol.duo_text(req, sugg, ping)
    await lol.set_duo_notify(222, False)
    _, sugg, ping = await lol.create_duo(111, "BOTTOM", now=NOW)
    assert ping == set() and "Bob" in lol.duo_text(req, sugg, ping) and "<@222>" not in lol.duo_text(req, sugg, ping)
    with pytest.raises(DuoError, match="propre"):
        await lol.accept_duo(req["id"], 111, now=NOW)
    acc = await lol.accept_duo(req["id"], 222, now=NOW + 60)
    assert acc["status"] == "accepted" and acc["partner_id"] == "222"
    with pytest.raises(DuoError, match="plus disponible"):
        await lol.accept_duo(req["id"], 333, now=NOW + 61)
    # expiration après 2 h
    req2, _, _ = await lol.create_duo(111, "TOP", queue="normal", now=NOW)
    with pytest.raises(DuoError, match="plus disponible"):
        await lol.accept_duo(req2["id"], 222, now=NOW + 2 * 3600 + 1)
    assert await lol.duo_sweep(NOW + 2 * 3600 + 1) == 2  # les deux demandes encore ouvertes
    assert (await lol.duo_request(req2["id"]))["status"] == "expired"


async def test_duo_voice_created_and_deleted_when_empty(lol):
    await _duo_members(lol)
    req, _, _ = await lol.create_duo(111, "BOTTOM", now=NOW)

    class VC:
        def __init__(self, cid, name):
            self.id, self.name, self.members, self.deleted = cid, name, [], False

        async def delete(self, reason=None):
            self.deleted = True

    class Guild:
        categories = [SimpleNamespace(id=1, name="Textes"), SimpleNamespace(id=2, name="──[ SALONS VOCAUX ]──")]
        created = []

        def get_member(self, uid):
            return SimpleNamespace(display_name={111: "Red", 222: "Bob"}.get(uid, "?"))

        async def create_voice_channel(self, name, category=None, **kw):
            self.created.append((name, category.id))
            return VC(900, name)

    g = Guild()
    with pytest.raises(DuoError, match="pas encore"):
        await lol.create_duo_voice(req["id"], 111, g, now=NOW)
    await lol.accept_duo(req["id"], 222, now=NOW)
    with pytest.raises(DuoError, match="deux joueurs"):
        await lol.create_duo_voice(req["id"], 333, g, now=NOW)
    vc = await lol.create_duo_voice(req["id"], 222, g, now=NOW)
    assert g.created == [("🎮 Duo Red & Bob", 2)]
    with pytest.raises(DuoError, match="existe"):
        await lol.create_duo_voice(req["id"], 111, g, now=NOW)
    vc.members = [object()]
    assert not await lol.duo_voice_check(vc)
    vc.members = []
    assert await lol.duo_voice_check(vc) and vc.deleted
    other = VC(901, "autre")  # salon non créé par le bot : jamais supprimé
    assert not await lol.duo_voice_check(other) and not other.deleted


def test_public_feed_match_detail(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        home = c.get("/public/lol").text
        assert "Dernières parties de la communauté" in home and f"/public/lol/partie/{FULL_ID}" in home
        assert "111" not in home and PUUID_A not in home
        # clé absente : version réduite sans erreur, bouton de chargement
        r = c.get(f"/public/lol/partie/{FULL_ID}")
        _wait_tasks(c, mod)
        assert r.status_code == 200 and "Charger le détail" in r.text and "Équipe bleue" in r.text and "Équipe rouge" in r.text
        assert "Objectifs" not in r.text and PUUID_A not in r.text and "111" not in r.text and "other-1" not in r.text
        assert "Inconnu#EUW" in r.text and "Joueur#EUW" in r.text
        assert 'href="/public/lol/joueur/exampleplayer-euw"' in r.text
        assert r.text.count("/public/lol/joueur/") == 1  # joueurs hors communauté sans lien
        # inconnue / mal formée
        for bad in ("EUW1_999", "..%2Fx", "EUW1_1; DROP", "x"):
            assert c.get(f"/public/lol/partie/{bad}").status_code == 404
        assert c.post("/public/lol/partie/EUW1_999/charger").status_code == 404
        # clé fournie : chargement via Riot simulé, une seule fois
        fake = FakeRiot()
        fake.add("/matches/" + FULL_ID, _full_raw())
        mod.riot.transport = fake
        mod.riot.key_provider = lambda: asyncio.sleep(0, "RGAPI-test")
        mod.riot.key_state = "unknown"
        ld = lol_detail.loader(mod)
        ld.tried.clear()
        r = c.post(f"/public/lol/partie/{FULL_ID}/charger", follow_redirects=True)
        assert r.status_code == 200 and "Objectifs" in r.text and "Charger le détail" not in r.text
        assert "Première tour" in r.text and "Barons" in r.text and "Hérauts" in r.text
        n = len(fake.calls)
        assert n == 1
        c.get(f"/public/lol/partie/{FULL_ID}")
        c.post(f"/public/lol/partie/{FULL_ID}/charger")
        assert len(fake.calls) == n  # déjà en base : plus aucun appel
        # membre masqué : 404
        async def hide():
            return await mod.toggle_private(111)
        assert c.portal.call(hide) is True
        assert c.get(f"/public/lol/partie/{FULL_ID}").status_code == 404
        home = c.get("/public/lol").text
        assert f"/partie/{FULL_ID}" not in home


def test_full_loader_cap_and_lock(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]

        async def go():
            await c.core.db.connect() if False else None
            ld = lol_detail.loader(mod)
            fake = FakeRiot()
            gate = asyncio.Event()

            async def slow(url, headers):
                fake.calls.append(url)
                await gate.wait()
                return 200, {}, json.dumps(_full_raw("EUW1_100")).encode()
            mod.riot.transport = slow
            mod.riot.key_provider = lambda: asyncio.sleep(0, "RGAPI-test")
            await mod.update_config(full_loads_per_hour=2)
            t1 = asyncio.create_task(ld.load("EUW1_100", "euw1"))
            await asyncio.sleep(0.05)
            assert await ld.load("EUW1_100", "euw1") == "busy"  # verrou par partie
            gate.set()
            assert await t1 == "ok" and len(fake.calls) == 1
            assert await ld.load("EUW1_100", "euw1") == "cached"
            mod.riot.transport = FakeRiot()  # 404 → missing, mais compte dans le plafond
            assert await ld.load("EUW1_200", "euw1") == "missing"
            assert await ld.load("EUW1_300", "euw1") == "cap"  # plafond atteint (2/h)
            assert await ld.load("EUW1_200", "euw1", force=True) == "recent"
            assert await ld.load("nimporte quoi", "euw1") == "missing"
        c.portal.call(go)


def test_full_loader_no_key(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]

        async def go():
            return await lol_detail.loader(mod).load("EUW1_100", "euw1")
        assert c.portal.call(go) in ("nokey", "error")


def test_player_history_filters(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    with client_factory(["lol"]) as c:
        base = "/public/lol/joueur/exampleplayer-euw"
        r = c.get(base)
        assert f'href="/public/lol/partie/{FULL_ID}"' in r.text and "Filtrer" in r.text
        assert "Victoire" in c.get(base + "?mode=solo&result=win&champ=Ahri").text
        for q in ("mode=aram", "result=loss", "champ=Ahri&result=loss"):
            r = c.get(base + "?" + q)
            assert r.status_code == 200 and "Aucune partie ne correspond aux filtres" in r.text, q
        assert "Victoire" in c.get(base + "?champ=Inconnu").text  # champion inconnu ignoré
        r = c.get(base + "?mode=%3Cscript%3E&champ=%3Cx%3E&result=zzz")  # valeurs invalides ignorées
        assert r.status_code == 200 and "<x>" not in r.text and "Victoire" in r.text
        assert lol_public.mode_of(420) == "solo" and lol_public.mode_of(440) == "flex"
        assert lol_public.mode_of(400) == "normal" and lol_public.mode_of(450) == "aram" and lol_public.mode_of(1700) == "other"
