"""Tests LoL : Riot ID, limiteur, profil, rangs, module, équilibreur, classement."""
from __future__ import annotations

from lol_support import *  # noqa: F401,F403

# --- Riot ID et routage --------------------------------------------------------------------------------
@pytest.mark.parametrize("raw,expected", [
    ("Caps#EUW", ("Caps", "EUW")),
    ("  Le Sanglier  # 1234 ", ("Le Sanglier", "1234")),
    ("Nom#Avec#Diese#EUW", ("Nom#Avec#Diese", "EUW")),
    ("Élodie＃FR1", ("Élodie", "FR1")),
])
def test_parse_riot_id_ok(raw, expected):
    assert logic.parse_riot_id(raw) == expected


@pytest.mark.parametrize("raw", ["Caps", "#EUW", "Ca#EUW", "Caps#", "Caps#TOOLONG", "x" * 17 + "#EUW", "Caps#E!"])
def test_parse_riot_id_errors(raw):
    with pytest.raises(logic.RiotIdError):
        logic.parse_riot_id(raw)


def test_routing():
    assert logic.region_for("euw1") == "europe"
    assert logic.region_for("tr1") == "europe" and logic.region_for("ru") == "europe"
    assert logic.region_for("na1") == "americas" and logic.region_for("la2") == "americas"
    assert logic.region_for("kr") == "asia" and logic.region_for("jp1") == "asia"
    assert logic.region_for("oc1", "account") == "americas"
    assert logic.region_for("oc1", "match") == "sea"
    assert logic.normalize_platform("EUN1") == "eun1"
    assert logic.normalize_platform("mars") == "euw1"
    assert logic.platform_host("kr") == "https://kr.api.riotgames.com"
    assert logic.region_host("euw1", "match") == "https://europe.api.riotgames.com"


async def test_limiter_short_window():
    c = Clock()
    lim = RateLimiter([(20, 1.0), (100, 120.0)], clock=c, sleep=c.sleep)
    for _ in range(20):
        await lim.acquire()
    assert c.t == 1000.0
    await lim.acquire()  # 21e : attend la fin de la fenêtre d'une seconde
    assert 1.0 <= c.t - 1000.0 < 1.1
    assert lim.count(1.0) <= 20


async def test_limiter_long_window():
    c = Clock()
    lim = RateLimiter([(20, 1.0), (100, 120.0)], clock=c, sleep=c.sleep)
    for _ in range(100):
        await lim.acquire()
    assert lim.count(120.0) == 100
    start = c.t
    await lim.acquire()  # 101e : doit attendre que la plus ancienne sorte de la fenêtre de 2 min
    assert c.t - 1000.0 >= 120.0
    assert c.t > start
    # jamais plus de 100 requêtes dans une fenêtre de 120 s, jamais plus de 20 dans une seconde
    stamps = list(lim.stamps)
    for s in stamps:
        assert sum(1 for x in stamps if s <= x < s + 120.0) <= 100
        assert sum(1 for x in stamps if s <= x < s + 1.0) <= 20


async def test_limiter_background_reserve_and_fail_fast():
    c = Clock()
    lim = RateLimiter([(20, 1.0), (100, 120.0)], clock=c, sleep=c.sleep, background_reserve=30)
    for i in range(70):
        await lim.acquire(background=True)
        c.t += 0.06  # étalé : la petite fenêtre ne bloque pas
    with pytest.raises(RateLimited):
        await lim.acquire(background=True)  # la réserve de 30 est laissée aux commandes
    await lim.acquire()  # une commande passe tout de suite
    assert lim.count(120.0) == 71


async def test_limiter_penalty_and_headers():
    c = Clock()
    lim = RateLimiter(clock=c, sleep=c.sleep)
    lim.penalize(7)
    await lim.acquire()
    assert c.t >= 1007.0
    lim.update_limits("500:10,30000:600")
    assert lim.limits == [(500, 10.0), (30000, 600.0)]
    lim.update_limits("n'importe quoi")
    assert lim.limits == [(500, 10.0), (30000, 600.0)]


