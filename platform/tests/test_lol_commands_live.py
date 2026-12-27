"""Tests LoL : paiement unique, commandes, page En direct, stats avancées."""
from __future__ import annotations

from lol_support import *  # noqa: F401,F403

async def test_challenges_paid_once_and_announced(lol):
    eco = await _chal_setup(lol)
    await _chal_games(lol, 3)
    new = await lol.update_challenges(111, now=WEEK_NOW)
    assert {n["slot"] for n in new} == {0, 1, 2, 3}
    assert sorted(a for u, a, r in eco.repo.log) == [50, 50, 50, 150]
    assert all(r.startswith("Défi LoL") for u, a, r in eco.repo.log) and eco.repo.bal["111"] == 300
    claims = await lol.core.db.fetchall("SELECT status, announced_at FROM lol_challenge_claims")
    assert {c["status"] for c in claims} == {"paid"} and all(c["announced_at"] for c in claims)
    assert len(lol.channel_out.sent) == 1 and "complété" in lol.channel_out.sent[0].title
    # anti-doublon : ré-évaluations, boucle, rechargement → rien de plus
    for _ in range(2):
        assert await lol.update_challenges(111, now=WEEK_NOW + 5) == []
    await lol.challenges_tick(WEEK_NOW + 60)
    assert len(eco.repo.log) == 4 and len(lol.channel_out.sent) == 1 and eco.repo.bal["111"] == 300
    # un défi payé ne se « dé-complète » pas
    await lol.core.db.execute("DELETE FROM lol_matches_seen")
    await lol.update_challenges(111, now=WEEK_NOW + 100)
    assert len(eco.repo.log) == 4


async def test_challenges_pending_retried_without_double_payment(lol):
    eco = await _chal_setup(lol)
    await _chal_games(lol, 3)
    real = eco.repo.credit
    calls = {"n": 0}

    async def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("base verrouillée")
        return await real(*a, **kw)

    eco.repo.credit = flaky
    await lol.update_challenges(111, now=WEEK_NOW)
    pend = await lol.core.db.fetchall("SELECT * FROM lol_challenge_claims WHERE status = 'pending'")
    assert len(pend) == 1
    assert await lol.challenges_pay_pending() == 1
    assert await lol.challenges_pay_pending() == 0
    assert len(eco.repo.log) == 4


async def test_challenges_without_economy_no_reward(lol):
    await _chal_setup(lol, economy=False, enabled=True)
    await _chal_games(lol, 3)
    assert await lol.challenges_on()
    new = await lol.update_challenges(111, now=WEEK_NOW)
    assert len(new) == 4 and all(n["amount"] == 0 for n in new)
    assert {c["status"] for c in await lol.core.db.fetchall("SELECT status FROM lol_challenge_claims")} == {"none"}
    assert "+" not in lol.channel_out.sent[0].description  # aucune récompense affichée
    # le badge de défi reste acquis
    stats = await lol.badge_stats(111)
    assert stats["challenge_done"] == 3 and stats["challenge_weeks"] == 1


async def test_challenges_auto_mode_follows_economy(lol):
    assert (await lol.get_config())["challenges_enabled"] is None
    assert not await lol.challenges_on()
    assert await lol.update_challenges(111, now=WEEK_NOW) == []
    lol.core.modules["economy"] = FakeEconomy(lol.core.db)
    assert await lol.challenges_on()
    lol.core.modules["economy"] = FakeEconomy(lol.core.db, enabled=False)
    assert not await lol.challenges_on()
    await lol.update_config(challenges_enabled=True)
    assert await lol.challenges_on()


async def test_challenges_hidden_member_invisible(lol):
    eco = await _chal_setup(lol)
    await lol.repo.set_hidden(111, True)
    await _chal_games(lol, 3)
    await lol.update_challenges(111, now=WEEK_NOW)
    assert lol.channel_out.sent == []  # jamais annoncé
    assert await lol.core.db.fetchone("SELECT 1 AS x FROM lol_challenge_claims WHERE announced_at IS NULL") is None
    week = await lol.current_week(WEEK_NOW)
    assert (await lol.week_results(week))["all_done"] == [] and await lol.challenge_hall(WEEK_NOW) == []
    assert all(not rows for rows in (await lol.challenge_board(week))["per_slot"].values())
    await lol.repo.set_hidden(111, False)  # réaffiché : l'historique masqué n'est pas annoncé après coup
    await lol.challenges_tick(WEEK_NOW + 30)
    assert all("complété" not in (e.title or "") for e in lol.channel_out.sent)


async def test_challenges_silent_during_reload_then_announced(lol):
    eco = await _chal_setup(lol)
    await _chal_games(lol, 3)
    lol.reload_state["running"] = True
    await lol.update_challenges(111, now=WEEK_NOW)
    assert lol.channel_out.sent == [] and len(eco.repo.log) == 4  # payé en silence
    lol.reload_state["running"] = False
    await lol.challenges_tick(WEEK_NOW + 30)
    assert len(lol.channel_out.sent) == 1 and len(eco.repo.log) == 4


async def test_challenges_tick_launch_once_and_stable_after_restart(lol):
    await _linked(lol)
    await lol.update_config(challenges_enabled=True)
    assert await lol.challenges_tick(WEEK_NOW)
    first = await lol.current_week(WEEK_NOW)
    assert [d["key"] for d in first["defs"]] == [c["key"] for c in chl.draw(first["week"])]
    assert [d["tier"] for d in first["defs"]] == list(chl.TIERS) and [d["reward"] for d in first["defs"]] == [50, 100, 200]
    assert len(lol.channel_out.sent) == 1 and "Défis de la semaine" in lol.channel_out.sent[0].title
    assert len(lol.channel_out.sent[0].fields) == 3
    await lol.challenges_tick(WEEK_NOW + 20)  # « redémarrage » : même tirage, pas de nouvelle annonce
    assert len(lol.channel_out.sent) == 1
    again = await lol.ensure_week(WEEK_NOW + 99)
    assert again["defs"] == first["defs"]
    await lol.core.db.execute("DELETE FROM lol_challenges_weeks")  # tirage perdu : même graine, même tirage
    assert [d["key"] for d in (await lol.ensure_week(WEEK_NOW))["defs"]] == [d["key"] for d in first["defs"]]


async def test_challenges_launch_with_rewards_text(lol):
    lol.core.modules["economy"] = FakeEconomy(lol.core.db)
    await lol.challenges_tick(WEEK_NOW)
    e = lol.channel_out.sent[0]
    assert "50 RC" in e.fields[0].value and "200 RC" in e.fields[2].value and "150 RC" in e.fields[3].value


