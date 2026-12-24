"""Tests LoL : actus, améliorations, phase de lane, profil à 8 axes."""
from __future__ import annotations

from lol_support import *  # noqa: F401,F403

def test_news_config_defaults_and_helpers():
    d = LolModule.default_config
    assert d["news_channel"] == "" and d["rotation_hour"] == 10
    assert d["rotation_enabled"] and d["patch_enabled"] and d["clash_enabled"]
    assert "lol_rotation_weeks" in LolModule.schema and "lol_clash_weekends" in LolModule.schema
    assert news.patch_short("16.23.1") == "16.23" and news.patch_short("bizarre") is None
    assert news.patch_notes_url("16.23.1") == "https://www.leagueoflegends.com/fr-fr/news/game-updates/patch-16-23-notes/"
    assert news.patch_notes_url("x") is None
    assert news.newer_version("16.24.1", "16.23.1") and not news.newer_version("16.23.1", "16.23.1")
    assert not news.newer_version("16.9.1", "16.10.1")
    assert news.clip("a" * 50, 10).endswith("…") and len(news.clip("a" * 50, 10)) <= 10


def test_rotation_week_iso_and_catch_up():
    rw = news.rotation_week(TUE, 10)
    assert rw["key"] == "2026-W49" and rw["is_due"]
    assert not news.rotation_week(_paris(2026, 12, 1, 9, 59), 10)["is_due"]  # avant l'heure
    assert news.rotation_week(_paris(2026, 12, 2, 9, 0), 10)["is_due"]  # rattrapage dans les 24 h
    late = news.rotation_week(_paris(2026, 12, 2, 10, 1), 10)
    assert not late["is_due"] and late["key"] == "2026-W49"  # trop tard
    assert news.rotation_week(_paris(2026, 12, 7, 12), 10)["key"] == "2026-W49"  # dimanche : même rotation
    assert news.rotation_week(_paris(2026, 12, 8, 10, 1), 10)["key"] == "2026-W50"


def test_embed_limits_truncate_cleanly():
    e = discord.Embed(title="T" * 400, description="d " * 3000)
    for i in range(30):
        e.add_field(name="n" * 300, value="v " * 800)
    out = news.enforce_limits(e)
    assert len(out.title) <= 256 and len(out.description) <= 4096 and len(out.fields) <= 25
    assert all(len(f.name) <= 256 and len(f.value) <= 1024 for f in out.fields)
    assert len(out.title) + len(out.description) + sum(len(f.name) + len(f.value) for f in out.fields) <= 6000
    lines = [f"ligne {i} " + "x" * 40 for i in range(80)]
    txt = news.fit_lines(lines, 1024)
    assert len(txt) <= 1024 and "autre" in txt.splitlines()[-1]


def test_diff_champions_items_and_community_filter():
    oc, nc = news.snapshot_champions(CHAMP_OLD), news.snapshot_champions(_champ_new(True))
    d = news.diff_champions(oc, nc)
    assert d["new"] == ["Zed"] and [c["name"] for c in d["changed"]] == ["Ahri"]
    ahri = d["changed"][0]
    assert any("Armure 21 → 22" in s for s in ahri["stats"]) and any("Q recharge 7 → 6" in s for s in ahri["spells"])
    di = news.diff_items(news.snapshot_items(ITEMS_OLD), news.snapshot_items(_items_new()))
    assert di["new"] == ["Nouvel objet"] and di["changed"][0]["name"] == "Coiffe de Rabadon"
    assert any("Coût 3600 → 3500" in x for x in di["changed"][0]["lines"])
    assert "Mode ARAM" not in news.snapshot_items(ITEMS_OLD) and "9999" not in news.snapshot_items(ITEMS_OLD)
    summary = news.build_summary("16.22.1", "16.23.1", oc, nc, news.snapshot_items(ITEMS_OLD),
                                 news.snapshot_items(_items_new()))
    mine = news.community_changes(summary, {"103": [{"name": "Exampleplayer", "games": 4}], "64": []})
    assert [c["name"] for c in mine] == ["Ahri"] and mine[0]["who"] == ["Exampleplayer"]
    assert news.community_changes(summary, {}) == []
    e = news.patch_embed("16.23.1", news.PATCH_LIST_URL, summary, mine, notes_ok=False)
    assert e.title == "🛠️ Patch 16.23" and any("Vos champions" in f.name for f in e.fields)
    assert "liste des patchs" in e.description and news.PATCH_LIST_URL in e.url


async def test_patch_first_start_silent_then_one_announcement_per_version(lol):
    net = _net(lol, notes=200)
    now = NOW
    assert (await lol.news_run(now))["patch"] == "init"
    assert lol.channel_out.sent == [] and (await lol.get_config())["patch_version"] == "16.23.1"
    assert (await lol.patch_latest())["version"] == "16.23.1"
    calls = len([c for c in net.calls if c.endswith("versions.json")])
    assert (await lol.news_run(now + 60))["patch"] == "wait"  # contrôle toutes les 30 min seulement
    assert len([c for c in net.calls if c.endswith("versions.json")]) == calls
    assert (await lol.news_run(now + 1900))["patch"] == "same" and lol.channel_out.sent == []
    net.versions.insert(0, "16.24.1")
    assert (await lol.news_run(now + 4000))["patch"] == "announced"
    assert len(lol.channel_out.sent) == 1
    e = lol.channel_out.sent[0]
    assert e.title == "🛠️ Patch 16.24" and "patch-16-24-notes" in e.url and "Lire les notes officielles" in e.description
    assert net.heads == ["https://www.leagueoflegends.com/fr-fr/news/game-updates/patch-16-23-notes/",
                         "https://www.leagueoflegends.com/fr-fr/news/game-updates/patch-16-24-notes/"]
    assert any("Champions modifiés" in f.name for f in e.fields) and any("Objets modifiés" in f.name for f in e.fields)
    assert (await lol.news_run(now + 8000))["patch"] == "same" and len(lol.channel_out.sent) == 1
    assert await lol.news_seen("patch:16.24.1")


