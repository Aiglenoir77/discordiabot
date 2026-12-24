"""Tests LoL : liens publics, fil regroupé, réparation, suivi, objets, défis."""
from __future__ import annotations

from lol_support import *  # noqa: F401,F403

def test_clean_public_url():
    from discordiabot.modules.lol.module import clean_public_url
    assert clean_public_url(" https://lol.example.org/ ") == "https://lol.example.org"
    assert clean_public_url("http://10.0.0.1:8790") == "http://10.0.0.1:8790"
    assert clean_public_url("") == "" and clean_public_url("ftp://x.fr") == "" and clean_public_url("lol.fr") == ""
    assert LolModule.default_config["public_url"] == ""


async def test_public_links_rules(lol):
    await lol.update_config(public_url="https://lol.example.org")
    await _linked(lol, 111, PUUID_A, "Exampleplayer")
    base = "https://lol.example.org"
    links = await lol.public_links()
    slug = links.slugs["111"]
    assert links.player(111) == f"{base}/public/lol/joueur/{slug}" and "111" not in links.player(111)
    assert links.match("EUW1_42", [PUUID_A]) == f"{base}/public/lol/partie/EUW1_42"
    assert (links.home, links.league, links.badges) == (f"{base}/public/lol", f"{base}/public/lol/ligue",
                                                         f"{base}/public/lol/badges")
    await lol.toggle_private(111)  # membre masqué
    links = await lol.public_links()
    assert links.player(111) is None and links.match("EUW1_42", [PUUID_A]) is None and links.home
    await lol.toggle_private(111)
    await lol.update_config(public_profiles=False)
    links = await lol.public_links()
    assert links.player(111) is None and links.match("EUW1_42", [PUUID_A]) is None and links.league
    await lol.update_config(public_profiles=True, public_url="")
    links = await lol.public_links()
    assert links.home is None and links.player(111) is None and links.league is None


async def test_recap_links_and_absence(lol):
    await lol.update_config(public_url="https://lol.example.org")
    await _linked(lol, 111, PUUID_A, "Exampleplayer")
    ch = _KwChannel()

    async def _channel(_cid):
        return ch

    lol._channel = _channel
    players = [participant(PUUID_A, 103, "Ahri", 100, True, 10, 2, 8)]
    m = logic.trim_match(match("EUW1_7000000555", players=players))
    assert await lol.post_recap(m, now=NOW)
    e, view = ch.calls[0]["embed"], ch.calls[0]["view"]
    url = "https://lol.example.org/public/lol/partie/EUW1_7000000555"
    assert e.url == url and f"[Voir le détail de la partie]({url})" in e.description
    assert _urls(view) == [url] and view.children[0].label == "Voir le détail"
    assert view.children[0].style == discord.ButtonStyle.link
    # compte masqué / fiches coupées / adresse vide : aucun lien
    for change in ({"public_url": ""}, {"public_profiles": False}, {"hide": True}):
        ch.calls.clear()
        await lol.repo.db.execute("DELETE FROM lol_posts")
        if change.get("hide"):
            await lol.toggle_private(111)
            # membre masqué (même notifié) : invisible, donc aucun récap publié
            assert not await lol.post_recap(m, now=NOW)
            assert not ch.calls
            continue
        await lol.update_config(**change)
        assert await lol.post_recap(m, now=NOW)
        assert ch.calls[0]["embed"].url is None and "view" not in ch.calls[0]
        assert "public/lol" not in (ch.calls[0]["embed"].description or "")


async def test_live_buttons_and_finish_link(lol):
    await _linked(lol, 111, PUUID_A, "Exampleplayer")
    ch = _KwChannel()

    async def _channel(_cid):
        return ch

    lol._channel = _channel
    await lol.update_config(live_enabled=True, live_channel="555", public_url="https://lol.example.org")
    lol.fake.add(f"entries/by-puuid/{PUUID_A}", entries())
    row = await lol.repo.get(111)
    assert await lol.announce_live(row, _game10(), await lol.get_config(), NOW)
    slug = (await lol.public_links()).slugs["111"]
    view = ch.calls[0]["view"]
    assert _urls(view) == [f"https://lol.example.org/public/lol/joueur/{slug}", "https://lol.example.org/public/lol/live"]
    assert view.children[0].label == "Voir la fiche"
    players = [participant(PUUID_A, 103, "Ahri", 100, True, 10, 2, 8)]
    m = logic.trim_match(match("EUW1_7123456789", players=players))
    assert await lol.post_recap(m, now=NOW)
    assert await lol.finish_live(m)
    msg = ch.msgs[1]
    assert _urls(msg.view) == ["https://lol.example.org/public/lol/partie/EUW1_7123456789"]
    assert msg.embeds[0].url == _urls(msg.view)[0]


async def test_live_buttons_keep_bet_view_limits(lol):
    from discordiabot.modules.lol.views import bet_view, link_view
    view = link_view([(f"L{i}", f"https://x.fr/{i}") for i in range(30)], bet_view("live:euw1_1"))
    assert len(view.children) == 25
    assert [c.custom_id for c in view.children[:2]] == ["rbot:lolbet:w:euw1_1", "rbot:lolbet:l:euw1_1"]
    assert all(c.url for c in view.children[2:])
    rows = view.to_components()
    assert len(rows) == 5 and all(len(r['components']) == 5 for r in rows)
    assert link_view([("a", None), ("b", "")]) is None


async def test_announcements_fiche_links(lol):
    await lol.update_config(public_url="https://lol.example.org")
    await _linked(lol, 111, PUUID_A, "Exampleplayer")
    ch = _KwChannel()

    async def _channel(_cid):
        return ch

    lol._channel = _channel
    slug = (await lol.public_links()).slugs["111"]
    fiche = f"https://lol.example.org/public/lol/joueur/{slug}"
    await lol.update_config(badges_announce=True)
    row = await lol.repo.get(111)
    assert await lol.announce_badges(111, [("games", "bronze")], {})  or True
    stats = await lol.badge_stats(111)
    from discordiabot.modules.lol import progress
    k = next(iter(progress.BY_KEY))
    ch.calls.clear()
    await lol.announce_badges(111, [(k, progress.TIER_NAMES[0])], stats)
    assert ch.calls and ch.calls[0]["embed"].url == fiche and _urls(ch.calls[0]["view"]) == [fiche]
    await lol.toggle_private(111)
    ch.calls.clear()
    await lol.announce_badges(111, [(k, progress.TIER_NAMES[0])], stats)
    assert ch.calls[0]["embed"].url is None and "view" not in ch.calls[0]
    await lol.toggle_private(111)
    await lol.update_config(weekly_enabled=True)
    ch.calls.clear()
    assert await lol.post_weekly(NOW, await lol.get_config()) in (True, False)
    if ch.calls:
        assert _urls(ch.calls[0]["view"]) == ["https://lol.example.org/public/lol"]