async def test_challenges_weekly_recap_once(lol):
    eco = await _chal_setup(lol)
    await _chal_games(lol, 3)
    await lol.update_challenges(111, now=WEEK_NOW)
    lol.channel_out.sent.clear()
    end = chl.week_bounds(WEEK_NOW)["end"]
    await lol.challenges_tick(end + 60)  # délai de grâce : pas encore de récap, nouvelle semaine annoncée
    assert [e.title for e in lol.channel_out.sent] == ["🎯 Défis de la semaine · League of Legends"]
    await lol.challenges_tick(end + chl.GRACE + 10)
    recaps = [e for e in lol.channel_out.sent if "Récap des défis" in e.title]
    assert len(recaps) == 1 and "<@111>" in recaps[0].fields[0].value and "Tout complété" in recaps[0].fields[3].name
    await lol.challenges_tick(end + chl.GRACE + 100)
    assert len([e for e in lol.channel_out.sent if "Récap des défis" in e.title]) == 1
    assert len(eco.repo.log) == 4


async def test_challenges_draw_and_redraw_rules(lol):
    await lol.update_config(challenges_enabled=True)
    w1 = await lol.draw_week(WEEK_NOW)
    with pytest.raises(chl.ChallengeError, match="déjà tirés"):
        await lol.draw_week(WEEK_NOW)
    w2 = await lol.draw_week(WEEK_NOW, redraw=True)
    assert w2["redraw"] == 1 and [d["key"] for d in w2["defs"]] == [c["key"] for c in chl.draw(w1["week"], 1)]
    await _linked(lol)
    await _chal_week(lol)
    await _chal_games(lol, 3)
    await lol.update_challenges(111, now=WEEK_NOW)
    with pytest.raises(chl.ChallengeError, match="relance impossible"):
        await lol.draw_week(WEEK_NOW, redraw=True)


async def test_challenges_friends_and_multi_accounts(lol):
    await _linked(lol)
    await lol.repo.upsert(222, puuid=PUUID_B, game_name="Keen", tag_line="EUW", platform="euw1", linked_at=NOW,
                          display_name="Keen")
    m = logic.trim_match(match("EUW1_fr1", end_offset=-3600, players=[
        participant(PUUID_A, 103, "Ahri", 100, True, 7, 2, 9), participant(PUUID_B, 64, "Lee Sin", 100, True, 2, 2, 9)]
        + [participant(f"z{j}", 5 + j, f"C{j}", 200, False, 1, 4, 1) for j in range(8)]))
    await lol.repo.save_match("EUW1_fr1", m, logic.match_end_ts(m["info"]), NOW)
    await lol.repo.mark_seen(111, ["EUW1_fr1"], NOW, puuid=PUUID_A)
    wb = chl.week_bounds(WEEK_NOW)
    games = await lol.member_week_games(111, wb["start"], wb["end"])
    assert len(games) == 1 and games[0]["friends"] == 1
    assert chl.evaluate(chl.BY_KEY["e_friend_1"], games)["done"]


async def test_command_defis_and_historique(lol):
    LolCog, cog = _cog(lol)
    inter, sent = _inter()
    await cog.defis(inter, None)
    assert "pas activés" in sent["content"]
    await _linked(lol)
    await lol.update_config(challenges_enabled=True)
    now = logic.now_ts()
    await lol.draw_week(now)
    inter, sent = _inter()
    await cog.defis(inter, None)
    e = sent["embed"]
    assert "Défis de la semaine" in e.title and len(e.fields) == 3 and "▱" in e.fields[0].value
    assert "temps restant" in e.description and sent["ephemeral"] is False
    inter, sent = _inter()
    await cog.defis(inter, SimpleNamespace(id=999, display_name="X"))
    assert "pas lié" in sent["content"]
    await lol.repo.upsert(222, puuid=PUUID_B, game_name="Keen", tag_line="EUW", platform="euw1", linked_at=NOW)
    await lol.repo.set_hidden(222, True)
    inter, sent = _inter()
    await cog.defis(inter, SimpleNamespace(id=222, display_name="Keen"))
    assert "masqué" in sent["content"]
    inter, sent = _inter()
    await cog.defis_historique(inter)
    assert "Historique" in sent["embed"].title and sent["embed"].fields