async def test_patch_notes_fallback_to_list_and_yours_filter(lol):
    await _linked(lol)
    await _chal_games(lol, 3, prefix="EUW1_pt")  # Ahri (103) × 3 → champion joué souvent
    net = _net(lol, notes=404)
    await lol.news_run(NOW)
    net.versions.insert(0, "16.24.1")
    await lol.news_run(NOW + 4000)
    e = lol.channel_out.sent[0]
    assert e.url == news.PATCH_LIST_URL and "liste des patchs" in e.description
    yours = next(f for f in e.fields if "Vos champions" in f.name)
    assert "Ahri" in yours.value and "Exampleplayer le joue souvent" in yours.value and "<@" not in yours.value
    p = await lol.patch_view(NOW)
    assert p["notes_ok"] is False and [c["name"] for c in p["yours"]] == ["Ahri"]


async def test_patch_failure_never_blocks_and_disabled_is_silent(lol):
    async def boom(url):
        raise RuntimeError("hors ligne")
    lol._news_json = boom
    assert (await lol.news_run(NOW))["patch"] == "unavailable"
    net = _net(lol)
    await lol.update_config(patch_enabled=False)
    await lol.news_run(NOW + 4000)
    net.versions.insert(0, "16.24.1")
    assert (await lol.news_run(NOW + 8000))["patch"] == "silent" and lol.channel_out.sent == []
    assert (await lol.get_config())["patch_version"] == "16.24.1"


async def test_patch_summary_unavailable_still_announces_link(lol):
    net = _net(lol)
    await lol.news_run(NOW)
    net.versions.insert(0, "16.99.1")
    assert (await lol.news_run(NOW + 4000))["patch"] == "announced"
    e = lol.channel_out.sent[0]
    assert "Résumé détaillé indisponible" in e.fields[0].value


async def test_rotation_published_once_per_week_with_community_champions(lol):
    await _linked(lol)
    await _chal_games(lol, 3, prefix="EUW1_rt")
    await lol.repo.upsert(222, puuid=PUUID_B, game_name="Keen", tag_line="EUW", platform="euw1", linked_at=NOW,
                          display_name="Masqué")
    await lol.repo.set_hidden(222, True)
    await _chal_games(lol, 3, uid=222, puuid=PUUID_B, prefix="EUW1_rh")
    lol.fake.add("/lol/platform/v3/champion-rotations", FREE)
    _net(lol)
    await lol.news_run(NOW)  # init du patch (silencieux) ; la rotation n'est pas due
    assert (await lol.news_run(_paris(2026, 12, 1, 9)))["rotation"] == "not-due"
    assert (await lol.news_run(TUE))["rotation"] == "published"
    sent = [e for e in lol.channel_out.sent if e.title.startswith("🆓")]
    assert len(sent) == 1
    e = sent[0]
    names = {f.name.split(" (")[0]: f.value for f in e.fields}
    assert "Rotation générale" in names and "Nouveaux joueurs" in names
    assert "⭐ **Ahri**" in names["Rotation générale"] and "Lee Sin" in names["Rotation générale"]
    loved = names["Joués par la communauté"]
    assert "Exampleplayer le joue souvent" in loved and "Masqué" not in loved and "<@" not in loved
    assert e.thumbnail.url.startswith("https://ddragon.leagueoflegends.com/cdn/16.23.1/img/champion/")
    assert "semaine" not in e.description or "mardi 1 déc." in e.description
    # anti-doublon : redémarrage, passages suivants
    assert (await lol.news_run(TUE + 60))["rotation"] == "done"
    lol._news_next = {}
    assert (await lol.news_run(TUE + 7200))["rotation"] == "done"
    assert len([e for e in lol.channel_out.sent if e.title.startswith("🆓")]) == 1
    row = (await lol.rotation_history())[0]
    assert row["week"] == "2026-W49" and row["regular"] == [103, 64, 7] and row["published_at"]
    # semaine suivante : nouvelle publication
    assert (await lol.news_run(_paris(2026, 12, 8, 10, 5)))["rotation"] == "published"


async def test_rotation_catch_up_after_restart_and_retry_on_failure(lol):
    _net(lol)
    await lol.update_config(patch_enabled=False)
    # Riot indisponible : pas de publication, nouvel essai plus tard
    assert (await lol.news_run(_paris(2026, 12, 2, 8, 0)))["rotation"] == "unavailable"
    assert (await lol.news_run(_paris(2026, 12, 2, 8, 1)))["rotation"] == "wait"
    lol.fake.add("/lol/platform/v3/champion-rotations", FREE)
    lol.riot.cache.clear()
    assert (await lol.news_run(_paris(2026, 12, 2, 8, 15)))["rotation"] == "published"  # rattrapage (mercredi, < 24 h)
    # trop tard : manqué, pas de publication
    lol._news_next, lol.riot.cache = {}, TTLCache()
    assert (await lol.news_run(_paris(2026, 12, 9, 11, 0)))["rotation"] == "not-due"
    await lol.update_config(rotation_enabled=False)
    assert (await lol.news_run(_paris(2026, 12, 15, 10, 30)))["rotation"] == "off"