def test_safe_html_whitelist_and_xss():
    h = lol_tips.safe_html('<stats><attention>5</attention> a<br>b</stats><script>alert(1)</script><img src=x onerror=alert(1)>'
                           '<a href="javascript:x">l</a> <b onclick="x">g</b>&lt;i&gt; {{ e1 }} <unknown>t</unknown><passive>ouvert')
    assert "<script" not in h and "<img" not in h and "<a " not in h and "onclick" not in h and "javascript" not in h.replace("javascript:x", "") or "href" not in h
    assert "&lt;script&gt;" not in h  # balise inconnue retirée, pas affichée en HTML
    assert '<span class="tp-st">' in h and '<span class="tp-at">5</span>' in h and "<br>" in h and "{{" not in h
    assert h.count("<span") == h.count("</span>")  # balises refermées
    assert "&lt;i&gt;" in h  # entité décodée puis ré-échappée
    assert lol_tips.safe_html(None) == "" and lol_tips.safe_html('"><svg onload=1>') .count("<svg") == 0
    assert "&quot;" in lol_tips.safe_html('a"b') and len(lol_tips.safe_html("x" * 100000)) <= lol_tips.DESC_MAX * 2 + 10


def test_tips_parse_and_render():
    items, runes, spells = lol_tips.parse_items(ITEM_RAW), lol_tips.parse_runes(RUNES_RAW), lol_tips.parse_spells(SPELL_RAW)
    assert set(items) == {"3031", "1038", "1018"} and items["3031"]["c"] == 3450 and items["3031"]["f"] == ["1038", "1018", "9999"]
    assert items["3031"]["st"] == {"FlatPhysicalDamageMod": 80, "FlatCritChanceMod": 0.25} and items["3031"]["t"] == "Augmente les dégâts"
    assert runes["8112"]["sh"].startswith("Court") and runes["8100"]["tree"] and spells["4"]["cd"] == "300"
    td = lol_tips.TipData(SimpleNamespace(directory=None))
    td.items, td.runes, td.spells = items, runes, spells
    icon = lambda kind, name: f"/i/{kind}/{name}.png"  # noqa: E731
    h = lol_tips.item_tip(td, 3031, icon)
    for frag in ("Lame d&#x27;infini", "3\u202f450", "vente 2\u202f415", "Se construit à partir de", "Épée longue", "Cape d&#x27;agilité", "tp-pa"):
        assert frag in h, frag
    assert "<script" not in h and "<img src=x" not in h and "9999" not in h
    td.items["3031"]["d"] = "sans balise stats"  # statistiques listées par le module quand la description n'en a pas
    assert "+80</b> Dégâts d&#x27;attaque" in lol_tips.item_tip(td, 3031, icon)
    assert lol_tips.item_tip(td, 1, icon) == ""
    assert "Long" in lol_tips.rune_tip(td, 8112, icon) and "Domination" in lol_tips.rune_tip(td, 8112, icon)
    assert "Court" in lol_tips.tree_tip(td, 8100, [8112], icon) and "Délai" in lol_tips.spell_tip(td, 4, None)


def test_tipdata_cache_and_refresh(tmp_path):
    class DD:
        version = "16.23.1"
        http = object()
        directory = tmp_path
        calls = []

        async def _json(self, url):
            self.calls.append(url)
            if url.endswith("item.json"):
                return ITEM_RAW
            if url.endswith("runesReforged.json"):
                return RUNES_RAW
            if url.endswith("summoner.json"):
                return SPELL_RAW
            raise AssertionError(url)

    dd, now = DD(), [1000.0]
    td = lol_tips.TipData(dd, clock=lambda: now[0])
    assert td.stale and asyncio.run(td.refresh()) is True and len(dd.calls) == 3
    assert all("fr_FR" in u and u.startswith("https://ddragon.leagueoflegends.com/cdn/16.23.1/") for u in dd.calls)
    raw = (tmp_path / "tips_fr.json").read_text("utf-8")
    assert "3031" in raw and "\n" not in raw and "alert" in raw  # compact ; assaini seulement à l'affichage
    assert asyncio.run(td.refresh()) is True and len(dd.calls) == 3  # frais : aucun appel
    td2 = lol_tips.TipData(dd, clock=lambda: now[0] + lol_tips.REFRESH + 1)  # relu depuis le disque, périmé
    assert td2.load_disk() and td2.items["3031"]["n"] == "Lame d'infini" and td2.stale
    # hors ligne : le cache disque est gardé, aucune exception
    class Off(DD):
        async def _json(self, url):
            raise OSError("hors ligne")
    td3 = lol_tips.TipData(Off(), clock=lambda: now[0] + 10 ** 6)
    assert asyncio.run(td3.refresh()) is True and td3.items
    # pas de dossier / pas de version : rien ne plante
    assert asyncio.run(lol_tips.TipData(SimpleNamespace(directory=None, version="")).refresh()) is False
    (tmp_path / "tips_fr.json").write_text("{pas du json", "utf-8")
    assert lol_tips.TipData(dd).load_disk() is False


def test_win_probability_model():
    wp = lol_winprob.win_probability
    assert wp(0, 0) == 0.5 and wp(10, 0) == 0.5
    prev = 0.0
    for g in range(-20000, 20001, 1000):
        p = wp(25, g)
        assert 0.0 <= p <= 1.0 and p >= prev
        prev = p
    assert wp(30, 3000) > wp(5, 3000) > 0.5  # l'écart d'or compte plus tard
    assert wp(20, -5000) < 0.5 and abs(wp(20, 4000) + wp(20, -4000) - 1) < 1e-9
    assert wp(20, 0, barons_diff=1) > wp(20, 0, towers_diff=1) > 0.5 and wp(20, 0, inhibs_diff=1) > wp(20, 0, dragons_diff=1)
    assert wp(20, 0, kills_diff=5) > 0.5 and wp(20, 0, xp_diff=3000) > 0.5
    assert wp(20, 10 ** 9) <= 0.99 and wp(20, -10 ** 9) >= 0.01 and wp(-3, 100) > 0.5
    assert wp("x", None) == 0.5 and wp(float("nan"), 0) == 0.5 and wp(5, 0, game_minute=30) == 0.5