async def test_client_429_retry_after():
    c = Clock()
    lim = RateLimiter(clock=c, sleep=c.sleep)
    responses = [(429, {"Retry-After": "5", "X-Rate-Limit-Type": "application"}, b"{}"),
                 (200, {"X-App-Rate-Limit": "20:1,100:120"}, json.dumps(account()).encode())]
    seen = []

    async def transport(url, headers):
        seen.append(headers["X-Riot-Token"])
        return responses.pop(0)

    async def key():
        return "RGAPI-abc"

    client = RiotClient(key, transport=transport, limiter=lim, sleep=c.sleep, clock=c)
    acc = await client.account_by_riot_id("Exampleplayer", "EUW", "euw1")
    assert acc["puuid"] == PUUID_A
    assert c.t >= 1005.0  # Retry-After respecté
    assert seen == ["RGAPI-abc", "RGAPI-abc"]
    # en tâche de fond, un 429 n'est pas réessayé : le suivi est reporté
    responses[:] = [(429, {"Retry-After": "3"}, b"{}")]
    with pytest.raises(RateLimited):
        await client.match_ids(PUUID_A, "euw1", background=True)


async def test_client_key_states():
    async def none():
        return None

    client = RiotClient(none, transport=FakeRiot(), sleep=_nosleep)
    with pytest.raises(KeyMissing):
        await client.summoner(PUUID_A, "euw1")
    assert client.key_state == "missing"

    calls = []

    async def forbidden(url, headers):
        calls.append(url)
        return 403, {}, b'{"status":{"message":"Forbidden","status_code":403}}'

    async def key():
        return "RGAPI-expired"

    client = RiotClient(key, transport=forbidden, sleep=_nosleep)
    with pytest.raises(KeyRejected):
        await client.summoner(PUUID_A, "euw1")
    assert client.key_state == "invalid"
    with pytest.raises(KeyRejected):  # même clé : pas de nouvel appel pendant 10 min
        await client.summoner(PUUID_A, "euw1")
    assert len(calls) == 1
    assert "expiré" in error_text(KeyRejected("x"))


async def test_client_cache_and_404():
    fake = FakeRiot()
    fake.add("by-riot-id/Exampleplayer/EUW", account())

    async def key():
        return "RGAPI-k"

    client = RiotClient(key, transport=fake, sleep=_nosleep)
    a1 = await client.account_by_riot_id("Exampleplayer", "EUW", "euw1")
    a2 = await client.account_by_riot_id("exampleplayer", "euw", "euw1")  # même compte, cache 24 h
    assert a1 == a2 and len(fake.calls) == 1
    assert "europe.api.riotgames.com/riot/account/v1/accounts/by-riot-id/Exampleplayer/EUW" in fake.calls[0]
    assert await client.active_game(PUUID_A, "euw1") is None  # 404 = pas en partie
    assert "euw1.api.riotgames.com/lol/spectator/v5/active-games/by-summoner/" in fake.calls[-1]


def test_ttl_cache_expiry():
    c = Clock()
    cache = TTLCache(clock=c)
    cache.set(("rank", "p"), [1], 600)
    assert cache.get(("rank", "p")) == (True, [1])
    c.t += 601
    assert cache.get(("rank", "p")) == (False, None)


async def test_ddragon_disk_cache(tmp_path):
    class Http:
        def __init__(self):
            self.calls = []

        async def get(self, url, headers):
            self.calls.append(url)
            if url.endswith("versions.json"):
                return 200, {}, b'["16.23.1", "16.22.1"]'
            if "champion.json" in url:
                assert "/fr_FR/" in url
                return 200, {}, json.dumps({"data": {"Ahri": {"key": "103", "id": "Ahri", "name": "Ahri"},
                                                     "MonkeyKing": {"key": "62", "id": "MonkeyKing",
                                                                    "name": "Wukong"}}}).encode()
            return 200, {}, json.dumps({"data": {"SummonerFlash": {"key": "4", "id": "SummonerFlash",
                                                                   "name": "Saut éclair"}}}).encode()

    http = Http()
    dd = DataDragon(tmp_path / "dd", http, clock=lambda: NOW)
    assert await dd.refresh()
    assert dd.champion_name(62) == "Wukong"
    assert dd.champion_icon(62).endswith("/cdn/16.23.1/img/champion/MonkeyKing.png")
    assert dd.profile_icon(5432).endswith("/img/profileicon/5432.png")
    assert dd.spell_name(4) == "Saut éclair"
    n = len(http.calls)
    assert await dd.refresh()  # moins de 24 h : rien n'est retéléchargé
    assert len(http.calls) == n
    dd2 = DataDragon(tmp_path / "dd", http, clock=lambda: NOW)
    assert dd2.champion_name("103") == "Ahri"  # relu depuis le disque


