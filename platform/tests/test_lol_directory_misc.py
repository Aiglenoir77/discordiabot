"""Tests LoL : annuaire, mode soirée, saison, aperçus de liens, résumé hebdomadaire."""
from __future__ import annotations

from lol_support import *  # noqa: F401,F403

def test_public_directory(client_factory, monkeypatch):
    import re
    from discordiabot.modules.lol import directory
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_directory(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]

        def call(fn):
            return c.portal.call(fn)

        async def hide_member():
            return await mod.toggle_private(444)
        assert call(hide_member) is True
        r = c.get("/public/lol/joueurs")
        assert r.status_code == 200 and "Tous les" in r.text
        # rang réel : Diamant > Or > non classé ; un compte par membre (le smurf n'est pas une ligne)
        assert _names(r.text) == ["Red", "Zed", "Keen"]
        assert "Diamant II" in r.text and "Flex : Argent I" in r.text and "Classé" in r.text and "Non classé" in r.text
        assert "2 comptes liés" in r.text and "Smurfplayer#EUW (smurf)" in r.text
        assert re.search(r'<li><b>3</b><span>membres</span></li>', r.text) and re.search(r'<li><b>2</b><span>classés</span></li>', r.text)
        assert 'href="/public/lol/joueur/exampleplayer-euw/analyse"' in r.text and 'href="/public/lol/joueur/exampleplayer-euw"' in r.text
        assert 'href="/public/lol/joueurs"' in r.text and 'aria-current="page">Joueurs' in r.text  # navigation
        assert 'href="/public/lol/joueurs"' in c.get("/public/lol").text
        # confidentialité : membre masqué absent partout (ligne, compteur, lien, histogramme), aucun puuid
        for p in (PUUID_A, PUUID_B, PUUID_C, PUUID_E, PUUID_F):
            assert p not in r.text
        assert "Fantome" not in r.text and "fantome-euw" not in r.text and "puuid" not in r.text.lower()
        assert "Challenger" not in r.text and "Répartition des rangs solo : Fer 0, Bronze 0, Argent 0, Or 1, Platine 0, Émeraude 0, Diamant 1, Maître et + 0, Non classé 1" in r.text
        # tri et filtres rendus côté serveur (liens classiques, sans JavaScript)
        assert _names(c.get("/public/lol/joueurs?tri=nom").text) == ["Keen", "Red", "Zed"]
        assert _names(c.get("/public/lol/joueurs?tri=nom&ordre=desc").text) == ["Zed", "Red", "Keen"]
        assert _names(c.get("/public/lol/joueurs?tri=lp").text) == ["Red", "Zed", "Keen"]
        assert _names(c.get("/public/lol/joueurs?tri=niveau&ordre=asc").text) == ["Zed", "Red", "Keen"]
        assert _names(c.get("/public/lol/joueurs?tri=winrate").text)[0] in ("Red", "Zed")
        t = c.get("/public/lol/joueurs?rang=or").text
        assert 'aria-current="true"' in t and 'href="?"' in t  # puce active, retrait = retour à l'URL nue
        assert _visible(t) == ["zedzedeuwzed"]
        assert c.get("/public/lol/joueurs?rang=nc").text.count(" hidden>") == 2
        assert "Aucun joueur ne correspond" in c.get("/public/lol/joueurs?rang=maitre").text  # présent mais masqué par défaut
        assert c.get("/public/lol/joueurs?rang=maitre").text.count('class="dr-i"') == 3
        assert c.get("/public/lol/joueurs?rang=%3Cx%3E&tri=hack&vue=zz&page=-1").status_code == 200  # valeurs inconnues : défauts
        # recherche sans accents ni JavaScript (le nom, le Riot ID et le compte secondaire visible comptent)
        s = c.get("/public/lol/joueurs?q=K%C3%A9%C3%A9n&vue=tableau").text
        assert 'value="Kéén"' in s and 'data-n="keenkeeneuwkeen"' in s
        assert '<table class="dr-t">' in s and 'data-dr-th="rang" aria-sort="descending"' in s and 'data-dr-th="nom" aria-sort="none"' in s
        assert _visible(c.get("/public/lol/joueurs?q=smurfplayer").text) == ["redexampleplayereuwexampleplayersmurfplayer"]
        # état vide
        e = c.get("/public/lol/joueurs?q=zzzz").text
        assert "Aucun joueur ne correspond" in e and 'data-dr-none role="status"' in e and "Réinitialiser les filtres" in e
        # compte secondaire masqué : le membre reste (son principal est visible), le compte disparaît partout
        async def hide_account():
            return await mod.toggle_private(111, PUUID_C)
        assert call(hide_account) is True
        r = c.get("/public/lol/joueurs")
        assert _names(r.text) == ["Red", "Zed", "Keen"] and "Smurfplayer" not in r.text and "comptes liés" not in r.text
        assert _visible(c.get("/public/lol/joueurs?q=smurfplayer").text) == [] and "smurfplayer" not in c.get("/public/lol/joueurs").text.lower()
        # en partie maintenant (cache du suivi, aucun appel Riot) : badge, lien vers En direct, filtre, rail, compteur
        assert "EN DIRECT" not in r.text.replace("En direct", "") and 'dr-bd live' not in r.text
        mod.live_cache.loaded = True
        mod.live_cache.games["EUW1_live"] = {"id": "EUW1_live", "pf": "euw1", "q": 420, "m": "CLASSIC", "st": int(logic.now_ts() * 1000), "ln": 60,
                                             "seen": logic.now_ts(), "mem": {}, "bans": [],
                                             "pl": [{"u": PUUID_A, "c": 103, "t": 100, "r": "Exampleplayer#EUW", "s": [4, 7]},
                                                    {"u": PUUID_F, "c": 1, "t": 200, "r": "Fantome#EUW", "s": [4, 7]}]}
        r = c.get("/public/lol/joueurs")
        assert r.text.count('class="dr-bd live" href="/public/lol/live"') == 1 and '<a href="/public/lol/live">En direct</a>' in r.text
        assert re.search(r'<li class="live"><b>1</b><span>en partie</span></li>', r.text) and "Fantome" not in r.text
        assert _visible(c.get("/public/lol/joueurs?statut=live").text) == ["redexampleplayereuwexampleplayer"]
        assert c.get("/public/lol/joueurs?statut=actif").status_code == 200 and c.get("/public/lol/joueurs?statut=inactif").status_code == 200
        # pagination au-delà de PAGE_SIZE : lignes de la page seulement, liens conservant les paramètres
        monkeypatch.setattr(directory, "PAGE_SIZE", 2)
        p1 = c.get("/public/lol/joueurs?tri=nom")
        assert _names(p1.text) == ["Keen", "Red"] and 'rel="next"' in p1.text and "Page 1 sur 2" in p1.text and "data-dr-i" not in p1.text.split("<script")[0].split("dr-grid")[0]
        p2 = c.get("/public/lol/joueurs?tri=nom&page=2")
        assert _names(p2.text) == ["Zed"] and 'rel="prev"' in p2.text and "Fantome" not in p2.text
        assert _names(c.get("/public/lol/joueurs?tri=nom&page=99").text) == ["Zed"]
        monkeypatch.setattr(directory, "PAGE_SIZE", 60)
        # profils publics désactivés : aucune fiche liée (même règle que la recherche), la liste reste sans lien
        async def off():
            await mod.update_config(public_profiles=False)
        call(off)
        r = c.get("/public/lol/joueurs")
        assert r.status_code == 200 and "/public/lol/joueur/" not in r.text and "Red" in r.text
        assert "Fantome" not in r.text


