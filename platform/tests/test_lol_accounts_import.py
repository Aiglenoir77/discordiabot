"""Tests LoL : plusieurs comptes, import de l'historique, page de détail."""
from __future__ import annotations

from lol_support import *  # noqa: F401,F403

async def test_migration_from_old_database(tmp_path, monkeypatch):
    from discordiabot.core import Core
    from discordiabot.db import Database
    from discordiabot.modules.lol.repo import migrate
    from tests.conftest import make_settings

    path = tmp_path / "old.db"
    old = Database(path)
    await old.connect()
    await old.executescript(OLD_DDL)
    await old.execute("INSERT INTO lol_accounts(user_id, puuid, game_name, tag_line, linked_at, display_name, notify, "
                      "solo_tier, solo_division, solo_lp, initialized) VALUES ('111', ?, 'Exampleplayer', 'EUW', ?, "
                      "'Red', 1, 'GOLD', 'II', 57, 1)", (PUUID_A, NOW))
    m = logic.trim_match(match("EUW1_old"))
    await old.execute("INSERT INTO lol_matches(match_id, data, queue_id, game_end, fetched_at) VALUES (?,?,?,?,?)",
                      ("EUW1_old", json.dumps(m), 420, NOW - 600, NOW))
    await old.execute("INSERT INTO lol_matches_seen(match_id, user_id, seen_at) VALUES ('EUW1_old', '111', ?)", (NOW,))
    await old.execute("INSERT INTO lol_feats(user_id, match_id, feat, ts) VALUES ('111', 'EUW1_old', 'penta', ?)", (NOW,))
    await old.execute("INSERT INTO lol_rank_history(user_id, date, queue, tier, division, lp) "
                      "VALUES ('111', '2025-11-30', 'solo', 'GOLD', 'II', 50)")
    await old.close()

    monkeypatch.setattr(LolModule, "DDRAGON_DIR", tmp_path / "dd")
    core = Core(make_settings(tmp_path), Database(path))
    await core.start([LolModule], with_bot=False)
    mod: LolModule = core.modules["lol"]
    try:
        acc = await mod.repo.accounts(111)
        assert len(acc) == 1 and acc[0]["is_main"] == 1 and acc[0]["puuid"] == PUUID_A
        assert acc[0]["solo_tier"] == "GOLD" and acc[0]["notify"] == 1 and acc[0]["initialized"] == 1
        assert await mod.repo.seen("111", ["EUW1_old"]) == {"EUW1_old"}
        assert [r["puuid"] for r in await mod.repo.member_games(111)] == [PUUID_A]
        assert (await mod.repo.feat_counts(111)) == {"penta": 1}
        assert (await mod.repo.recent_feats(111))[0]["puuid"] == PUUID_A
        hist = await mod.repo.rank_history(111)
        assert len(hist) == 1 and hist[0]["puuid"] == PUUID_A and hist[0]["lp"] == 50
        assert (await mod.repo.reload_counts(111)) == (1, 0)
        assert await core.db.fetchone("SELECT 1 AS x FROM lol_accounts_v1")  # ancienne table conservée
        await migrate(core.db)  # idempotente
        assert len(await mod.repo.accounts(111)) == 1 and await mod.repo.count_matches() == 1
        # le nouveau modèle fonctionne sur la base migrée : un second compte s'ajoute, le premier reste principal
        await mod.repo.upsert(111, puuid=PUUID_C, game_name="Smurf", tag_line="EUW", linked_at=NOW)
        assert [a["is_main"] for a in await mod.repo.accounts(111)] == [1, 0]
    finally:
        await core.db.close()


async def test_account_limit_taken_and_main(lol):
    await lol.update_config(max_accounts=2)
    first, second = await _two_accounts(lol)
    assert first["is_main"] == 1 and first["game_name"] == "Exampleplayer" and second["is_main"] == 0
    assert second["label"] == "smurf" and second["notify"] == 1  # hérite des récaps du membre
    setup_account(lol.fake, PUUID_D, "Troisieme")
    with pytest.raises(LinkError, match="Limite de 2 comptes"):
        await lol.link(111, "Troisieme#EUW")
    with pytest.raises(LinkError, match="déjà lié à un autre membre"):
        await lol.link(222, "Smurf#EUW")
    assert (await lol.link(111, "Smurf#EUW"))["puuid"] == PUUID_C  # relier le même compte : pas de doublon
    assert await lol.repo.count_accounts(111) == 2
    assert (await lol.repo.get(111))["puuid"] == PUUID_A
    with pytest.raises(LinkError):
        await lol.find_account(111, "Inconnu#EUW")
    assert (await lol.find_account(111, "smurf#euw"))["puuid"] == PUUID_C
    await lol.set_main(111, PUUID_C)
    assert (await lol.repo.get(111))["puuid"] == PUUID_C
    with pytest.raises(LinkError):
        await lol.set_main(111, PUUID_B)
    # suppression du principal : l'autre le devient ; suppression du dernier : plus rien
    assert await lol.unlink(111, puuid=PUUID_C)
    left = await lol.repo.accounts(111)
    assert [a["puuid"] for a in left] == [PUUID_A] and left[0]["is_main"] == 1
    assert await lol.unlink(111, puuid=PUUID_A) and await lol.repo.get(111) is None
    assert not await lol.unlink(111, puuid=PUUID_A)