# --- profil et rangs -----------------------------------------------------------------------------------
def test_rank_formatting():
    assert logic.format_rank("GOLD", "II", 57) == "Or II · 57 LP"
    assert logic.format_rank("MASTER", "I", 120) == "Maître · 120 LP"
    assert logic.format_rank(None) == "Non classé"
    assert logic.format_rank("EMERALD", "IV", emoji=True).startswith("💚 Émeraude IV")
    assert logic.format_record(48, 41) == "48 V / 41 D (53,9 %)"
    assert logic.format_record(1, 1) == "1 V / 1 D (50 %)"
    assert logic.format_record(0, 0) == "Aucune partie"
    assert logic.rank_points("GOLD", "IV", 0) == 1200
    assert logic.rank_points("GOLD", "I", 99) == 1599
    assert logic.rank_points("MASTER", "I", 250) == 3050
    assert logic.rank_points("CHALLENGER", "I", 1200) > logic.rank_points("GRANDMASTER", "I", 600)
    assert logic.rank_change("GOLD", "I", "PLATINUM", "IV") == "promotion"
    assert logic.rank_change("GOLD", "I", "GOLD", "II") == "relegation"
    assert logic.rank_change("GOLD", "I", "GOLD", "I") is None
    assert logic.rank_change(None, None, "SILVER", "II") == "placement"
    assert logic.rank_change("MASTER", "I", "GRANDMASTER", "I") == "promotion"


def test_profile_embed():
    data = {"account": account(), "platform": "euw1", "level": 312, "icon": 5432, "entries": entries(),
            "masteries": [{"championId": 103, "championLevel": 7, "championPoints": 245_300}],
            "recent": [logic.summarize(match(), PUUID_A)], "member_name": "Red"}
    e = embeds.profile(data, FakeDD())
    assert e.title == "Exampleplayer#EUW"
    assert "Niveau **312**" in e.description
    fields = {f.name: f.value for f in e.fields}
    assert "Or II · 57 LP" in fields["Classée solo/duo"] and "48 V / 41 D (53,9 %)" in fields["Classée solo/duo"]
    assert "Argent I" in fields["Classée flexible"]
    assert "**Ahri** · niv. 7 · 245 k pts" in fields["Meilleures maîtrises"]
    assert any(n.startswith("Dernières parties") for n in fields)
    assert e.color.value == logic.TIER_COLOR["GOLD"]


# --- résumés de parties --------------------------------------------------------------------------------
def test_summary_kda_cs():
    m = logic.trim_match(match())
    s = logic.summarize(m, PUUID_A)
    assert (s["kills"], s["deaths"], s["assists"]) == (7, 2, 9)
    assert s["kda"] == 8.0 and s["kda_text"] == "8,00 KDA"
    assert s["cs"] == 192 and s["cs_per_min"] == 6.4  # 192 CS en 30 min
    assert s["result"] == "Victoire" and s["queue"] == "Classée solo/duo"
    assert s["duration_text"] == "30 min 00 s"
    assert s["damage"] == 24300 and s["vision"] == 31
    assert s["kill_participation"] == round(100 * 16 / (7 + 3 * 4))
    assert "perks" not in m["info"]["participants"][0]  # réduit avant stockage (objets conservés pour la carte)
    assert logic.summarize(m, "inconnu") is None


def test_summary_perfect_and_remake():
    p = participant(PUUID_A, 64, "LeeSin", 100, False, 0, 0, 1, gameEndedInEarlySurrender=True)
    s = logic.summarize(match(players=[p], duration=200, queue=450), PUUID_A)
    assert s["kda"] is None and s["kda_text"] == "KDA parfait"
    assert s["result"] == "Remake" and s["queue"] == "ARAM"
    line = logic.summary_line(s, "Lee Sin")
    assert line.startswith("⚪ **Lee Sin** 0/0/1")
    # anciennes parties : durée en millisecondes sans gameEndTimestamp
    info = {"gameDuration": 1_800_000, "gameCreation": 1}
    assert logic.duration_seconds(info) == 1800