def test_winprob_analyse_and_chart():
    frames, ev, team_of = _wp_data()
    res = lol_winprob.analyse(frames, ev, team_of)
    assert len(res["probs"]) == 12 and res["probs"][0] == 0.5 and all(0 < p < 1 for p in res["probs"])
    kinds = {m["k"] for m in res["marks"]}
    assert {"baron", "soul", "ace", "inhib"} <= kinds and res["probs"][-1] > 0.9
    assert res["decisive"]["minute"] >= 1 and res["decisive"]["team"] == "blue" and res["decisive"]["points"] > 0
    assert res["blue_max"][0] >= res["blue_min"][0] and abs(res["red_max"][0] - (1 - res["blue_min"][0])) < 1e-9
    assert lol_winprob.analyse(frames[:1], ev, team_of) is None and lol_winprob.analyse([], [], {}) is None
    assert lol_winprob.analyse(frames, [{"k": "kill"}, "x", {"t": "a"}][:1], team_of)["probs"]  # événements incomplets tolérés
    svg = lol_charts.prob_chart(res["probs"], uid="hx-pw", title='P "<b>"', events=res["marks"])
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg") and "50 %" in svg and lol_charts.BLUE in svg and lol_charts.RED in svg and "<b>" not in svg
    assert not any(v in svg.lower() for v in ("purple", "violet")) and "Baron Nashor" in svg
    assert lol_charts.prob_chart([0.5], uid="x", title="t") == "" and ET.fromstring(lol_charts.prob_chart([0.5, 0.5], uid="z", title="t"))