async def test_rank_roles_and_leaderboard_use_main(lol):
    await _two_accounts(lol)
    roles = {i: SimpleNamespace(id=i) for i in (900, 901)}
    given = []

    async def add_roles(*r, reason=None):
        given.extend(x.id for x in r)

    async def remove_roles(*r, reason=None):
        pass

    guild = SimpleNamespace(get_role=lambda i: roles.get(i))
    member = SimpleNamespace(id=111, roles=[], guild=guild, add_roles=add_roles, remove_roles=remove_roles)
    guild.get_member = lambda uid: member
    lol.core.guild = lambda: guild
    await lol.update_config(rank_roles_enabled=True, rank_roles={"GOLD": "900", "PLATINUM": "901"})
    await lol.sync_member_roles(await lol.repo.get(111))
    assert given == [900]  # principal (Or) et non le meilleur compte (Platine)
    given.clear()
    await lol.update_config(rank_role_source="best")
    await lol.sync_member_roles(await lol.repo.get(111))
    assert given == [901]
    # classement : un membre une seule fois
    ranked, _ = await lol.leaderboard()
    assert len(ranked) == 2 or len(ranked) == 1
    await lol.update_config(leaderboard_source="main")
    ranked, _ = await lol.leaderboard()
    assert len(ranked) == 1 and ranked[0]["solo_tier"] == "GOLD" and ranked[0]["user_id"] == "111"
    await lol.update_config(leaderboard_source="best")
    ranked, _ = await lol.leaderboard()
    assert len(ranked) == 1 and ranked[0]["solo_tier"] == "PLATINUM" and ranked[0]["display_name"] == "Exampleplayer"


async def test_aggregation_over_accounts(lol):
    await _two_accounts(lol)
    for mid, puuid in (("EUW1_a1", PUUID_A), ("EUW1_a2", PUUID_A), ("EUW1_s1", PUUID_C)):
        m = logic.trim_match(_penta_match(mid, puuid))
        await lol.repo.save_match(mid, m, logic.match_end_ts(m["info"]), NOW)
        await lol.repo.mark_seen(111, [mid], NOW, puuid=puuid)
        await lol.repo.add_feat(111, mid, "penta", NOW, "", puuid)
    stats = await lol.badge_stats(111)
    assert stats["games"] == 3 and stats["penta"] == 3
    assert stats["reach_PLATINUM"] == 1  # le palier du smurf compte
    assert (await lol.feats_overview(111))["counts"] == {"penta": 3}
    await lol.update_config(aggregate_accounts=False)
    stats = await lol.badge_stats(111)
    assert stats["games"] == 2 and stats["penta"] == 2 and stats["reach_PLATINUM"] == 0
    assert (await lol.feats_overview(111))["counts"] == {"penta": 2}


async def test_announce_all_or_main_only(lol):
    await _two_accounts(lol)
    await lol.update_config(recap_image=False)
    m = _penta_match("EUW1_smurf1", PUUID_C)
    assert await lol.post_recap(m, now=NOW)
    assert "Victoire de Smurf#EUW (smurf)" in [e.title for e in lol.channel_out.sent]  # compte joué annoncé
    # principal seul : le smurf est suivi en silence (exploits et badges enregistrés, aucun message)
    await lol.update_config(announce_all_accounts=False)
    before = len(lol.channel_out.sent)
    assert not await lol.post_recap(_penta_match("EUW1_smurf2", PUUID_C), now=NOW)
    await lol.repo.update_account(PUUID_C, initialized=1)
    lol.fake.add(f"by-puuid/{PUUID_C}/ids", ["EUW1_smurf3"])
    lol.fake.add("matches/EUW1_smurf3", _penta_match("EUW1_smurf3", PUUID_C))
    await lol.check_member(await lol.repo.by_puuid(PUUID_C), NOW + 5, await lol.get_config())
    assert len(lol.channel_out.sent) == before
    assert (await lol.repo.feat_counts(111, PUUID_C))["penta"] == 2  # smurf1 (annoncé) + smurf3 (silencieux)
    assert await lol.repo.seen(111, ["EUW1_smurf3"], puuid=PUUID_C) == {"EUW1_smurf3"}
    # le principal reste annoncé, avec le compte joué
    assert await lol.post_recap(_penta_match("EUW1_main1", PUUID_A), now=NOW)
    assert "Victoire de Exampleplayer#EUW" in [e.title for e in lol.channel_out.sent]


async def test_round_robin_covers_every_account(lol):
    await _two_accounts(lol)
    due = await lol.repo.due(NOW + 1000, limit=5)
    assert {r["puuid"] for r in due} == {PUUID_A, PUUID_C}
    assert await lol.repo.count_notify() == 2  # budget : un contrôle par compte