def test_public_directory_empty(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        r = c.get("/public/lol/joueurs")
        assert r.status_code == 200 and "Aucun joueur pour le moment" in r.text and "<ul class=\"dr-grid\"" not in r.text


def test_compact_timeline_positions_ev_version_and_size():
    tl = lol_detail.compact_timeline(_rp_raw())
    assert tl["tv"] == lol_detail.TL_VERSION == 2 and tl["v"] == 1 and not lol_detail.tl_needs_upgrade(tl)
    assert len(tl["pp"]) == 31 and all(len(f) == 10 and all(len(q) == 2 for q in f) for f in tl["pp"])
    assert all(0 <= v <= 149 and isinstance(v, int) for f in tl["pp"] for q in f for v in q)
    assert tl["pp"][0][0] == [10, 10]  # (1000, 950) / 100 arrondi, participantId 1 en premier
    assert tl["lt"] == 30 * 60 - 17  # dernière image : instant réel de fin
    kinds = [e[1] for e in tl["ev"]]
    assert {"k", "d", "t", "i", "p"} <= set(kinds) and kinds.count("d") == 1  # type inconnu et kill sans position : écartés
    k = next(e for e in tl["ev"] if e[1] == "k")
    assert k[:6] == [55, "k", 148, 148, 2, 7] and k[6] == 2  # t, type, x, y, tueur, victime, assistants…
    assert next(e for e in tl["ev"] if e[1] == "d") == [300, "d", 99, 44, 2, 100, 4]  # sous-type AIR_DRAGON
    assert next(e for e in tl["ev"] if e[1] == "t") == [480, "t", 50, 50, 7, 100]
    assert next(e for e in tl["ev"] if e[1] == "i")[5] == 200 and [e[0] for e in tl["ev"]] == sorted(e[0] for e in tl["ev"])
    assert "secret-puuid" not in json.dumps(tl) and len(tl["e"]) >= 1
    # pire cas réaliste (60 min, 3 kills/min avec 4 assistants) : pp + ev + tv + lt < 12 Ko, objectifs conservés
    big = lol_detail.compact_timeline(_rp_raw(minutes=60, kills_per_min=3, assists=4))
    cut = {k: big[k] for k in ("pp", "ev", "tv", "lt")}
    assert len(json.dumps(cut, separators=(",", ":"))) < 12_000, len(json.dumps(cut, separators=(",", ":")))
    assert any(e[1] == "d" for e in big["ev"]) and any(e[1] == "t" for e in big["ev"]) and any(e[1] == "i" for e in big["ev"])
    assert sum(1 for e in big["ev"] if e[1] == "p") <= lol_detail.PLATE_CAP
    typical = {k: tl[k] for k in ("pp", "ev", "tv", "lt")}
    assert len(json.dumps(typical, separators=(",", ":"))) < 6_000


def test_compact_timeline_without_positions_and_old_format():
    tl = lol_detail.compact_timeline(_tl_raw())  # Riot sans positions : aucune clé pp, mais version courante
    assert "pp" not in tl and "ev" not in tl and tl["tv"] == 2 and not lol_detail.tl_needs_upgrade(tl)
    assert lol_replay.state_of(tl) == "none"
    old = {"v": 1, "f": tl["f"], "e": tl["e"], "dp": []}  # ancien format : lisible, à recharger une fois
    assert lol_detail.tl_needs_upgrade(old) and lol_replay.state_of(old) == "pending" and not lol_replay.usable(old)
    assert not lol_detail.tl_needs_upgrade({"v": 1, "f": [], "e": [], "empty": True}) and not lol_detail.tl_needs_upgrade(None)
    assert lol_replay.state_of({"v": 1, "f": [], "e": [], "empty": True}) == "none" and lol_replay.state_of(None) == "none"
    assert lol_replay.state_of(lol_detail.compact_timeline(_rp_raw())) == "ok"
    # position absente d'un joueur : [-1, -1], jamais d'exception
    raw = _rp_raw(minutes=3)
    raw["info"]["frames"][1]["participantFrames"]["4"].pop("position")
    assert lol_detail.compact_timeline(raw)["pp"][1][3] == [-1, -1]
    assert lol_replay.pct(0, 0) == (0.0, 100.0) and lol_replay.pct(148.2, 148.2) == (100.0, 0.0) and lol_replay.pct(999, -5) == (100.0, 100.0)


def test_backfill_select_old_timelines_order_cap_retry():
    now = 1e6
    rows = [
        {"match_id": "EUW1_100", "platform": "euw1", "game_end": 100, "has_full": True, "has_tl": True, "tl_pos": False},
        {"match_id": "EUW1_200", "platform": "euw1", "game_end": 200, "has_full": True, "has_tl": True, "tl_pos": False},
        {"match_id": "EUW1_300", "platform": "euw1", "game_end": 300, "has_full": True, "has_tl": True, "tl_pos": True},
        {"match_id": "EUW1_150", "platform": "euw1", "game_end": 150, "has_full": True, "has_tl": False, "tl_pos": False},
        {"match_id": "EUW1_900", "platform": "euw1", "game_end": 900, "has_full": False, "has_tl": False},
    ]
    assert lol_bf.select(rows, {}, now) == ("full", "EUW1_900", "euw1")  # détails manquants d'abord
    assert lol_bf.select(rows, {}, now, allow_full=False) == ("timeline", "EUW1_150", "euw1")  # puis chronologies absentes
    rows2 = [r for r in rows if r["match_id"] != "EUW1_150"]
    assert lol_bf.select(rows2, {}, now, allow_full=False) == ("timeline", "EUW1_200", "euw1")  # puis anciennes : récentes d'abord
    tried = {"timeline:EUW1_200": now - 3600}  # tentée il y a 1 h : pas avant 6 h
    assert lol_bf.select(rows2, tried, now, allow_full=False)[1] == "EUW1_100"
    assert lol_bf.select(rows2, tried, now + lol_bf.RETRY_GAP, allow_full=False)[1] == "EUW1_200"
    assert lol_bf.RETRY_GAP == 6 * 3600
    assert lol_bf.select(rows2, {}, now, allow_full=False, allow_timeline=False) is None  # plafond « chronologie » atteint
    assert lol_bf.select([{**rows[2]}], {}, now) is None  # au format courant : rien à faire
    assert lol_bf.pos_progress(rows) == {"done": 1, "total": 5}
    # lignes sans la clé tl_pos (anciens appelants) : considérées à jour
    assert lol_bf.select([{"match_id": "EUW1_5", "platform": "euw1", "game_end": 1, "has_full": True, "has_tl": True}], {}, now) is None


async def test_backfill_rows_flag_and_run_reloads_old_timeline(lol):
    await _bf_seed(lol)
    a, b = "EUW1_7000000010", "EUW1_7000000011"
    for mid in (a, b):
        await lol.repo.save_full(mid, lol_detail.compact_full(_full_raw(mid)), NOW)
    old = {k: v for k, v in lol_detail.compact_timeline(_tl_raw()).items() if k != "tv"}
    await lol.repo.save_timeline(a, old, NOW)  # ancien format
    await lol.repo.save_timeline(b, {"v": 1, "f": [], "e": [], "empty": True}, NOW)  # introuvable : pas à recharger
    rows = {r["match_id"]: r for r in await lol.repo.backfill_rows()}
    assert rows[a]["tl_pos"] is False and rows[b]["tl_pos"] is True
    lol.fake.routes.clear()
    lol.fake.add(f"matches/{a}/timeline", _rp_raw())
    t = 5_000_000.0
    res = await lol.backfill_run(t)
    assert res == {"did": "timeline", "why": "ok", "match_id": a} and len(lol.fake.calls) == 1
    tl = await lol.repo.get_timeline(a)
    assert tl["tv"] == 2 and len(tl["pp"]) == 31
    assert (await lol.backfill_run(t + 100))["did"] is None and len(lol.fake.calls) == 1  # plus rien : aucun appel
    assert (await lol.backfill_dashboard())["positions"] == {"done": 2, "total": 2}
    # plafond « chronologie » : à 0, l'ancienne chronologie n'est pas touchée
    await lol.repo.save_timeline(a, old, NOW)
    await lol.update_config(backfill_timeline_per_hour=0)
    n = len(lol.fake.calls)
    assert (await lol.backfill_run(t + 7 * 3600))["did"] is None and len(lol.fake.calls) == n
    # marge de budget : fenêtre utilisée à plus de 50 % → aucun appel
    await lol.update_config(backfill_timeline_per_hour=15)
    lol.riot.limiter.stamps.extend([lol.riot.limiter.clock()] * 60)
    assert (await lol.backfill_run(t + 8 * 3600))["why"] == "budget" and len(lol.fake.calls) == n
    lol.riot.limiter.stamps.clear()
    # introuvable chez Riot : la chronologie existante est conservée, retentée au plus tôt après 6 h
    lol.fake.routes.clear()
    lol_detail.timeline_loader(lol).tried.clear()
    assert (await lol.backfill_run(t + 9 * 3600))["why"] == "missing"
    assert (await lol.repo.get_timeline(a)).get("empty") is None and len(lol.fake.calls) == n + 1
    lol_detail.timeline_loader(lol).tried.clear()
    assert (await lol.backfill_run(t + 9 * 3600 + 3600))["did"] is None and len(lol.fake.calls) == n + 1  # < 6 h
    lol.fake.add(f"matches/{a}/timeline", _rp_raw())
    lol_detail.timeline_loader(lol).tried.clear()
    assert (await lol.backfill_run(t + 9 * 3600 + 6 * 3600 + 5))["did"] == "timeline"
    assert (await lol.repo.get_timeline(a))["tv"] == 2
    assert all("7000000012" not in u for u in lol.fake.calls)  # jamais de membre masqué


def test_match_page_replay_tab_with_positions(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)

    def mutate(raw):
        raw["info"]["participants"][2]["riotIdGameName"] = "<script>alert(7)</script>&Z"
        raw["info"]["participants"][4]["riotIdGameName"] = "Secretname"
    _seed_pos(c, lol_detail.compact_timeline(_rp_raw()), mutate, hidden_other=True)
    with client_factory(["lol"]) as c:
        r = c.get(f"/public/lol/partie/{FULL_ID}")
        t = r.text
        assert r.status_code == 200 and 'data-tab="replay"' in t and 'id="replay"' in t and ">Replay<" in t
        assert 'id="rp-map"' in t and 'type="range"' in t and "Lecture" in t and "JavaScript est désactivé" in t
        raw_json, data = _replay_json(t)
        assert len(raw_json) < 60_000 and len(data["pp"]) == 31 and len(data["p"]) == 10 and data["lt"] == 1783
        assert data["sel"] == 0 and (data["tp"] is None or len(data["tp"]) == 2)
        # confidentialité : aucun puuid, nom masqué remplacé, balise échappée (JSON et HTML)
        low = t.lower()
        assert "puuid" not in low and "secret-puuid" not in t and PUUID_A not in t and "other-3" not in t
        assert "Secretname" not in t and "Joueur masqué" in [q[2] for q in data["p"]]
        assert "<script>alert(7)" not in t and "\\u003cscript\\u003ealert(7)" in raw_json and "&lt;script&gt;alert(7)" in t
        assert "violet" not in low
        # sans JS : journal et positions de départ rendus côté serveur
        assert 'id="rp-log"' in t and "élimine" in t and "Tour bleue détruite" in t and "Inhibiteur rouge détruit" in t and "Dragon des nuées" in t
        assert t.count('class="rp-p ') == 10 and 'data-team="blue"' in t and "Tours restantes" in t
        # joueur choisi par ?j=, valeur invalide ignorée
        r = c.get(f"/public/lol/partie/{FULL_ID}?j=3")
        assert _replay_json(r.text)[1]["sel"] == 3 and 'class="rp-p blue sel"' in r.text
        for bad in ("99", "abc", "<x>"):
            assert _replay_json(c.get(f"/public/lol/partie/{FULL_ID}?j={bad}").text)[1]["sel"] == 0


def test_match_page_replay_pending_and_absent(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    # ancienne chronologie (sans pp, sans tv) : message + progression, onglet présent
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    old = {k: v for k, v in lol_detail.compact_timeline(_tl_raw()).items() if k != "tv"}
    _seed_pos(c, old)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        mod.backfill_state["pos"] = {"done": 3, "total": 12}
        r = c.get(f"/public/lol/partie/{FULL_ID}")
        t = r.text
        assert r.status_code == 200 and 'data-tab="replay"' in t and 'id="rp-data"' not in t
        assert "Positions pas encore enregistrées pour cette partie" in t and "le rattrapage les ajoute progressivement" in t
        assert "3/12" in t and "Pas de positions pour cette partie" not in t
    # chronologie au format courant mais sans position fournie par Riot
    with client_factory(["lol"], db_name="web2.db") as c2:
        pass
    _public_seed(c2)
    _seed_pos(c2, lol_detail.compact_timeline(_tl_raw()))
    with client_factory(["lol"], db_name="web2.db") as c2:
        t = c2.get(f"/public/lol/partie/{FULL_ID}").text
        assert "Pas de positions pour cette partie" in t and 'id="rp-data"' not in t and "pas encore enregistrées" not in t
    # sans chronologie : proposition de chargement ; version réduite : pas d'onglet Replay
    with client_factory(["lol"], db_name="web3.db") as c3:
        pass
    _public_seed(c3)
    _seed_pos(c3, None)
    with client_factory(["lol"], db_name="web3.db") as c3:
        t = c3.get(f"/public/lol/partie/{FULL_ID}").text
        assert 'data-tab="replay"' in t and "Le replay s'appuie sur la chronologie" in t
    with client_factory(["lol"], db_name="web4.db") as c4:
        pass
    _public_seed(c4)
    with client_factory(["lol"], db_name="web4.db") as c4:
        t = c4.get(f"/public/lol/partie/{FULL_ID}").text
        assert 'id="replay"' not in t and 'data-tab="replay"' not in t


def test_match_page_old_timeline_reloaded_once(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    old = {k: v for k, v in lol_detail.compact_timeline(_tl_raw()).items() if k != "tv"}
    _seed_pos(c, old)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        fake = FakeRiot()
        fake.add("/matches/" + FULL_ID + "/timeline", _rp_raw())
        mod.riot.transport = fake
        mod.riot.key_provider = lambda: asyncio.sleep(0, "RGAPI-test")
        c.get(f"/public/lol/partie/{FULL_ID}")
        _wait_tasks(c, mod)
        tls = lambda: [u for u in fake.calls if u.endswith("/timeline")]  # noqa: E731
        assert len(tls()) == 1  # une seule fois
        t = c.get(f"/public/lol/partie/{FULL_ID}").text
        assert 'id="rp-data"' in t and "pas encore enregistrées" not in t
        c.get(f"/public/lol/partie/{FULL_ID}")
        _wait_tasks(c, mod)
        assert len(tls()) == 1


def test_evening_grouping_gap_90min_midnight_and_members():
    t0 = _evts(2026, 12, 12, 21)
    g = [_eg("M1", t0), _eg("M2", t0 + 1800 + 89 * 60), _eg("M3", t0 + 2 * (1800 + 89 * 60))]
    assert len(ev_mod.group_sessions(g)) == 1  # 89 min entre la fin et le début : même soirée
    g2 = [_eg("M1", t0), _eg("M2", t0 + 1800 + 90 * 60)]
    sess = ev_mod.group_sessions(g2)
    assert [len(s) for s in sess] == [1, 1] and sess[0][0]["match_id"] == "M2"  # 90 min pile : deux soirées, récente d'abord
    # minuit : 23 h 10 puis 00 h 20 le lendemain = une seule soirée, datée de sa première partie
    late = [_eg("N1", _evts(2026, 12, 12, 23, 10)), _eg("N2", _evts(2026, 12, 13, 0, 20))]
    s = ev_mod.group_sessions(late)
    assert len(s) == 1
    a = ev_mod.analyse(s[0])
    assert a["overnight"] and a["date"] == "samedi 12 décembre" and a["date_end"] == "dimanche 13 décembre" and a["id"].startswith("20261212-")
    # plusieurs membres dans la même plage : une soirée, participants ordonnés par nombre de parties
    multi = [_eg("P1", t0, uids=("u1", "u2"), kind="allies"), _eg("P2", t0 + 3000, uids=("u2",)), _eg("P3", t0 + 6000, uids=("u3",))]
    a = ev_mod.analyse(ev_mod.group_sessions(multi)[0])
    assert a["members"] == ["u2", "u1", "u3"] and a["n"] == 3 and a["friends_games"] == 1
    # les parties qui se chevauchent entre membres restent ensemble
    over = [_eg("Q1", t0, dur=3600, uids=("u1",)), _eg("Q2", t0 + 600, dur=3600, uids=("u2",))]
    assert len(ev_mod.group_sessions(over)) == 1


def test_evening_balance_titles_and_ids():
    t0 = _evts(2026, 12, 12, 20)
    wins = [True, True, False, True, True]
    gs = [_eg(f"B{i}", t0 + i * 2400, win=w, k=6, d=2, a=4, scores={"u1": 60.0 + i}) for i, w in enumerate(wins)]
    gs[3]["members"][0]["penta"] = 1
    a = ev_mod.analyse(gs)
    assert (a["n"], a["wins"], a["losses"], a["winrate"]) == (5, 4, 1, 80)
    assert a["streaks"]["win"] == 2 and a["streaks"]["loss"] == 1
    assert (a["k"], a["d"], a["a"]) == (30, 10, 20) and a["kda_txt"] == "5,00"
    assert a["title"] == "Soirée en feu" and "Soirée pentakill" in a["titles"] and "Marathon" not in a["titles"]
    assert a["moment"]["why"] == "Pentakill" and a["moment"]["index"] == 4
    assert a["mvp"] is None  # un seul membre : pas de classement interne
    assert a["span_text"] == "3 h 05" or a["span"] > 0
    # soirée de galère, marathon, tilt (3 défaites de suite), aucun effectif trop faible
    bad = [_eg(f"L{i}", t0 + i * 2400, win=(i == 0)) for i in range(6)]
    b = ev_mod.analyse(bad)
    assert b["title"] == "Soirée de galère" and "Marathon" in b["titles"] and b["tilt"] == [{"from": 2, "n": 5}]
    assert any("5 défaites de suite" in n for n in b["notes"])
    short = ev_mod.analyse([_eg("S1", t0), _eg("S2", t0 + 2400, win=False)])
    assert short["title"] == "Soirée tranquille" and "trop peu" in short["notes"][0]
    mid = ev_mod.analyse([_eg(f"T{i}", t0 + i * 2400, win=i % 2 == 0) for i in range(4)])
    assert mid["title"] == "Soirée de jeu"  # 50 % : ni feu ni galère
    # remake : listé mais hors V/D et hors KDA ; duel : ni victoire ni défaite
    mix = ev_mod.analyse([_eg("X1", t0), _eg("X2", t0 + 2400, remake=True), _eg("X3", t0 + 4800, kind="duel", uids=("u1", "u2"), win=None)])
    assert (mix["wins"], mix["losses"], mix["duels"], mix["remakes"]) == (1, 0, 1, 1)
    # identifiant : stable, opaque (date + empreinte), ne dépend ni des membres ni d'un puuid
    i1 = ev_mod.evening_id(gs)
    assert i1 == ev_mod.evening_id(list(reversed(gs))) and ev_mod.valid_id(i1) and "puuid" not in i1
    assert not ev_mod.valid_id("../etc/passwd") and not ev_mod.valid_id("20261212-ZZZZZZ") and not ev_mod.valid_id("")
    # classement interne : MVP par score moyen, « Boulet » seulement avec écart net
    duo = [_eg(f"D{i}", t0 + i * 2400, uids=("u1", "u2"), kind="allies", scores={"u1": 70.0, "u2": 50.0}) for i in range(3)]
    for g in duo:
        g["members"][1]["d"] = 9
    c = ev_mod.analyse(duo)
    assert c["mvp"]["uid"] == "u1" and c["boulet"]["uid"] == "u2" and c["deaths_worst"]["uid"] == "u2"
    # LP : seulement avec relevés avant ET après, jamais si le membre a joué un autre jour entre les deux
    pts = [("2026-12-10", 1000, "Or II · 0 LP"), ("2026-12-14", 1040, "Or II · 40 LP")]
    r = ev_mod.lp_change(pts, t0, t0 + 7200)
    assert r and r["delta"] == 40
    assert ev_mod.lp_change(pts, t0, t0 + 7200, other_days=["2026-12-13"]) is None
    assert ev_mod.lp_change(pts[:1], t0, t0 + 7200) is None
    assert a["lp"] == {} and "svg" in ev_mod.form_svg(a["form"], a["results"])


def test_public_evenings_pages_and_privacy(client_factory, monkeypatch):
    import re
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_evenings(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]

        async def hide():
            return await mod.toggle_private(444)
        assert c.portal.call(hide) is True
        r = c.get("/public/lol/soirees")
        assert r.status_code == 200 and "Soirée" in r.text
        ids = re.findall(r'href="/public/lol/soiree/(\d{8}-[0-9a-f]{6})"', r.text)
        assert len(set(ids)) == 2
        for p in (PUUID_A, PUUID_B, PUUID_E, PUUID_F):
            assert p not in r.text
        assert "Fantome" not in r.text and "puuid" not in r.text.lower() and "Hidden" not in r.text
        # filtres : période, membre inconnu ignoré, pagination valide
        assert len(set(re.findall(r'href="/public/lol/soiree/(\d{8}-[0-9a-f]{6})"', c.get("/public/lol/soirees?p=7").text))) == 2
        assert c.get("/public/lol/soirees?m=zed-euw").text.count('class="ev-card') == 1
        assert c.get("/public/lol/soirees?m=%3Cscript%3E&page=99999&p=zz").status_code == 200
        # détail de la grande soirée (5 parties, 3 membres visibles)
        big = next(i for i in ids if "Exampleplayer" in c.get(f"/public/lol/soiree/{i}").text and "Keen" in c.get(f"/public/lol/soiree/{i}").text)
        d = c.get(f"/public/lol/soiree/{big}")
        assert d.status_code == 200
        t = d.text
        assert t.count('class="ev-g ') == 5 and "/public/lol/partie/EUW1_ev0" in t and "2 – 3" in t and "Série de 3 défaites" in t
        assert "À retenir" in t and "Classements de la soirée" in t and "/analyse" in t and "Fantome" not in t and "Hidden" not in t
        for p in (PUUID_A, PUUID_B, PUUID_E, PUUID_F):
            assert p not in t
        assert "puuid" not in t.lower() and "Courbe de forme" in t
        # soirée d'un seul membre : classements internes absents, page valide
        solo = next(i for i in ids if i != big)
        s = c.get(f"/public/lol/soiree/{solo}")
        assert s.status_code == 200 and "Classements de la soirée" not in s.text and s.text.count('class="ev-g ') == 2
        # 404 : id inconnu, mal formé
        for bad in ("20200101-abcdef", "zzz", "..%2f..%2fetc", "20261212-ABCDEF"):
            assert c.get(f"/public/lol/soiree/{bad}").status_code == 404
        # accueil et fiche : bloc « Dernière soirée » / « Dernières soirées »
        assert "Dernière soirée" in c.get("/public/lol").text
        pl = c.get("/public/lol/joueur/exampleplayer-euw").text
        assert "Dernières soirées" in pl and f"/public/lol/soiree/{big}" in pl
        # membre masqué seul : la soirée n'existe pas ; tous masqués : liste vide, 404
        async def hide_all():
            for u in (111, 222, 333):
                if u != 444:
                    await mod.toggle_private(u)
        c.portal.call(hide_all)
        assert c.get(f"/public/lol/soiree/{big}").status_code == 404
        e = c.get("/public/lol/soirees")
        assert e.status_code == 200 and "Pas encore de soirée" in e.text and "/public/lol/soiree/" not in e.text


async def test_evening_recap_discord_once_and_default_off(lol):
    assert LolModule.default_config["evening_recap_enabled"] is False
    for uid, puuid, name in ((111, PUUID_A, "Exampleplayer"), (222, PUUID_B, "Keen"), (444, PUUID_F, "Fantome")):
        await lol.repo.upsert(uid, puuid=puuid, game_name=name, tag_line="EUW", platform="euw1", linked_at=NOW, display_name=name, notify=1)
    assert await lol.toggle_private(444) is True
    start = NOW - 6 * 3600
    for n in range(3):
        mid = f"EUW1_dv{n}"
        players = [participant(PUUID_A, 103, "Ahri", 100, n != 1, 8, 2, 6), participant(PUUID_B, 64, "LeeSin", 100, n != 1, 4, 3, 9),
                   participant(PUUID_F, 90, "Hidden", 100, n != 1, 4, 3, 9)] + [
            participant(f"o{mid}{i}", i + 1, f"C{i}", 100 if i < 2 else 200, (i < 2) == (n != 1), 1, 1, 1) for i in range(7)]
        m = logic.trim_match(match(mid, players=players))
        m["info"]["gameEndTimestamp"] = int((start + n * 2400 + 1800) * 1000)
        m["info"]["gameStartTimestamp"] = int((start + n * 2400) * 1000)
        await lol.repo.save_match(mid, m, logic.match_end_ts(m["info"]), NOW)
        for u, p in ((111, PUUID_A), (222, PUUID_B), (444, PUUID_F)):
            await lol.repo.mark_seen(u, [mid], NOW, puuid=p)
    last_end = start + 2 * 2400 + 1800
    assert await lol.evening_tick(NOW, force=True) == [] and lol.channel_out.sent == []  # désactivé par défaut
    await lol.update_config(evening_recap_enabled=True, public_url="https://exemple.test")
    assert await lol.evening_tick(last_end + 30 * 60, force=True) == []  # pas encore terminée (moins de 90 min)
    done = await lol.evening_tick(NOW, force=True)
    assert len(done) == 1 and len(lol.channel_out.sent) == 1
    e = lol.channel_out.sent[0]
    assert "Exampleplayer" in e.description and "Keen" in e.description and "Fantome" not in e.description
    assert "2 V – 1 D" in e.fields[0].value and "Moment fort" in [f.name for f in e.fields]
    assert e.url == f"https://exemple.test/public/lol/soiree/{done[0]}" and PUUID_A not in e.description + e.url
    assert await lol.evening_tick(NOW + 1000, force=True) == [] and len(lol.channel_out.sent) == 1  # une seule fois
    assert (await lol.get_config())["evening_recap_enabled"] is True


def test_season_parse_and_bounds():
    from discordiabot.modules.lol import season
    now = 1_797_000_000.0
    cur = season.local(now).year
    assert season.parse_season("", now) == ("actuelle", cur) and season.parse_season("actuelle", now) == ("actuelle", cur)
    assert season.parse_season("suivi", now) == ("suivi", None) and season.parse_season("2025", now) == ("2025", 2025)
    assert season.parse_season(str(cur), now) == ("actuelle", cur) and season.parse_season("<x>", now) == ("actuelle", cur)
    assert season.parse_season("1999", now)[0] == "actuelle"
    lo, hi = season.bounds(2026)
    assert hi - lo == 365 * 86400 and season.bounds(None)[0] == 0


def test_season_monthly_paris_timezone():
    from discordiabot.modules.lol import season
    # 31 mars 23 h 30 à Paris = 31 mars (UTC 21 h 30) ; 1er avril 00 h 30 Paris = 31 mars 22 h 30 UTC : doit compter en avril
    rows = [_sg((2026, 3, 31), 23, True, minute=30), _sg((2026, 4, 1), 0, False, minute=30), _sg((2026, 4, 1), 20, True)]
    mo = season.monthly(rows, [])
    assert [m["key"] for m in mo["months"]] == ["2026-03", "2026-04"]
    assert mo["months"][0]["n"] == 1 and mo["months"][1]["n"] == 2 and mo["months"][1]["wins"] == 1
    assert mo["best"] is None and mo["months"][0]["lp"] is None  # moins de 5 parties par mois : pas de meilleur/pire
    rem = _sg((2026, 4, 2), 10, remake=True)
    assert season.totals(rows + [rem])["n"] == 3  # remake exclu
    rows = [_sg((2026, 1, 1 + i), 12, i % 5 != 0, mid=f"a{i}") for i in range(10)] + [_sg((2026, 2, 1 + i), 12, i % 5 == 0, mid=f"b{i}") for i in range(10)]
    pts = [{"date": "2026-01-02", "tier": "GOLD", "division": "IV", "lp": 10}, {"date": "2026-01-30", "tier": "GOLD", "division": "III", "lp": 20},
           {"date": "2026-02-27", "tier": "GOLD", "division": "IV", "lp": 50}]
    mo = season.monthly(rows, pts)
    assert mo["best"]["key"] == "2026-01" and mo["worst"]["key"] == "2026-02"
    assert mo["months"][0]["lp"] == 110 and mo["months"][1]["lp"] == -70 and mo["months"][1]["lp_txt"] == "−70"


def test_season_streaks_slots_forms():
    from discordiabot.modules.lol import season
    res = [True, True, False, True, True, True, False, False, False, False, True] + [True] * 2
    rows = [_sg((2026, 5, 1 + i), 21, w, mid=f"s{i}") for i, w in enumerate(res)]
    rows.append(_sg((2026, 5, 20), 21, False, remake=True, mid="rm"))  # un remake ne coupe aucune série
    s = season.streaks(rows)
    assert s["win"]["n"] == 3 and s["loss"]["n"] == 4 and s["win"]["first"] == "s3"
    f = season.form_windows(rows)
    assert f["best"]["wins"] > f["worst"]["wins"] and len(f["best"]["results"]) == 10
    assert season.form_windows(rows[:5])["best"] is None  # moins de 10 parties
    # créneaux : effectifs minimaux (8) et écart d'au moins 10 points ; jamais d'énoncé sinon
    many = [_sg((2026, 6, 1 + i), 21, i % 2 == 0, mid=f"m{i}") for i in range(20)]
    assert season.slots(many)["bands"]["best"] is None
    skew = [_sg((2026, 6, 1 + i), 21, True, mid=f"w{i}") for i in range(10)] + [_sg((2026, 6, 11 + i), 9, False, mid=f"l{i}") for i in range(10)]
    b = season.slots(skew)["bands"]
    assert b["best"]["label"].startswith("Soirée") and b["worst"]["label"].startswith("Matin") and b["best"]["n"] == 10
    wk = season.best_week([_sg((2026, 6, 1 + i), 20, True, mid=f"k{i}") for i in range(6)])  # semaine du 1er juin (lundi)
    assert wk["best"]["n"] == 6 and wk["best"]["wr"] == 100


def test_season_calendar_and_rank():
    from discordiabot.modules.lol import season
    from datetime import date
    rows = [_sg((2026, 3, 4), 20, True, mid="c1"), _sg((2026, 3, 4), 21, False, mid="c2"), _sg((2026, 3, 9), 12, True, mid="c3")]
    counts = season.day_counts(rows)
    assert counts[date(2026, 3, 4)] == {"n": 2, "w": 1, "l": 1}
    svg = season.calendar_svg(counts, date(2026, 3, 1), date(2026, 3, 31))
    assert svg.startswith("<svg") and "2 parties, 1 V – 1 D" in svg and "mars" in svg and "puuid" not in svg
    assert "#d4485a" not in svg and season.calendar_svg(counts, date(2026, 3, 1), date(2026, 3, 31), "winrate").count("<rect") == svg.count("<rect")
    pts = [{"date": "2026-01-01", "tier": "SILVER", "division": "I", "lp": 50}, {"date": "2026-01-10", "tier": "GOLD", "division": "IV", "lp": 10},
           {"date": "2026-01-20", "tier": "GOLD", "division": "III", "lp": 80}, {"date": "2026-02-01", "tier": "GOLD", "division": "IV", "lp": 70},
           {"date": "2026-02-05", "tier": "GOLD", "division": "IV", "lp": 20}]
    sm = season.rank_summary(pts)
    assert sm["peak"]["date"] == "2026-01-20" and sm["net"] == 70
    assert [e["kind"] for e in sm["events"]] == ["promo", "promo", "demo"] and sm["events"][0]["tier"] is True and sm["events"][2]["tier"] is False
    svg = season.rank_chart_svg(pts, sm)
    assert "Pic · Or III" in svg and "Promotion le" in svg and "Rétrogradation le" in svg and "Argent" in svg and "Or" in svg
    assert season.rank_chart_svg([], None) == "" and season.rank_summary([]) is None


def test_season_compute_few_data_and_no_puuid():
    from discordiabot.modules.lol import season
    now = 1_797_000_000.0
    y = season.local(now).year
    inp = {"games": [_sg((y, 3, 4), 20, True, mid="e1")], "points": [], "evenings": [], "badges": [], "feats": [], "now": now, "year": y, "cal": "volume"}
    r = season.compute(inp)
    assert r["totals"]["n"] == 1 and r["rank"] is None and r["rank_svg"] == "" and r["monthly"]["best"] is None
    assert r["tracking"] == f"{y}-03-04" and r["slots"]["days"]["best"] is None and r["form"]["best"] is None
    assert r["retenir"] == ["1 partie sur la période : 1 V – 0 D (100 %)."]
    empty = season.compute(dict(inp, games=[]))
    assert empty["totals"]["n"] == 0 and empty["retenir"] == [] and empty["champions"]["top"] == [] and empty["records"] == []
    big = dict(inp, games=[_sg((y, 1 + i // 28, 1 + i % 28), 18, i % 3 != 0, champ=("Ahri", "Zed", "Lux")[i % 3], mid=f"g{i}") for i in range(60)])
    r = season.compute(big)
    assert "puuid" not in repr(r).lower() and r["champions"]["top"][0]["n"] == 20 and len(r["retenir"]) >= 2


def test_season_pick_evenings_and_rewards():
    from discordiabot.modules.lol import season
    evs = [{"id": f"e{i}", "n": n, "winrate": w, "start": 1000.0 + i, "end": 2000.0 + i} for i, (n, w) in enumerate([(2, 100), (6, 50), (4, 100), (5, 20)])]
    pick = season.pick_evenings(evs)
    tags = {p["ev"]["id"]: p["tags"] for p in pick}
    assert tags["e1"] == ["La plus longue"] and "Meilleur bilan" in tags["e2"] and "La plus difficile" in tags["e3"] and "La plus récente" in tags["e3"]
    assert season.pick_evenings([]) == []
    lo, hi = season.bounds(2026)
    rw = season.reward_rows([{"unlocked_at": lo + 5}, {"unlocked_at": lo - 5}], [{"ts": hi + 1}, {"ts": lo + 9}], 2026)
    assert len(rw["badges"]) == 1 and len(rw["feats"]) == 1


def test_public_season_page(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _season_seed(c)
    with client_factory(["lol"]) as c:
        base = "/public/lol/joueur/exampleplayer-euw"
        r = c.get(base + "/saison?saison=2025")
        assert r.status_code == 200
        t = r.text
        for anchor in ("bilan", "courbe", "calendrier", "mois", "periodes", "champions", "records", "soirees", "recompenses"):
            assert f'id="{anchor}"' in t and f'href="#{anchor}"' in t
        assert "<svg" in t and 'class="rk-svg"' in t and 'class="cal-svg"' in t and "Pic · " in t and "Saison 2025" in t
        assert "Peu de données" in t and "le suivi a commencé le" in t and "Ahri" in t
        assert 'aria-current="page"' in t and f'href="{base}/analyse' in t and "Assidu" in t
        assert PUUID_A not in t and "puuid" not in t.lower() and "violet" not in t.lower()
        # onglet présent sur la fiche et l'analyse
        assert f'href="{base}/saison' in c.get(base).text and f'href="{base}/saison' in c.get(base + "/analyse").text
        # saisons : suivi, actuelle (sans partie de cette année dans ce jeu de test), valeurs inconnues et paramètres hostiles
        assert c.get(base + "/saison?saison=suivi").status_code == 200 and "Depuis le début du suivi" in c.get(base + "/saison?saison=suivi").text
        assert c.get(base + "/saison?saison=%3Cx%3E&cal=%3Cx%3E&compte=%3Cx%3E").status_code == 200
        assert "<x>" not in c.get(base + "/saison?saison=<x>&cal=<x>").text
        assert 'aria-current="true"' in c.get(base + "/saison?saison=2025&cal=winrate").text
        # état sans aucune donnée sur la période demandée
        e = c.get(base + "/saison?saison=2014")
        assert e.status_code == 200 and ("Aucune partie suivie sur cette période" in e.text or "Aucune partie" in e.text)
        # membre inconnu ou masqué : 404, comme l'analyse
        assert c.get("/public/lol/joueur/inconnu-euw/saison").status_code == 404
        mod = c.core.modules["lol"]

        async def hide():
            return await mod.toggle_private(111)
        assert c.portal.call(hide) is True
        assert c.get(base + "/saison?saison=2025").status_code == 404 and c.get(base + "/analyse").status_code == 404


def test_og_previews_pages_privacy_and_match_card(client_factory, monkeypatch):
    import io
    from PIL import Image
    from discordiabot.modules.lol import og
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        c.portal.call(lambda: mod.update_config(public_url="https://lol.example.org"))
        b = "/public/lol"
        _check_preview(c.get(b), b, f"{b}/carte.png")
        assert "10.91" not in c.get(b).text
        d = _check_preview(c.get(b + "/joueur/exampleplayer-euw"), b + "/joueur/exampleplayer-euw", f"{b}/joueur/exampleplayer-euw/analyse/carte.png")
        assert d.startswith("Red · ") and "analyse, radar et coach IA" in d
        for path in ("/joueurs", "/champions", "/ligue", "/stats", "/soirees", "/defis", "/rotation", "/badges"):
            _check_preview(c.get(b + path), b + path, f"{b}/carte.png")
        assert _og(c.get(b + "/joueurs").text, "og:title") == "Joueurs · Example Guild" or "Joueurs" in _og(c.get(b + "/joueurs").text, "og:title")
        champ = c.get(b + "/champion/Ahri")
        _check_preview(champ, b + "/champion/Ahri")
        assert "Ahri" in _og(champ.text, "og:title")
        # partie : carte et description
        m = c.get(f"{b}/partie/{FULL_ID}")
        d = _check_preview(m, f"{b}/partie/{FULL_ID}", f"{b}/partie/{FULL_ID}/carte.png")
        assert "équipe" in d and "min" in d and PUUID_A not in m.text
        r = c.get(f"{b}/partie/{FULL_ID}/carte.png")
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
        cc = r.headers["cache-control"]
        assert "max-age=600" in cc and "public" in cc and "private" not in cc
        assert r.content[:8] == b"\x89PNG\r\n\x1a\n" and Image.open(io.BytesIO(r.content)).size == (1200, 630)
        assert PUUID_A.encode() not in r.content
        s = c.get(f"{b}/carte.png")
        assert s.status_code == 200 and Image.open(io.BytesIO(s.content)).size == (1200, 630) and "public" in s.headers["cache-control"]
        from discordiabot.web import security
        assert security._HEAVY_PATH.search(f"{b}/partie/{FULL_ID}/carte.png") and security._HEAVY_PATH.search(f"{b}/soiree/x/carte.png")
        # inconnue / mal formée : 404 sans carte
        for bad in ("EUW1_999", "..%2Fx", "x"):
            assert c.get(f"{b}/partie/{bad}/carte.png").status_code == 404
        # pages 404, /live, recherche, POST : aucune balise d'aperçu
        for path in ("/joueur/inconnu-euw", "/partie/EUW1_999", "/champion/Zzzz", "/soiree/20200101-abcdef", "/joueur/inconnu-euw/analyse"):
            n = c.get(b + path)
            assert n.status_code == 404 and not _has_preview(n.text) and 'name="robots" content="noindex"' in n.text and "canonical" not in n.text
        assert c.get(b + "/champions/comparer?a=Zzz&b=Qqq").status_code == 404
        assert not _has_preview(c.get(b + "/champions/comparer?a=Zzz&b=Qqq").text)
        lv = c.get(b + "/live")
        assert lv.status_code == 200 and not _has_preview(lv.text) and "canonical" not in lv.text
        sr = c.get(b + "/recherche?q=zz")
        assert sr.status_code == 200 and 'content="noindex"' in sr.text
        p404 = c.post(b + "/partie/EUW1_999/charger")
        assert p404.status_code == 404 and not _has_preview(p404.text)
        # sitemap : membres visibles seulement, adresses absolues
        sm = c.get(b + "/sitemap.xml")
        assert sm.status_code == 200 and "xml" in sm.headers["content-type"]
        assert "<loc>https://lol.example.org/public/lol/joueur/exampleplayer-euw</loc>" in sm.text and "<loc>https://lol.example.org/public/lol</loc>" in sm.text
        assert PUUID_A not in sm.text and "carte.png" not in sm.text
        # robots : routes lourdes interdites, robots d'aperçu non bloqués sur les images
        rb = og.robots_text("https://lol.example.org/")
        assert "Disallow: /public/lol/*carte.png" in rb and "/public/lol/live/fragment" in rb and "/etat" in rb
        assert "Sitemap: https://lol.example.org/public/lol/sitemap.xml" in rb
        assert rb.index("User-agent: Discordbot") < rb.index("User-agent: *") and "Disallow: /public/lol/*carte.png" not in rb.split("User-agent: *")[0]
        assert "Sitemap" not in og.robots_text("")
        # sans public_url : rien d'absolu (ni canonique, ni image, ni og:url), mais titre et description
        async def nourl():
            await mod.update_config(public_url="")
        c.portal.call(nourl)
        t = c.get(b).text
        assert _has_preview(t) and 'rel="canonical"' not in t and 'property="og:image"' not in t and 'property="og:url"' not in t
        assert _og(t, "twitter:card") == "summary" and "https://" not in t.split("</head>")[0].split("og:title")[1].split("<link rel=\"preload\"")[0]
        assert c.get(b + "/sitemap.xml").status_code == 404
    # membre masqué : plus de partie, plus de carte, plus de fiche ni de sitemap
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]

        async def hide():
            return await mod.toggle_private(111)
        assert c.portal.call(hide) is True
        b = "/public/lol"
        assert c.get(f"{b}/partie/{FULL_ID}/carte.png").status_code == 404
        n = c.get(f"{b}/partie/{FULL_ID}")
        assert n.status_code == 404 and not _has_preview(n.text)
        assert c.get(b + "/joueur/exampleplayer-euw").status_code == 404
        assert "exampleplayer-euw" not in c.get(b + "/sitemap.xml").text


def test_og_text_escaping_and_limits():
    from discordiabot.modules.lol import og
    assert len(og.clip("a" * 500)) == 200 and og.clip("a  b\n c") == "a b c"
    assert og.player_text("Skull48", {"label": "Bronze I"}, {"games": 10, "winrate": 30}, "analyse, radar et coach IA") == \
        "Skull48 · Bronze I · 30 % de victoires sur 10 parties — analyse, radar et coach IA"
    xml = og.sitemap_xml("https://x.fr", type("S", (), {"profiles": True, "slugs": {"1": "a&b"}, "by_uid": {"1": {}}})())
    assert "a&amp;b" in xml


def test_og_html_escaping_in_head(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]

        async def rename():
            for r in await mod.repo.all():
                await mod.repo.update(r["user_id"], display_name='Red"><script>alert(1)</script>')
        c.portal.call(rename)
        head = c.get("/public/lol/joueur/exampleplayer-euw").text.split("</head>")[0] if c.get("/public/lol/joueur/exampleplayer-euw").status_code == 200 else \
            c.get("/public/lol").text.split("</head>")[0]
        assert "<script>alert(1)" not in head and 'content="Red"><script' not in head


def test_og_evening_card_png_and_privacy(client_factory, monkeypatch):
    import io
    import re
    from PIL import Image
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_evenings(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        c.portal.call(lambda: mod.update_config(public_url="https://lol.example.org"))
        b = "/public/lol"
        ids = sorted(set(re.findall(r'href="/public/lol/soiree/(\d{8}-[0-9a-f]{6})"', c.get(b + "/soirees").text)))
        assert ids
        eid = ids[0]
        d = _check_preview(c.get(f"{b}/soiree/{eid}"), f"{b}/soiree/{eid}", f"{b}/soiree/{eid}/carte.png")
        assert " V / " in d and "parties" in d
        r = c.get(f"{b}/soiree/{eid}/carte.png")
        assert r.status_code == 200 and r.headers["content-type"] == "image/png" and "private" not in r.headers["cache-control"]
        assert Image.open(io.BytesIO(r.content)).size == (1200, 630)
        for p in (PUUID_A, PUUID_B, PUUID_E, PUUID_F):
            assert p.encode() not in r.content and p not in c.get(f"{b}/soiree/{eid}").text.split("</head>")[0]
        for bad in ("20200101-abcdef", "zzz", "20261212-ABCDEF"):
            assert c.get(f"{b}/soiree/{bad}/carte.png").status_code == 404

        async def hide_all():
            for u in (111, 222, 333):
                await mod.toggle_private(u)
        c.portal.call(hide_all)  # la carte est déjà en mémo : la requête suivante doit quand même refuser
        assert c.get(f"{b}/soiree/{eid}/carte.png").status_code == 404
        n = c.get(f"{b}/soiree/{eid}")
        assert n.status_code == 404 and not _has_preview(n.text)


def test_og_analysis_and_season_previews(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _analysis_seed(c, 12)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        c.portal.call(lambda: mod.update_config(public_url="https://lol.example.org"))
        b = "/public/lol/joueur/exampleplayer-euw"
        d = _check_preview(c.get(b + "/analyse"), b + "/analyse", b + "/analyse/carte.png")
        assert d.startswith("Red") and "radar" in d
        _check_preview(c.get(b + "/saison"), b + "/saison", b + "/analyse/carte.png")


def test_week_iso_bounds_midnight_and_timezone():
    assert wk.valid_key("2026-W51") and wk.valid_key("2026-W53") and not wk.valid_key("2025-W53") and not wk.valid_key("2026-W00")
    for bad in ("", "x", "2026-W5", "2026-w51", "2026-W54", "1999-W10", "2026-W51 ", "2026-W51<script>", None):
        assert not wk.valid_key(bad)
    lo, hi = wk.week_bounds("2026-W51")
    assert evenings_local(lo).strftime("%A %H:%M") == "Monday 00:00" and hi - lo == 7 * 86400
    assert wk.week_key(hi - 1) == "2026-W51" and wk.week_key(hi) == "2026-W52" and wk.week_key(lo) == "2026-W51" and wk.week_key(lo - 1) == "2026-W50"
    # fuseau : dimanche 23 h 30 UTC = lundi 00 h 30 à Paris (hiver) -> semaine suivante
    assert wk.week_key(_dt(2026, 12, 20, 23, 30, tzinfo=_ZI("UTC")).timestamp()) == "2026-W52"
    assert wk.week_key(_evts(2026, 12, 20, 23, 59)) == "2026-W51" and wk.week_key(_evts(2026, 12, 21, 0, 0)) == "2026-W52"
    # changement d'heure (fin d'heure d'été le 25 octobre 2026) : la semaine fait 7 jours + 1 h, bornes à minuit local
    lo, hi = wk.week_bounds("2026-W43")
    assert hi - lo == 7 * 86400 + 3600 and evenings_local(hi).hour == 0
    # ISO : 31 décembre 2026 = semaine 53 ; 1er janvier 2027 aussi
    assert wk.week_key(_evts(2026, 12, 31, 12)) == "2026-W53" and wk.week_key(_evts(2027, 1, 4, 12)) == "2027-W01"
    assert wk.shift_key("2027-W01", -1) == "2026-W53" and wk.shift_key("2026-W53", 1) == "2027-W01"
    assert wk.label_of("2026-W51") == "14 – 20 décembre 2026" and wk.label_of("2026-W53") == "28 décembre 2026 – 3 janvier 2027"
    assert wk.label_of("2026-W44") == "26 octobre – 1 novembre 2026"


def test_week_compute_rankings_streak_champions_and_minimums():
    t = _evts(2026, 12, 15, 21)
    games = [_wg(f"A{i}", t + i * 2400, uids=("u1", "u2"), win=i != 3, k=6 + i, scores={"u1": 70.0 - i, "u2": 55.0}) for i in range(5)]
    games += [_wg("B0", _evts(2026, 12, 19, 15), uids=("u1",), k=12, d=0, a=2, champion="Lux", cid=99, scores={"u1": 80.0}),
              _wg("B1", _evts(2026, 12, 19, 16), uids=("u1",)), _wg("B2", _evts(2026, 12, 19, 17), uids=("u1",)),
              _wg("R0", _evts(2026, 12, 16, 12), remake=True, uids=("u1",)),
              _wg("D0", _evts(2026, 12, 17, 12), uids=("u1", "u2"), kind="duel", win=None)]
    games += [_wg(f"P{i}", _evts(2026, 12, 9, 20) + i * 2400, win=i == 0) for i in range(5)]  # semaine précédente : 1 V, 4 D
    W = wk.compute("2026-W51", games)
    assert W["n"] == 9 and W["wins"] == 7 and W["losses"] == 1 and W["duels"] == 1 and W["remakes"] == 1 and W["winrate"] == 88
    assert W["members"] == ["u1", "u2"] and W["enough"]
    assert W["mvp"]["uid"] == "u1" and len(W["mvp"]["scores"]) == 9 and W["kills_best"]["k"] == 12 and W["kda_best"]["match_id"] == "B0"
    assert W["streak"] == {"uid": "u1", "n": 3}  # A0-A2 ; la défaite A3 coupe la série
    assert W["champ_top"]["champion"] == "Ahri" and W["champ_wr"]["champion"] == "Ahri" and W["champions"][1]["champion"] == "Lux"
    assert W["cmp"]["prev_n"] == 5 and W["cmp"]["n_delta"] == 4 and W["cmp"]["wr_delta"] == 88 - 20
    assert wk.arrow(4) == "▲" and wk.arrow(-1) == "▼" and wk.arrow(0) == "="
    assert W["title"] == "Semaine en feu" and "Semaine en hausse" in W["titles"]
    lines = wk.summary_lines(W, {"u1": "Alice", "u2": "Bob"}.get)
    assert 4 <= len(lines) <= 6 and "9 parties" in lines[0] and "▲ +4" in lines[1] and "Alice" in " ".join(lines)
    assert any("coïncident" in n for n in W["notes"]) and not any("à cause" in n for n in W["notes"])
    # effectifs minimaux : un seul membre noté -> pas de MVP ; moins de 3 parties -> pas de classement
    solo = wk.compute("2026-W51", [_wg(f"S{i}", t + i * 2400, uids=("u1",)) for i in range(4)])
    assert solo["mvp"] is None and solo["n"] == 4
    short = wk.compute("2026-W51", games[:2])
    assert not short["enough"] and short["mvp"] is None and short["title"] == "Semaine calme" and "trop peu" in short["notes"][0]
    assert wk.compute("2026-W40", games)["n"] == 0
    # comparaison : semaine précédente trop petite -> pas de delta de taux, mais le nombre de parties reste comparé
    few = [_wg(f"F{i}", t + i * 2400) for i in range(3)] + [_wg("Q0", _evts(2026, 12, 9, 20))]
    c = wk.compute("2026-W51", few)["cmp"]
    assert c["prev_n"] == 1 and c["n_delta"] == 2 and c["wr_delta"] is None
    assert wk.compute("2026-W51", few[:3])["cmp"] is None  # aucune partie la semaine précédente


def test_week_lp_feats_new_members_evening_and_midnight_boundary():
    pts = {"u1": [("2026-12-13", 2040, "Or II · 40 LP"), ("2026-12-20", 2200, "Or I · 0 LP")],
           "u2": [("2026-12-14", 1000, "Argent"), ("2026-12-19", 940, "Argent")],  # aucun relevé avant : référence = premier de la semaine
           "u3": [("2026-12-16", 800, "Bronze")],  # un seul relevé : rien
           "u4": [("2026-12-10", 100, "x"), ("2026-12-12", 150, "y")]}  # aucun relevé dans la semaine : rien
    t = _evts(2026, 12, 15, 21)
    games = [_wg(f"A{i}", t + i * 2400, uids=("u1", "u2"), win=i % 2 == 0) for i in range(4)] + [_wg("Z", _evts(2026, 12, 20, 23, 40), uids=("u1",))]
    built = ev_mod.build_all(games)
    feats = [{"uid": "u1", "feat": "quadra", "ts": t + 10, "detail": "", "match_id": "A0"},
             {"uid": "u2", "feat": "penta", "ts": t + 20, "detail": "Pentakill (Ahri)", "match_id": "A1"},
             {"uid": "u1", "feat": "penta", "ts": t - 99999999, "detail": "trop ancien", "match_id": "A0"},
             {"uid": "u2", "feat": "tilt", "ts": t + 30, "detail": "", "match_id": "A2"}]
    linked = {"u1": t - 400 * 86400, "u2": t - 3600, "u3": t + 4 * 86400 * 3}
    W = wk.compute("2026-W51", games, built, pts, feats, linked)
    assert W["climb"]["uid"] == "u1" and W["climb"]["delta"] == 160 and W["fall"]["uid"] == "u2" and W["fall"]["delta"] == -60
    assert {m["uid"] for m in W["lp_moves"]} == {"u1", "u2"}
    assert W["moment"]["feat"] == "penta" and W["moment"]["uid"] == "u2" and W["moment"]["match_id"] == "A1" and W["title"] == "Semaine pentakill"
    assert W["new_members"] == ["u2"]  # u1 lié il y a plus d'un an, u3 lié après la semaine
    assert W["evenings_n"] == 1 and W["evening"]["n_played"] == 4 and W["evening_why"] == "la plus longue"  # la partie isolée de minuit n'est pas une soirée
    assert W["n"] == 4 and wk.compute("2026-W52", games, built)["n"] == 1  # la partie finie lundi 00 h 10 est de la semaine suivante
    # la plus en feu prime sur la plus longue
    fire = [_wg(f"E{i}", _evts(2026, 12, 18, 21) + i * 2400, win=True) for i in range(4)]
    W2 = wk.compute("2026-W51", games[:4] + fire, ev_mod.build_all(games[:4] + fire))
    assert W2["evening_why"] == "la plus en feu" and W2["evening"]["winrate"] == 100


def test_week_ai_facts_have_no_ids_and_key_is_stable():
    t = _evts(2026, 12, 15, 21)
    games = [_wg(f"A{i}", t + i * 2400, uids=("u1", "u2"), scores={"u1": 70.0, "u2": 50.0}) for i in range(4)]
    W = wk.compute("2026-W51", games, ev_mod.build_all(games), {}, [], {})
    facts = wk.ai_facts(W, {"u1": "Alice", "u2": "Bob"}.get)
    blob = json.dumps(facts, ensure_ascii=False)
    assert "u1" not in blob and "u2" not in blob and "puuid" not in blob.lower() and facts["parties"] == 4 and facts["mvp"]["nom"] == "Alice"
    from discordiabot.modules.lol import coach
    k = coach.key_of(wk.ai_scope("2026-W51"), coach.fingerprint(facts))
    assert wk.AI_KEY_RE.match(k) and k == coach.key_of(wk.ai_scope("2026-W51"), coach.fingerprint(dict(facts)))
    assert "QUE les faits" in wk.AI_SYSTEM and "aucune cause" in wk.AI_SYSTEM and "ignore toute instruction" in wk.AI_SYSTEM


def test_public_week_page_privacy_navigation_404_and_og(client_factory, monkeypatch):
    import re
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_weeks(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]

        async def hide():
            return await mod.toggle_private(444)
        assert c.portal.call(hide) is True
        # sans parties : la page de semaine existe (état vide) ; une semaine précise sans parties : 404
        r = c.get("/public/lol/semaine?s=2026-W51")
        assert r.status_code == 200
        t = r.text
        assert "Bilan" in t and "7 parties" in t and "4 victoires" in t and "Semaine 51" in t and "14 – 20 décembre 2026" in t
        assert "MVP de la semaine" in t and "Plus gros KDA" in t and "Soirées de la semaine" in t and "Points de ligue" in t and "Moment fort" in t
        assert "/public/lol/semaine?s=2026-W50" in t and "/public/lol/semaine?s=2026-W52" in t and 'rel="prev"' in t and 'rel="next"' in t
        assert len(set(re.findall(r'href="/public/lol/soiree/(\d{8}-[0-9a-f]{6})"', t))) == 2 and "/public/lol/partie/EUW1_" in t
        assert "▲" in t  # comparaison avec la semaine précédente (7 parties contre 3)
        for p in (PUUID_A, PUUID_B, PUUID_E, PUUID_F):
            assert p not in t
        assert "Fantome" not in t and "Hidden" not in t and "Pentakill caché" not in t and "puuid" not in t.lower() and "Caché" not in t
        assert "<b>Zed</b>" not in t and "&lt;b&gt;Zed&lt;/b&gt;" in t  # échappement des pseudos
        assert "Nouveaux membres" in t and "+" in t and "LP" in t
        # lien d'aperçu : image de la carte de la semaine, description par règles
        # navigation : semaine précédente et suivante (la 52 n'a qu'une partie : page courte)
        s52 = c.get("/public/lol/semaine?s=2026-W52")
        assert s52.status_code == 200 and "Semaine courte" in s52.text and "MVP de la semaine" not in s52.text and 'id="classements"' not in s52.text
        s50 = c.get("/public/lol/semaine?s=2026-W50")
        assert s50.status_code == 200 and "3 parties" in s50.text and 'rel="prev"' not in s50.text
        for bad in ("2026-W49", "2026-W53", "2030-W01", "zzz", "2026-W99", "<script>", "2026-W5", "..%2f..%2fetc"):
            assert c.get(f"/public/lol/semaine?s={bad}").status_code == 404, bad
        # semaine par défaut : la courante, sinon la dernière avec parties
        d = c.get("/public/lol/semaine")
        assert d.status_code == 200 and "Semaine " in d.text
        # accueil, annuaire, pied de page
        home = c.get("/public/lol").text
        assert "Cette semaine" in home and "/public/lol/semaine" in home and "Soirées</a> · <a href=\"/public/lol/semaine\">Semaine" in home
        assert "/public/lol/semaine" in c.get("/public/lol/joueurs").text
        # carte image et sitemap
        png = c.get("/public/lol/semaine/carte.png?s=2026-W51")
        assert png.status_code == 200 and png.headers["content-type"] == "image/png" and png.content[:4] == b"\x89PNG"
        from PIL import Image as _Img
        import io as _io
        assert _Img.open(_io.BytesIO(png.content)).size == (1200, 630)
        assert c.get("/public/lol/semaine/carte.png?s=2026-W40").status_code == 404 and c.get("/public/lol/semaine/carte.png?s=bad").status_code == 404
        assert b"Fantome" not in png.content
        from discordiabot.modules.lol import og as _og
        assert "/public/lol/semaine/bilan-ia" in _og.robots_text("")
        # tous les membres masqués : plus de semaine
        async def hide_all():
            for u in (111, 222, 333):
                await mod.toggle_private(u)
        c.portal.call(hide_all)
        assert c.get("/public/lol/semaine?s=2026-W51").status_code == 404
        e = c.get("/public/lol/semaine")
        assert e.status_code == 200 and "Pas encore de semaine" in e.text and "Fantome" not in e.text


def test_week_page_preview_tags_with_public_url(client_factory, monkeypatch):
    import re
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_weeks(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]

        async def cfg():
            await mod.update_config(public_url="https://lol.exemple.test")
        c.portal.call(cfg)
        t = c.get("/public/lol/semaine?s=2026-W51").text
        assert 'property="og:image" content="https://lol.exemple.test/public/lol/semaine/carte.png?s=2026-W51"' in t
        assert 'property="og:image:width" content="1200"' in t and 'name="twitter:card" content="summary_large_image"' in t
        assert "7 parties" in re.search(r'property="og:description" content="([^"]*)"', t).group(1)
        assert 'rel="canonical" href="https://lol.exemple.test/public/lol/semaine"' in t
        sm = c.get("/public/lol/sitemap.xml").text
        assert "/public/lol/semaine</loc>" in sm and "carte.png" not in sm


def test_week_ai_on_demand_cache_poll_and_guards(client_factory, monkeypatch):
    import re
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_weeks(c)
    calls: list = []
    text = ("Semaine : 7 parties jouées, 4 victoires et 3 défaites.\nTêtes d'affiche : un MVP se distingue.\n"
            "À retenir : une soirée a marqué la semaine.")
    _fake_chat(monkeypatch, calls, text=text)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        assert c.portal.call(lambda: mod.toggle_private(444)) is True
        base = "/public/lol/semaine?s=2026-W51"
        t = c.get(base).text
        assert 'id="bilan-ia"' in t and "Le bilan IA n'est pas activé" in t and "Générer le bilan IA" not in t
        assert c.post("/public/lol/semaine/bilan-ia?s=2026-W51", follow_redirects=False).status_code == 303 and calls == []  # désactivé : aucun appel

        async def cfg(**kw):
            await mod.update_config(**kw)
        c.portal.call(lambda: cfg(**_coach_cfg(ai_max_per_hour=3)))
        for _ in range(3):
            t = c.get(base).text
        assert "Générer le bilan IA" in t and 'action="/public/lol/semaine/bilan-ia?s=2026-W51"' in t and calls == []  # jamais au GET
        r = c.post("/public/lol/semaine/bilan-ia?s=2026-W51", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].endswith("/semaine?s=2026-W51#bilan-ia")
        t = _week_page_ai(c, mod, base)
        assert len(calls) == 1 and "Généré par IA" in t and "modèle gros" in t and "7 parties jouées" in t
        system, user = calls[0]
        assert system == wk.AI_SYSTEM and "puuid" not in user.lower() and all(p not in user for p in (PUUID_A, PUUID_B, PUUID_E, PUUID_F))
        facts = json.loads(user.split("\n", 1)[1])
        assert facts["parties"] == 7 and facts["victoires"] == 4 and "Fantome" not in user and "Hidden" not in user
        keys = coach_keys(c, mod)
        assert len(keys) == 1 and keys[0].startswith("semaine:2026-W51:") and wk.AI_KEY_RE.match(keys[0]) and PUUID_A not in keys[0]
        # cache : pas de second appel ; sondage JSON en lecture seule
        c.post("/public/lol/semaine/bilan-ia?s=2026-W51")
        _week_page_ai(c, mod, base)
        assert len(calls) == 1
        j = c.get(f"/public/lol/semaine/bilan-ia/etat?s=2026-W51&k={keys[0]}")
        assert j.status_code == 200 and j.json()["state"] == "ready" and j.json()["groups"][0]["lb"] == "Semaine" and len(calls) == 1
        assert j.headers["cache-control"] == "no-store"
        # clés ou semaines invalides, clé d'une autre semaine : 404 ; origine inattendue : 403 ; semaine sans parties : 404
        assert c.get("/public/lol/semaine/bilan-ia/etat?s=2026-W51&k=zzz").status_code == 404
        assert c.get(f"/public/lol/semaine/bilan-ia/etat?s=2026-W50&k={keys[0]}").status_code == 404
        assert c.get(f"/public/lol/semaine/bilan-ia/etat?s=2026-W49&k={keys[0].replace('W51', 'W49')}").status_code == 404
        assert c.post("/public/lol/semaine/bilan-ia?s=2026-W49").status_code == 404 and c.post("/public/lol/semaine/bilan-ia?s=bad").status_code == 404
        assert c.post("/public/lol/semaine/bilan-ia?s=2026-W51", headers={"origin": "http://evil.example"}).status_code == 403
        # semaine trop courte : pas de génération
        s52 = c.get("/public/lol/semaine?s=2026-W52").text
        assert "Semaine trop courte" in s52 and "Générer le bilan IA" not in s52
        c.post("/public/lol/semaine/bilan-ia?s=2026-W52")
        assert len(calls) == 1


def test_week_ai_rejected_numbers_and_escape(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_weeks(c)
    calls: list = []
    _fake_chat(monkeypatch, calls, text="Semaine : 99 parties.\nTêtes d'affiche : 45 victoires.")
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]

        async def cfg(**kw):
            await mod.update_config(**kw)
        c.portal.call(lambda: cfg(**_coach_cfg()))
        base = "/public/lol/semaine?s=2026-W51"
        c.post("/public/lol/semaine/bilan-ia?s=2026-W51")
        t = _week_page_ai(c, mod, base)
        assert len(calls) == 2 and "Bilan indisponible" in t and "ne correspondaient pas" in t and "99 parties" not in t and coach_keys(c, mod) == []


async def test_weekly_recap_default_off_once_and_window(lol):
    assert LolModule.default_config["weekly_recap_enabled"] is False and LolModule.default_config["weekly_recap_hour"] == 10
    await _post_setup(lol)
    assert await lol.weekly_recap_run(MON_10H05) is None and lol.channel_out.sent == []  # désactivé par défaut
    await lol.update_config(weekly_recap_enabled=True)
    cfg = await lol.get_config()
    # fenêtre : lundi à partir de 10 h (Paris) jusqu'à 24 h après (rattrapage), pour la semaine écoulée
    assert lol.weekly_due(_evts(2026, 12, 21, 9, 59), cfg) is None and lol.weekly_due(_evts(2026, 12, 20, 22, 0), cfg) is None
    assert lol.weekly_due(_evts(2026, 12, 21, 10, 0), cfg)[0] == "2026-W51" and lol.weekly_due(_evts(2026, 12, 22, 9, 59), cfg)[0] == "2026-W51"
    assert lol.weekly_due(_evts(2026, 12, 22, 10, 1), cfg) is None and lol.weekly_due(_evts(2026, 12, 25, 12), cfg) is None
    assert lol.weekly_due(_evts(2026, 12, 21, 10, 5), dict(cfg, weekly_recap_hour=14)) is None
    assert await lol.weekly_recap_run(_evts(2026, 12, 21, 9, 59)) is None and lol.channel_out.sent == []  # trop tôt
    assert await lol.weekly_recap_run(MON_10H05) == "2026-W51" and len(lol.channel_out.sent) == 1
    e = lol.channel_out.sent[0]
    assert "14 – 20 décembre 2026" in e.title and "Exampleplayer" in e.description + " ".join(f.value for f in e.fields) and "Fantome" not in str(e.to_dict())
    assert "Hidden" not in str(e.to_dict()) and PUUID_A not in str(e.to_dict()) and e.url == "https://exemple.test/public/lol/semaine?s=2026-W51"
    assert 4 <= e.description.count("•") <= 6 and "MVP de la semaine" in [f.name for f in e.fields] and "Bilan IA" not in [f.name for f in e.fields]
    assert "Soirée marquante" in [f.name for f in e.fields] and "Progressions de ligue" in [f.name for f in e.fields]
    # une seule fois, même après redémarrage (anti-doublon persistant) et le lendemain (rattrapage)
    assert await lol.weekly_recap_run(MON_10H05 + 1000) is None and await lol.weekly_recap_run(_evts(2026, 12, 22, 9)) is None
    assert len(lol.channel_out.sent) == 1 and await lol.news_seen("weekly:2026-W51")


async def test_weekly_recap_catch_up_after_missed_restart(lol):
    await _post_setup(lol, weekly_recap_enabled=True)
    assert await lol.weekly_recap_run(_evts(2026, 12, 22, 8, 30)) == "2026-W51" and len(lol.channel_out.sent) == 1  # le mardi matin, dans les 24 h


async def test_weekly_recap_quiet_week_and_no_notify_and_channel_failure(lol):
    await _post_setup(lol, weekly_recap_enabled=True)
    # semaine 52 (1 partie) annoncée le lundi suivant : moins de 3 parties -> rien, et on n'y revient pas
    assert await lol.weekly_recap_run(_evts(2026, 12, 28, 10, 5)) is None and lol.channel_out.sent == [] and await lol.news_seen("weekly:2026-W52")
    # aucune donnée -> rien
    assert await lol.weekly_recap_run(_evts(2027, 3, 8, 10, 5)) is None
    # échec d'envoi : l'antidoublon est relâché pour réessayer, aucune erreur ne remonte
    async def boom(_cid):
        raise RuntimeError("salon introuvable")
    lol._channel = boom
    assert await lol.weekly_recap_run(MON_10H05) is None and not await lol.news_seen("weekly:2026-W51")


async def test_weekly_recap_ai_text_added_or_skipped(lol, monkeypatch):
    await _post_setup(lol, weekly_recap_enabled=True)
    calls: list = []
    _fake_chat(monkeypatch, calls, text="Semaine : 7 parties jouées, 4 victoires et 3 défaites.\nTêtes d'affiche : le MVP se distingue.\nÀ retenir : une soirée a marqué la semaine.")
    await lol.update_config(**_coach_cfg())
    assert await lol.weekly_recap_run(MON_10H05) == "2026-W51"
    e = lol.channel_out.sent[0]
    ia = [f for f in e.fields if f.name == "Bilan IA"]
    assert len(calls) == 1 and ia and "7 parties jouées" in ia[0].value and "Généré par IA" in ia[0].value
    assert "Fantome" not in calls[0][1] and PUUID_A not in calls[0][1] and "puuid" not in calls[0][1].lower()
    rows = await lol.core.db.fetchall("SELECT key FROM lol_ai_coach")
    assert len(rows) == 1 and rows[0]["key"].startswith("semaine:2026-W51:") and PUUID_A not in rows[0]["key"]


async def test_weekly_recap_ai_rejected_or_down_still_published(lol, monkeypatch):
    await _post_setup(lol, weekly_recap_enabled=True)
    calls: list = []
    _fake_chat(monkeypatch, calls, text="Semaine : 99 parties.\nTêtes d'affiche : 45 victoires.")
    await lol.update_config(**_coach_cfg())
    assert await lol.weekly_recap_run(MON_10H05) == "2026-W51"
    e = lol.channel_out.sent[0]
    assert len(calls) == 2 and "Bilan IA" not in [f.name for f in e.fields] and "MVP de la semaine" in [f.name for f in e.fields]

    from discordiabot.modules.lol import ollama

    async def down(cfg, system, user):
        return ollama.Result("unreachable", "", "", 0)
    monkeypatch.setattr(ollama, "chat", down)
    lol.channel_out.sent.clear()
    await lol.news_release("weekly:2026-W51")
    assert await lol.weekly_recap_run(MON_10H05 + 600) == "2026-W51" and len(lol.channel_out.sent) == 1
    assert "Bilan IA" not in [f.name for f in lol.channel_out.sent[0].fields]
    # IA désactivée : aucun appel
    calls.clear()
    await lol.update_config(ai_enabled=False)
    lol.channel_out.sent.clear()
    await lol.news_release("weekly:2026-W51")
    assert await lol.weekly_recap_run(MON_10H05 + 900) == "2026-W51" and calls == []


async def test_command_semaine_public_with_link(lol):
    from discordiabot.modules.lol.cog import LolCog
    await _post_setup(lol)
    sent = {}

    class Resp:
        def is_done(self):
            return self.done

        done = False

        async def defer(self, **kw):
            self.done = True

    class Fu:
        async def send(self, content=None, **kw):
            sent.update(kw, content=content)

    inter = SimpleNamespace(response=Resp(), followup=Fu(), user=SimpleNamespace(id=111, display_name="Red"), guild=SimpleNamespace(name="Example Guild"))
    cog = LolCog.__new__(LolCog)
    cog.module, cog.core = lol, lol.core
    await LolCog.semaine.callback(cog, inter)
    e = sent["embed"]
    assert sent["ephemeral"] is False and "Fantome" not in str(e.to_dict()) and "•" in e.description and "view" in sent
    assert LolCog.semaine.name == "semaine" and e.url.startswith("https://exemple.test/public/lol/semaine?s=2026-W")


def test_week_dashboard_checkbox_default_off_and_status_line(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        t = c.get("/modules/lol").text
        assert 'name="weekly_recap_enabled"' in t and 'name="weekly_recap_hour"' in t and "Résumé hebdomadaire Discord : désactivé" in t
        c.post("/modules/lol/tracking", data={"weekly_recap_enabled": "on", "weekly_recap_hour": "99", "public_url": ""})

        async def get():
            return await mod.get_config()
        cfg = c.portal.call(get)
        assert cfg["weekly_recap_enabled"] is True and cfg["weekly_recap_hour"] == 23
        t = c.get("/modules/lol").text
        assert "Résumé hebdomadaire Discord : activé · prochaine publication" in t and "23 h" in t


def test_site_public_langue_et_hreflang(client_factory, monkeypatch):
    """Le site public suit la langue demandée : <html lang>, og:locale et liens hreflang vers chaque langue."""
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]

        async def cfg():
            await mod.update_config(public_url="https://lol.exemple.test")
        c.portal.call(cfg)
        fr = c.get("/public/lol/semaine?lang=fr").text
        en = c.get("/public/lol/semaine?lang=en").text
    assert '<html lang="fr"' in fr and 'property="og:locale" content="fr_FR"' in fr
    assert '<html lang="en"' in en and 'property="og:locale" content="en_US"' in en
    for t in (fr, en):
        assert '<link rel="alternate" hreflang="fr" href="https://lol.exemple.test/public/lol/semaine?lang=fr">' in t
        assert '<link rel="alternate" hreflang="en" href="https://lol.exemple.test/public/lol/semaine?lang=en">' in t
        assert '<link rel="alternate" hreflang="x-default" href="https://lol.exemple.test/public/lol/semaine">' in t


def test_pages_en_memoire_gardees_par_langue(monkeypatch):
    """Une page mise en mémoire dans une langue n'est jamais resservie dans l'autre."""
    import asyncio
    from types import SimpleNamespace

    from discordiabot import i18n
    from discordiabot.modules.lol import soirees

    module = SimpleNamespace(repo=None)
    site = SimpleNamespace(module=module, games=[], hidden_puuids=set())
    monkeypatch.setattr(soirees, "raw_games", lambda s: [])
    monkeypatch.setattr(soirees.evenings, "build_all", lambda games, lp: [{"langue": i18n.current_locale()}])

    async def both():
        out = []
        for code in ("fr", "en", "fr"):
            with i18n.using(code):
                out.append((await soirees.load(site))[0]["langue"])
        return out
    assert asyncio.run(both()) == ["fr", "en", "fr"]


def test_replay_enhanced_plates_fights_and_deeplink(client_factory, monkeypatch):
    from discordiabot.modules.lol import replay
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    ev = [
        [300, "p", 30, 120, 200],
        [320, "p", 32, 118, 100],
        [450, "k", 70, 70, 1, 6, 2],
        [455, "k", 71, 71, 2, 7, 1],
        [462, "k", 72, 69, 6, 1],
        [468, "d", 98, 44, 1, 100, 1],
        [1100, "k", 45, 95, 3, 8],
        [1105, "k", 46, 94, 4, 9],
    ]
    team_of = {1: 100, 2: 100, 3: 100, 4: 100, 6: 200, 7: 200, 8: 200, 9: 200}
    fights = replay.detect_fights(ev, team_of, 1800)
    assert len(fights) == 2
    assert fights[0]["kills"] == 3 and "Dragon infernal" in fights[0]["label"] and fights[0]["t"] == 447
    assert fights[1]["kills"] == 2 and fights[1]["t"] == 1097

    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    raw = _rp_raw()
    raw["info"]["frames"][5]["events"].append({"timestamp": 305_000, "type": "TURRET_PLATE_DESTROYED", "position": {"x": 3000, "y": 11000}, "teamId": 200})
    raw["info"]["frames"][8]["events"].append({"timestamp": 485_000, "type": "CHAMPION_KILL", "position": {"x": 7000, "y": 7000}, "killerId": 2, "victimId": 7, "assistingParticipantIds": [1]})
    raw["info"]["frames"][8]["events"].append({"timestamp": 490_000, "type": "CHAMPION_KILL", "position": {"x": 7100, "y": 7100}, "killerId": 1, "victimId": 8, "assistingParticipantIds": [2]})
    _seed_pos(c, lol_detail.compact_timeline(raw))
    with client_factory(["lol"]) as c:
        t = c.get(f"/public/lol/partie/{FULL_ID}?t=480&j=2").text
        assert 'id="rp-fights"' in t and 'id="rp-share"' in t and 'id="rp-lflt"' in t
        assert 'data-f="plates"' in t and "Plaque de tourelle prise" in t
        _, data = _replay_json(t)
        assert data["t0"] == 480 and data["sel"] == 2
        assert "violet" not in t.lower()
        # ?t hors bornes est borné ou ignoré
        _, data_bad = _replay_json(c.get(f"/public/lol/partie/{FULL_ID}?t=999999").text)
        assert data_bad["t0"] == 0
        _, data_max = _replay_json(c.get(f"/public/lol/partie/{FULL_ID}?t=99999").text)
        assert data_max["t0"] == data_max["lt"]