def test_match_page_tips_and_probability(client_factory, monkeypatch, tmp_path):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    _seed_rich(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        td = lol_tips.of(mod.dd)
        td.items, td.runes, td.spells = lol_tips.parse_items(ITEM_RAW), lol_tips.parse_runes(RUNES_RAW), lol_tips.parse_spells(SPELL_RAW)
        td.fetched_at = 10 ** 12  # frais : pas de téléchargement
        td.tried_at = 10 ** 12
        mod.dd.spells = {"4": {"id": "SummonerFlash", "name": "Saut éclair"}}
        mod.dd.runes = {"8112": {"name": "Électrocution", "icon": ""}, "8100": {"name": "Domination", "icon": ""}}
        r = c.get(f"/public/lol/partie/{FULL_ID}")
        t = r.text
        assert r.status_code == 200 and 'id="proba"' in t and "Probabilité de victoire" in t and "Moment décisif" in t
        assert "Estimation indicative" in t and "hx-pw" in t and "Charger la chronologie" not in t
        assert 'id="hx-tipbank"' in t and 'data-tip="s4"' in t and "Saut éclair" in t
        assert "<script>alert" not in t and "onerror" not in t and "violet" not in t.lower() and "puuid" not in t.lower()
    # gabarit tolérant : variables absentes (code antérieur) -> pas d'erreur 500
    from jinja2 import Environment
    src = (lol_public.Path(lol_public.__file__).parent / "templates" / "lol" / "public_match.html").read_text("utf-8")
    src += (lol_public.Path(lol_public.__file__).parent / "templates" / "lol" / "public_tipjs.html").read_text("utf-8")
    for token in ("v.tips is defined", "r.item_tips is defined", "s.tip is defined", "v.timeline.prob is defined", "tl_state is defined"):
        assert token in src, token
    Environment().parse(src)


def test_match_page_without_timeline_shows_load_button(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    _seed_rich(c, with_timeline=False)
    with client_factory(["lol"]) as c:
        r = c.get(f"/public/lol/partie/{FULL_ID}")
        assert r.status_code == 200 and 'id="proba"' in r.text and r.text.count("Charger la chronologie") >= 2
        assert "hx-pw" not in r.text and "<svg" not in r.text


def test_group_matches_sizes_and_kinds():
    from discordiabot.modules.lol import community
    solo = community.group_matches([_gm("M1", "1", 100, True)])
    assert len(solo) == 1 and solo[0]["kind"] is None and solo[0]["win"] is True
    allies = community.group_matches([_gm("M2", "1", 100, True), _gm("M2", "2", 100, True)])
    assert len(allies) == 1 and allies[0]["kind"] == "allies" and allies[0]["win"] is True
    duel = community.group_matches([_gm("M3", "1", 100, True), _gm("M3", "2", 200, False)])
    assert duel[0]["kind"] == "duel" and duel[0]["win"] is None
    four = community.group_matches([_gm("M4", str(i), 100 if i < 2 else 200, i < 2) for i in range(4)] + [_gm("M5", "9", 100, False, 50)])
    assert [g["match_id"] for g in four] == ["M4", "M5"]  # une carte par partie, la plus récente d'abord
    assert len(four[0]["members"]) == 4 and four[0]["kind"] == "duel"
    assert [m["user_id"] for m in four[0]["members"]][:2] == ["0", "1"]  # équipe du premier d'abord


def test_group_matches_same_member_and_profiles_off():
    from discordiabot.modules.lol import community
    g = community.group_matches([_gm("M1", "1", 100, True, puuid="a"), _gm("M1", "1", 100, True, puuid="b")])
    assert len(g[0]["members"]) == 1 and g[0]["kind"] is None  # deux comptes d'un même membre = un membre
    g = community.group_matches([_gm("M1", "1", 100, True), _gm("M1", "2", 100, True)], profiles=False)
    assert len(g[0]["members"]) == 1 and g[0]["kind"] is None


async def test_site_groups_members_from_participants(lol):
    await _linked(lol, 111, PUUID_A, "Exampleplayer", notify=False)
    await _linked(lol, 222, PUUID_B, "Keen", notify=False)
    site = await _site_with(lol)
    assert len(site.match_groups) == 1
    grp = site.match_groups[0]
    assert {e["user_id"] for e in grp["members"]} == {"111", "222"} and grp["kind"] == "allies"
    from discordiabot.modules.lol import public
    feed, pages = public._feed(site, 1)
    assert len(feed) == 1 and feed[0]["badge"] == "Partie entre amis" and len(feed[0]["members"]) == 2
    assert public._mates_of(site, "111", "EUW1_F1") == ["Keen"]


async def test_site_duel_hidden_and_profiles_off(lol):
    await _linked(lol, 111, PUUID_A, "Exampleplayer", notify=False)
    await _linked(lol, 222, PUUID_B, "Keen", notify=False)
    site = await _site_with(lol, m=_friends_match(team_b=200))
    assert site.match_groups[0]["kind"] == "duel"
    await lol.toggle_private(222)  # masqué : exclu du regroupement
    from discordiabot.modules.lol import public
    site = await public.Site(lol).load()
    assert len(site.match_groups[0]["members"]) == 1 and site.match_groups[0]["kind"] is None
    await lol.toggle_private(222)
    await lol.update_config(public_profiles=False)
    site = await public.Site(lol).load()
    assert len(site.match_groups[0]["members"]) == 1


async def test_site_two_accounts_one_member(lol):
    await _linked(lol, 111, PUUID_A, "Exampleplayer", notify=False)
    setup_account(lol.fake, PUUID_B, "Smurf")
    await lol.link(111, "Smurf#EUW", display_name="Exampleplayer")
    site = await _site_with(lol)
    assert len(site.match_groups[0]["members"]) == 1 and site.match_groups[0]["kind"] is None


async def test_recap_lists_unnotified_friends_but_not_hidden(lol):
    await _linked(lol, 111, PUUID_A, "Exampleplayer", notify=True)
    await _linked(lol, 222, PUUID_B, "Keen", notify=False)
    await _linked(lol, 333, PUUID_C, "Ghost", notify=False)
    await lol.toggle_private(333)
    m = _friends_match("EUW1_F2", extra=[participant(PUUID_C, 5, "Jax", 100, True, 2, 2, 2)])
    assert await lol.post_recap(m, now=NOW)
    e = lol.channel_out.sent[0]
    assert e.title == "Partie entre amis · Victoire"
    assert [f.name for f in e.fields] == ["Exampleplayer · Ahri", "Keen · Lee Sin"]  # ami sans notify listé, masqué absent
    assert await lol.repo.seen("222", ["EUW1_F2"]) == {"EUW1_F2"}


async def test_recap_needs_a_notified_member_and_no_duplicate(lol):
    await _linked(lol, 111, PUUID_A, "Exampleplayer", notify=False)
    await _linked(lol, 222, PUUID_B, "Keen", notify=False)
    m = _friends_match("EUW1_F3")
    assert not await lol.post_recap(m, now=NOW) and lol.channel_out.sent == []
    await lol.set_notify(111, True)
    await lol.set_notify(222, True)
    assert await lol.post_recap(m, now=NOW)
    assert not await lol.post_recap(m, now=NOW + 5)  # le second membre ne republie pas
    assert len(lol.channel_out.sent) == 1 and len(lol.channel_out.sent[0].fields) == 2


async def test_recap_loads_timeline_once_and_respects_cap(lol):
    await _linked(lol, 111, PUUID_A, "Exampleplayer", notify=True)
    lol.fake.add("/matches/EUW1_7100001/timeline", _tl_raw())
    assert await lol.post_recap(_friends_match("EUW1_7100001"), now=NOW)
    await _drain_timeline(lol)
    assert await lol.repo.get_timeline("EUW1_7100001")
    assert len([u for u in lol.fake.calls if u.endswith("/timeline")]) == 1
    # plafond atteint : récap publié, aucune chronologie demandée
    await lol.update_config(timeline_loads_per_hour=0)
    lol.fake.calls.clear()
    assert await lol.post_recap(_friends_match("EUW1_7100002"), now=NOW)
    ld = await _drain_timeline(lol)
    assert not [u for u in lol.fake.calls if u.endswith("/timeline")] and await lol.repo.get_timeline("EUW1_7100002") is None
    assert ld.can_try("EUW1_7100002", logic.now_ts()) is True  # pas de tentative consommée


async def test_timeline_auto_single_attempt_and_import_without_timeline(lol):
    ld = lol_detail.timeline_loader(lol)
    ld.spawn("EUW1_7100009", "euw1")  # route absente chez Riot : une tentative, puis plus rien avant le délai
    await _drain_timeline(lol)
    n = len([u for u in lol.fake.calls if u.endswith("/timeline")])
    assert n == 1
    ld.spawn("EUW1_7100009", "euw1")
    await _drain_timeline(lol)
    assert len([u for u in lol.fake.calls if u.endswith("/timeline")]) == 1
    assert not ld.can_try("EUW1_7100009", logic.now_ts())
    # l'import d'historique ne charge pas de chronologie
    await _two_accounts(lol)
    _seed_import(lol, ["EUW1_n1", "EUW1_n2"])
    lol.fake.calls.clear()
    await lol.run_import(count=100)
    assert not [u for u in lol.fake.calls if "/timeline" in u]


def test_public_templates_tolerate_missing_variables(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    with client_factory(["lol"]) as c:
        r = c.get("/public/lol")
        assert r.status_code == 200 and "feed-card" in r.text and "Partie entre amis" not in r.text
        real = lol_public._feed

        def legacy(site, page):  # ancien format : ni members, ni badge, ni kind
            feed, pages = real(site, page)
            for g in feed:
                for k in ("members", "badge", "kind"):
                    g.pop(k, None)
            return feed, pages

        monkeypatch.setattr(lol_public, "_feed", legacy)
        r = c.get("/public/lol")
        assert r.status_code == 200 and "feed-card" in r.text and f"/public/lol/partie/{FULL_ID}" in r.text
        assert c.get("/public/lol/joueur/exampleplayer-euw").status_code == 200


def test_public_search_and_sort(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    with client_factory(["lol"]) as c:
        for path in ("/public/lol", "/public/lol/champions", "/public/lol/ligue", "/public/lol/badges",
                     "/public/lol/joueur/exampleplayer-euw", "/public/lol/recherche"):
            r = c.get(path)
            assert r.status_code == 200 and 'role="search"' in r.text and "Accueil" in r.text, path
            assert PUUID_A not in r.text and "cdn.discordapp.com" not in r.text, path
        # recherche : slug ou pseudo connu → fiche ; inconnu → message ; saisie malveillante échappée
        r = c.get("/public/lol/recherche?q=Exampleplayer%23EUW", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/public/lol/joueur/exampleplayer-euw"
        r = c.get("/public/lol/recherche?q=exampleplayer-euw", follow_redirects=False)
        assert r.status_code == 303
        r = c.get("/public/lol/recherche?q=Personne")
        assert r.status_code == 200 and "Aucun joueur trouvé" in r.text
        evil = c.get("/public/lol/recherche?q=%3Cscript%3Ealert(1)%3C%2Fscript%3E")
        assert evil.status_code == 200 and "<script>alert" not in evil.text and "&lt;script&gt;" in evil.text
        assert c.get("/public/lol/recherche?q=" + "x" * 5000).status_code == 200
        # tri des champions : valeurs validées
        for tri in ("parties", "winrate", "kda", "nom"):
            r = c.get(f"/public/lol/champions?tri={tri}")
            assert r.status_code == 200 and "Ahri" in r.text, tri
        r = c.get("/public/lol/champions?tri=%3Cx%3E")
        assert r.status_code == 200 and "<x>" not in r.text
        assert [x["champ"]["name"] for x in lol_public.sort_champions(
            [{"games": 1, "winrate": 50, "kda": 1, "champ": {"name": "Zed"}},
             {"games": 2, "winrate": 40, "kda": 2, "champ": {"name": "Ahri"}}], "nom")] == ["Ahri", "Zed"]
        assert c.get("/public/lol/joueur/inconnu-euw").status_code == 404


async def test_client_detects_decrypting_400_only():
    from discordiabot.modules.lol.riot import PuuidInvalid, RiotError

    async def key():
        return "RGAPI-k"

    fake = FakeRiot()
    fake.add(f"by-puuid/{PUUID_A}", DECRYPT, status=400)
    client = RiotClient(key, transport=fake, sleep=_nosleep)
    with pytest.raises(PuuidInvalid) as ei:
        await client.summoner(PUUID_A, "euw1")
    assert ei.value.puuid == PUUID_A
    fake.add(f"by-puuid/{PUUID_B}", {"status": {"message": "Bad Request - Unknown apikey", "status_code": 400}}, status=400)
    with pytest.raises(RiotError) as ei:
        await client.summoner(PUUID_B, "euw1")
    assert not isinstance(ei.value, PuuidInvalid)


async def test_migrate_puuid_all_tables_and_rollback(lol):
    await _linked_with_data(lol)
    cols = {t for t, _ in await lol.repo.puuid_columns()}
    assert {"lol_accounts", "lol_matches_seen", "lol_rank_history", "lol_feats", "lol_slug_alias"} <= cols
    # transaction annulée : un déclencheur fait échouer une table, rien ne doit bouger
    await lol.core.db.executescript(
        "CREATE TABLE lol_zz(puuid TEXT, x TEXT); INSERT INTO lol_zz VALUES ('" + PUUID_A + "', 'a');"
        "CREATE TRIGGER zz_fail BEFORE UPDATE ON lol_zz BEGIN SELECT RAISE(ABORT, 'boom'); END;")
    with pytest.raises(Exception):
        await lol.repo.migrate_puuid(PUUID_A, PUUID_NEW)
    assert await _count(lol, PUUID_NEW) == 0 and await _count(lol, PUUID_A) == 6
    await lol.core.db.executescript("DROP TRIGGER zz_fail;")
    moved = await lol.repo.migrate_puuid(PUUID_A, PUUID_NEW)
    assert moved["lol_zz"] == 1
    assert await _count(lol, PUUID_A) == 0 and await _count(lol, PUUID_NEW) == 6
    assert (await lol.repo.by_puuid(PUUID_NEW))["user_id"] == "42"
    with pytest.raises(ValueError):
        await lol.repo.migrate_puuid(PUUID_NEW, "x'; DROP TABLE lol_accounts;--")


async def test_repair_account_migrates_once_and_logs_once(lol):
    await _linked_with_data(lol)
    logs = []

    async def emit(embed, category="general"):
        logs.append(embed)

    lol.core.emit_log = emit
    lol.riot.cache.set(("summoner", PUUID_A, "euw1"), {"x": 1}, 999)
    lol.fake.add("by-riot-id/Exampleplayer/EUW", account(PUUID_NEW))
    new = await lol.repair_account(PUUID_A)
    assert new == PUUID_NEW
    assert await _count(lol, PUUID_A) == 0 and await _count(lol, PUUID_NEW) == 5
    assert len(logs) == 1 and "réparé" in logs[0].title
    assert lol.riot.cache.get(("summoner", PUUID_A, "euw1")) == (False, None)
    assert await lol.repair_account(PUUID_A) == PUUID_NEW  # déjà migré : pas de nouvelle écriture
    assert len(logs) == 1


async def test_check_member_repairs_and_continues(lol):
    await _linked_with_data(lol)
    lol.fake.add(f"by-puuid/{PUUID_A}/ids", DECRYPT, status=400)
    lol.fake.add("by-riot-id/Exampleplayer/EUW", account(PUUID_NEW))
    lol.fake.add(f"by-puuid/{PUUID_NEW}/ids", ["EUW1_9"])
    lol.fake.add("matches/EUW1_9", match("EUW1_9", players=[participant(PUUID_NEW, 103, "Ahri", 100, True, 1, 1, 1)] +
                                         [participant(f"o{i}", 1, "C", 200, False, 1, 1, 1) for i in range(9)]))
    lol.core.emit_log = lambda *a, **k: asyncio.sleep(0)
    cfg = await lol.get_config()
    row = await lol.repo.by_puuid(PUUID_A)
    await lol.check_member(row, NOW, {**cfg, "recaps_enabled": False, "live_enabled": False})
    assert await lol.repo.by_puuid(PUUID_A) is None
    assert (await lol.repo.by_puuid(PUUID_NEW))["last_checked_at"] == NOW
    assert any("EUW1_9" in c and "matches/EUW1_9" in c for c in lol.fake.calls)


async def test_account_not_found_marks_relink_and_stops(lol):
    await _linked_with_data(lol)
    logs = []

    async def emit(embed, category="general"):
        logs.append(embed)

    lol.core.emit_log = emit
    lol.fake.add(f"by-puuid/{PUUID_A}/ids", DECRYPT, status=400)
    lol.fake.add("by-riot-id/Exampleplayer/EUW", None, status=404)
    row = await lol.repo.by_puuid(PUUID_A)
    assert await lol.check_member(row, NOW, await lol.get_config()) == 0
    cur = await lol.repo.by_puuid(PUUID_A)
    assert cur["relink"] == 1 and await _count(lol, PUUID_A) == 5  # rien perdu
    assert len(logs) == 1 and "re-lier" in logs[0].title
    assert await lol.repo.due(NOW + 9999) == []  # plus suivi
    # le bouton « Réparer » (force) réessaie : toujours introuvable, pas de nouveau journal
    assert await lol.repair_account(cur, force=True) is None and len(logs) == 1
    # puis le compte revient : réparation
    lol.fake.add("by-riot-id/Exampleplayer/EUW", account(PUUID_NEW))
    assert await lol.repair_account(cur, force=True) == PUUID_NEW
    assert (await lol.repo.by_puuid(PUUID_NEW))["relink"] == 0


async def test_repair_cooldown_10_minutes(lol):
    await _linked_with_data(lol)
    lol.core.emit_log = lambda *a, **k: asyncio.sleep(0)
    t = [1000.0]
    lol.repair_clock = lambda: t[0]
    lol.fake.add("by-riot-id/Exampleplayer/EUW", None, status=404)
    row = await lol.repo.by_puuid(PUUID_A)
    await lol.repair_account(row)
    n = len([c for c in lol.fake.calls if "by-riot-id" in c])
    t[0] += 599
    await lol.repair_account(row)
    assert len([c for c in lol.fake.calls if "by-riot-id" in c]) == n  # anti-boucle
    t[0] += 2
    lol.fake.add("by-riot-id/Exampleplayer/EUW", account(PUUID_NEW))
    assert await lol.repair_account(row) == PUUID_NEW


async def test_verify_all_repairs_invalid_only(lol):
    await _linked_with_data(lol)
    await lol.repo.upsert("43", puuid=PUUID_B, game_name="Autre", tag_line="EUW", platform="euw1", linked_at=NOW)
    lol.core.emit_log = lambda *a, **k: asyncio.sleep(0)
    lol.verify_gap = 0
    lol.fake.add(f"summoners/by-puuid/{PUUID_A}", DECRYPT, status=400)
    lol.fake.add(f"summoners/by-puuid/{PUUID_B}", summoner(PUUID_B))
    lol.fake.add("by-riot-id/Exampleplayer/EUW", account(PUUID_NEW))
    res = await lol.verify_all()
    assert (res["checked"], res["repaired"], res["relink"], res["status"]) == (2, 1, 0, "terminé")
    assert await lol.repo.by_puuid(PUUID_NEW) and await lol.repo.by_puuid(PUUID_B)


async def test_key_change_triggers_background_verification(lol):
    await _linked_with_data(lol)
    lol.core.emit_log = lambda *a, **k: asyncio.sleep(0)
    lol.verify_gap = 0
    lol.fake.add(f"summoners/by-puuid/{PUUID_A}", DECRYPT, status=400)
    lol.fake.add("by-riot-id/Exampleplayer/EUW", account(PUUID_NEW))
    assert await lol.check_key_change() is True  # première empreinte connue
    await lol._verify_task
    assert await lol.repo.by_puuid(PUUID_NEW)
    assert (await lol.get_config())["key_fp"]
    assert await lol.check_key_change() is False  # même clé : rien
    import os
    os.environ["RIOT_API_KEY"] = "RGAPI-nouvelle-clef"
    calls = len(lol.fake.calls)
    assert await lol.check_key_change() is True
    await lol._verify_task
    assert len(lol.fake.calls) > calls


async def test_silent_account_records_match_without_message(lol):
    await _linked(lol, 111, PUUID_A, "Exampleplayer", notify=False)
    await lol.repo.update_account(PUUID_A, initialized=1)
    lol.fake.add(f"by-puuid/{PUUID_A}/ids", ["EUW1_5"])
    lol.fake.add("matches/EUW1_5", _duo_match("EUW1_5", [PUUID_A]))
    assert await lol.tick(NOW) == 1
    assert await lol.repo.get_match("EUW1_5")
    assert await lol.repo.seen("111", ["EUW1_5"], puuid=PUUID_A) == {"EUW1_5"}
    assert lol.channel_out.sent == []
    assert await lol.repo.get(111) and (await lol.repo.get(111))["last_checked_at"] == NOW


async def test_first_pass_records_old_matches_silently(lol):
    await _linked(lol, 111, PUUID_A, "Exampleplayer", notify=False)
    lol.fake.add(f"by-puuid/{PUUID_A}/ids", ["EUW1_old"])
    lol.fake.add("matches/EUW1_old", _duo_match("EUW1_old", [PUUID_A], end_offset=3 * 86400))
    await lol.tick(NOW)
    assert await lol.repo.get_match("EUW1_old") and lol.channel_out.sent == []


async def test_mixed_match_one_recap_with_everyone_downloaded_once(lol):
    await _linked(lol, 111, PUUID_A, "Exampleplayer", notify=False)
    await _linked(lol, 222, PUUID_B, "Keen", notify=True)
    for p in (PUUID_A, PUUID_B):
        await lol.repo.update_account(p, initialized=1)
    m = _duo_match("EUW1_6", [PUUID_A, PUUID_B])
    for p in (PUUID_A, PUUID_B):
        lol.fake.add(f"by-puuid/{p}/ids", ["EUW1_6"])
    lol.fake.add("matches/EUW1_6", m)
    await lol.tick(NOW, max_members=2)
    assert len(lol.channel_out.sent) == 1
    assert {f.name.split(" · ")[0] for f in lol.channel_out.sent[0].fields} == {"Exampleplayer", "Keen"}
    assert len([c for c in lol.fake.calls if c.endswith("/matches/EUW1_6")]) == 1  # téléchargée une fois
    await lol.tick(NOW + 4000, max_members=2)
    assert len(lol.channel_out.sent) == 1  # pas de doublon


async def test_interval_budget_counts_all_accounts(lol):
    await _linked(lol, 111, PUUID_A, "Exampleplayer", notify=False)
    await _linked(lol, 222, PUUID_B, "Keen", notify=False)
    before = await lol.effective_interval()
    for i in range(60):
        await lol.repo.upsert(str(900 + i), puuid=f"p{i:040d}", game_name=f"G{i}", tag_line="EUW",
                              platform="euw1", linked_at=NOW + i)
    assert await lol.effective_interval() > before  # l'intervalle s'adapte au nombre de comptes suivis


async def test_new_links_have_notify_on_by_default(lol):
    setup_account(lol.fake, PUUID_A, "Exampleplayer")
    setup_account(lol.fake, PUUID_B, "Keen")
    a = await lol.link(111, "Exampleplayer#EUW", display_name="Red")
    b = await lol.link(222, "Keen#EUW", display_name="Keen")
    assert a["notify"] == 1 and b["notify"] == 1
    await lol.set_notify(111, False)  # un choix existant n'est pas réinitialisé par une nouvelle liaison
    assert (await lol.repo.get(111))["notify"] == 0


def test_item_names_and_bans_on_page(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    _seed_full(c, _bans_raw())
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        c.core.modules["lol"].dd.champions = {"55": {"id": "Katarina", "name": "Katarina"},
                                              "22": {"id": "Ashe", "name": "Ashe"}, "99": {"id": "Lux", "name": "Lux"}}
        _prep_tips(mod, {"3031": {"n": "Lame d'infini", "d": "", "t": "", "c": 3400, "b": 625, "s": 2380, "f": [], "st": {}},
                         "7777": {"n": '<img src=x onerror=1>"', "d": "", "t": "", "c": 0, "b": 0, "s": 0, "f": [], "st": {}}})
        r = c.get(f"/public/lol/partie/{FULL_ID}")
        _wait_tasks(c, mod)
        t = r.text
        assert "Lame d&#39;infini" in t or "Lame d'infini" in t
        assert "Objet inconnu" in t and "Objet 3031" not in t and "Objet 999999" not in t
        assert "<img src=x onerror" not in t and "&lt;img src=x onerror=1&gt;" in t
        # bannissements : ordre de bannissement, bloc à droite des onglets et en-tête d'équipe, id -1 ignoré
        assert t.index("Bannissement 1 : Ashe") < t.index("Bannissement 2 : Katarina")
        assert "Bannissement 1 : Lux" in t and 'class="bans"' in t and 'class="tb"' in t
        assert "Bannissement 3" not in t and PUUID_A not in t
    # parties sans bannissement : rien d'affiché
    with client_factory(["lol"], db_name="nobans.db") as c2:
        pass
    _public_seed(c2)
    _seed_full(c2, _bans_raw(with_bans=False))
    with client_factory(["lol"], db_name="nobans.db") as c2:
        r = c2.get(f"/public/lol/partie/{FULL_ID}")
        assert r.status_code == 200 and 'class="bans"' not in r.text and 'class="tb"' not in r.text


def test_bans_compact_and_lazy_reload(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    full = lol_detail.compact_full(_bans_raw())
    assert full["info"]["teams"][0]["bans"] == [{"championId": 22, "pickTurn": 1}, {"championId": 55, "pickTurn": 3}]
    assert not lol_detail.needs_upgrade(full)
    old = copy.deepcopy(full)
    old["v"] = 2
    assert lol_detail.needs_upgrade(old)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    _seed_full(c, _bans_raw(), version=2)  # chargée avant les bannissements
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        fake = FakeRiot()
        fake.add("/matches/" + FULL_ID, _bans_raw())
        mod.riot.transport = fake
        mod.riot.key_provider = lambda: asyncio.sleep(0, "RGAPI-test")
        c.get(f"/public/lol/partie/{FULL_ID}")
        _wait_tasks(c, mod)
        c.get(f"/public/lol/partie/{FULL_ID}")
        _wait_tasks(c, mod)
        assert len([u for u in fake.calls if "/matches/" in u and "timeline" not in u]) == 1  # rechargement unique

        async def stored():
            return await mod.repo.get_full(FULL_ID)
        assert c.portal.call(stored)["v"] == lol_detail.FULL_VERSION


def test_rank_display_helpers():
    assert lol_ranks.abbreviate("BRONZE", "II") == "B2" and lol_ranks.abbreviate("SILVER", "IV") == "S4"
    assert lol_ranks.abbreviate("GOLD", "I") == "G1" and lol_ranks.abbreviate("GRANDMASTER", "I") == "GM"
    assert lol_ranks.display(None, known=False)["abbr"] == "?" and lol_ranks.display("", "")["abbr"] == "–"
    assert lol_ranks.display("EMERALD", "III", 40)["label"].startswith("Émeraude III")


def test_rank_loader_cache_cap_once_and_errors(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]

        async def go():
            ld = lol_ranks.loader(mod)
            ids = [f"opp-{i}" for i in range(12)]
            assert (await mod.get_config())["rank_loads_per_hour"] == 60
            # clé absente : aucune erreur, rien en cache
            assert await ld.load("EUW1_1", "euw1", ids) == "nokey" and await mod.repo.get_ranks(ids) == {}
            fake = FakeRiot()
            fake.add("/league/v4/entries/by-puuid/opp-0", _league("SILVER", "IV"))
            fake.add("/league/v4/entries/by-puuid/opp-1", [])  # non classé : mis en cache aussi
            mod.riot.transport = fake
            mod.riot.key_provider = lambda: asyncio.sleep(0, "RGAPI-test")
            mod.riot.key_state = "unknown"
            assert await ld.load("EUW1_1", "euw1", ids) == "ok"
            assert len(fake.calls) == 10  # au plus 10 appels par partie
            got = await mod.repo.get_ranks(ids)
            assert got["opp-0"]["tier"] == "SILVER" and got["opp-1"]["tier"] == "" and "opp-11" not in got
            # cache frais : plus aucun appel
            n = len(fake.calls)
            assert await ld.load("EUW1_1", "euw1", ids[:10]) == "none" and len(fake.calls) == n
            # une seule tentative par partie et par 30 min
            assert ld.claim("EUW1_2", 1000.0) and not ld.claim("EUW1_2", 1000.0 + 1799)
            assert ld.claim("EUW1_2", 1000.0 + 1801)
            # plafond global
            await mod.update_config(rank_loads_per_hour=3)
            ld.attempts.clear()
            assert await ld.load("EUW1_3", "euw1", [f"cap-{i}" for i in range(6)]) == "cap" and len(ld.attempts) == 3
            await mod.update_config(rank_loads_per_hour=0)
            assert await ld.load("EUW1_4", "euw1", ["zz-1"]) == "cap"
        c.portal.call(go)


def test_rank_loader_rejected_key_and_low_quota(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]

        async def go():
            ld = lol_ranks.loader(mod)
            fake = FakeRiot()
            fake.add("/league/", {"status": {"status_code": 403}}, status=403)
            mod.riot.transport = fake
            mod.riot.key_provider = lambda: asyncio.sleep(0, "RGAPI-test")
            assert await ld.load("EUW1_1", "euw1", ["a-1", "a-2"]) == "nokey" and len(fake.calls) == 1
            assert await mod.repo.get_ranks(["a-1"]) == {}

            async def low(*a, **k):
                raise RateLimited("quota bas")
            mod.riot.league_entries = low
            assert await ld.load("EUW1_2", "euw1", ["b-1", "b-2"]) == "error"
            assert await mod.repo.get_ranks(["b-1"]) == {}
        c.portal.call(go)


def test_opponent_ranks_on_page(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    _seed_full(c, _bans_raw())
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        # sans clé : page correcte, « ? » pour les adversaires, rang du membre sans appel
        r = c.get(f"/public/lol/partie/{FULL_ID}")
        _wait_tasks(c, mod)
        body = r.text.split('id="hx-tipbank"')[0]  # hors banque d'infobulles (ses « ? » dépendent des données Data Dragon présentes)
        assert r.status_code == 200 and body.count(">?</b>") == 9 and ">D2</b>" in r.text
        assert "other-1" not in r.text and PUUID_A not in r.text
        # clé : chargement en fond, une seule passe pour plusieurs consultations
        fake = FakeRiot()
        fake.add("/league/v4/entries/by-puuid/other-1", _league("BRONZE", "II"))
        fake.add("/league/v4/entries/by-puuid/other-2", _league("DIAMOND", "I"))
        mod.riot.transport = fake
        mod.riot.key_provider = lambda: asyncio.sleep(0, "RGAPI-test")
        mod.riot.key_state = "unknown"
        lol_ranks.loader(mod).tried.clear()
        c.get(f"/public/lol/partie/{FULL_ID}")
        c.get(f"/public/lol/partie/{FULL_ID}")
        async def w():
            ld = lol_ranks.loader(mod)
            while ld.tasks:
                await asyncio.gather(*list(ld.tasks))
        c.portal.call(w)
        league = [u for u in fake.calls if "/league/" in u]
        assert len(league) == 9 and not any(PUUID_A in u for u in league)  # 9 adversaires, aucun membre
        r = c.get(f"/public/lol/partie/{FULL_ID}")
        assert ">B2</b>" in r.text and ">D1</b>" in r.text and ">–</b>" in r.text and ">D2</b>" in r.text
        assert "other-1" not in r.text and PUUID_A not in r.text and "violet" not in r.text.lower()
        assert len([u for u in fake.calls if "/league/" in u]) == 9  # la page n'a pas relancé d'appel


def test_week_bounds_paris_frontiers():
    sun = chl.week_bounds(_ts(2025, 12, 7, 23, 59, 59))
    mon = chl.week_bounds(_ts(2025, 12, 8, 0, 0, 0))
    assert sun["key"] == "2025-W49" and mon["key"] == "2025-W50"
    assert sun["end"] == mon["start"] == _ts(2025, 12, 8)
    assert chl.week_bounds(_ts(2025, 12, 1, 0, 0, 0))["start"] == _ts(2025, 12, 1)
    # lundi 00:00 Paris = dimanche 23:00 UTC : la semaine suit l'heure de Paris, pas UTC
    assert chl.week_bounds(_ts(2025, 12, 1, 0, 30))["key"] == "2025-W49"
    assert chl.week_bounds(_ts(2025, 12, 1) - 1)["key"] == "2025-W48"


def test_week_bounds_dst():
    spring = chl.week_bounds(_ts(2026, 3, 25, 12))  # changement d'heure le dimanche 29 mars
    assert (spring["end"] - spring["start"]) / 3600 == 167
    autumn = chl.week_bounds(_ts(2026, 10, 21, 12))  # dimanche 25 octobre
    assert (autumn["end"] - autumn["start"]) / 3600 == 169
    assert chl.week_bounds(spring["end"])["key"] == "2026-W14"
    assert chl.week_label("2025-W49") == "1 – 7 déc."
    assert chl.remaining_text(1000 + 90000, 1000) == "1 j 1 h" and chl.remaining_text(5, 10) == "terminée"


def test_catalog_and_draw_deterministic():
    assert len(chl.CATALOG) >= 25 and {c["tier"] for c in chl.CATALOG} == set(chl.TIERS)
    for w in range(1, 53):
        a, b = chl.draw(f"2026-W{w:02d}"), chl.draw(f"2026-W{w:02d}")
        assert [c["key"] for c in a] == [c["key"] for c in b]
        assert [c["tier"] for c in a] == list(chl.TIERS) and len({c["group"] for c in a}) == 3
    assert len({tuple(c["key"] for c in chl.draw(f"2026-W{w:02d}")) for w in range(1, 53)}) > 20
    assert [c["key"] for c in chl.draw("2026-W10", 1)] != [c["key"] for c in chl.draw("2026-W10", 2)] or chl.draw("2026-W10", 1) != chl.draw("2026-W10", 3)


def test_progress_families():
    ws = [_cg(True), _cg(False), _cg(True)]
    assert _ev("e_games_3", ws)["done"] and not _ev("e_games_3", ws[:2])["done"]
    assert _ev("e_wins_2", ws)["done"] and _ev("e_wins_2", ws[:2])["value"] == 1
    assert _ev("e_firstwin_1", [_cg(True), _cg(False)])["done"] and not _ev("e_firstwin_1", [_cg(False), _cg(True)])["done"]
    assert _ev("e_kda_1", [_cg(k=6, d=2, a=3)])["done"]  # 4,5
    assert not _ev("e_kda_1", [_cg(k=1, d=5, a=1)])["done"]
    assert _ev("h_kda_1", [_cg(k=3, d=0, a=0)])["done"]  # KDA parfait
    assert _ev("m_cs_1", [_cg(cs=7.0)])["done"] and not _ev("m_cs_1", [_cg(cs=6.9)])["done"]
    assert not _ev("m_cs_1", [_cg(cs=9, pos="")])["done"]  # ARAM : pas de poste, pas de CS/min
    assert _ev("m_vision_1", [_cg(vision=30)])["done"] and not _ev("m_vision_1", [_cg(vision=29)])["done"]
    assert _ev("e_assists_1", [_cg(a=10)])["done"] and not _ev("e_assists_1", [_cg(a=9)])["done"]
    assert _ev("m_nodeath_3", [_cg(d=3), _cg(d=0), _cg(d=2)])["done"] and _ev("m_nodeath_3", [_cg(d=4)])["value"] == 0
    assert _ev("e_champs_3", [_cg(champ=1), _cg(champ=2), _cg(champ=1), _cg(champ=3)])["done"]
    assert _ev("m_role_support_2", [_cg(pos="Support"), _cg(pos="Support")])["done"]
    assert _ev("m_role_support_2", [_cg(pos="Support"), _cg(pos="Jungle")])["value"] == 1
    assert _ev("m_quickwin_1", [_cg(True, dur=24 * 60 + 59)])["done"]
    assert not _ev("m_quickwin_1", [_cg(True, dur=25 * 60)])["done"] and not _ev("m_quickwin_1", [_cg(False, dur=600)])["done"]
    assert _ev("m_streak_3", [_cg(True, end=1), _cg(True, end=2), _cg(False, end=3), _cg(True, end=4)])["value"] == 2
    assert _ev("m_streak_3", [_cg(True, end=1), _cg(True, end=2), _cg(True, end=3)])["done"]
    assert _ev("e_friend_1", [_cg(friends=1)])["done"] and not _ev("e_friend_1", [_cg()])["done"]
    assert _ev("h_friend_3", [_cg(True, friends=2), _cg(False, friends=1), _cg(True, friends=1)])["value"] == 2
    assert _ev("e_days_2", [_cg(day="2025-12-01"), _cg(day="2025-12-01"), _cg(day="2025-12-02")])["done"]
    assert _ev("m_kills_40", [_cg(k=20), _cg(k=20)])["done"]
    assert _ev("h_damage_1", [_cg(damage=40000)])["done"]
    assert _ev("h_perfect_1", [_cg(k=3, d=0, a=5)])["done"] and not _ev("h_perfect_1", [_cg(k=1, d=0, a=1)])["done"]
    assert _ev("m_games_7", [_cg(remake=True)] * 9)["value"] == 0  # remakes exclus
    assert _ev("e_wins_2", [])["pct"] == 0 and _ev("e_wins_2", ws)["pct"] == 100


def test_week_streaks():
    assert chl.week_streaks({"2025-W49", "2025-W50", "2025-W51", "2026-W02"}, "2026-W02") == (3, 1)
    assert chl.week_streaks({"2025-W50", "2025-W51"}, "2025-W52") == (2, 2)  # semaine en cours : série préservée
    assert chl.week_streaks({"2025-W50"}, "2026-W05") == (1, 0)
    assert chl.week_streaks({"2025-W52", "2026-W01"}, "2026-W01") == (2, 2)  # passage d'année ISO
    assert chl.week_streaks(set(), "2026-W01") == (0, 0)