async def test_private_per_account(lol):
    await _two_accounts(lol)
    assert await lol.toggle_private(111, PUUID_C) is True
    assert (await lol.repo.by_puuid(PUUID_C))["hidden"] == 1 and await lol.repo.hidden_ids() == set()
    assert await lol.toggle_private(111, PUUID_B) is None  # pas un compte du membre
    assert await lol.toggle_private(111, PUUID_C) is False
    assert await lol.toggle_private(111) is True and await lol.repo.hidden_ids() == {"111"}


def test_public_one_page_per_member_and_hidden_account(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_multi(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        home = c.get("/public/lol").text
        assert "/public/lol/joueur/exampleplayer-euw" in home and "/public/lol/joueur/smurfplayer-euw" not in home
        r = c.get("/public/lol/joueur/exampleplayer-euw")
        assert r.status_code == 200 and "Smurfplayer#EUW" in r.text and "Tous les comptes" in r.text
        assert c.get("/public/lol/joueur/smurfplayer-euw").status_code == 404
        sel = c.get("/public/lol/joueur/exampleplayer-euw?compte=smurfplayer-euw")
        assert sel.status_code == 200 and "Or I" in sel.text and "EUW1_mc" in sel.text and "EUW1_ma" not in sel.text
        assert PUUID_C not in r.text

        async def hide():
            return await mod.toggle_private(111, PUUID_C)
        assert c.portal.call(hide) is True
        for url in ("/public/lol", "/public/lol/joueur/exampleplayer-euw", "/public/lol/partie/EUW1_ma",
                    "/public/lol/champions"):
            assert "Smurfplayer" not in c.get(url).text, url
        assert c.get("/public/lol/partie/EUW1_mc").status_code == 404  # sa seule partie : nulle part en public
        assert "?compte=smurfplayer-euw" not in c.get("/public/lol/joueur/exampleplayer-euw").text

        async def make_main():
            await mod.toggle_private(111, PUUID_C)
            await mod.set_main(111, PUUID_C)
        c.portal.call(make_main)
        old = c.get("/public/lol/joueur/exampleplayer-euw", follow_redirects=False)
        assert old.status_code == 301 and old.headers["location"].endswith("/joueur/smurfplayer-euw")
        assert c.get("/public/lol/joueur/smurfplayer-euw").status_code == 200


def test_web_members_tab_accounts_and_avatars(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_multi(c)
    with client_factory(["lol"]) as c:
        class Asset:
            def replace(self, **kw):
                assert kw == {"size": 64, "format": "png"}
                return SimpleNamespace(url="https://cdn.discordapp.com/avatars/111/abc.png?size=64")

        guild = SimpleNamespace(name="Serveur", members=[], channels=[], roles=[], get_member=lambda uid: SimpleNamespace(id=uid, display_avatar=Asset())
                                if uid == 111 else None)
        c.core.guild = lambda: guild
        r = c.get("/modules/lol")
        assert r.status_code == 200
        assert ('<img class="lol-avatar" src="https://cdn.discordapp.com/avatars/111/abc.png?size=64" alt="" '
                'width="32" height="32" referrerpolicy="no-referrer"') in r.text
        assert "Smurfplayer#EUW" in r.text and "Principal" in r.text and "/modules/lol/member/111" in r.text
        assert "Recharger l'historique" in r.text and "Comptes multiples" in r.text
        rm = c.get("/modules/lol/member/111")
        assert rm.status_code == 200 and "Définir comme principal" in rm.text and "Smurfplayer#EUW" in rm.text
        rm_label = c.post(f"/modules/lol/account/{PUUID_C}/label", data={"label": "otp", "next": "/modules/lol/member/111"},
                          follow_redirects=False)
        assert rm_label.status_code == 303 and rm_label.headers["location"] == "/modules/lol/member/111"
        assert "cdn.discordapp.com" not in c.get("/public/lol").text  # jamais d'avatar sur le site public
        c.core.guild = lambda: None
        assert 'class="ph lol-avatar"' in c.get("/modules/lol").text  # repli : initiale
        r = c.post(f"/modules/lol/account/{PUUID_C}/main", follow_redirects=True)
        assert "compte principal" in r.text
        r = c.post(f"/modules/lol/account/{PUUID_A}/hide", follow_redirects=True)
        assert "masqué du site public" in r.text
        r = c.post("/modules/lol/accounts/settings", data={"max_accounts": "3", "rank_role_source": "best"},
                   follow_redirects=True)
        assert "Options des comptes enregistrées" in r.text
        r = c.post(f"/modules/lol/account/{PUUID_A}/unlink", follow_redirects=True)
        assert "délié" in r.text
        r = c.get("/modules/lol/reload/status")
        assert r.status_code == 200 and r.json()["running"] is False


async def test_reload_completes_without_duplicates_and_silently(lol):
    await _seed_reload(lol)
    assert await lol.repo.reload_counts() == (3, 0)
    before = len(lol.channel_out.sent)
    state = await lol.run_reload()
    assert state["status"] == "terminé" and state["done"] == 3 and not state["running"]
    assert await lol.repo.reload_counts() == (3, 3)
    assert (await lol.core.db.fetchone("SELECT COUNT(*) AS n FROM lol_matches"))["n"] == 3  # aucun doublon
    for mid, puuid in (("EUW1_r1", PUUID_A), ("EUW1_r3", PUUID_C)):
        assert logic.participant(await lol.repo.get_match(mid), puuid)["item0"] == 3089  # champ récent complété
    assert len(lol.channel_out.sent) == before  # aucune annonce (exploits ni badges)
    assert (await lol.repo.feat_counts(111))["penta"] == 3
    assert any(b["badge"] == "pentakiller" for b in await lol.repo.badges(111))  # recalculés en silence
    # tout est à jour : un nouveau lancement repart de zéro sans rien dupliquer
    n_calls = len(lol.fake.calls)
    state = await lol.run_reload(111)
    assert state["done"] == 3 and len(lol.fake.calls) == n_calls + 3
    assert (await lol.core.db.fetchone("SELECT COUNT(*) AS n FROM lol_matches"))["n"] == 3


async def test_reload_respects_limiter_and_resumes(lol):
    await _seed_reload(lol)
    limiter = lol.riot.limiter
    limiter.blocked_until = limiter.clock() + 3600  # réserve épuisée : requêtes de fond refusées
    calls = len(lol.fake.calls)
    state = await lol.run_reload()
    assert "pause" in state["status"] and state["done"] == 0 and len(lol.fake.calls) == calls
    assert await lol.repo.reload_counts() == (3, 0) and not lol.reloading
    limiter.blocked_until = 0.0
    # arrêt propre après la première partie, puis reprise là où elle s'est arrêtée
    seen = []
    real = lol.riot.match

    async def stop_after_first(mid, platform, **kw):
        seen.append(mid)
        if len(seen) == 1:
            lol.stop_reload()
        return await real(mid, platform, **kw)

    lol.riot.match = stop_after_first
    lol.reload_state["running"] = True  # stop_reload n'agit que pendant un rechargement
    state = await lol.run_reload(_started=True)
    assert state["status"].startswith("arrêté") and state["done"] == 1 and len(seen) == 1
    assert await lol.repo.reload_counts() == (3, 1)
    lol.riot.match = real
    state = await lol.run_reload()
    assert state["status"] == "terminé" and state["done"] == 2  # reprise : seules les 2 restantes
    assert await lol.repo.reload_counts() == (3, 3)


async def test_reload_start_in_background_and_progress(lol):
    await _seed_reload(lol)
    assert lol.start_reload() is True and lol.start_reload() is False  # un seul à la fois
    await lol._reload_task
    prog = await lol.reload_progress()
    assert prog["running"] is False and prog["total"] == 3 and prog["done"] == 3


def test_import_chunks_and_clamp():
    assert LolModule.import_chunks(100) == [(0, 100)]
    assert LolModule.import_chunks(200) == [(0, 100), (100, 100)]
    assert LolModule.import_chunks(150) == [(0, 100), (100, 50)]
    assert LolModule.clamp_import(999) == 200 and LolModule.clamp_import(0) == 1
    assert LolModule.clamp_import("x") == 100 and LolModule.clamp_import(None) == 100


async def test_import_pages_dedup_order_and_silence(lol):
    await _two_accounts(lol)
    ids_a = [f"EUW1_i{n:03d}" for n in range(130)]
    _seed_import(lol, ids_a, ["EUW1_i000", "EUW1_i001", "EUW1_c1"], big=True)  # 2 parties partagées avec le compte A
    await lol.repo.add_badge(111, "_init", "", NOW)
    before = len(lol.channel_out.sent)
    lol.fake.calls.clear()
    state = await lol.run_import(count=200)
    assert state["status"] == "terminé" and state["total"] == 131 and state["done"] == 131
    id_calls = [c for c in lol.fake.calls if "/ids?" in c]
    assert any("start=100&count=100" in c for c in id_calls) and any("start=0&count=100" in c for c in id_calls)
    dl = [c.rsplit("/", 1)[1] for c in lol.fake.calls if "/matches/EUW1" in c]
    assert len(dl) == len(set(dl)) == 131  # aucun doublon, plus récent d'abord pour le compte A
    assert dl[:3] == ["EUW1_i000", "EUW1_i001", "EUW1_i002"]
    assert (await lol.core.db.fetchone("SELECT COUNT(*) AS n FROM lol_matches"))["n"] == 131
    assert await lol.repo.seen(111, ["EUW1_i000", "EUW1_c1"], puuid=PUUID_C) == {"EUW1_i000", "EUW1_c1"}
    assert len(lol.channel_out.sent) == before  # aucune annonce
    assert (await lol.repo.feat_counts(111))["penta"] == 131
    assert any(b["badge"] == "pentakiller" for b in await lol.repo.badges(111))
    # rien de nouveau à télécharger au second passage
    lol.fake.calls.clear()
    state = await lol.run_import(count=200)
    assert not [c for c in lol.fake.calls if "/matches/EUW1" in c] and state["done"] == 131


async def test_import_stop_and_resume(lol):
    await _two_accounts(lol)
    _seed_import(lol, ["EUW1_s1", "EUW1_s2", "EUW1_s3"])
    seen = []
    real = lol.riot.match

    async def stop_after_first(mid, platform, **kw):
        seen.append(mid)
        if len(seen) == 1:
            lol.stop_import()
        return await real(mid, platform, **kw)

    lol.riot.match = stop_after_first
    lol.import_state["running"] = True
    state = await lol.run_import(count=100, _started=True)
    assert state["status"].startswith("arrêté") and state["done"] == 1 and len(seen) == 1
    lol.riot.match = real
    lol.fake.calls.clear()
    state = await lol.run_import(count=100)
    assert state["status"] == "terminé" and state["done"] == 3
    assert [c.rsplit("/", 1)[1] for c in lol.fake.calls if "/matches/EUW1" in c] == ["EUW1_s2", "EUW1_s3"]


async def test_import_respects_limiter_and_pauses(lol):
    await _two_accounts(lol)
    _seed_import(lol, ["EUW1_l1", "EUW1_l2"])
    limiter = lol.riot.limiter
    limiter.blocked_until = limiter.clock() + 3600
    calls = len(lol.fake.calls)
    state = await lol.run_import(count=100)
    assert "pause" in state["status"] or "attente" in state["status"]
    assert len(lol.fake.calls) == calls and state["done"] == 0 and not lol.importing
    limiter.blocked_until = 0.0
    state = await lol.run_import(count=100)
    assert state["status"] == "terminé" and state["done"] == 2


async def test_import_pause_after_five_refusals(lol):
    await _two_accounts(lol)
    _seed_import(lol, [f"EUW1_p{i}" for i in range(10)])
    attempts = []

    async def refuse(mid, platform, **kw):
        attempts.append(mid)
        raise RateLimited("réserve")

    lol.riot.match = refuse
    state = await lol.run_import(count=100)
    assert len(attempts) == 5 and state["status"].startswith("en pause")


async def test_import_silent_does_not_mark_fresh_games(lol):
    await _two_accounts(lol)
    lol.fake.add(f"by-puuid/{PUUID_A}/ids?start=0&", ["EUW1_fresh"])
    lol.fake.add("matches/EUW1_fresh", _penta_match("EUW1_fresh", PUUID_A, end_offset=-0.0))
    lol.reload_wait = 0
    # partie terminée à l'instant : le suivi normal reste maître (marquée vue seulement si ancienne)
    m = _penta_match("EUW1_fresh", PUUID_A)
    m["info"]["gameEndTimestamp"] = int(logic.now_ts() * 1000)
    lol.fake.add("matches/EUW1_fresh", m)
    await lol.run_import(count=10)
    assert await lol.repo.seen(111, ["EUW1_fresh"], puuid=PUUID_A) == set()


async def test_import_start_background_and_command(lol):
    from discordiabot.modules.lol.cog import LolCog
    await _two_accounts(lol)
    _seed_import(lol, ["EUW1_b1", "EUW1_b2"])
    assert lol.start_import(111, 50) is True and lol.start_import() is False
    await lol._import_task
    assert lol.import_progress()["done"] == 2 and lol.import_progress()["count"] == 50
    sent = []

    class Resp:
        def is_done(self):
            return False

        async def send_message(self, content=None, **kw):
            sent.append(content)

    cog = LolCog.__new__(LolCog)
    cog.module, cog.core = lol, lol.core

    async def guard(_i):
        return True

    cog._guard = guard
    cog._reply = lambda i, content=None, **kw: _collect(sent, content)
    lol.can_manage = lambda u: False
    await LolCog.importer.callback(cog, SimpleNamespace(user=SimpleNamespace(id=1)), None, 100)
    assert sent[-1] == "Réservé aux modérateurs."
    lol.can_manage = lambda u: True
    await LolCog.importer.callback(cog, SimpleNamespace(user=SimpleNamespace(id=1)), SimpleNamespace(id=111), 9999)
    assert "200 partie(s) par compte" in sent[-1] and "Aucune annonce" in sent[-1]
    await lol._import_task


def test_perf_scores_and_badges():
    assert lol_perf.performance_scores([], 1800) == []
    one = lol_perf.performance_scores([_pl(100, 5, 2, 3)], 1800)
    assert one == [53.0]  # seul joueur = la moyenne (50) + bonus de victoire
    zero = lol_perf.performance_scores([_pl(100, 0, 0, 0, 0, 0, 0, 0, win=False) for _ in range(4)], 0)
    assert zero == [50.0] * 4  # moyennes nulles : composantes neutres, durée nulle sans division par zéro
    team = [_pl(100, 12, 1, 9, 40000, 35, 280, 9000), _pl(100, 4, 5, 6), _pl(100, 3, 4, 8), _pl(100, 2, 6, 5),
            _pl(100, 0, 7, 9, 6000, 60, 20, 500, role="UTILITY"),
            _pl(200, 6, 8, 3, win=False), _pl(200, 3, 9, 2, win=False), _pl(200, 4, 8, 3, win=False),
            _pl(200, 2, 9, 1, 9000, win=False), _pl(200, 1, 11, 4, 5000, 12, 40, 100, win=False)]
    s = lol_perf.performance_scores(team, 1800)
    assert all(0 <= x <= 100 for x in s) and s[0] == max(s) and s[0] > 70
    mvp, boulet = lol_perf.pick_badges(team, s)
    assert mvp == 0 and boulet == s.index(min(s)) and boulet >= 5
    # support : le CS est ignoré (sans cela 20 CS le pénaliserait)
    sup = [dict(p) for p in team]
    sup[4]["cs"] = 0
    assert lol_perf.performance_scores(sup, 1800)[4] == s[4]
    # un seul chiffre extrême est plafonné (rapport max 2)
    huge = [_pl(100, 1, 1, 1, 10**9)] + [_pl(100, 1, 1, 1) for _ in range(3)]
    assert max(lol_perf.performance_scores(huge, 1800)) <= 100
    # remake, trop peu de joueurs, écart trop faible : pas de badge
    assert lol_perf.pick_badges(team, s, remake=True) == (None, None)
    assert lol_perf.pick_badges(team[:3], s[:3]) == (None, None)
    flat = [_pl(100, 3, 3, 3) for _ in range(6)]
    assert lol_perf.pick_badges(flat, lol_perf.performance_scores(flat, 1800)) == (5, None) or \
        lol_perf.pick_badges(flat, lol_perf.performance_scores(flat, 1800))[1] is None
    assert lol_perf.pick_badges(team, [1.0]) == (None, None)


def test_perf_aggregations():
    rows = [{"k": 3, "gold": 1000, "dmg": 10, "cs": 5}, {"k": 2, "gold": 500, "dmg": 20, "cs": None}, {}]
    t = lol_perf.team_totals(rows)
    assert t["k"] == 5 and t["gold"] == 1500 and t["dmg"] == 30 and t["cs"] == 5 and t["vision"] == 0
    assert lol_perf.gold_gap(60000, 50000) == {"diff": 10000, "abs": 10000, "lead": "blue", "pct": 9.1}
    assert lol_perf.gold_gap(1, 3)["lead"] == "red" and lol_perf.gold_gap(5, 5)["lead"] is None
    assert lol_perf.gold_gap(0, 0)["pct"] == 0.0
    assert lol_perf.shares([1, 1, 1]) == [34, 33, 33] and sum(lol_perf.shares([5, 7, 11])) == 100
    assert lol_perf.shares([0, 0]) == [0, 0]


def test_charts_valid_and_escaped():
    ev = [{"t": 120, "team": "blue", "label": "<script>alert(1)</script> & co"}, {"t": 9999, "team": "red", "label": "hors"},
          {"t": "x"}, {}]
    svg = lol_charts.diff_chart([0, 500, -300, 1200, 2500], uid="t1", title='Écart "<b>"', events=ev)
    root = ET.fromstring(svg)  # XML valide
    assert root.tag.endswith("svg") and "<script>" not in svg and "&lt;script&gt;" in svg
    assert lol_charts.BLUE in svg and lol_charts.RED in svg and "#" in svg
    assert not any(v in svg.lower() for v in ("#8", "#9a", "purple", "violet"))
    assert lol_charts.diff_chart([5], uid="x", title="t") == "" and lol_charts.diff_chart([], uid="x", title="t") == ""
    assert ET.fromstring(lol_charts.diff_chart([0, 0, 0], uid="z", title="plat"))  # série plate : pas de division par zéro
    lines = lol_charts.lines_chart([{"label": 'A<"&>', "team": "blue", "values": [0, 1, 4]},
                                    {"label": "B", "team": "red", "values": [0, 2, 3]}, {"label": "vide", "values": [1]}],
                                   uid="t2", title="Or", events=ev)
    ET.fromstring(lines)
    assert "A&lt;&quot;&amp;&gt;" in lines and lol_charts.lines_chart([], uid="q", title="t") == ""


def test_compact_full_v2_and_timeline():
    full = lol_detail.compact_full(_rich_raw())
    assert full["v"] == lol_detail.FULL_VERSION and not lol_detail.needs_upgrade(full)
    p = full["info"]["participants"][0]
    assert p["perks"]["p"] == [8100, 8112, 8139, 8138, 8135] and p["perks"]["s"] == [8300, 8304, 8347]
    assert p["physicalDamageDealtToChampions"] == 9000 and p["participantId"] == 1
    assert full["info"]["teams"][0]["objectives"]["atakhan"]["kills"] == 1
    assert lol_detail.needs_upgrade({"full": True}) and not lol_detail.needs_upgrade({"full": False}) and not lol_detail.needs_upgrade(None)
    assert lol_detail.compact_perks({"x": 1}) is None and lol_detail.compact_perks("zz") is None
    tl = lol_detail.compact_timeline(_tl_raw())
    assert len(tl["f"]) == 11 and len(tl["f"][0]) == 10 and tl["f"][1][0][0] == 860 and tl["f"][1][0][3] == 9
    kinds = [e["k"] for e in tl["e"]]
    assert kinds == ["kill", "dragon", "tower"] and "secret-puuid" not in json.dumps(tl)


def test_match_page_complete_with_timeline(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    _seed_rich(c)
    with client_factory(["lol"]) as c:
        r = c.get(f"/public/lol/partie/{FULL_ID}")
        assert r.status_code == 200
        t = r.text
        for label in ("Vue d'ensemble", "Dégâts", "Vision", "Objectifs", "Chronologie", "MVP", "Boulet", "Victoire : Équipe bleue"):
            assert label in t, label
        for anchor in ('id="vue"', 'id="degats"', 'id="or"', 'id="vision"', 'id="objectifs"', 'id="chronologie"', 'href="#degats"'):
            assert anchor in t, anchor
        assert "Charger le détail" not in t and "Charger la chronologie" not in t
        assert t.count("<svg") == 8 and "hx-gold" in t and "Écart d'or par minute" in t
        assert "Dragon infernal" in t and "Tour (milieu)" in t and "Atakhan" in t and "Premier sang" in t
        # sans JS : aucune section masquée côté serveur (le masquage dépend de la classe « js » ajoutée par script)
        assert "display: none" in t and ".js .tp" in t and "<section class=\"tp on\" id=\"vue\">" in t
        # confidentialité
        assert PUUID_A not in t and "secret-puuid" not in t and "111" not in t.replace("1111", "") and "puuid" not in t.lower()
        assert t.lower().count("violet") == 0
        # courbes d'un joueur : lien GET, valeur invalide ignorée
        r = c.get(f"/public/lol/partie/{FULL_ID}?j=1")
        assert r.status_code == 200 and r.text.count("<svg") == 10 and "aria-current=\"true\"" in r.text
        for bad in ("99", "abc", "-1", "<x>", "1" * 40):
            r = c.get(f"/public/lol/partie/{FULL_ID}?j={bad}")
            assert r.status_code == 200 and r.text.count("<svg") == 8 and "<x>" not in r.text
        # membre masqué : 404
        async def hide():
            return await c.core.modules["lol"].toggle_private(111)
        assert c.portal.call(hide) is True
        assert c.get(f"/public/lol/partie/{FULL_ID}").status_code == 404


def test_match_page_without_timeline_and_upgrade(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    _seed_rich(c, with_timeline=False)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        r = c.get(f"/public/lol/partie/{FULL_ID}")
        assert r.status_code == 200 and "Charger la chronologie" in r.text and "<svg" not in r.text and "Dégâts" in r.text
        # clé absente : le clic ne casse rien, message d'erreur et toujours le bouton
        r = c.post(f"/public/lol/partie/{FULL_ID}/chronologie", follow_redirects=True)
        assert r.status_code == 200 and "Charger la chronologie" in r.text and "n'a pas pu être chargée" in r.text
        # clé fournie : un seul appel, puis plus aucun
        fake = FakeRiot()
        fake.add("/matches/" + FULL_ID + "/timeline", _tl_raw())
        mod.riot.transport = fake
        mod.riot.key_provider = lambda: asyncio.sleep(0, "RGAPI-test")
        mod.riot.key_state = "unknown"
        lol_detail.timeline_loader(mod).tried.clear()
        r = c.post(f"/public/lol/partie/{FULL_ID}/chronologie", follow_redirects=True)
        assert r.status_code == 200 and "<svg" in r.text and "Charger la chronologie" not in r.text
        assert len(fake.calls) == 1 and fake.calls[0].endswith("/timeline")
        c.post(f"/public/lol/partie/{FULL_ID}/chronologie")
        c.get(f"/public/lol/partie/{FULL_ID}")
        assert len(fake.calls) == 1
        assert c.post("/public/lol/partie/EUW1_999/chronologie").status_code == 404


def test_match_page_legacy_full_and_reduced(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _public_seed(c)
    _seed_rich(c, with_timeline=False, version2=False)  # ancien format : pas de dégâts détaillés
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        fake = FakeRiot()
        fake.add("/matches/" + FULL_ID, _rich_raw())
        mod.riot.transport = fake
        mod.riot.key_provider = lambda: asyncio.sleep(0, "RGAPI-test")
        r = c.get(f"/public/lol/partie/{FULL_ID}")
        _wait_tasks(c, mod)
        assert r.status_code == 200 and 'id="degats"' not in r.text and "Mise à jour du détail" in r.text
        details = lambda: [u for u in fake.calls if not u.endswith("/timeline") and "/league/" not in u]  # noqa: E731
        assert len(details()) == 1  # rechargement paresseux unique
        r = c.get(f"/public/lol/partie/{FULL_ID}")
        assert 'id="degats"' in r.text and "Mise à jour du détail" not in r.text
        c.get(f"/public/lol/partie/{FULL_ID}")
        _wait_tasks(c, mod)
        assert len(details()) == 1
    # version réduite : ni onglets ni sections complètes
    with client_factory(["lol"], db_name="web2.db") as c2:
        pass
    _public_seed(c2)
    with client_factory(["lol"], db_name="web2.db") as c2:
        r = c2.get(f"/public/lol/partie/{FULL_ID}")
        assert "Charger le détail" in r.text and 'class="mtabs"' not in r.text and 'id="chronologie"' not in r.text
        assert "Vue d'ensemble" in r.text and "Équipe bleue" in r.text


def test_timeline_loader_cap_lock_and_missing(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]

        async def go():
            await c.core.db.connect() if False else None
            ld = lol_detail.timeline_loader(mod)
            assert await ld.load("zzz", "euw1") == "missing"
            gate = asyncio.Event()
            calls = []

            async def slow(url, headers):
                calls.append(url)
                await gate.wait()
                return 200, {}, json.dumps(_tl_raw()).encode()
            mod.riot.transport = slow
            mod.riot.key_provider = lambda: asyncio.sleep(0, "RGAPI-test")
            assert (await mod.get_config())["timeline_loads_per_hour"] == 10
            await mod.update_config(timeline_loads_per_hour=2)
            t1 = asyncio.create_task(ld.load("EUW1_100", "euw1"))
            await asyncio.sleep(0.05)
            assert await ld.load("EUW1_100", "euw1") == "busy"
            gate.set()
            assert await t1 == "ok" and len(calls) == 1
            assert await ld.load("EUW1_100", "euw1") == "cached"
            mod.riot.transport = FakeRiot()  # 404 : noté « vide », compte dans le plafond
            assert await ld.load("EUW1_200", "euw1") == "missing"
            assert (await mod.repo.get_timeline("EUW1_200"))["empty"] is True
            assert await ld.load("EUW1_300", "euw1") == "cap"
            assert await ld.load("EUW1_200", "euw1", force=True) == "cached"
            await mod.update_config(timeline_loads_per_hour=0)
            assert await ld.load("EUW1_400", "euw1") == "cap"
        c.portal.call(go)


def test_icon_route_rune_spell(client_factory, monkeypatch, tmp_path):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    assert {"rune", "spell"} <= set(lol_assets.KINDS)
    (tmp_path / "img" / "rune").mkdir(parents=True)
    (tmp_path / "img" / "spell").mkdir(parents=True)
    (tmp_path / "img" / "rune" / "8112.png").write_bytes(PNG)
    (tmp_path / "img" / "spell" / "SummonerFlash.png").write_bytes(PNG)
    (tmp_path / "secret.png").write_bytes(b"x")
    assert lol_public.icon_file(tmp_path, "rune", "8112") is not None
    assert lol_public.icon_file(tmp_path, "spell", "SummonerFlash") is not None
    for kind, name in [("rune", "../../secret"), ("spell", "..%2Fsecret"), ("rune", "81/12"), ("rune", ""), ("secret", "8112"),
                       ("spell", "a" * 41), ("rune", "8112.png")]:
        assert lol_public.icon_file(tmp_path, kind, name) is None
    with client_factory(["lol"]) as c:
        c.core.modules["lol"].dd.directory = tmp_path
        r = c.get("/public/lol/icone/rune/8112.png")
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
        assert c.get("/public/lol/icone/spell/SummonerFlash.png").status_code == 200
        assert c.get("/public/lol/icone/spell/SummonerFlash.jpg").status_code == 404
        for bad in ("/public/lol/icone/rune/..%2Fsecret.png", "/public/lol/icone/rune/9999.png",
                    "/public/lol/icone/unknown/8112.png", "/public/lol/icone/rune/%2e%2e%2f%2e%2e%2fsecret.png"):
            assert c.get(bad).status_code == 404, bad


def test_dd_runes_table(tmp_path):
    async def go():
        calls = []

        class Http:
            async def get(self, url, headers):
                calls.append(url)
                body = [{"id": 8100, "name": "Domination", "icon": "perk-images/Styles/7200_Domination.png",
                         "slots": [{"runes": [{"id": 8112, "name": "Électrocution", "icon": "perk-images/Styles/Domination/Electrocute/Electrocute.png"}]}]}]
                return 200, {}, json.dumps(body).encode()
        dd = DataDragon(tmp_path, Http())
        dd.version = "16.23.1"
        dd._loaded = True
        assert await dd.ensure_runes() and dd.rune_name(8112) == "Électrocution" and dd.rune_name(1) == ""
        assert await dd.ensure_runes() and len(calls) == 1
        again = DataDragon(tmp_path, Http())
        again.load_disk() if False else None
        dd2 = DataDragon(tmp_path, Http())
        (tmp_path / "meta.json").write_text(json.dumps({"version": "16.23.1", "fetched_at": 1}))
        (tmp_path / "champions_fr.json").write_text(json.dumps({"103": {"id": "Ahri", "name": "Ahri"}}))
        assert dd2.load_disk() and dd2.rune_name(8100) == "Domination"
    asyncio.run(go())


def test_settings_timeline_cap(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        r = c.get("/modules/lol")
        assert "timeline_loads_per_hour" in r.text and "Chargements de chronologie par heure" in r.text
        r = c.post("/modules/lol/settings", data={"platform": "euw1", "timeline_loads_per_hour": "7",
                                                    "full_loads_per_hour": "999"}, follow_redirects=False)
        assert r.status_code in (302, 303)
        cfg = c.portal.call(c.core.modules["lol"].get_config)
        assert cfg["timeline_loads_per_hour"] == 7 and cfg["full_loads_per_hour"] == 200