def test_challenges_pages(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pub = c.get("/public/lol/defis")
        assert pub.status_code == 200 and "Pas de défis pour l'instant" in pub.text
        assert "/public/lol/defis" in c.get("/public/lol").text and 'aria-current="page"' in pub.text
        dash = c.get("/modules/lol")
        assert dash.status_code == 200 and "Défis de la semaine" in dash.text and "Tirer les défis maintenant" in dash.text
        r = c.post("/modules/lol/challenges/settings", data={"challenges_enabled": "on", "challenge_reward_easy": "10",
                  "challenge_reward_medium": "20", "challenge_reward_hard": "30", "challenge_bonus": "5",
                  "challenges_announce": "on"}, follow_redirects=True)
        assert "Réglages des défis enregistrés" in r.text
        assert c.post("/modules/lol/challenges/settings", data={"challenge_channel": "abc"},
                      follow_redirects=True).text.count("Salon invalide") == 1
        r = c.post("/modules/lol/challenges/draw", follow_redirects=True)
        assert "tirés" in r.text and "Relancer le tirage" in r.text
        assert "déjà tirés" in c.post("/modules/lol/challenges/draw", follow_redirects=True).text
        pub = c.get("/public/lol/defis")
        assert "Défis en cours" in pub.text and "Hall of fame" in pub.text and "{{" not in pub.text
        r = c.post("/modules/lol/challenges/redraw", follow_redirects=True)
        assert "relancés" in r.text
        assert "tirage n° 2" in c.get("/modules/lol").text
        c.post("/modules/lol/challenges/settings", data={"challenges_enabled": "off"})
        assert "Pas de défis" in c.get("/public/lol/defis").text


def test_live_snapshot_is_compact_and_pure():
    from discordiabot.modules.lol import live
    snap = live.snapshot(_live_game(), "euw1", [PUUID_A], NOW)
    assert snap["id"] == "EUW1_7001" and snap["q"] == 420 and len(snap["pl"]) == 10 and snap["bans"] == [[55, 100], [77, 200]]
    assert "SECRET" not in json.dumps(snap) and snap["mem"] == {PUUID_A: 0}
    assert snap["pl"][0]["k"] == 8112 and snap["pl"][0]["ps"] == 8100 and snap["pl"][0]["ss"] == 8200
    assert live.estimate(1600, 1600) == 50 and live.estimate(2800, 0) == 65 and live.estimate(0, 2800) == 35
    assert live.estimate(None, 1200) is None and 50 < live.estimate(1200, 800) < 65
    assert live.elapsed({"st": 1764599000000, "ln": 0, "seen": NOW}, NOW) == 1000
    assert live.elapsed({"st": 0, "ln": 120, "seen": NOW}, NOW + 30) == 150  # pas encore lancée : durée relevée
    assert live.clock(75) == "01:15" and live.clock(3725) == "1:02:05"


async def test_live_cache_records_groups_and_expires(lol):
    from discordiabot.modules.lol import live
    await _linked(lol, 111, PUUID_A, "Exampleplayer")
    await _linked(lol, 222, PUUID_B, "Keen")
    rows = {r["puuid"]: r for r in await lol.repo.all()}
    game = _live_game()
    await live.record(lol, rows[PUUID_A], game, NOW)
    await live.record(lol, rows[PUUID_B], game, NOW + 5)
    assert len(lol.live_cache.games) == 1  # une seule partie pour deux amis
    snap = lol.live_cache.games["EUW1_7001"]
    assert set(snap["mem"]) == {PUUID_A, PUUID_B} and len(await lol.repo.live_rows()) == 1
    # le cache survit à un redémarrage (table)
    from discordiabot.modules.lol.live import LiveCache
    fresh = LiveCache()
    await fresh.load(lol.repo, NOW + 10)
    assert list(fresh.games) == ["EUW1_7001"]
    # un seul des deux revient sans la partie : elle reste ; deux passages manqués de chacun : elle disparaît
    await live.record(lol, rows[PUUID_A], None, NOW + 200)
    await live.record(lol, rows[PUUID_A], None, NOW + 400)
    assert "EUW1_7001" in lol.live_cache.games
    await live.record(lol, rows[PUUID_B], None, NOW + 420)
    await live.record(lol, rows[PUUID_B], None, NOW + 440)
    assert lol.live_cache.games == {} and "EUW1_7001" in lol.live_cache.drops and await lol.repo.live_rows() == []
    # expiration au délai : 10 minutes sans nouvelles
    await live.record(lol, rows[PUUID_A], _live_game(7002, (PUUID_A,)), NOW + 500)
    assert lol.live_cache.active(NOW + 500 + 599) and not lol.live_cache.active(NOW + 500 + 601)
    await lol.live_cache.sweep(lol.repo, NOW + 500 + 601)
    assert "EUW1_7002" not in lol.live_cache.games


async def test_live_tick_caches_even_without_announcement(lol):
    await _linked(lol, notify=False)
    await lol.update_config(live_enabled=True)
    lol.fake.add(f"by-puuid/{PUUID_A}/ids", [])
    await lol.tick(NOW)
    lol.fake.add(f"active-games/by-summoner/{PUUID_A}", _live_game(7003, (PUUID_A,)))
    await lol.tick(NOW + 400)
    assert "EUW1_7003" in lol.live_cache.games
    assert lol.channel_out.sent == []  # compte non annoncé : cache seulement, aucun message


async def test_live_discord_button_present_and_absent(lol):
    await _linked(lol)
    buttons = await _announce_views(lol)
    assert ("Suivre en direct", "https://lol.example.org/public/lol/live") in buttons
    assert not any("puuid" in (u or "") for _, u in buttons)


async def test_live_discord_button_absent_if_hidden_or_no_profiles(lol):
    await lol.update_config(public_url="https://lol.example.org")
    await _linked(lol)
    links = await lol.public_links()
    assert links.live([PUUID_A]) == "https://lol.example.org/public/lol/live"
    await lol.toggle_private(111, PUUID_A)
    assert (await lol.public_links()).live([PUUID_A]) is None  # compte masqué : aucun lien
    assert (await lol.public_links()).live([PUUID_A, PUUID_B]) is not None  # un autre compte visible : lien


async def test_live_discord_button_absent_without_public_profiles(lol):
    await _linked(lol)
    assert "Suivre en direct" not in [b for b, _ in await _announce_views(lol, public_profiles=False)]


def test_live_page_empty_state(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed(c)
    with client_factory(["lol"]) as c:
        r = c.get("/public/lol/live")
        assert r.status_code == 200 and "Personne n'est en partie pour le moment" in r.text
        assert "Dernières parties terminées" in r.text and "/public/lol/partie/EUW1_web" in r.text
        assert "En direct" in r.text and 'class="bz-dot"' not in r.text.split("<main")[0]  # pas de pastille
        f = c.get("/public/lol/live/fragment")
        assert f.status_code == 200 and "<html" not in f.text and "Personne n'est en partie" in f.text


def test_live_page_with_games_and_privacy(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        _put_live(c, _live_game(start=int((logic.now_ts() - 420) * 1000)))
        page = c.get("/public/lol/live")
        assert page.status_code == 200 and "Classée solo/duo" in page.text and "Partie entre amis" in page.text
        assert 'class="bz-dot"' in page.text.split("<main")[0]  # pastille rouge dans la navigation
        t = page.text
        assert "▸ <a href=\"/public/lol/joueur/exampleplayer-euw\">Ami0#EUW</a>" in t  # membre : or, ▸, lien fiche
        assert "Foe0#EUW" in t and "/joueur/foe" not in t  # hors communauté : sans lien
        assert "Chances de victoire" in t and "(estimation)" in t and "Équipe bleue" in t and "Équipe rouge" in t
        assert 'data-elapsed="' in t and "En direct" in t
        assert "E4" in t and "D2" in t  # rangs abrégés (cache de rangs et compte lié)
        for secret in (PUUID_A, PUUID_B, "puuid-", "foe-7001", "SECRET-KEY", "111", "222", "euw1.api"):
            assert secret not in t, secret
        # fragment : même contenu, sans habillage, non mis en cache
        f = c.get("/public/lol/live/fragment")
        assert f.status_code == 200 and "<html" not in f.text and "Ami0#EUW" in f.text
        assert f.headers["cache-control"] == "no-store" and PUUID_A not in f.text
        # un compte masqué n'apparaît plus ; le second ami reste, le premier devient « Joueur masqué »
        assert c.portal.call(lambda: mod.toggle_private(111, PUUID_A)) is True
        t2 = c.get("/public/lol/live").text
        assert "Exampleplayer#" not in t2 and "exampleplayer-euw" not in t2 and "Ami0#EUW" not in t2 and "Joueur masqué" in t2 and "Partie entre amis" not in t2
        # plus aucun membre visible : la partie disparaît (état vide)
        assert c.portal.call(lambda: mod.toggle_private(222)) is True
        t3 = c.get("/public/lol/live").text
        assert "Personne n'est en partie" in t3 and "Ami1#EUW" not in t3 and 'class="bz-dot"' not in t3.split("<main")[0]


def test_live_ended_card_links_to_detail(client_factory, monkeypatch):
    from discordiabot.modules.lol import live
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        _put_live(c, _live_game(7001, (PUUID_A,)), members=(PUUID_A,))

        async def finish():
            now = logic.now_ts()
            # la partie en cours disparaît, puis la partie terminée (même identifiant) apparaît en base
            await mod.live_cache.sweep(mod.repo, now + live.TTL + 5)
            m = logic.trim_match(match("EUW1_7001", end_offset=30, players=[
                participant(PUUID_A, 103, "Ahri", 100, True, 7, 2, 9)] + [
                participant(f"z{i}", 1 + i, f"C{i}", 100 if i < 4 else 200, i < 4, 1, 1, 1) for i in range(9)]))
            m["info"]["gameEndTimestamp"] = int((now - 30) * 1000)
            await mod.repo.save_match("EUW1_7001", m, logic.match_end_ts(m["info"]), now)
            await mod.repo.mark_seen(111, ["EUW1_7001"], now, puuid=PUUID_A)
        c.portal.call(finish)
        t = c.get("/public/lol/live").text
        assert "Partie terminée" in t and 'href="/public/lol/partie/EUW1_7001"' in t and "Voir le détail" in t
        assert 'class="lv-clock' not in t  # plus de compteur
        # la mention disparaît quelques minutes plus tard
        mod.live_cache.drops["EUW1_7001"]["ended_at"] -= live.ENDED_SHOW + 1
        assert "Partie terminée" not in c.get("/public/lol/live").text


def test_live_templates_tolerate_missing_variables(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        env = c.app.state.jinja
        frag = env.get_template("lol/public_live_fragment.html")
        assert "Personne n'est en partie" in frag.render()
        assert "Personne n'est en partie" in frag.render(live={})
        odd = {"games": [{}, {"queue": "ARAM", "blue": {"players": [{"name": "X"}]}, "red": {}, "odds": None}],
               "ended": [{"ended": True}], "recent": None}
        out = frag.render(live=odd)
        assert "ARAM" in out and "X" in out
        page = c.get("/public/lol/live")
        assert page.status_code == 200 and "setInterval(load, 30000)" in page.text and "document.hidden" in page.text


def test_prematch_prediction():
    from discordiabot.modules.lol import winprob
    even = [_pm(1600, 50, 100)] * 5
    r = winprob.prematch(even, even)
    assert r == {"blue": 50, "red": 50, "known": 10, "total": 10}
    hi, lo = [_pm(2400, 55, 100)] * 5, [_pm(1200, 48, 100)] * 5
    r = winprob.prematch(hi, lo)
    assert r["blue"] == 65 and r["red"] == 35  # borné
    assert winprob.prematch(lo, hi)["blue"] == 35
    # le taux de victoire pèse (≥ 20 parties seulement)
    base = winprob.prematch([_pm(1600)] * 5, [_pm(1600)] * 5)["blue"]
    assert winprob.prematch([_pm(1600, 60, 100)] * 5, [_pm(1600, 50, 100)] * 5)["blue"] > base
    assert winprob.prematch([_pm(1600, 90, 5)] * 5, [_pm(1600, 10, 5)] * 5)["blue"] == base
    # absence de rangs : pas de prédiction
    assert winprob.prematch([None] * 5, [None] * 5) is None
    assert winprob.prematch([_pm(None)] * 5, even) is None
    assert winprob.prematch([_pm(1600), None, None, None, None], [None] * 5) is None  # une équipe sans rang
    assert winprob.prematch([_pm(1600), None, None, None, None], even)["known"] == 6
    assert winprob.prematch([_pm(1600), _pm(1500), None, None, None], even)["known"] == 7


def test_prematch_in_live_embed():
    game = _game10()
    ranks = {f"p{i}": {"tier": "GOLD", "rank": "II", "leaguePoints": 10, "wins": 30, "losses": 30} for i in range(1, 5)}
    ranks[PUUID_A] = {"tier": "PLATINUM", "rank": "I", "leaguePoints": 0, "wins": 60, "losses": 40}
    ranks.update({f"p{i}": {"tier": "SILVER", "rank": "II", "leaguePoints": 0, "wins": 25, "losses": 30} for i in range(5, 10)})
    e = embeds.live(game, [{"display_name": "Exampleplayer", "puuid": PUUID_A}], FakeDD(), ranks=ranks)
    f = e.fields[-1]
    assert "estimation" in f.name.lower() and "%" in f.value and "10/10 rangs connus" in f.value
    # sans rangs : pas de champ de prédiction
    e2 = embeds.live(game, [], FakeDD(), ranks={})
    assert all("estimation" not in x.name.lower() for x in e2.fields)
    e3 = embeds.live(game, [], FakeDD())
    assert all("estimation" not in x.name.lower() for x in e3.fields)


def test_analytics_rows_and_aggregates():
    ms = []
    for i in range(12):  # Ahri milieu, 8 victoires
        ms.append(_sim_match(i, [PUUID_A], (103, "Ahri", "MIDDLE"), win=i < 8, hour_shift=i * 3600, fb=i % 2 == 0))
    ms.append(_sim_match(50, [PUUID_A], (103, "Ahri", "MIDDLE"), win=False, opp="Syndra", opp_id=134))
    ms.append(_sim_match(51, [PUUID_A], (103, "Ahri", "MIDDLE"), win=True, opp="Syndra", opp_id=134))
    rem = _sim_match(60, [PUUID_A], (103, "Ahri", "MIDDLE"))
    rem["info"]["participants"][0]["gameEndedInEarlySurrender"] = True
    ms.append(rem)
    games, data = _games_from(ms, [("1", PUUID_A)])
    rows = an.build_rows(games, data, {})
    assert len(rows) == 14  # remake exclu
    t = an.summary(rows)
    assert t["games"] == 14 and t["wins"] == 9 and t["winrate"] == 64
    assert t["kda"] == round((8 + 6) / 3, 2)
    roles = an.by_role(rows)
    assert roles[0]["role"] == "MIDDLE" and roles[0]["label"] == "Milieu" and roles[0]["games"] == 14
    mu = an.matchups(rows)  # adversaires du même poste, minimum 2 parties
    assert [x["champion"] for x in mu] == ["Zed", "Syndra"]
    assert an.matchups(rows, 3)[0]["champion"] == "Zed" and len(an.matchups(rows, 3)) == 1
    assert [x["games"] for x in an.matchups(rows)] == [12, 2]
    assert mu[1]["winrate"] == 50
    # premier sang : connu partout (parties réduites), premier dragon : inconnu sans détail complet
    imp = {i["key"]: i for i in an.objectives_impact(rows)}
    assert imp["first_blood"]["known"] == 14 and imp["first_dragon"]["known"] == 0
    assert imp["first_blood"]["with"]["games"] == 6
    hm = an.heatmap(rows)
    assert len(hm) == 7 and len(hm[0]) == 24 and sum(c["games"] for r in hm for c in r) == 14
    assert sum(h["games"] for h in an.by_hour(rows)) == 14
    dur = {d["label"]: d["games"] for d in an.by_duration(rows)}
    assert dur["30-40 min"] == 14 and dur["< 20 min"] == 0 and dur["40 min et +"] == 0
    assert an.by_queue(rows)[0]["games"] == 14
    # builds : bottes à part, trinket exclu, 3 objets terminés regroupés
    b = an.builds(rows)
    assert b["boots"][0]["ids"] == (3020,) and b["boots"][0]["games"] == 14
    assert {x["ids"][0] for x in b["items"]} == {3089, 3157, 3135}
    assert b["combos3"][0]["ids"] == (3089, 3135, 3157) and b["combos3"][0]["games"] == 14
    assert not b["combos5"] and 3340 not in {x["ids"][0] for x in b["items"]}
    assert an.spells(rows)[0]["ids"] == (4, 14)
    # runes : seulement avec le détail complet
    assert an.runes(rows)["games"] == 0


def test_analytics_runes_duos_rankings_compare():
    ms = [_sim_match(100 + i, [PUUID_A, PUUID_B], (103, "Ahri", "MIDDLE"), win=i < 4, full=i < 3)
          for i in range(5)]  # A et B dans la même équipe : 4 victoires sur 5 (3 avec détail complet)
    ms.append(_sim_match(200, [PUUID_A], (64, "LeeSin", "JUNGLE"), win=False))
    games, data = _games_from(ms, [("1", PUUID_A), ("2", PUUID_B)])
    full = {}
    for m in ms:
        if m.get("info", {}).get("teams") and m["info"]["teams"][0].get("objectives"):
            full[m["metadata"]["matchId"]] = an.slim_full(_store(m, True), {PUUID_A, PUUID_B})
    rows = an.build_rows(games, data, full)
    d = an.duos(rows)
    assert d == [{"uids": ("1", "2"), "games": 5, "wins": 4, "winrate": 80}]
    assert an.duos(rows, 6) == []  # minimum de parties
    rn = an.runes([r for r in rows if r["uid"] == "1"])
    assert rn["games"] == 3 and rn["of"] == 6 and rn["keystones"][0]["id"] == 8112 and rn["keystones"][0]["winrate"] == 100
    assert rn["primary"][0]["id"] == 8100 and rn["secondary"][0]["id"] == 8200
    imp = {i["key"]: i for i in an.objectives_impact(rows)}
    assert imp["first_dragon"]["known"] == 6 and imp["first_dragon"]["with"]["games"] == 6
    rk = an.rankings(rows, min_games=5)
    assert [a["uid"] for a in rk["kda"]] == ["1", "2"] or {a["uid"] for a in rk["kda"]} == {"1", "2"}
    assert [a["uid"] for a in an.rankings(rows, min_games=6)["kda"]] == ["1"]  # B n'a que 5 parties
    assert an.rankings(rows, min_games=7)["kda"] == []
    perf = an.champion_performance(rows, min_games=5)
    assert [c["champion"] for c in perf["best"]] == ["Ahri"] and perf["worst"] == []
    assert an.champion_performance(rows, min_games=20) == {"best": [], "worst": []}
    pl = an.champion_players([r for r in rows if r["key"] == "103"])
    assert [p["uid"] for p in pl] == ["1", "2"] or len(pl) == 2
    assert sum(1 for p in pl if p["best"]) == 1
    # comparaison à la communauté : joueur identique → dans la moyenne ; trop peu de parties → rien
    mine = [r for r in rows if r["uid"] == "1"]
    cmp_ = an.compare(mine, rows)
    assert cmp_ and all(c["verdict"] == "neutre" for c in cmp_ if abs(c["diff"]) < 10)
    assert an.compare(mine[:3], rows) == []
    weak = [dict(r, cs_min=1.0, k=0) for r in mine]
    w = {c["key"]: c for c in an.compare(weak, rows)}
    assert w["cs_min"]["verdict"] == "faiblesse" and w["kda"]["verdict"] == "faiblesse"
    assert an.recommendations(list(w.values())) and an.recommendations([]) == []
    assert len(an.evolution(rows, 4)) == 4 and an.evolution(rows)[-1]["winrate"] in range(0, 101)


def test_analytics_hidden_members_never_counted():
    ms = [_sim_match(300 + i, [PUUID_A], (103, "Ahri", "MIDDLE")) for i in range(3)]
    games, data = _games_from(ms, [("1", PUUID_A)])
    assert an.build_rows([], data, {}) == []
    assert all(r["uid"] == "1" for r in an.build_rows(games, data, {}))


def test_analytics_charts_svg():
    hm = an.heatmap(an.build_rows(*[x for x in (lambda g, d: (g, d))(*_games_from(
        [_sim_match(400 + i, [PUUID_A], hour_shift=i * 4000) for i in range(6)], [("1", PUUID_A)]))], {}))
    svg = statcharts.heatmap_svg(hm)
    assert svg.startswith("<svg") and "Lun" in svg and "<title>" in svg and "#a855f7" not in svg
    assert statcharts.heatmap_svg(an.heatmap([])) == ""
    line = statcharts.lines_svg([{"label": "<b>KDA</b>", "color": statcharts.BLUE, "values": [1, 2, 3], "wins": [True, False, True]}])
    assert "<polyline" in line and "&lt;b&gt;" in line and "<b>" not in line
    assert statcharts.lines_svg([{"label": "x", "color": "#fff", "values": [1]}]) == ""


def test_analytics_perf_2000_games():
    import random
    import time
    rnd = random.Random(7)
    who = [(str(u), f"puuid-{u}") for u in range(1, 9)]
    ms, games, data = [], [], {}
    for i in range(2000):
        champ = KEEPERS[rnd.randrange(5)]
        pz = rnd.choice(who)[1]
        m = _sim_match(1000 + i, [pz], champ, win=rnd.random() < 0.55, hour_shift=rnd.randrange(0, 90 * 86400),
                       items=rnd.sample([3089, 3157, 3135, 3020, 6655, 3031, 3036, 3046], 6))
        mid = m["metadata"]["matchId"]
        data[mid] = m
        s = logic.summarize(m, pz)
        games.append({"user_id": pz[6:], "match_id": mid, "puuid": pz, "s": s})
    t0 = time.perf_counter()
    rows = an.build_rows(games, data, {})
    an.by_role(rows), an.heatmap(rows), an.duos(rows), an.rankings(rows), an.champion_performance(rows)
    for key in {r["key"] for r in rows}:
        mine = [r for r in rows if r["key"] == key]
        an.builds(mine), an.matchups(mine), an.runes(mine), an.weekly(mine), an.champion_players(mine)
    an.player_report([r for r in rows if r["uid"] == "1"], rows)
    assert len(rows) == 2000 and time.perf_counter() - t0 < 6.0


def test_stats_and_champion_pages(client_factory, monkeypatch):
    import time
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        r = c.get("/public/lol/stats")  # base vide
        assert r.status_code == 200 and "Pas encore de statistiques" in r.text
        assert c.get("/public/lol/champion/Ahri").status_code == 404
    _seed_stats_site(c)
    with client_factory(["lol"]) as c:
        t0 = time.perf_counter()
        st = c.get("/public/lol/stats")
        assert st.status_code == 200 and time.perf_counter() - t0 < 5
        for label in ("Winrate par poste", "Winrate par file", "Jour de la semaine et heure", "<svg class=\"hx-heat\"",
                      "Durée de la partie", "Impact des premiers objectifs", "Premier sang", "Première tour",
                      "Premier dragon", "Meilleurs duos", "Classements", "Meilleur KDA moyen", "Plus de pentakills",
                      "Champions les plus performants", "Champions en difficulté", "/public/lol/champion/Ahri"):
            assert label in st.text, label
        assert "Mordekaiser" not in st.text and "Caché" not in st.text  # membre masqué exclu
        assert PUUID_A not in st.text and PUUID_B not in st.text and PUUID_C not in st.text
        assert 'href="/public/lol/stats"' in st.text
        # parties comptées : 40 participations (les 10 parties du membre masqué sont exclues)
        assert "<span class=\"num\">40</span>" in st.text
        for tab in ("vue", "builds", "runes", "confrontations", "joueurs", "parties"):
            r = c.get(f"/public/lol/champion/Ahri?onglet={tab}")
            assert r.status_code == 200 and "Ahri" in r.text, tab
            assert PUUID_A not in r.text and PUUID_B not in r.text and "Mordekaiser" not in r.text
        assert "Évolution du winrate" in c.get("/public/lol/champion/Ahri").text
        b = c.get("/public/lol/champion/Ahri?onglet=builds").text
        assert "Bottes" in b and "Objets les plus joués" in b and "Builds fréquents" in b
        ru = c.get("/public/lol/champion/Ahri?onglet=runes").text
        assert "Runes clés" in ru and "Sorts d'invocateur" in ru and "partie" in ru
        cf = c.get("/public/lol/champion/Ahri?onglet=confrontations").text
        assert "Confrontations" in cf and ("Zed" in cf or "Syndra" in cf)
        jo = c.get("/public/lol/champion/Ahri?onglet=joueurs").text
        assert "Red" in jo and "Keen" in jo and "Meilleur" in jo and "/public/lol/joueur/exampleplayer-euw" in jo
        pa = c.get("/public/lol/champion/Ahri?onglet=parties").text
        assert "/public/lol/partie/EUW1_" in pa
        assert c.get("/public/lol/champion/Ahri?onglet=n%27importe-quoi").status_code == 200
        for bad in ("Inconnu", "Zed", "Mordekaiser", "..%2F..%2Fmeta", "a%20b", "x" * 60):
            assert c.get(f"/public/lol/champion/{bad}").status_code == 404, bad
        champs = c.get("/public/lol/champions").text
        assert 'href="/public/lol/champion/Ahri"' in champs
        pl = c.get("/public/lol/joueur/exampleplayer-euw")
        assert pl.status_code == 200 and 'id="analyse"' in pl.text and "Forces et faiblesses" in pl.text
        assert "/public/lol/champion/Ahri" in pl.text and PUUID_A not in pl.text and "Mordekaiser" not in pl.text
        assert "Par champion" in pl.text and 'href="?atri=winrate' in pl.text
        assert c.get("/public/lol/joueur/exampleplayer-euw?atri=zzz").status_code == 200
        assert c.get("/public/lol/joueur/exampleplayer-euw?atri=kda").status_code == 200
        match = c.get("/public/lol/partie/EUW1_100").text
        assert 'href="/public/lol/champion/Ahri"' in match
        # le membre masqué ne revient pas, même après le cache mémoire
        assert c.get("/public/lol/champion/Mordekaiser").status_code == 404


def test_stats_templates_tolerate_missing_variables(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        env = c.app.state.jinja
        for name, ctx in (("public_stats.html", {}), ("public_stats.html", {"st": {}}),
                          ("public_champion.html", {}), ("public_champion.html", {"v": {}})):
            out = env.get_template(f"lol/{name}").render(base="/public/lol", guild_name="X", active="", **ctx)
            assert "Statistiques" in out or "introuvable" in out
        out = env.get_template("lol/public_player.html").render(
            base="/public/lol", guild_name="X", active="", p={"name": "A", "letter": "A"}, recent={"games": 0},
            filt={"count": 0, "modes": {}, "results": {}, "champs": [], "active": False}, history=[], badges=[],
            champions=[], mates=[], feats=[], solo={"winrate": None}, flex={"winrate": None}, accounts=[], tier_class={}, stats={}, selected="")
        assert "Analyse" in out and "Pas encore de partie à analyser" in out


def test_stats_hidden_member_toggle_updates_pages(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_stats_site(c, 16)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        assert c.get("/public/lol/champion/LeeSin").status_code == 200
        before = c.get("/public/lol/stats").text

        async def hide_all():
            await mod.repo.set_hidden(111, True)
            await mod.repo.set_hidden(222, True)
        c.portal.call(hide_all)
        assert c.get("/public/lol/champion/LeeSin").status_code == 404  # le cache suit l'ensemble des parties visibles
        after = c.get("/public/lol/stats").text
        assert "Pas encore de statistiques" in after and "Pas encore de statistiques" not in before


def test_live_result_winner_remake_and_unknown():
    owners = {"pz-a": "u1", "pz-b": "u2", "pz-h": "u3"}
    r = lol_live.result(_res_site(True), "EUW1_1", owners, hidden={"pz-h"})
    assert r["state"] == "win" and r["winner"] == "blue" and r["label"] == "VICTOIRE DE L'ÉQUIPE BLEUE"
    assert r["blue"]["kills"] == 11 and r["blue"]["gold"] == 26000 and r["red"]["kills"] == 4 and r["duration"] == "29 min 10 s"
    assert r["members"] == [{"name": "Skull48", "win": True}, {"name": "Keen", "win": True}]  # masqué exclu
    r = lol_live.result(_res_site(False), "EUW1_1", owners)
    assert r["winner"] == "red" and r["label"] == "VICTOIRE DE L'ÉQUIPE ROUGE" and r["members"][0]["win"] is False
    r = lol_live.result(_res_site(False, with_teams=False), "EUW1_1", owners)  # repli sur les participants
    assert r["winner"] == "red"
    r = lol_live.result(_res_site(True, remake=True), "EUW1_1", owners)
    assert r["state"] == "remake" and r["winner"] is None and "remake" in r["detail"] and all(m["win"] is None for m in r["members"])
    r = lol_live.result(_res_site(None), "EUW1_1", owners)  # données absentes
    assert r["state"] == "unknown" and r["winner"] is None and r["members"] == [] and "récupération" in r["detail"]
    assert "pz-" not in repr(lol_live.result(_res_site(True), "EUW1_1", owners))


def test_live_fragment_banner_classes_and_no_replayed_animation(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        frag = c.app.state.jinja.get_template("lol/public_live_fragment.html")
        base = {"key": "EUW1_1", "queue": "Classée", "ended": True, "url": "/public/lol/partie/EUW1_1", "blue": {}, "red": {}}
        win = {"state": "win", "winner": "red", "label": "VICTOIRE DE L'ÉQUIPE ROUGE", "detail": "", "duration": "29 min 10 s",
               "blue": {"kills": 25, "gold": 52000, "gold_txt": "52 000", "win": False}, "red": {"kills": 50, "gold": 69500, "gold_txt": "69 500", "win": True},
               "members": [{"name": "Skull48", "win": False}, {"name": "Keen", "win": True}]}
        out = frag.render(live={"games": [], "ended": [{**base, "res": win}], "recent": []})
        assert 'class="lv-res red"' in out and "VICTOIRE DE L&#39;ÉQUIPE ROUGE" in out and "Durée finale" in out
        assert "Défaite de Skull48" in out and "Victoire de Keen" in out and 'data-count="50"' in out and 'data-count="69500"' in out
        assert 'lv-team red win' in out and 'lv-team blue lose' in out and "VICTOIRE" in out and "DÉFAITE" in out
        assert 'data-state="ended"' in out and "Voir le détail" in out
        # le fragment ne porte jamais de classe d'animation d'entrée : elles sont posées côté navigateur, une seule fois
        for token in ("fx-in", "fx-end", "lv-first", "animation"):
            assert token not in out, token
        neutral = frag.render(live={"games": [], "ended": [{**base, "res": {"state": "remake", "detail": "Partie annulée (remake) : aucun vainqueur.", "duration": "3 min 00 s"}}]})
        assert "lv-res neutral" in neutral and "remake" in neutral and "VICTOIRE DE" not in neutral and "lv-rib" not in neutral
        for odd in ({"ended": True}, {"ended": True, "res": None}, {"ended": True, "res": {}}):
            assert "Résultat en cours de récupération" in frag.render(live={"games": [], "ended": [odd]})
        page = c.get("/public/lol/live").text
        assert 'class="lv-box lv-first"' in page and "prefers-reduced-motion" in page and "matchMedia" in page
        assert ".lv-card.fx-end .lv-team.win::after" in page and "data-count" in page and "stagger" not in page
        assert "translateY" in page and "will-change: transform" in page


def test_live_ended_card_shows_winner_and_members(client_factory, monkeypatch):
    from discordiabot.modules.lol import live
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        _put_live(c, _live_game(7001, (PUUID_A,)), members=(PUUID_A,))

        async def finish():
            now = logic.now_ts()
            await mod.live_cache.sweep(mod.repo, now + live.TTL + 5)
            m = logic.trim_match(match("EUW1_7001", end_offset=30, players=[
                participant(PUUID_A, 103, "Ahri", 100, True, 7, 2, 9)] + [
                participant(f"z{i}", 1 + i, f"C{i}", 100 if i < 4 else 200, i < 4, 1, 1, 1) for i in range(9)]))
            m["info"]["gameEndTimestamp"] = int((now - 30) * 1000)
            await mod.repo.save_match("EUW1_7001", m, logic.match_end_ts(m["info"]), now)
            await mod.repo.mark_seen(111, ["EUW1_7001"], now, puuid=PUUID_A)
        c.portal.call(finish)
        t = c.get("/public/lol/live").text
        assert "VICTOIRE DE L&#39;ÉQUIPE BLEUE" in t and "Victoire de" in t and "lv-team blue win" in t and "lv-team red lose" in t
        assert 'data-key="EUW1_7001"' in t and "Durée finale" in t and "Voir le détail" in t
        f = c.get("/public/lol/live/fragment").text
        assert "VICTOIRE DE L&#39;ÉQUIPE BLEUE" in f and "fx-end" not in f and "lv-first" not in f
        for secret in (PUUID_A, PUUID_B, "puuid-", "z0", "SECRET-KEY"):
            assert secret not in t, secret


def test_champion_tips_content_escaping_unknown_and_offline_cache(tmp_path):
    ch = lol_tips.parse_champions(CHAMP_RAW)
    assert ch["103"]["t"] == "la Renarde à neuf queues" and ch["103"]["g"] == ["Mage", "Assassin"]
    assert len(ch["103"]["b"]) <= lol_tips.BLURB_MAX + 1 and "<b>" not in ch["103"]["b"] and ch["103"]["b"].endswith("…")
    cd = SimpleNamespace(champs=ch)
    h = lol_tips.champion_tip(cd, 103, "Ahri", "/i/Ahri.png", role="Milieu", level=16, kda=(7, 2, 9))
    for frag in ("Ahri", "la Renarde à neuf queues", "Mage", "Assassin", "Poste <b>Milieu", "Niveau atteint <b>16", "7 / 2 / 9", "8,00", "/i/Ahri.png"):
        assert frag in h, frag
    assert "parfait" in lol_tips.champion_tip(cd, 103, "Ahri", None, kda=(5, 0, 4))
    bad = lol_tips.champion_tip(cd, 999, "", None)
    assert "<script>" not in bad and "&lt;script&gt;" in bad
    unk = lol_tips.champion_tip(cd, 12345, "Inconnu <i>", None, level=3)  # champion absent des données : nom seul
    assert "Inconnu &lt;i&gt;" in unk and "tp-tags" not in unk and "Niveau atteint" in unk
    assert lol_tips.champion_tip(cd, 12345, "", None) == "" and lol_tips.champion_tip(None, 1, "", None) == ""
    # cache disque hors ligne : lecture sans réseau, rafraîchissement sans client HTTP = pas d'erreur
    dd = SimpleNamespace(directory=tmp_path, version="16.1.1", http=None)
    a = lol_tips.ChampData(dd)
    a.champs, a.version, a.fetched_at = ch, "16.1.1", 1.0
    a.save()
    b = lol_tips.ChampData(dd)
    assert b.load_disk() and b.champs["103"]["n"] == "Ahri" and b.stale
    assert asyncio.run(b.refresh()) is True and b.champs["103"]["n"] == "Ahri"
    assert lol_tips.ChampData(SimpleNamespace(directory=tmp_path / "vide", version="", http=None)).load_disk() is False


def test_objective_tips_with_and_without_dragon_types():
    h = lol_tips.objective_tip("dragon", "Équipe bleue", 3, "Équipe rouge", 1, True, ["Infernal", "Montagne", "Océan"])
    for frag in ("Dragons", "Équipe bleue", "Équipe rouge", ">3<", ">1<", "Infernal, Montagne, Océan", "Premier dragon"):
        assert frag in h, frag
    no = lol_tips.objective_tip("dragon", "Équipe bleue", 2, "Équipe rouge", 0, False, None)
    assert "Types de dragons indisponibles" in no and "Premier dragon" not in no
    assert "Première tour" in lol_tips.objective_tip("tower", "Équipe rouge", 9, None, None, True)
    assert lol_tips.objective_tip("inconnu", "x", 1) == ""
    aria = lol_tips.objective_text("dragon", "Équipe bleue", 3, "Équipe rouge", 1, True, ["Infernal", "Océan"])
    assert aria == "Dragons de Équipe bleue : 3 (contre 1 pour Équipe rouge). Types : Infernal, Océan. Premier dragon pour Équipe bleue"
    teams = [{"id": 100, "objectives": {"dragon": {"first": True, "kills": 2}, "tower": {"first": False, "kills": 3}, "atakhan": {"first": False, "kills": 1}}},
             {"id": 200, "objectives": {"dragon": {"first": False, "kills": 1}, "tower": {"first": True, "kills": 9}}}]
    bank = {}
    tl = {"e": [{"k": "dragon", "tm": 100, "m": "FIRE_DRAGON"}, {"k": "dragon", "tm": 100, "m": "WATER_DRAGON"}, {"k": "dragon", "tm": 200, "m": "AIR_DRAGON"}]}
    types = lol_mv._dragon_types(tl)
    assert types == {100: ["Infernal", "Océan"], 200: ["Nuée"]} and lol_mv._dragon_types(None) == {}
    pills, rows = lol_mv._objectives(teams[0], teams[1], bank, types)
    assert [p["label"] for p in pills] == ["Tours", "Dragons"] and [r["label"] for r in rows] == ["Tours", "Dragons", "Atakhan"]
    d = next(p for p in pills if p["kind"] == "dragon")
    assert "Infernal, Océan" in bank[d["tip"]] and "Premier dragon" in d["aria"] and d["n"] == 2
    _, rows2 = lol_mv._objectives(teams[0], teams[1], {}, {})
    assert next(r for r in rows2 if r["kind"] == "dragon")["tip"]  # sans types : infobulle quand même


def test_match_page_champion_icons_sizes_and_tips(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    _seed_rich(c)
    with client_factory(["lol"]) as c:
        t = c.get(f"/public/lol/partie/{FULL_ID}").text
        assert 'data-tip="cp' in t and 'id="hx-tipbank"' in t and "Niveau atteint" in t and "KDA de la partie" in t and "Poste" in t
        assert "puuid" not in t.lower() and "violet" not in t.lower()
        src = (_TPL_DIR / "public_match.html").read_text("utf-8")
        assert "--ci: 44px" in src and "--ci: 52px" in src and "min-width: 1100px" in src  # 44 px, 52 px sur grand écran, 44 px mobile
        assert ".tb .ci.ban { width: 32px; height: 32px" in src and ".bans .ci { width: 32px; height: 32px" in src
        assert ".hero-ic { flex: none; width: 76px" in src and 'class="hero-ic"' in src
        assert ".hero-ic { width: 60px" in src  # mobile
        assert 'aria-label="{{ o.aria }}"' in src and "t.obj_rows" in src
        for name in ("public_live.html", "public_live_fragment.html"):  # pas de violet
            assert "violet" not in (_TPL_DIR / name).read_text("utf-8").lower()
        live_page = c.get("/public/lol/live").text
        assert 'id="hx-tip"' in live_page and "hxTipCheck" in live_page


def test_live_templates_tolerate_missing_variables_winner(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        frag = c.app.state.jinja.get_template("lol/public_live_fragment.html")
        odd = {"games": [{"blue": {"players": [{"champ": {"name": "Ahri", "tip": "c103"}, "name": "X"}]}}],
               "ended": [{"ended": True, "res": {"state": "win", "winner": "blue", "label": "VICTOIRE DE L'ÉQUIPE BLEUE",
                                                 "blue": {"kills": 1, "gold": 2, "gold_txt": "2", "win": True},
                                                 "red": {"kills": 0, "gold": 0, "gold_txt": "0", "win": False}}}],
               "recent": [], "bank": {"c103": "<div>Ahri</div>"}}
        out = frag.render(live=odd)
        assert 'data-tip="c103"' in out and 'id="hx-tipbank"' in out and "VICTOIRE DE L&#39;ÉQUIPE BLEUE" in out
        assert "Personne n'est en partie" in frag.render()
        mac = c.app.state.jinja.get_template("lol/public_macros.html").module
        assert "data-tip" not in str(mac.av({"icon": None, "letter": "A", "name": "Ahri"}))
        assert 'tabindex="0"' in str(mac.av({"icon": None, "letter": "A", "name": "Ahri", "tip": "c1"}))


@pytest.mark.asyncio
async def test_lol_profil_buttons_unlinked_and_linked(lol):
    from unittest.mock import AsyncMock, MagicMock
    from discordiabot.modules.lol.cog import LolCog
    from discordiabot.modules.lol.views import LolAccountsView, LolExtrasView, LolProfileView

    cog = LolCog(lol)
    # Unlinked owner -> helpful embed with LolProfileView containing "Mes comptes Riot" button
    resp1 = SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock(), is_done=MagicMock(return_value=True))
    user1 = SimpleNamespace(id=9999, name="NewPlayer", display_name="NewPlayer", mention="<@9999>",
                            display_avatar=SimpleNamespace(url="https://cdn.example/a.png"))
    inter1 = SimpleNamespace(guild=SimpleNamespace(id=1), user=user1, response=resp1,
                             followup=SimpleNamespace(send=AsyncMock()))
    await cog.profil.callback(cog, inter1, None, None, None)
    kw1 = inter1.followup.send.await_args.kwargs
    assert isinstance(kw1["view"], LolProfileView)
    acc_btn = next(c for c in kw1["view"].children if getattr(c, "custom_id", "") == "lolp:accounts")
    acc_inter = SimpleNamespace(user=user1, response=SimpleNamespace(send_message=AsyncMock()))
    await acc_btn.callback(acc_inter)
    assert isinstance(acc_inter.response.send_message.await_args.kwargs["view"], LolAccountsView)

    # Linked player -> LolProfileView with Analyse, Badges, Exploits, Defis & Actus
    await _linked(lol)
    resp2 = SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock(), is_done=MagicMock(return_value=True))
    user2 = SimpleNamespace(id=111, name="Keen", display_name="Keen", mention="<@111>",
                            display_avatar=SimpleNamespace(url="https://cdn.example/b.png"))
    inter2 = SimpleNamespace(guild=SimpleNamespace(id=1), user=user2, response=resp2,
                             followup=SimpleNamespace(send=AsyncMock()))
    await cog.profil.callback(cog, inter2, None, None, None)
    kw2 = inter2.followup.send.await_args.kwargs
    assert isinstance(kw2["view"], LolProfileView)
    ext_btn = next(c for c in kw2["view"].children if getattr(c, "custom_id", "") == "lolp:extras")
    ext_inter = SimpleNamespace(user=user2, response=SimpleNamespace(send_message=AsyncMock()))
    await ext_btn.callback(ext_inter)
    assert isinstance(ext_inter.response.send_message.await_args.kwargs["view"], LolExtrasView)