async def test_rotation_send_failure_releases_claim(lol):
    lol.fake.add("/lol/platform/v3/champion-rotations", FREE)
    _net(lol)

    async def no_channel(_cid):
        return None
    ok = lol._channel
    lol._channel = no_channel
    assert (await lol.news_run(TUE))["rotation"] == "failed"
    assert not await lol.news_seen("rotation:2026-W49")
    lol._channel, lol._news_next = ok, {}
    assert (await lol.news_run(TUE + 30))["rotation"] == "published"


def test_played_text_forms():
    assert news.played_text(["A"]) == "A le joue souvent"
    assert news.played_text(["A", "B"]) == "A et B le jouent souvent"
    assert news.played_text(["A", "B", "C"]) == "A, B et 1 autre le jouent souvent"
    assert news.played_text([]) == ""


def test_parse_tournaments_groups_a_weekend():
    ws = news.parse_tournaments(_clash_raw(CLASH_START, CLASH_REG))
    assert len(ws) == 1 and ws[0]["name"] == "Clash Bandle City" and len(ws[0]["days"]) == 2
    assert ws[0]["reg_ts"] == CLASH_REG and ws[0]["start_ts"] == CLASH_START and ws[0]["key"] == "bandle-city-20261212"
    assert news.parse_tournaments("nimporte quoi") == [] and news.parse_tournaments([{"schedule": None}]) == []
    e = news.clash_embed(ws[0], teams=[{"name": "Les Vengeurs", "abbr": "VNG", "members": [
        {"name": "Exampleplayer", "role": "Milieu"}]}], missing=["Keen"])
    assert f"<t:{int(CLASH_REG)}:F>" in e.description and f"<t:{int(CLASH_REG)}:R>" in e.description
    assert "Les Vengeurs" in e.fields[1].value and "Exampleplayer (Milieu)" in e.fields[1].value
    assert "Keen" in e.fields[2].value and "<@" not in e.fields[1].value + e.fields[2].value


async def test_clash_announce_reminders_antidoublon_and_members(lol):
    await _clash_setup(lol)
    far = CLASH_REG - 6 * 86400
    out = (await lol.news_run(far))["clash"]
    assert out["announced"] == 1 and "registered" not in out  # hors fenêtre des 3 jours : aucune requête d'équipe
    assert not any("clash/v1/players" in u for u in lol.fake.calls)
    e = _clash_msgs(lol)[0]
    assert e.title.startswith("🏆 Nouveau week-end Clash") and f"<t:{int(CLASH_REG)}:F>" in e.description
    # le week-end est annoncé une seule fois, même après redémarrage
    lol._news_next = {}
    assert (await lol.news_run(far + 100))["clash"]["announced"] == 0
    # fenêtre des 3 jours : équipes des membres vérifiées (toutes les 2 h), puis rappel 24 h
    t24 = CLASH_REG - 86400 + 60
    out = (await lol.news_run(t24))["clash"]
    assert out["registered"] == 1 and out["reminders"] == ["reg24"]
    reminder = _clash_msgs(lol)[-1]
    assert "24 h" in reminder.title and "Les Vengeurs" in reminder.fields[1].value
    assert "Exampleplayer (Milieu)" in reminder.fields[1].value and "<@" not in str([f.value for f in reminder.fields])
    n_players = len([u for u in lol.fake.calls if "clash/v1/players" in u])
    assert (await lol.news_run(t24 + 600))["clash"]["reminders"] == []  # anti-doublon
    assert len([u for u in lol.fake.calls if "clash/v1/players" in u]) == n_players  # budget : 2 h
    t1 = CLASH_REG - 1800
    out = (await lol.news_run(t1))["clash"]
    assert out["reminders"] == ["reg1"] and out["registered"] == 1
    assert (await lol.news_run(t1 + 60))["clash"]["reminders"] == []
    s1 = CLASH_START - 1800
    assert (await lol.news_run(s1))["clash"]["reminders"] == ["start1"]
    assert (await lol.news_run(s1 + 60))["clash"]["reminders"] == []
    assert len(_clash_msgs(lol)) == 4
    teams, missing, checked = await lol.clash_members("bandle-city-20261212")
    assert checked and teams[0]["name"] == "Les Vengeurs" and teams[0]["members"][0]["captain"] and missing == []


async def test_clash_late_start_only_latest_reminder_and_hidden_member(lol):
    await _clash_setup(lol)
    await lol.repo.upsert(222, puuid=PUUID_B, game_name="Keen", tag_line="EUW", platform="euw1", linked_at=NOW,
                          display_name="Keen", is_main=1)
    await lol.repo.upsert(333, puuid="puuid-c" + "c" * 70, game_name="Caché", tag_line="EUW", platform="euw1",
                          linked_at=NOW, display_name="Caché", is_main=1)
    await lol.repo.set_hidden(333, True)
    out = (await lol.news_run(CLASH_REG - 1800))["clash"]  # redémarrage dans la dernière heure
    assert out["reminders"] == ["reg1"]  # pas de rappel 24 h en retard
    e = _clash_msgs(lol)[-1]
    assert "Keen" in e.fields[2].value and "Caché" not in str([f.value for f in e.fields])
    assert not any("by-puuid/puuid-ccc" in u for u in lol.fake.calls)  # membre masqué : jamais interrogé


async def test_clash_disabled_and_no_tournaments(lol):
    await _clash_setup(lol)
    await lol.update_config(clash_enabled=False)
    assert (await lol.news_run(CLASH_REG - 6 * 86400))["clash"]["off"] is True
    assert _clash_msgs(lol) == []
    lol.fake.routes.clear()
    lol.fake.add("/lol/clash/v1/tournaments", [])
    await lol.update_config(clash_enabled=True)
    assert (await lol.news_run(NOW))["clash"]["announced"] == 0