def test_new_match_detection_order():
    ids = ["EUW1_5", "EUW1_4", "EUW1_3", "EUW1_2"]  # match-v5 : du plus récent au plus ancien
    assert logic.new_match_ids(ids, {"EUW1_3", "EUW1_2"}) == ["EUW1_4", "EUW1_5"]
    assert logic.new_match_ids(ids, set(ids)) == []


# --- module : liaison, suivi, anti-doublon, amis -----------------------------------------------------------
async def test_link_and_unlink(lol):
    setup_account(lol.fake)
    row = await lol.link(111, "Exampleplayer#EUW", display_name="Red")
    assert row["puuid"] == PUUID_A and row["summoner_level"] == 312 and row["profile_icon"] == 5432
    assert row["solo_tier"] == "GOLD" and row["solo_lp"] == 57 and row["flex_tier"] == "SILVER"
    assert row["platform"] == "euw1" and row["notify"] == 1  # récaps actifs par défaut
    with pytest.raises(LinkError):  # déjà lié à quelqu'un d'autre
        await lol.link(222, "Exampleplayer#EUW")
    with pytest.raises(LinkError):
        await lol.link(222, "Inconnu#EUW")
    with pytest.raises(logic.RiotIdError):
        await lol.link(222, "SansTag")
    assert await lol.unlink(111)
    assert await lol.repo.get(111) is None
    assert not await lol.unlink(111)


async def test_api_key_env_has_priority(lol, monkeypatch):
    await lol.update_config(api_key="RGAPI-web")
    assert await lol.api_key() == "RGAPI-test-0000" and await lol.key_source() == "env"
    monkeypatch.delenv("RIOT_API_KEY")
    assert await lol.api_key() == "RGAPI-web" and await lol.key_source() == "web"
    await lol.update_config(api_key="")
    assert (await lol.key_status())["state"] == "missing"
    with pytest.raises(KeyMissing):
        await lol.link(1, "Exampleplayer#EUW")


async def test_tracking_first_pass_then_new_match(lol):
    await _linked(lol)
    lol.fake.add(f"by-puuid/{PUUID_A}/ids", ["EUW1_7000000001"])
    assert await lol.tick(NOW) == 1
    assert lol.channel_out.sent == []  # premier passage : historique marqué vu, rien publié
    assert (await lol.repo.get(111))["initialized"] == 1
    assert await lol.tick(NOW + 10) == 0  # pas encore dû (intervalle)

    lol.fake.add(f"by-puuid/{PUUID_A}/ids", ["EUW1_7000000002", "EUW1_7000000001"])
    lol.fake.add("matches/EUW1_7000000002", match("EUW1_7000000002"))
    lol.fake.add(f"entries/by-puuid/{PUUID_A}", entries("GOLD", "I", 12))
    await lol.tick(NOW + 400)
    assert len(lol.channel_out.sent) == 1
    e = lol.channel_out.sent[0]
    assert e.title == "Victoire de Exampleplayer" and "Classée solo/duo" in e.description
    assert (await lol.repo.get(111))["solo_division"] == "I"  # rang rafraîchi après une classée
    # anti-doublon : un nouveau passage ne republie pas
    await lol.tick(NOW + 800)
    assert len(lol.channel_out.sent) == 1
    assert await lol.repo.get_match("EUW1_7000000002")  # partie gardée en base
    assert await lol.post_recap(await lol.repo.get_match("EUW1_7000000002")) is False


async def test_tracking_skips_old_matches_and_non_optin(lol):
    await _linked(lol)
    lol.fake.add(f"by-puuid/{PUUID_A}/ids", [])
    await lol.tick(NOW)
    lol.fake.add(f"by-puuid/{PUUID_A}/ids", ["EUW1_old"])
    lol.fake.add("matches/EUW1_old", match("EUW1_old", end_offset=3 * 86400))
    await lol.tick(NOW + 400)
    assert lol.channel_out.sent == []  # partie trop ancienne : marquée vue, pas de récap
    await lol.set_notify(111, False)
    calls = len(lol.fake.calls)
    lol.fake.add(f"by-puuid/{PUUID_A}/ids", ["EUW1_old", "EUW1_new"])
    lol.fake.add("matches/EUW1_new", match("EUW1_new", end_offset=60))
    await lol.tick(NOW + 800)
    assert any("/ids" in u for u in lol.fake.calls[calls:])  # sans notify : parties suivies, en silence
    assert lol.channel_out.sent == []
    assert await lol.repo.get_match("EUW1_new")


