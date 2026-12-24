"""Tests LoL : web, partie en cours, carte récap, exploits, site communautaire."""
from __future__ import annotations

from lol_support import *  # noqa: F401,F403

def test_web_pages(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        r = c.get("/modules/lol")
        assert r.status_code == 200
        for label in ("Vue d'ensemble", "Membres liés", "Suivi & annonces", "Rôles de rang", "Équilibreur",
                      "Réglages", "Clé absente", "Aucun compte lié"):
            assert label in r.text, label
        assert "!" not in r.text.split("<main")[1].replace("<!--", "").replace("!=", "")
        r = c.get("/public/lol")
        assert r.status_code == 200 and "Personne n'est classé" in r.text


def test_web_with_data(client_factory, monkeypatch, tmp_path):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed(c)
    with client_factory(["lol"]) as c:
        r = c.get("/modules/lol")
        assert "Exampleplayer#EUW" in r.text and "Diamant II" in r.text and "Dernières parties suivies" in r.text
        assert "Victoire" in r.text
        pub = c.get("/public/lol").text
        assert "Red" in pub and "Diamant II" in pub
        assert "111" not in pub and PUUID_A not in pub  # vitrine sans identifiants
        # équilibreur depuis le web : 2 membres liés + 2 joueurs saisis
        r = c.post("/modules/lol/balance", data={"players": ["111", "222"], "extra": "Alice, Or II\nBob, Argent I"})
        assert r.status_code == 200 and "Équipes proposées" in r.text and "Mélanger autrement" in r.text
        r = c.post("/modules/lol/balance", data={"players": ["111"], "extra": "Alice, Or II\nBob"})
        assert "impair" in r.text


def test_web_posts(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        r = c.post("/modules/lol/settings", data={"platform": "kr", "api_key": "RGAPI-secret-123",
                                                   "unranked_value": "1300"}, follow_redirects=True)
        assert r.status_code == 200 and "Réglages et clé API enregistrés" in r.text
        assert "RGAPI-secret-123" not in r.text  # jamais réaffichée
        assert "Clé enregistrée, laisser vide pour la garder" in r.text
        cfg = asyncio.run(_cfg(c, mod))
        assert cfg["platform"] == "kr" and cfg["api_key"] == "RGAPI-secret-123"
        assert cfg["unranked_value"] == 1200  # réglé avec l'équilibreur, plus ici
        r = c.post("/modules/lol/settings", data={"platform": "euw1", "api_key": "pas-une-cle"}, follow_redirects=True)
        assert "RGAPI-" in r.text and "Clé invalide" in r.text
        r = c.post("/modules/lol/settings", data={"platform": "euw1", "clear_key": "on"}, follow_redirects=True)
        assert "clé du tableau de bord effacée" in r.text
        r = c.post("/modules/lol/tracking", data={"recap_channel": "1500000000000013865", "recaps_enabled": "on",
                                                   "live_enabled": "on", "weekly_hour": "20"}, follow_redirects=True)
        assert "Suivi et annonces enregistrés" in r.text
        cfg = asyncio.run(_cfg(c, mod))
        assert cfg["live_enabled"] and not cfg["rank_changes_enabled"] and cfg["weekly_hour"] == 20
        r = c.post("/modules/lol/tracking", data={"roles_form": "1", "rank_roles_enabled": "on", "role_GOLD": "123", "role_SILVER": "123"},
                   follow_redirects=True)
        assert "même rôle" in r.text
        r = c.post("/modules/lol/tracking", data={"roles_form": "1", "rank_roles_enabled": "on", "role_GOLD": "123", "role_IRON": "456"},
                   follow_redirects=True)
        assert "Suivi et annonces enregistrés" in r.text
        cfg = asyncio.run(_cfg(c, mod))
        assert cfg["rank_roles"] == {"GOLD": "123", "IRON": "456"} and cfg["rank_roles_enabled"]
        # liaison depuis le web : clé absente → message clair, rien de lié
        r = c.post("/modules/lol/link", data={"user_id": "111", "riot_id": "Exampleplayer#EUW"}, follow_redirects=True)
        assert "Liaison impossible" in r.text and "clé API Riot" in r.text
        r = c.post("/modules/lol/link", data={"user_id": "abc", "riot_id": "x"}, follow_redirects=True)
        assert "Choisis un membre" in r.text
        r = c.post("/modules/lol/test-key", follow_redirects=True)
        assert "clé API Riot" in r.text


def test_web_link_with_fake_riot(client_factory, monkeypatch):
    monkeypatch.setenv("RIOT_API_KEY", "RGAPI-test")
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        fake = FakeRiot()
        setup_account(fake)
        mod.riot.transport = fake
        mod.dd = FakeDD()
        r = c.post("/modules/lol/link", data={"user_id": "111", "riot_id": "Exampleplayer#EUW", "display_name": "Red"},
                   follow_redirects=True)
        assert "Compte Exampleplayer#EUW lié" in r.text
        r = c.post("/modules/lol/member/111/notify", follow_redirects=True)
        assert "Récaps activés" in r.text
        fake.add(f"entries/by-puuid/{PUUID_A}", entries("PLATINUM", "III", 20))
        r = c.post("/modules/lol/member/111/refresh", follow_redirects=True)
        assert "Platine III · 20 LP" in r.text
        r = c.post("/modules/lol/member/111/unlink", follow_redirects=True)
        assert "Compte délié" in r.text
        assert all("X-Riot-Token" not in u for u in fake.calls)


def test_live_card_ten_players_grouped_with_averages():
    game = _game10()
    ranks = {PUUID_A: {"tier": "GOLD", "rank": "II", "leaguePoints": 57, "wins": 48, "losses": 41},
             "p1": {"tier": "GOLD", "rank": "IV", "leaguePoints": 0, "wins": 10, "losses": 10},
             "p2": {}, "p3": None,
             "p5": {"tier": "SILVER", "rank": "I", "leaguePoints": 20, "wins": 5, "losses": 5}}
    e = embeds.live(game, [{"display_name": "Exampleplayer", "puuid": PUUID_A}], FakeDD(), ranks=ranks)
    assert [f.name for f in e.fields][:2] == ["🟦 Équipe bleue · moyenne Or III", "🟥 Équipe rouge · moyenne Argent I"]
    assert len(e.fields) == 3 and "estimation" in e.fields[2].name.lower()
    blue = e.fields[0].value.split("\n")
    red = e.fields[1].value.split("\n")
    assert len(blue) == 5 and len(red) == 5
    assert blue[0].startswith("**▸ Ahri · Exampleplayer") and "Or II · 57 LP · 54 %" in blue[0]
    assert "Non classé" in blue[2] and blue[3].endswith("· ?") and blue[4].endswith("· ?")
    assert "Argent I · 20 LP · 50 %" in red[0]
    e2 = embeds.live(game, [], FakeDD(), ranks={})
    assert e2.fields[0].name.endswith("moyenne ?")


async def test_live_ranks_budget_and_cache(lol):
    game = _game10()
    for i in range(1, 10):
        lol.fake.add(f"entries/by-puuid/p{i}", entries("SILVER", "I", 10))
    lol.fake.add(f"entries/by-puuid/{PUUID_A}", entries())
    ranks = await lol.live_ranks(game, "euw1")
    assert len(ranks) == 10 and ranks["p1"]["tier"] == "SILVER" and ranks[PUUID_A]["tier"] == "GOLD"
    assert sum("entries/by-puuid" in c for c in lol.fake.calls) == 10
    await lol.live_ranks(game, "euw1")  # cache : aucun nouvel appel
    assert sum("entries/by-puuid" in c for c in lol.fake.calls) == 10
    # budget bas : la carte s'affiche, rangs manquants inconnus
    lol.riot.cache.clear()
    lol.riot.limiter.stamps.extend([lol.riot.limiter.clock()] * 80)
    before = len(lol.fake.calls)
    ranks = await lol.live_ranks(game, "euw1")
    assert all(v is None for v in ranks.values()) and len(lol.fake.calls) - before <= 1


def test_live_channel_fallback():
    assert LolModule.live_channel_id({"live_channel": "42", "recap_channel": "7"}) == "42"
    assert LolModule.live_channel_id({"live_channel": "", "recap_channel": "7"}) == "7"
    assert LolModule.default_config["live_channel"] == ""


async def test_live_posted_in_live_channel_then_edited_at_end(lol):
    await _linked(lol)
    used, msgs = [], {}

    class Chan:
        def __init__(self, cid):
            self.id = cid

        async def send(self, content=None, **kw):
            m = _Msg(kw.get("embed"), self, len(msgs) + 1)
            msgs[m.id] = m
            return m

        async def fetch_message(self, mid):
            return msgs[mid]

    async def _channel(cid):
        used.append(str(cid))
        return Chan(int(cid))

    lol._channel = _channel
    await lol.update_config(live_enabled=True, live_channel="555", recap_channel="777")
    game = _game10()
    lol.fake.add(f"entries/by-puuid/{PUUID_A}", entries())
    row = await lol.repo.get(111)
    assert await lol.announce_live(row, game, await lol.get_config(), NOW)
    assert not await lol.announce_live(row, game, await lol.get_config(), NOW)  # une seule fois par partie
    assert used == ["555"] and msgs[1].embeds[0].fields[0].name.startswith("🟦 Équipe bleue")
    # repli sur le salon des récaps
    await lol.update_config(live_channel="")
    assert await lol.announce_live(row, _game10(gid=1), await lol.get_config(), NOW)
    assert used[-1] == "777"
    # fin de partie : récap publié puis annonce live modifiée
    players = [participant(PUUID_A, 103, "Ahri", 100, True, 10, 2, 8)]
    m = logic.trim_match(match("EUW1_7123456789", players=players))
    assert await lol.post_recap(m, now=NOW)
    assert await lol.finish_live(m)
    e = msgs[1].embeds[0]
    assert e.title == "Partie terminée : Victoire"
    assert "voir le récap" in e.description and "/777/" in e.description
    assert len(e.fields) == 2  # équipes conservées
    assert not await lol.finish_live(m)  # une seule modification


def test_card_png_victory_and_defeat():
    for win in (True, False):
        data = lolcard.build_card_data(_card_match(win), [ROW_A], FakeDD())
        assert data["outcome"] == ("Victoire" if win else "Défaite") and data["win"] is win
        png = lolcard.render_match_card(data)
        assert png[:8] == PNG_SIG and _png_size(png) == (1000, 420)


def test_card_items_missing_and_icons():
    m = _card_match(items=False)
    assert not logic.participant(m, PUUID_A).get("item0")
    data = lolcard.build_card_data(m, [ROW_A], FakeDD())
    assert data["rows"][0]["items"] == [None] * 7 and data["rows"][0]["champ_icon"] is None  # repli initiale
    assert lolcard.render_match_card(data)[:8] == PNG_SIG
    m = _card_match()
    assert logic.participant(m, PUUID_A)["item0"] == 3089  # objets conservés par trim_match
    icons = {("item", "3089"): _icon_png(), ("champion", "Ahri"): _icon_png((40, 90, 200)),
             ("item", "3020"): b"pas une image"}  # icône corrompue → case grisée
    data = lolcard.build_card_data(m, [ROW_A], FakeDD(), icons)
    row = data["rows"][0]
    assert row["items"][0] and row["items"][2] is None and row["champ_icon"]
    assert lolcard.render_match_card(data)[:8] == PNG_SIG


def test_card_lp_change():
    before = {"solo_tier": "GOLD", "solo_division": "II", "solo_lp": 57}
    after = {"solo_tier": "GOLD", "solo_division": "I", "solo_lp": 12}
    lp = lolcard.lp_change(before, after)
    assert lp["delta"] == "+55 LP" and "→" in lp["rank"]
    assert lolcard.lp_change(after, before)["delta"] == "−55 LP"
    assert lolcard.lp_change(None, after) is None and lolcard.lp_change({"solo_tier": None}, after) is None
    data = lolcard.build_card_data(_card_match(), [ROW_A], FakeDD(), lp={"111": lp})
    assert data["rows"][0]["lp"] == lp
    assert lolcard.render_match_card(data)[:8] == PNG_SIG
    assert lolcard.build_card_data(_card_match(), [ROW_A], FakeDD())["rows"][0]["lp"] is None


def test_card_friends_rows():
    players = [participant(PUUID_A, 103, "Ahri", 100, True, 7, 2, 9),
               participant(PUUID_B, 64, "LeeSin", 100, True, 4, 3, 12)] + [
        participant(f"o{i}", i + 1, f"C{i}", 100 if i < 3 else 200, i < 3, 1, 1, 1) for i in range(8)]
    m = logic.trim_match(match("EUW1_F", players=players))
    rows = [ROW_A, {"user_id": "222", "puuid": PUUID_B, "display_name": "Keen"}]
    data = lolcard.build_card_data(m, rows, FakeDD())
    assert data["outcome"] == "Partie entre amis · Victoire" and [r["name"] for r in data["rows"]] == ["Exampleplayer", "Keen"]
    png = lolcard.render_match_card(data)
    assert png[:8] == PNG_SIG and _png_size(png)[1] == lolcard.HEADER_H + 2 * lolcard.MULTI_ROW_H + 12


async def test_icon_cache_no_redownload(tmp_path):
    calls = []

    class Http:
        async def get(self, url, headers):
            calls.append(url)
            return (200, {}, _icon_png()) if "3089" in url else (404, {}, b"")

    dd = SimpleNamespace(directory=tmp_path, version="16.23.1", http=Http(), champions={}, spells={})
    lolcard._failed.clear()
    got = await lolcard.fetch_icons(dd, [("item", "3089"), ("item", "9999")])
    assert list(got) == [("item", "3089")] and (tmp_path / "img/item/3089.png").exists()
    await lolcard.fetch_icons(dd, [("item", "3089"), ("item", "9999")])
    assert len(calls) == 2  # cache disque + échec mémorisé : aucun nouvel appel
    assert await lolcard.fetch_icons(FakeDD(), [("item", "1")]) == {}  # sans cache disque : rien


async def test_recap_with_image_and_fallback(lol, monkeypatch):
    await _linked(lol)
    ch = FileChannel()
    monkeypatch.setattr(lol, "_channel", lambda _cid: asyncio.sleep(0, ch))
    assert await lol.post_recap(_card_match(), now=NOW)
    assert ch.files[0] is not None and ch.files[0].filename == "recap.png"
    assert ch.sent[0].image.url == "attachment://recap.png"

    def boom(_data):
        raise RuntimeError("Pillow en panne")
    monkeypatch.setattr(lolcard, "render_match_card", boom)
    m = _card_match()
    m["metadata"]["matchId"] = "EUW1_C2"
    assert await lol.post_recap(m, now=NOW)  # repli : embed texte seul
    assert ch.files[1] is None and ch.sent[1].image.url is None and ch.sent[1].title == "Victoire de Exampleplayer"
    await lol.update_config(recap_image=False)
    m["metadata"]["matchId"] = "EUW1_C3"
    monkeypatch.undo()
    monkeypatch.setattr(lol, "_channel", lambda _cid: asyncio.sleep(0, ch))
    assert await lol.post_recap(m, now=NOW) and ch.files[2] is None


def test_trim_keeps_feat_fields():
    m = match(players=[participant(PUUID_A, 103, "Ahri", 100, True, 7, 2, 9, quadraKills=1, tripleKills=2,
                                   firstBloodKill=True, largestKillingSpree=8)])
    p = logic.trim_match(m)["info"]["participants"][0]
    assert p["quadraKills"] == 1 and p["tripleKills"] == 2 and p["firstBloodKill"] is True
    assert p["largestKillingSpree"] == 8


def test_feats_multikills_and_options():
    f = logic.detect_feats(_p(pentaKills=1, quadraKills=2), [])
    assert _kinds(f) == ["penta"] and f[0]["legendary"]
    assert _kinds(logic.detect_feats(_p(quadraKills=1, tripleKills=1), [])) == ["quadra"]
    assert logic.detect_feats(_p(tripleKills=1), []) == []  # triple désactivé par défaut
    kinds = logic.feat_kinds({"feat_kinds": {"triple": True, "penta": False}})
    assert _kinds(logic.detect_feats(_p(tripleKills=1), [], kinds=kinds)) == ["triple"]
    assert logic.detect_feats(_p(pentaKills=1), [], kinds=kinds) == []


def test_feats_perfect_godlike_firstblood_cs():
    assert "perfect" in _kinds(logic.detect_feats(_p(kills=4, deaths=0, assists=6), []))
    assert "perfect" not in _kinds(logic.detect_feats(_p(kills=4, deaths=0, assists=5), []))
    assert "perfect" not in _kinds(logic.detect_feats(_p(kills=20, deaths=1, assists=5), []))
    assert "godlike" in _kinds(logic.detect_feats(_p(largestKillingSpree=10), []))
    assert "godlike" not in _kinds(logic.detect_feats(_p(largestKillingSpree=9), []))
    assert "first_blood" in _kinds(logic.detect_feats(_p(firstBloodKill=True), []))
    assert "cs10" in _kinds(logic.detect_feats(_p(totalMinionsKilled=300), [], duration=1800))
    assert "cs10" not in _kinds(logic.detect_feats(_p(totalMinionsKilled=299), [], duration=1800))
    assert logic.detect_feats(_p(pentaKills=1, gameEndedInEarlySurrender=True), []) == []


def test_feats_streaks_and_tilt():
    assert "win_streak" in _kinds(logic.detect_feats(_p(), [False, True, True]))
    assert "win_streak" not in _kinds(logic.detect_feats(_p(), [True, True, True]))  # 4 : pas un palier
    assert "win_streak" in _kinds(logic.detect_feats(_p(), [True] * 9))
    loss = _p(win=False)
    assert _kinds(logic.detect_feats(loss, [True] + [False] * 4)) == ["tilt"]
    assert logic.detect_feats(loss, [False] * 5) == []  # une seule fois par série
    assert logic.detect_feats(loss, [False] * 4, kinds=logic.feat_kinds({"feat_kinds": {"tilt": False}})) == []
    f = logic.detect_feats(_p(), [False] * 3, queue_id=420, lp_delta="+21 LP")
    assert "lp_comeback" in _kinds(f) and "+21 LP" in f[-1]["detail"]
    assert "lp_comeback" not in _kinds(logic.detect_feats(_p(), [False] * 3, queue_id=450))
    assert logic.results_history([{"win": True, "remake": True}, {"win": False, "remake": False}, None]) == [False]


async def test_feats_in_recap_and_dedup(lol):
    await _feat_linked(lol)
    await lol.update_config(recap_image=False)
    players = [participant(PUUID_A, 103, "Ahri", 100, True, 12, 0, 8, pentaKills=1)] + [
        participant(f"o{i}", i + 1, f"C{i}", 100 if i < 4 else 200, i < 4, 1, 3, 2) for i in range(9)]
    m = match(mid="EUW1_9", players=players)
    assert await lol.post_recap(m, now=NOW)
    emb = lol.channel_out.sent[-1]
    field = [f for f in emb.fields if f.name == "Exploits"][0]
    assert "Pentakill" in field.value and "Partie parfaite" in field.value
    assert await lol.match_feats(m, [await lol.repo.get("111")], await lol.get_config()) == []  # anti-doublon
    data = await lol.feats_overview("111")
    assert data["counts"] == {"penta": 1, "perfect": 1}
    counters = await lol.community_feat_counters()
    assert counters[0]["penta"] == 1 and counters[0]["quadra"] == 0


async def test_feats_disabled_and_standalone(lol):
    await _feat_linked(lol)
    players = [participant(PUUID_A, 103, "Ahri", 100, True, 5, 1, 2, quadraKills=1)] + [
        participant(f"o{i}", i + 1, f"C{i}", 100 if i < 4 else 200, i < 4, 1, 3, 2) for i in range(9)]
    await lol.update_config(feats_enabled=False)
    assert not await lol.post_feats(match(mid="EUW1_10", players=players), now=NOW)
    await lol.update_config(feats_enabled=True)
    assert await lol.post_feats(match(mid="EUW1_10", players=players), now=NOW)
    assert "Quadrakill" in lol.channel_out.sent[-1].title
    assert not await lol.post_feats(match(mid="EUW1_10", players=players), now=NOW)


async def test_feats_win_streak_from_history(lol):
    await _feat_linked(lol)
    for i in range(2):
        m = match(mid=f"EUW1_2{i}", end_offset=5000 - i * 1000)
        await lol.repo.save_match(m["metadata"]["matchId"], m, logic.match_end_ts(m["info"]), NOW)
        await lol.repo.mark_seen("111", [m["metadata"]["matchId"]], NOW)
    m = match(mid="EUW1_30")
    assert await lol.member_results("111", m) == [True, True]
    found = await lol.match_feats(m, [await lol.repo.get("111")], await lol.get_config())
    assert "win_streak" in [x["feat"] for x in found[0][1]]


async def test_command_exploits(lol):
    from discordiabot.modules.lol.cog import LolCog
    await lol.repo.add_feat("111", "EUW1_1", "penta", NOW)
    sent = {}

    class Resp:
        def is_done(self):
            return False

        async def send_message(self, content=None, **kw):
            sent.update(kw)

    inter = SimpleNamespace(response=Resp(), guild=SimpleNamespace(name="Example Guild"))
    cog = LolCog.__new__(LolCog)
    cog.module, cog.core = lol, lol.core
    await LolCog.exploits.callback(cog, inter, None)
    assert "Pentakill : 1" in sent["embed"].fields[0].value and sent["ephemeral"] is False


def test_community_aggregations():
    games = [_g("1", "m1", 10, 2, 5, True, 1), _g("1", "m2", 2, 6, 4, False, 2, 64, "LeeSin"),
             _g("1", "m3", 6, 0, 6, True, 3, penta=1), _g("1", "m4", 0, 0, 0, False, 4, remake=True),
             _g("2", "m1", 3, 3, 3, True, 1), _g("2", "m5", 20, 4, 2, True, 5, 64, "LeeSin")]
    t = community.totals([g for g in games if g["user_id"] == "1"])
    assert t["games"] == 3 and t["wins"] == 2 and t["winrate"] == 67
    assert t["kda"] == round((18 + 15) / 8, 2) and t["cs_per_min"] == 6.0
    champs = community.by_champion(games)
    assert [c["champion"] for c in champs] == ["Ahri", "LeeSin"]
    assert champs[1]["games"] == 2 and champs[1]["winrate"] == 50 and champs[1]["players"][0]["games"] == 1
    rec = community.records(games)
    assert rec["kda"]["value"] == 12.0 and rec["kda"]["user_id"] == "1"
    assert rec["kills"]["value"] == 20 and rec["kills"]["user_id"] == "2"
    assert rec["streak"]["value"] == 2 and rec["pentas"]["value"] == 1
    assert community.longest_win_streak(games[:4]) == 1
    assert community.teammates("1", games) == [{"user_id": "2", "games": 1, "wins": 1, "allied": 1, "winrate": 100}]
    assert community.records([])["kda"] is None
    assert community.slugify("Rédding ton", "EUW") == "redding-ton-euw"
    slugs = community.assign_slugs([{"user_id": "a", "game_name": "X", "tag_line": "1", "linked_at": 1},
                                    {"user_id": "b", "game_name": "x", "tag_line": "1", "linked_at": 2}])
    assert slugs == {"a": "x-1", "b": "x-1-2"}


def test_icon_file_no_traversal(tmp_path):
    (tmp_path / "img" / "champion").mkdir(parents=True)
    (tmp_path / "img" / "champion" / "Ahri.png").write_bytes(PNG)
    (tmp_path / "secret.png").write_bytes(b"x")
    assert lol_public.icon_file(tmp_path, "champion", "Ahri") is not None
    for kind, name in [("champion", "../../secret"), ("..", "secret"), ("champion", "Absent"),
                       ("champion", "a/b"), ("profileicon", ""), ("champion", "..")]:
        assert lol_public.icon_file(tmp_path, kind, name) is None
    assert lol_public.icon_file(None, "champion", "Ahri") is None


def test_public_site(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed(c)
    with client_factory(["lol"]) as c:
        home = c.get("/public/lol").text
        assert "Classement du serveur" in home and "Records du serveur" in home and "Champions les plus joués" in home
        assert "/public/lol/joueur/exampleplayer-euw" in home
        assert "111" not in home and PUUID_A not in home
        r = c.get("/public/lol/joueur/exampleplayer-euw")
        assert r.status_code == 200 and "Historique des parties" in r.text and "Victoire" in r.text
        assert "Diamant II" in r.text and "Ahri" in r.text and PUUID_A not in r.text
        assert c.get("/public/lol/joueur/inconnu-euw").status_code == 404
        assert c.get("/public/lol/joueur/111").status_code == 404
        ch = c.get("/public/lol/champions")
        assert ch.status_code == 200 and "Ahri" in ch.text and "Meilleurs joueurs" in ch.text
        assert c.get("/public/lol/icone/champion/..%2F..%2Fmeta.png").status_code == 404
        assert c.get("/public/lol/icone/autre/Ahri.png").status_code == 404
        mod = c.core.modules["lol"]

        async def hide():
            return await mod.toggle_private(111)
        assert c.portal.call(hide) is True
        assert c.get("/public/lol/joueur/exampleplayer-euw").status_code == 404
        home = c.get("/public/lol").text
        assert "Exampleplayer#EUW" not in home and "Keen" in home

        async def unhide_and_close():
            await mod.toggle_private(111)
            await mod.update_config(public_profiles=False)
        c.portal.call(unhide_and_close)
        assert c.get("/public/lol/joueur/exampleplayer-euw").status_code == 404
        assert "/public/lol/joueur/" not in c.get("/public/lol").text


async def test_toggle_private(lol):
    assert await lol.toggle_private(999) is None
    await lol.repo.upsert(5, puuid="p5", game_name="A", tag_line="B", linked_at=NOW)
    assert await lol.toggle_private(5) is True and await lol.repo.hidden_ids() == {"5"}
    assert await lol.toggle_private(5) is False and await lol.repo.hidden_ids() == set()


def test_asset_file_whitelist(tmp_path):
    (tmp_path / "img" / "splash").mkdir(parents=True)
    (tmp_path / "img" / "splash" / "Ahri.jpg").write_bytes(JPG)
    assert lol_assets.asset_file(tmp_path, "splash", "Ahri") is not None
    assert lol_assets.asset_file(tmp_path, "skin", "Ahri") is None
    assert lol_assets.asset_file(tmp_path, "splash", "../Ahri") is None
    assert lol_assets.asset_file(tmp_path, "item", "3031", must_exist=False).name == "3031.png"


async def test_image_preload_simulated(tmp_path):
    http = _FakeImgHttp()
    dd = SimpleNamespace(directory=tmp_path, version="16.23.1", http=http,
                         champions={"103": {"id": "Ahri", "name": "Ahri"}, "1": {"id": "Absent", "name": "X"}})
    cache = lol_assets.ImageCache(dd)
    keys = lol_assets.champion_keys(dd) + [("splash", "Ahri"), ("loading", "Ahri"), ("bad", "x"), ("item", "../x")]
    assert cache.schedule(keys) == 4
    assert cache.schedule(keys) == 0  # dédupliqué pendant le téléchargement
    await cache.wait()
    assert (tmp_path / "img" / "champion" / "Ahri.png").read_bytes() == PNG
    assert (tmp_path / "img" / "splash" / "Ahri.jpg").is_file() and (tmp_path / "img" / "loading" / "Ahri.jpg").is_file()
    assert any(u.endswith("/cdn/img/champion/splash/Ahri_0.jpg") for u in http.urls)
    assert cache.errors == 1 and not cache.running
    assert cache.schedule(keys) == 0  # présent ou en échec : rien à refaire
    assert lol_assets.ImageCache(SimpleNamespace(directory=tmp_path, version="", http=http)).schedule(keys) == 0


async def test_corrupt_images_ignored_and_redownloaded(tmp_path):
    d = tmp_path / "img" / "champion"
    d.mkdir(parents=True)
    (d / "Ahri.png").write_bytes(b"x")  # 1 octet : corrompu
    (d / "Lux.png").write_bytes(b"<html>" + b"0" * 400)  # mauvais en-tête
    assert lol_assets.asset_file(tmp_path, "champion", "Ahri") is None and not (d / "Ahri.png").exists()
    assert lol_assets.asset_file(tmp_path, "champion", "Lux") is None and not (d / "Lux.png").exists()
    (d / "Ahri.png").write_bytes(b"x")
    http = _FakeImgHttp()
    cache = lol_assets.ImageCache(SimpleNamespace(directory=tmp_path, version="16.23.1", http=http, champions={}))
    assert cache.schedule([("champion", "Ahri")]) == 1
    await cache.wait()
    assert (d / "Ahri.png").read_bytes() == PNG and not list(d.glob("*.part"))

    class Bad:
        async def get(self, url, headers):
            return 200, {"content-type": "text/html"}, PNG
    c2 = lol_assets.ImageCache(SimpleNamespace(directory=tmp_path, version="1", http=Bad(), champions={}))
    c2.schedule([("champion", "Zed")])
    await c2.wait()
    assert c2.errors == 1 and not (d / "Zed.png").exists()
    assert not lol_assets.valid_image(b"\x89PNG\r\n\x1a\n", "png") and lol_assets.valid_image(JPG, "jpg")


def test_public_images_rendered(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed(c)
    with client_factory(["lol"]) as c:
        d = c.core.modules["lol"].dd.directory / "img"
        for kind, name, ext in [("champion", "Ahri", "png"), ("splash", "Ahri", "jpg"), ("loading", "Ahri", "jpg")]:
            (d / kind).mkdir(parents=True, exist_ok=True)
            (d / kind / f"{name}.{ext}").write_bytes(PNG if ext == "png" else JPG)
        home = c.get("/public/lol").text
        from discordiabot.modules.lol.public import ICON_REV
        assert f'src="/public/lol/icone/splash/Ahri.jpg?v={ICON_REV}"' in home and "/public/lol/icone/champion/Ahri.png" in home
        assert f'src="/public/lol/icone/loading/Ahri.jpg?v={ICON_REV}"' in c.get("/public/lol/champions").text
        assert "/public/lol/icone/splash/Ahri.jpg" in c.get("/public/lol/joueur/exampleplayer-euw").text
        r = c.get("/public/lol/icone/splash/Ahri.jpg")
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
        assert c.get("/public/lol/icone/splash/Ahri.png").status_code == 404
        assert c.get("/public/lol/icone/skin/Ahri.jpg").status_code == 404
        assert c.get("/public/lol/icone/splash/..%2F..%2Fmeta.jpg").status_code == 404
        assert c.get("/public/lol/static/Cinzel.ttf").status_code == 200
        assert c.get("/public/lol/static/..%2Fpublic.py").status_code == 404