async def test_commands_rotation_patch_clash(lol, monkeypatch):
    from discordiabot.modules.lol.cog import LolCog
    from discordiabot.modules.lol import logic as _logic
    monkeypatch.setattr(_logic, "now_ts", lambda: CLASH_REG - 5 * 86400)  # le week-end de test doit rester à venir
    _, cog = _cog(lol)
    await _linked(lol)
    await _chal_games(lol, 3, prefix="EUW1_cm")
    net = _net(lol, notes=200)
    inter, sent = _slash_inter()
    await LolCog.rotation.callback(cog, inter)
    assert "Riot" in sent["content"] or "disponible" in sent["content"]  # rien de connu, Riot muet
    lol.fake.add("/lol/platform/v3/champion-rotations", FREE)
    lol.riot.cache.clear()
    inter, sent = _slash_inter()
    await LolCog.rotation.callback(cog, inter)
    assert sent["embed"].title == "🆓 Champions gratuits de la semaine" and sent["ephemeral"] is False
    assert any("Joués par la communauté" in f.name for f in sent["embed"].fields)
    await lol.update_config(patch_version="16.22.1")
    inter, sent = _slash_inter()
    await LolCog.patch.callback(cog, inter)
    assert sent["embed"].title == "🛠️ Patch 16.23" and any("Vos champions" in f.name for f in sent["embed"].fields)
    await _clash_setup(lol)
    inter, sent = _slash_inter()
    await LolCog.clash.callback(cog, inter)
    assert sent["embed"].title.startswith("🏆 Prochain Clash") and sent["view"] is not None
    assert any(getattr(getattr(c, "item", c), "label", "") == "Je cherche une équipe" for c in sent["view"].children)


async def test_clash_lft_creates_duo_request_in_discussion_channel(lol):
    await _clash_setup(lol)
    await lol.news_run(CLASH_REG - 6 * 86400)
    w = (await lol.clash_weekends(CLASH_REG - 6 * 86400))[0]
    msgs = []

    async def send(content=None, **kw):
        msgs.append(content)
        return SimpleNamespace(id=5, channel=SimpleNamespace(id=9), jump_url="https://discord.test/m")
    lol._channel = lambda cid: _aret(SimpleNamespace(send=send))
    url = await lol.clash_lft(111, w["id"], "MIDDLE")
    assert url == "https://discord.test/m" and "cherche une équipe pour le **Clash**" in msgs[0]
    row = await lol.core.db.fetchone("SELECT * FROM lol_duo_requests")
    assert row["queue"] == "clash" and row["message_id"] == "5"
    from discordiabot.modules.lol.news import NewsError
    with pytest.raises(NewsError):
        await lol.clash_lft(999, w["id"], "MIDDLE")  # pas de compte lié
    from discordiabot.modules.lol.views import ClashLftButton
    assert ClashLftButton(w["id"]).item.custom_id == f"rbot:lolclash:lft:{w['id']}"


async def test_publish_now_does_not_consume_antidoublon(lol):
    await lol.update_config(news_channel="1500000000000014865")
    await _clash_setup(lol)
    lol.fake.add("/lol/platform/v3/champion-rotations", FREE)
    assert "Rotation" in await lol.publish_now("rotation", TUE)
    assert not await lol.news_seen("rotation:2026-W49")
    assert "Patch" in await lol.publish_now("patch", TUE)
    assert "Clash" in await lol.publish_now("clash", CLASH_REG - 86400 * 6)
    assert len(lol.channel_out.sent) == 3
    from discordiabot.modules.lol.news import NewsError
    with pytest.raises(NewsError):
        await lol.publish_now("autre")
    data = await lol.news_dashboard(TUE)
    assert data["rotation"]["published"] is False and "mardi" in data["rotation"]["next"]
    assert data["channel"] == "1500000000000014865" and data["clash"]["name"] == "Clash Bandle City"