async def test_friends_grouped_in_one_recap(lol):
    await _linked(lol, 111, PUUID_A, "Exampleplayer")
    await _linked(lol, 222, PUUID_B, "Keen")
    players = [participant(PUUID_A, 103, "Ahri", 100, True, 7, 2, 9),
               participant(PUUID_B, 64, "LeeSin", 100, True, 4, 3, 12)] + [
        participant(f"o{i}", i + 1, f"C{i}", 100 if i < 3 else 200, i < 3, 1, 1, 1) for i in range(8)]
    m = logic.trim_match(match("EUW1_9", players=players))
    linked = {r["puuid"]: r for r in await lol.repo.all()}
    assert [f["user_id"] for f in logic.group_friends(m, linked)] == ["111", "222"]
    assert await lol.post_recap(m, now=NOW)
    assert not await lol.post_recap(m, now=NOW)  # une seule publication
    e = lol.channel_out.sent[0]
    assert e.title == "Partie entre amis · Victoire"
    assert [f.name for f in e.fields] == ["Exampleplayer · Ahri", "Keen · Lee Sin"]
    assert await lol.repo.seen("222", ["EUW1_9"]) == {"EUW1_9"}  # l'ami ne sera pas republié
    # adversaires dans une personnalisée
    players[1] = participant(PUUID_B, 64, "LeeSin", 200, False, 4, 3, 12)
    e2 = embeds.recap(logic.trim_match(match("EUW1_10", players=players)),
                      [await lol.repo.get(111), await lol.repo.get(222)], FakeDD())
    assert e2.title == "Partie entre amis · Duel entre amis"


async def test_live_announcement_once(lol):
    await _linked(lol)
    await lol.update_config(live_enabled=True)
    lol.fake.add(f"by-puuid/{PUUID_A}/ids", [])
    await lol.tick(NOW)
    game = {"gameId": 7123456789, "gameMode": "CLASSIC", "gameQueueConfigId": 420, "gameStartTime": 1764599000000,
            "gameLength": 420, "participants": [{"puuid": PUUID_A, "teamId": 100, "championId": 103,
                                                 "riotId": "Exampleplayer#EUW"},
                                                {"puuid": "x", "teamId": 200, "championId": 64, "riotId": "Foe#EUW"}]}
    lol.fake.add(f"active-games/by-summoner/{PUUID_A}", game)
    await lol.tick(NOW + 400)
    assert len(lol.channel_out.sent) == 1
    assert lol.channel_out.sent[0].title == "Exampleplayer est en partie"
    lol.riot.cache.clear()
    await lol.tick(NOW + 800)
    assert len(lol.channel_out.sent) == 1  # même partie : pas de seconde annonce


async def test_rank_change_announcement_and_roles(lol):
    await _linked(lol)
    await lol.update_config(rank_changes_enabled=True, rank_roles_enabled=True,
                            rank_roles={"GOLD": "900", "PLATINUM": "901", "SILVER": "902"})

    class Role(SimpleNamespace):
        pass

    roles = {i: Role(id=i) for i in (900, 901, 902, 5)}
    added, removed = [], []

    class Guild:
        def get_role(self, rid):
            return roles.get(rid)

        def get_member(self, uid):
            return member

    member = SimpleNamespace(id=111, roles=[roles[900], roles[5]], guild=Guild())

    async def add_roles(*r, reason=None):
        added.extend(x.id for x in r)

    async def remove_roles(*r, reason=None):
        removed.extend(x.id for x in r)

    member.add_roles, member.remove_roles = add_roles, remove_roles
    lol.core.guild = lambda: Guild()
    lol.fake.add(f"entries/by-puuid/{PUUID_A}", entries("PLATINUM", "IV", 0))
    change = await lol.refresh_rank(await lol.repo.get(111))
    assert change == "promotion"
    assert lol.channel_out.sent[-1].title.startswith("📈 Exampleplayer passe 💠 Platine IV")
    assert added == [901] and removed == [900]


def test_rank_role_changes_pure():
    mapping = {"GOLD": "1", "PLATINUM": "2", "SILVER": "3", "bogus": "x"}
    assert logic.rank_role_changes(["1", "9"], mapping, "PLATINUM") == ({"2"}, {"1"})
    assert logic.rank_role_changes(["2"], mapping, "PLATINUM") == (set(), set())
    assert logic.rank_role_changes(["1", "3"], mapping, None) == (set(), {"1", "3"})
    assert logic.rank_role_changes([], mapping, "DIAMOND") == (set(), set())  # palier sans rôle
    assert logic.normalize_role_map({"gold": "<@&12>", "XYZ": "1", "IRON": "abc"}) == {"GOLD": "12"}


async def test_key_rejected_pauses_tracking_and_logs(lol):
    await _linked(lol)
    logged = []

    async def emit_log(embed, category="general"):
        logged.append(embed.title)

    lol.core.emit_log = emit_log
    lol.fake.add(f"by-puuid/{PUUID_A}/ids", {"status": {"status_code": 401}}, status=401)
    assert await lol.tick(NOW) == 0
    assert lol.riot.key_state == "invalid"
    await lol.tick(NOW + 400)
    assert logged == ["⚔️ Clé API Riot refusée"]  # signalé une seule fois
    assert (await lol.key_status())["label"] == "Clé refusée"


async def test_effective_interval_respects_budget(lol):
    for i in range(30):
        await lol.repo.upsert(1000 + i, puuid=f"p{i}", game_name=f"J{i}", tag_line="EUW", platform="euw1",
                              linked_at=NOW, notify=1)
    await lol.update_config(member_interval_minutes=1, live_enabled=True)
    interval = await lol.effective_interval()
    # 30 membres × 2,6 requêtes / 25 par minute → au moins 3,1 min
    assert interval >= 3.1
    assert 30 * 2.6 / interval <= 25.01


async def test_weekly_recap(lol):
    await _linked(lol, 111, PUUID_A, "Exampleplayer")
    for i, (win, k, d, a) in enumerate([(True, 10, 1, 5), (True, 5, 2, 5), (True, 3, 3, 3), (False, 0, 5, 1)]):
        p = [participant(PUUID_A, 103, "Ahri", 100, win, k, d, a)]
        m = logic.trim_match(match(f"EUW1_w{i}", players=p, end_offset=86400 * (4 - i)))
        await lol.repo.save_match(f"EUW1_w{i}", m, logic.match_end_ts(m["info"]), NOW)
        await lol.repo.mark_seen(111, [f"EUW1_w{i}"], NOW)
    stats = await lol.weekly_data(NOW)
    assert stats["games"] == 4
    assert stats["most_wins"] == {"user_id": "111", "wins": 3, "games": 4}
    assert stats["best_streak"] == {"user_id": "111", "streak": 3}
    assert stats["best_kda"]["ratio"] == round((18 + 14) / 11, 2)
    await lol.update_config(weekly_enabled=True, weekly_hour=0)
    # NOW tombe un lundi ? on force un lundi local
    from datetime import datetime
    from zoneinfo import ZoneInfo
    monday = datetime(2025, 12, 1, 18, 0, tzinfo=ZoneInfo("Europe/Paris")).timestamp()
    assert await lol._weekly(monday, await lol.get_config())
    assert not await lol._weekly(monday + 3600, await lol.get_config())  # une fois par semaine


def test_balance_optimal_known_case():
    sols = logic.balance(_players([100, 200, 300, 400, 500, 600, 700, 800, 900, 1000]))
    best = sols[0]
    assert best["diff"] == 100  # total 5500 : impossible de faire mieux qu'un écart de 100
    assert best["blue_total"] + best["red_total"] == 5500
    assert len(best["blue"]) == len(best["red"]) == 5
    assert sols[1]["score"] >= best["score"]


def test_balance_exhaustive_matches_bruteforce():
    import itertools
    values = [2950, 2410, 2010, 1660, 1210, 1200, 870, 420, 0, 1030]
    best = logic.balance(_players(values), limit=200)
    assert len(best) == 126  # C(10,5)/2
    brute = min(abs(sum(c) * 2 - sum(values)) for c in itertools.combinations(values, 5))
    assert best[0]["diff"] == brute
    keys = {s["key"] for s in best}
    assert len(keys) == 126  # aucun doublon miroir