def test_news_pages_and_dashboard_tab(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        for path in ("rotation", "patch", "clash"):
            r = c.get(f"/public/lol/{path}")
            assert r.status_code == 200 and "{{" not in r.text and 'aria-current="page"' in r.text
            assert f"/public/lol/{path}" in c.get("/public/lol").text
        assert "Pas encore de rotation" in c.get("/public/lol/rotation").text
        assert "Aucun patch suivi" in c.get("/public/lol/patch").text
        assert "Aucun tournoi à venir" in c.get("/public/lol/clash").text
        mod = c.core.modules["lol"]
        mod.dd = FakeDD()

        async def seed():
            db = mod.core.db
            await db.execute("INSERT INTO lol_rotation_weeks(week, start_ts, regular, newbies, level, published_at, "
                             "fetched_at) VALUES ('2026-W49', 1, '[103,64]', '[103]', 10, 1, 1)")
            await db.execute("INSERT INTO lol_rotation_weeks(week, start_ts, regular, newbies, level, published_at, "
                             "fetched_at) VALUES ('2026-W48', 0, '[64]', '[]', 10, 1, 1)")
            summary = news.build_summary("16.22.1", "16.23.1", news.snapshot_champions(CHAMP_OLD),
                                         news.snapshot_champions(_champ_new(True)), news.snapshot_items(ITEMS_OLD),
                                         news.snapshot_items(_items_new()))
            await mod._store_patch("16.23.1", news.PATCH_LIST_URL, summary, 1)
            far = logic.now_ts() + 5 * 86400
            await db.execute("INSERT INTO lol_clash_weekends(key, name, days, reg_ts, start_ts, last_ts, updated_at) "
                             "VALUES ('k-1', 'Clash Demacia', ?, ?, ?, ?, 1)",
                             (json.dumps([{"n": 1, "reg_ts": far - 3600, "start_ts": far}]), far - 3600, far, far))
        c.portal.call(seed)
        r = c.get("/public/lol/rotation")
        assert "Champions gratuits" in r.text and "Ahri" in r.text and "Lee Sin" in r.text and "Historique" in r.text
        r = c.get("/public/lol/patch")
        assert "Patch 16.23" in r.text and "Zed" in r.text and "Coiffe de Rabadon" in r.text
        r = c.get("/public/lol/clash")
        assert "Clash Demacia" in r.text
        dash = c.get("/modules/lol")
        assert dash.status_code == 200 and 'id="actus"' in dash.text and "Publier maintenant" in dash.text
        assert 'name="news_channel"' in dash.text
        r = c.post("/modules/lol/tracking", data={"news_form": "1", "news_channel": "123", "rotation_hour": "9",
                   "rotation_enabled": "on"}, follow_redirects=True)
        assert "Suivi et annonces enregistrés" in r.text
        cfg = c.portal.call(mod.get_config)
        assert cfg["news_channel"] == "123" and cfg["rotation_hour"] == 9 and cfg["patch_enabled"] is False
        assert "Salon invalide" in c.post("/modules/lol/tracking", data={"news_form": "1", "news_channel": "abc"},
                                          follow_redirects=True).text
        assert "pas connecté" in c.post("/modules/lol/news/publish/rotation", follow_redirects=True).text
        assert "inconnu" in c.post("/modules/lol/news/publish/zzz", follow_redirects=True).text


# --- améliorations : infobulles d'accueil/fiche, intervalle en secondes, préchargement, membres masqués ---------
def test_home_and_player_champion_tips(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_multi(c)
    with client_factory(["lol"]) as c:
        for url in ("/public/lol", "/public/lol/joueur/exampleplayer-euw"):
            t = c.get(url).text
            assert 'data-tip="c103"' in t and 'id="hx-tipbank"' in t and 'id="hx-tip"' in t, url
            assert 'data-k="c103"' in t and "Ahri" in t
            assert "puuid" not in t.lower()
        # pages sans infobulle de champion : aucune banque inutile
        assert 'id="hx-tipbank"' not in c.get("/public/lol/ligue").text


def test_member_interval_seconds_and_legacy_minutes():
    assert LolModule.default_config["member_interval_seconds"] == 30
    w = LolModule.wanted_seconds
    assert w({"member_interval_seconds": 30}) == 30
    assert w({"member_interval_seconds": 1}) == 10 and w({"member_interval_seconds": 99999}) == 3600
    assert w({"member_interval_minutes": 2}) == 120  # ancienne clé seule
    assert w({}) == 30


async def test_interval_30s_budget_and_legacy(lol):
    await lol.set_config({"member_interval_seconds": 30})
    for i in range(3):
        await lol.repo.upsert(1000 + i, puuid=f"p{i}", game_name=f"J{i}", tag_line="EUW", platform="euw1",
                              linked_at=NOW, notify=1)
    assert await lol.effective_interval() == 0.5  # 3 comptes : 30 s tenues (3 × 1,6 / 0,5 min = 9,6 req/min < 25)
    for i in range(3, 30):
        await lol.repo.upsert(1000 + i, puuid=f"p{i}", game_name=f"J{i}", tag_line="EUW", platform="euw1",
                              linked_at=NOW, notify=1)
    n, interval = 30, await lol.effective_interval()
    assert interval > 0.5 and n * 1.6 / interval <= 25.01  # relevé tout seul pour rester sous le budget
    # 25 req/min de suivi = 50 par 2 min < 100 (réserve de 30 gardée pour les commandes dans le limiteur)
    assert 25 * 2 <= 100 - lol.riot.limiter.background_reserve
    # rétrocompatibilité : ancienne clé en minutes seule
    await lol.set_config({"member_interval_minutes": 2})
    assert (await lol.get_config())["member_interval_seconds"] == 120
    await lol.set_config({"member_interval_minutes": 2, "member_interval_seconds": 45})
    assert (await lol.get_config())["member_interval_seconds"] == 45


async def test_tick_skips_when_window_nearly_full(lol):
    await _linked(lol)
    await lol.set_config({"member_interval_seconds": 30})
    calls = len(lol.fake.calls)
    lim = lol.riot.limiter
    now = lim.clock()
    lim.stamps.extend([now - 1.0] * 100)  # grande fenêtre pleine : rien ne part en arrière-plan
    assert await lol.tick(NOW + 1000) == 0
    assert len(lol.fake.calls) == calls


def test_web_interval_seconds_setting(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        r = c.post("/modules/lol/tracking", data={"member_interval_seconds": "45"},
                   follow_redirects=True)
        assert r.status_code == 200 and 'name="member_interval_seconds"' in r.text
        assert asyncio.run(_cfg(c, mod))["member_interval_seconds"] == 45
        c.post("/modules/lol/tracking", data={"member_interval_seconds": "2"})
        assert asyncio.run(_cfg(c, mod))["member_interval_seconds"] == 10
        c.post("/modules/lol/settings", data={"platform": "euw1"})
        c.post("/modules/lol/tracking", data={"recaps_enabled": "on"})
        assert asyncio.run(_cfg(c, mod))["member_interval_seconds"] == 10  # champ absent : valeur gardée


async def test_bulk_preload_once_per_version(tmp_path):
    class Http(_FakeImgHttp):
        async def get(self, url, headers):
            self.urls.append(url)
            if "Tiny" in url:
                return 200, {"Content-Type": "image/png"}, b"\x89PNG\r\n\x1a\n"  # < 200 octets : rejeté
            return await super().get(url, headers)

    http = Http()
    dd = SimpleNamespace(directory=tmp_path, version="16.23.1", http=http,
                         champions={"103": {"id": "Ahri"}, "1": {"id": "Lux"}})
    cache = lol_assets.ImageCache(dd)
    cache.bulk_delay = 0
    keys = lol_assets.champion_art_keys(dd)
    assert {k for k, _ in keys} == {"champion", "splash", "loading"} and len(keys) == 6
    assert cache.schedule_bulk(keys) is True and cache.running  # rendu immédiatement : non bloquant
    assert cache.schedule_bulk(keys) is False  # déjà en cours
    await cache.bulk_task
    for kind, ext in (("champion", "png"), ("splash", "jpg"), ("loading", "jpg")):
        for n in ("Ahri", "Lux"):
            assert (tmp_path / "img" / kind / f"{n}.{ext}").is_file()
    assert not list((tmp_path / "img").rglob("*.part")) and not cache.running
    assert cache.bulk_done_for("16.23.1") and not cache.bulk_done_for("16.24.1")
    n_calls = len(http.urls)
    assert cache.schedule_bulk(keys) is False and len(http.urls) == n_calls  # une fois par version
    # nouvelle version : repasse (fichiers présents ignorés), une image trop petite échoue sans marqueur
    dd2 = SimpleNamespace(directory=tmp_path, version="16.24.1", http=http, champions={"9": {"id": "Tiny"}})
    c2 = lol_assets.ImageCache(dd2)
    c2.bulk_delay = 0
    assert c2.schedule_bulk(lol_assets.champion_art_keys(dd2)) is True
    await c2.bulk_task
    assert c2.errors == 3 and not (tmp_path / "img" / "splash" / "Tiny.jpg").exists()
    assert not c2.bulk_done_for("16.24.1")  # échec : à retenter plus tard
    # sans version ni client HTTP : rien
    assert lol_assets.ImageCache(SimpleNamespace(directory=tmp_path, version="", http=http)).schedule_bulk(keys) is False


async def test_module_preload_images_starts_bulk(lol, tmp_path):
    http = _FakeImgHttp()

    class DD(FakeDD):
        directory, version = tmp_path / "ddl", "16.23.1"
        champions = {"103": {"id": "Ahri"}}

        def __init__(self):
            self.http = http

        async def refresh(self):
            return True
    lol.dd = DD()
    lol.images = lol_assets.ImageCache(lol.dd)
    lol.images.bulk_delay = 0
    await lol.preload_images()
    assert lol.images.bulk_task is not None
    await lol.images.wait()
    await lol.images.bulk_task
    assert (tmp_path / "ddl" / "img" / "splash" / "Ahri.jpg").is_file()
    assert (tmp_path / "ddl" / "img" / "loading" / "Ahri.jpg").is_file()


def test_web_hidden_members_listing_and_unhide(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_multi(c)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        assert "Aucun membre masqué" in c.get("/modules/lol").text

        async def hide():
            await mod.toggle_private(111)  # membre entier
            await mod.toggle_private(111, PUUID_C)  # un compte
        c.portal.call(hide)
        page = c.get("/modules/lol").text
        assert "Membres masqués du site public" in page and "Membre entier" in page and "Démasquer le membre" in page
        assert "Démasquer Smurfplayer#EUW" in page and "/modules/lol/member/111/unhide" in page
        assert c.get("/public/lol/joueur/exampleplayer-euw").status_code == 404
        r = c.post("/modules/lol/member/111/unhide", follow_redirects=True)
        assert "de nouveau visible" in r.text and "Démasquer le membre" not in r.text
        assert "Démasquer Smurfplayer#EUW" in r.text  # le compte reste masqué jusqu'à action explicite
        assert "pas masqué" in c.post("/modules/lol/member/111/unhide", follow_redirects=True).text  # pas une bascule
        assert "introuvable" in c.post("/modules/lol/member/999/unhide", follow_redirects=True).text
        assert c.get("/public/lol/joueur/exampleplayer-euw").status_code == 200
        c.post(f"/modules/lol/account/{PUUID_C}/hide")
        assert "Aucun membre masqué" in c.get("/modules/lol").text


def test_lane_nominal():
    from discordiabot.modules.lol import lane
    r = lane.lane_stats(_lane_tl(), _lane_players(), PUUID_A, 1800)
    assert (r["cs10"], r["cs15"], r["gold10"], r["xp15"]) == (90, 135, 3500, 6750)
    assert (r["cs_diff10"], r["cs_diff15"], r["gold_diff15"], r["xp_diff10"]) == (20, 30, 750, 500)
    assert r["opp_champion"] == "Zed" and r["role"] == "MIDDLE"
    assert r["first_blood_got"] is True and r["first_blood_lost"] is False
    assert (r["deaths10"], r["deaths15"]) == (1, 2)
    assert r["first_tower_got"] is True and r["first_tower_t"] == 800


def test_lane_unknown_role_no_diff():
    from discordiabot.modules.lol import lane
    for role in ("", "Invalid"):
        r = lane.lane_stats(_lane_tl(), _lane_players(me_role=role), PUUID_A, 1800)
        assert r["cs15"] == 135 and r["gold_diff15"] is None and r["cs_diff10"] is None and r["opp_champion"] is None
    r = lane.lane_stats(_lane_tl(), _lane_players(opp_role="TOP"), PUUID_A, 1800)  # adversaire non apparié
    assert r["cs10"] == 90 and r["cs_diff10"] is None
    assert lane.lane_stats(_lane_tl(), _lane_players(), "inconnu", 1800)["cs10"] is None


@pytest.mark.parametrize("tl", [None, {}, {"v": 1, "f": [], "e": []}, {"f": "x", "e": [1, None]}])
def test_lane_empty_timeline(tl):
    from discordiabot.modules.lol import lane
    r = lane.lane_stats(tl, _lane_players(), PUUID_A, 1800)
    assert r["has_timeline"] is False and not lane.usable(r)
    assert all(r[k] is None for k in lane.STATS) and r["first_blood_got"] is None and r["first_tower_got"] is None


def test_lane_short_game_and_remake():
    from discordiabot.modules.lol import lane
    r = lane.lane_stats(_lane_tl(13), _lane_players(), PUUID_A, 12 * 60 + 30)  # 12 min 30 : repère 10 seulement
    assert r["cs10"] == 90 and r["cs15"] is None and r["gold_diff15"] is None and r["deaths15"] is None and r["deaths10"] == 1
    # dernière image = fin de partie (14 min 30) : ne compte pas comme la minute 15
    assert lane.lane_stats(_lane_tl(16), _lane_players(), PUUID_A, 14 * 60 + 30)["cs15"] is None
    m = match(players=_lane_players(), duration=200)
    m["info"]["participants"][0]["gameEndedInEarlySurrender"] = True
    row = lane.lane_row(m, _lane_tl(), PUUID_A)
    assert row["remake"] is True and not lane.usable(row) and row["cs10"] is None


def test_lane_aggregate():
    from discordiabot.modules.lol import lane
    good = lane.lane_row(match(players=_lane_players()), _lane_tl(), PUUID_A)
    bad = dict(good, gold_diff15=-200, cs_diff15=-5, cs10=70, first_blood_got=False, first_blood_lost=True)
    empty = lane.lane_row(match(mid="EUW1_7000000002", players=_lane_players()), None, PUUID_A)
    agg = lane.aggregate([good, bad, empty])
    assert (agg["games"], agg["analyzed"]) == (3, 2)
    assert agg["avg"]["cs10"] == 80.0 and agg["median"]["cs10"] == 80.0 and agg["avg"]["gold_diff15"] == 275.0
    assert agg["gold_lead15_pct"] == 50 and agg["first_blood_pct"] == 50 and agg["first_tower_pct"] == 100
    none = lane.aggregate([])
    assert none["games"] == 0 and none["avg"]["cs10"] is None and none["gold_lead15_pct"] is None
    json.dumps([good, agg])  # sérialisable


async def test_lane_rows_cache_only_and_privacy(lol):
    await _linked(lol)
    m = match(mid="EUW1_lane1", players=_lane_players())
    await lol.repo.save_match("EUW1_lane1", m, logic.match_end_ts(m["info"]), NOW)
    await lol.repo.mark_seen(111, ["EUW1_lane1"], NOW, PUUID_A)
    m2 = match(mid="EUW1_lane2", end_offset=1200, players=_lane_players())
    await lol.repo.save_match("EUW1_lane2", m2, logic.match_end_ts(m2["info"]), NOW)
    await lol.repo.mark_seen(111, ["EUW1_lane2"], NOW, PUUID_A)
    await lol.repo.save_timeline("EUW1_lane1", _lane_tl(), NOW)
    calls = len(lol.fake.calls)
    rows = await lol.repo.lane_rows(PUUID_A, 10)
    assert [r["match_id"] for r in rows] == ["EUW1_lane1", "EUW1_lane2"]
    assert rows[0]["cs15"] == 135 and rows[1]["cs15"] is None
    assert len(await lol.repo.lane_rows(PUUID_A, 1)) == 1
    assert len(lol.fake.calls) == calls  # aucun appel Riot
    assert await lol.repo.lane_rows("inconnu") == []
    await lol.repo.set_hidden(111, True)
    assert await lol.repo.lane_rows(PUUID_A) == []
    await lol.repo.set_hidden(111, False)
    await lol.repo.update_account(PUUID_A, hidden=1)
    assert await lol.repo.lane_rows(PUUID_A) == []


async def test_rotation_backfill_hors_fenetre(lol):
    """Hors fenêtre de publication, la rotation de la semaine est quand même enregistrée (sans annonce) pour le site."""
    await _clash_setup(lol)
    lol.fake.add("/lol/platform/v3/champion-rotations", FREE)
    lol.riot.cache.clear()
    lol.channel_out.sent.clear()
    t = _paris(2026, 12, 9, 11, 0)  # mercredi, fenêtre de 24 h passée
    assert (await lol.news_run(t))["rotation"] == "not-due"
    hist = await lol.rotation_history(1)
    assert hist and hist[0]["regular"] and hist[0]["published_at"] is None
    assert not [e for e in lol.channel_out.sent if "gratuit" in (e.title or "").lower()]


def test_parse_rotation_nouveau_format_riot():
    from discordiabot.modules.lol import news
    r = news.parse_rotation({"sr": [1, 2, "3"], "newplayer": [4], "maxNewPlayerLevel": 10})
    assert r == {"regular": [1, 2, 3], "newbies": [4], "level": 10}
    assert news.parse_rotation({"sr": []}) is None


def test_profile_nominal():
    from discordiabot.modules.lol import profile
    games, _ = _prof_games()
    r = profile.build_profile(games, requested=10)
    assert r["insufficient"] is False and r["games"] == 8 and r["lane_games"] == 4
    rad = r["radar"]
    assert rad["base"] == "opponents" and rad["games"] == 8 and rad["matched_games"] == 8 and rad["lane_games"] == 4
    assert [a["key"] for a in rad["axes"]] == [k for k, _l in profile.AXES]
    sc = {a["key"]: a["score"] for a in rad["axes"]}
    assert all(v is None or 0 <= v <= 100 for v in sc.values()) and sc["combat"] > 50 and sc["farm"] > 50
    assert "gold_diff15" in next(a for a in rad["axes"] if a["key"] == "aggression")["used"]
    assert r["weak"]["advice"] and r["weak"]["key"] in sc and r["strong"]["score"] >= r["weak"]["score"]
    b = r["banner"]
    assert (b["games"], b["wins"], b["losses"]) == (8, 5, 3) and b["role"]["role"] == "MIDDLE"
    assert b["champions"][0]["champion"] == "Ahri" and b["champions"][0]["games"] == 4 and len(b["champions"]) == 3
    assert r["community"] is None and r["style"]["name"]
    json.dumps(r)


def test_profile_insufficient():
    from discordiabot.modules.lol import profile
    games, _ = _prof_games(4)
    r = profile.build_profile(games, requested=10)
    assert r["insufficient"] is True and r["radar"] is None and r["weak"] is None and r["style"] is None
    assert r["banner"]["games"] == 4 and r["min_games"] == profile.MIN_GAMES
    assert profile.build_profile([], requested=10)["banner"]["winrate"] is None


def test_profile_partial_data_without_timelines():
    from discordiabot.modules.lol import profile
    games, _ = _prof_games(with_tl=False)
    rad = profile.build_profile(games, requested=10)["radar"]
    assert rad["lane_games"] == 0
    axes = {a["key"]: a for a in rad["axes"]}
    assert axes["farm"]["used"] == ["cs_min"] and axes["farm"]["score"] is not None  # renormalisé sans cs@10/15
    assert "gold_diff15" not in axes["aggression"]["used"] and "deaths15" not in axes["survival"]["used"]
    games[0]["me"] = {k: None for k in games[0]["me"]}  # données absentes : jamais d'erreur ni de zéro inventé
    profile.build_profile(games, requested=10)


def test_profile_caps_and_scores():
    from discordiabot.modules.lol import profile
    assert profile.sub_score(1000, 10, "hi") == 100 and profile.sub_score(10, 10, "hi") == 50
    assert profile.sub_score(0, 0, "hi") == 50 and profile.sub_score(1, 0, "hi") == 100
    assert profile.sub_score(0, 5, "lo") == 100 and profile.sub_score(10, 5, "lo") == 25
    assert profile.sub_score(9999, 0, "diff") == 100 and profile.sub_score(-9999, 0, "diff") == 0
    games, _ = _prof_games()
    for a in profile.build_profile(games, requested=10)["radar"]["axes"]:
        assert a["score"] is None or 0 <= a["score"] <= 100


def test_profile_style_rules():
    from discordiabot.modules.lol import profile

    def g(diff, win):
        return {"me": {"gold_diff15": diff}, "win": win}
    axes = [{"key": k, "label": l, "score": 50, "gap": 0, "used": []} for k, l in profile.AXES]
    assert profile.pick_style([g(100, True)] * 3 + [g(-100, False)], axes)["name"] == "Départ en force"
    assert profile.pick_style([g(-100, True), g(-100, True), g(-100, False), g(100, True)], axes)["name"] == "Finisseur"
    assert profile.pick_style([g(None, True)] * 5, axes)["name"] == "Polyvalent"
    for key, name in (("aggression", "Fer de lance"), ("vision", "Gardien de la carte"), ("consistency", "Régulier")):
        hi = [dict(a, score=80) if a["key"] == key else a for a in axes]
        assert profile.pick_style([g(None, True)] * 5, hi)["name"] == name


def test_profile_community_reference():
    from discordiabot.modules.lol import profile
    mine, _ = _prof_games()
    weak, _ = _prof_games(strong=False)
    assert profile.community_reference([weak, weak], "MIDDLE") is None  # moins de 3 membres
    assert profile.community_reference([weak, weak, weak[:3]], "MIDDLE") is None  # un membre sans assez de parties
    ref = profile.community_reference([weak, weak, weak], "MIDDLE")
    assert ref["members"] == 3 and ref["role"] == "MIDDLE"
    r = profile.build_profile(mine, requested=10, community=ref)
    assert r["community"]["base"] == "community" and r["community"]["members"] == 3
    assert {a["key"]: a["score"] for a in r["community"]["axes"]}["combat"] > 50


async def test_profile_repo_cache_only_privacy(lol):
    from discordiabot.modules.lol import profile
    await _linked(lol)
    for i, m in enumerate(_prof_matches(6)):
        mid = f"EUW1_p{i}"
        await lol.repo.save_match(mid, m, logic.match_end_ts(m["info"]), NOW)
        await lol.repo.mark_seen(111, [mid], NOW, PUUID_A)
    await lol.repo.save_timeline("EUW1_p0", _lane_tl(), NOW)
    calls = len(lol.fake.calls)
    r = await lol.player_profile(PUUID_A, 10)
    assert r["games"] == 6 and r["lane_games"] == 1 and r["radar"]["base"] == "opponents" and r["community"] is None
    assert r["banner"]["rank"]["text"].startswith("Or") or r["banner"]["rank"]["tier"] == "GOLD"
    assert (await lol.repo.profile(PUUID_A, 99))["requested"] == profile.MAX_N == 30  # plafonné (relevé de 20 à 30)
    assert (await lol.repo.profile(PUUID_A, 3))["insufficient"] is True
    assert await lol.repo.profile("inconnu") is None
    assert len(lol.fake.calls) == calls  # aucune requête Riot
    await lol.repo.set_hidden(111, True)
    assert await lol.repo.profile(PUUID_A) is None
    await lol.repo.set_hidden(111, False)
    await lol.repo.update_account(PUUID_A, hidden=1)
    assert await lol.repo.profile(PUUID_A) is None