def test_balance_perfect_split_and_small():
    sols = logic.balance(_players([1200, 1200, 1600, 800]))
    assert sols[0]["diff"] == 0
    assert logic.balance(_players([1, 2]))[0]["diff"] == 1


@pytest.mark.parametrize("values,msg", [([1, 2, 3], "impair"), ([1], "au moins"), (list(range(12)), "10 joueurs")])
def test_balance_refuses(values, msg):
    with pytest.raises(logic.BalanceError, match=msg):
        logic.balance(_players(values))


def test_balance_roles():
    team = [{"id": str(i), "name": str(i), "value": 1000, "roles": r} for i, r in enumerate(
        [["TOP"], ["TOP"], ["JUNGLE"], ["JUNGLE"], ["MIDDLE"], ["MIDDLE"], ["BOTTOM"], ["BOTTOM"], ["UTILITY"],
         ["UTILITY"]])]
    sol = logic.balance(team, use_roles=True)[0]
    assert sol["role_gaps"] == 0 and sol["diff"] == 0
    assert sorted(p["roles"][0] for p in sol["blue"]) == sorted(logic.ROLES)
    no_roles = logic.balance(team, use_roles=False)[0]
    assert no_roles["role_gaps"] == 0  # non calculé


def test_parse_extra_players_and_rank_text():
    players, errors = logic.parse_extra_players("Alice, Or II\nBob\nCarl, 1500\nDan, Plutonium\n, Or", 1200)
    assert [p["name"] for p in players] == ["Alice", "Bob", "Carl"]
    assert [p["value"] for p in players] == [1400, 1200, 1500]
    assert len(errors) == 2
    assert logic.parse_rank_text("Maître 120", 0) == 2920
    assert logic.parse_rank_text("diamant 4", 0) == 2400
    assert logic.value_to_rank_label(1450) == "Or II"
    assert logic.value_to_rank_label(3000) == "Maître 200 LP"


async def test_team_players_values(lol):
    await _linked(lol, 111, PUUID_A, "Exampleplayer")
    await lol.update_config(unranked_value=1000)
    players = await lol.team_players([("111", "Red"), ("999", "Invité")])
    assert players[0]["value"] == logic.rank_points("GOLD", "II", 57) and players[0]["label"] == "Or II"
    assert players[1]["value"] == 1000 and players[1]["label"] == "Non lié"


def test_parse_user_ids():
    assert logic.parse_user_ids("<@800000000000001000> <@!1500000000000004000> 800000000000001000") == [
        800000000000001000, 1500000000000004000]


# --- classement ---------------------------------------------------------------------------------------
def test_leaderboard_sorting():
    rows = [
        {"user_id": "1", "display_name": "A", "solo_tier": "GOLD", "solo_division": "I", "solo_lp": 80,
         "solo_wins": 10, "solo_losses": 5},
        {"user_id": "2", "display_name": "B", "solo_tier": "PLATINUM", "solo_division": "IV", "solo_lp": 0,
         "solo_wins": 3, "solo_losses": 9},
        {"user_id": "3", "display_name": "C", "solo_tier": "GOLD", "solo_division": "I", "solo_lp": 95,
         "solo_wins": 1, "solo_losses": 1},
        {"user_id": "4", "display_name": "D"},
        {"user_id": "5", "display_name": "E", "solo_tier": "MASTER", "solo_division": "I", "solo_lp": 42,
         "solo_wins": 100, "solo_losses": 90},
    ]
    ranked, unranked = logic.leaderboard(rows)
    assert [r["display_name"] for r in ranked] == ["E", "B", "C", "A"]
    assert [r["rank"] for r in ranked] == [1, 2, 3, 4]
    assert [r["display_name"] for r in unranked] == ["D"]
    e = embeds.leaderboard(ranked, unranked, "Example Guild")
    assert "🥇 **E**" in e.description and e.fields[0].value == "D"


def test_teams_embed():
    sol = logic.balance(_players([1200, 1400, 1600, 2000]))[0]
    e = embeds.teams(sol, 0, 3)
    assert e.fields[0].name.startswith("🟦 Équipe bleue · moyenne")
    assert e.footer.text.startswith("Répartition 1 sur 3")
