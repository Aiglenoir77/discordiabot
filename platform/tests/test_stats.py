"""Tests du module stats (sans connexion Discord)."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import discordiabot.modules.stats as stats_module
from discordiabot.modules.stats import logic, svg
from discordiabot.modules.stats.cog import StatsCog

GUILD = 800000000000002000
UTC = timezone.utc
NS = "{http://www.w3.org/2000/svg}"


# --- objets factices --------------------------------------------------------------------------------
def _member(uid, bot=False, name=None):
    return SimpleNamespace(id=uid, bot=bot, display_name=name or f"m{uid}",
                           display_avatar=SimpleNamespace(with_size=lambda s: SimpleNamespace(url=f"https://cdn/{uid}.png")))


def _message(uid=1, channel_id=10, bot=False, guild_id=GUILD, when=None, parent_id=None, webhook_id=None):
    return SimpleNamespace(
        id=1, guild=SimpleNamespace(id=guild_id), author=_member(uid, bot),
        channel=SimpleNamespace(id=channel_id, parent_id=parent_id), webhook_id=webhook_id,
        created_at=when or datetime.now(UTC),
    )


class FakeChannel:
    def __init__(self, cid, name, category=None):
        self.id = cid
        self.name = name
        self.category = category
        self.edit = AsyncMock(side_effect=self._edit)
        self.delete = AsyncMock()

    async def _edit(self, name=None, reason=None):
        self.name = name


def _guild(members=None, channels=None, voice=None, afk=None):
    members = members if members is not None else [_member(1), _member(2), _member(3, bot=True)]
    chans = {c.id: c for c in (channels or [])}
    return SimpleNamespace(
        id=GUILD, members=members, member_count=len(members), premium_subscription_count=2,
        channels=list(chans.values()), roles=[], voice_channels=voice or [], stage_channels=[], afk_channel=afk,
        get_channel=lambda cid: chans.get(cid), get_member=lambda uid: None,
    )


async def _enable(core):
    await core.db.set_module_enabled("stats", True)


# --- logique pure -----------------------------------------------------------------------------------------
def test_series_by_day_fills_gaps():
    s = logic.series_by_day({"2026-11-02": 5, "2026-11-04": 3}, date(2026, 11, 1), date(2026, 11, 5))
    assert s == [("2026-11-01", 0), ("2026-11-02", 5), ("2026-11-03", 0), ("2026-11-04", 3), ("2026-11-05", 0)]
    p = logic.series_by_day({"2026-10-30": 10, "2026-11-03": 12}, date(2026, 11, 1), date(2026, 11, 4),
                            fill="previous")
    assert [v for _, v in p] == [10, 10, 12, 12]
    p = logic.series_by_day({"2026-11-03": 12}, date(2026, 11, 1), date(2026, 11, 4), fill="previous")
    assert [v for _, v in p] == [None, None, 12, 12]


def test_heatmap_and_top():
    # 2026-11-30 est un lundi, 2026-12-06 un dimanche
    g = logic.heatmap([("2026-11-30", 9, 4), ("2026-11-30", 9, 1), ("2026-12-06", 23, 2), ("bad", 1, 1)])
    assert len(g) == 7 and all(len(r) == 24 for r in g)
    assert g[0][9] == 5 and g[6][23] == 2 and sum(map(sum, g)) == 7
    assert logic.top_n({"a": 1, "b": 5, "c": 0, "d": 5}, 2) == [("b", 5), ("d", 5)]


def test_local_day_paris():
    # 23h30 UTC le 30/11 = 00h30 le 01/12 à Paris
    tz = logic.as_tz("Europe/Paris")
    assert logic.local_day(datetime(2026, 11, 30, 23, 30, tzinfo=UTC), tz) == "2026-12-01"
    assert logic.parse_period("90") == 90 and logic.parse_period("12") == 30 and logic.parse_period(None) == 30


def test_render_counter_name():
    vals = {"members": 1234, "humans": 1200, "bots": 34, "online": None, "boosts": 2}
    assert logic.render_counter_name("👥 Membres : {members}", vals) == "👥 Membres : 1 234"
    assert logic.render_counter_name("{online} en ligne · {foo}", vals) == "? en ligne · {foo}"
    assert logic.render_counter_name("", vals).startswith("👥 Membres")
    assert len(logic.render_counter_name("x" * 150, vals)) == 100
    assert logic.validate_template("{nope}")[1] and logic.validate_template("")[1]
    assert logic.validate_template("Bots : {bots}") == ("Bots : {bots}", None)


def test_counter_should_rename():
    now = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    assert not logic.counter_should_rename("A", "A", None, now)
    assert logic.counter_should_rename("A", "B", None, now)
    assert not logic.counter_should_rename("A", "B", now - timedelta(minutes=9), now)
    assert logic.counter_should_rename("A", "B", now - timedelta(minutes=10), now)
    # un intervalle configuré sous 10 min est relevé à 10 min
    assert not logic.counter_should_rename("A", "B", now - timedelta(minutes=5), now, 1)
    assert not logic.counter_should_rename("A", "B", now - timedelta(minutes=20), now, 30)


def test_csv():
    out = logic.build_csv([{"date": "2026-11-30", "membres": 16, "messages": 3, "en_ligne": None}])
    assert out.startswith("﻿date;membres")
    assert "2026-11-30;16;;;3;;;" in out


# --- SVG ------------------------------------------------------------------------------------------------
def _parse(s):
    root = ET.fromstring(s)
    assert root.tag == NS + "svg" and root.get("viewBox")
    return root


def test_svg_charts_valid():
    pts = [("2026-11-01", 3), ("2026-11-02", None), ("2026-11-03", 7)]
    line = _parse(svg.svg_line_chart(pts, "Membres", unit="membres"))
    titles = [t.text for t in line.iter(NS + "title")]
    assert "03/11 : 7 membres" in titles
    bars = _parse(svg.svg_bar_chart([(f"2026-11-{i:02d}", i) for i in range(1, 31)], "Messages"))
    assert len(list(bars.iter(NS + "rect"))) == 30
    heat = _parse(svg.svg_heatmap(logic.heatmap([("2026-11-30", 9, 4)]), "Carte"))
    assert len(list(heat.iter(NS + "rect"))) == 168
    assert any("Lun 09 h–10 h : 4" in (t.text or "") for t in heat.iter(NS + "title"))
    _parse(svg.svg_line_chart([], "Vide"))
    _parse(svg.svg_bar_chart([("2026-11-01", 0)], "Zéros"))
    _parse(svg.svg_heatmap([[0] * 24] * 7, "Vide"))
    _parse(svg.svg_hbar_chart([], "Vide"))


def test_svg_escaping():
    evil = '<script>alert("x")</script> & \'co\''
    s = svg.svg_hbar_chart([{"label": evil, "value": 3, "image": 'https://cdn/a.png?x=1&y="2"'}], evil)
    root = _parse(s)
    assert "<script>" not in s
    assert root.find(NS + "title").text == evil
    assert root.find(NS + "image").get("href") == 'https://cdn/a.png?x=1&y="2"'
    _parse(svg.svg_bar_chart([(evil, 1)], evil, unit=evil, day_labels=False))


# --- collecte (fixture core) ----------------------------------------------------------------------------------
async def test_message_buffer_flush(core):
    module = core.modules["stats"]
    assert not await module.handle_message(_message())  # module inactif
    await _enable(core)
    when = datetime(2026, 11, 30, 8, 15, tzinfo=UTC)  # 09h15 à Paris
    assert await module.handle_message(_message(1, 10, when=when))
    assert await module.handle_message(_message(1, 10, when=when))
    assert await module.handle_message(_message(2, 99, when=when, parent_id=10))  # fil -> salon parent
    assert not await module.handle_message(_message(3, bot=True))
    assert not await module.handle_message(_message(4, webhook_id=5))
    assert not await module.handle_message(_message(5, guild_id=1))
    assert module.pending_messages == 3
    assert await core.db.fetchall("SELECT * FROM stats_messages_daily") == []
    assert await module.flush() == 3
    assert module.pending_messages == 0
    rows = await core.db.fetchall("SELECT * FROM stats_messages_daily ORDER BY user_id")
    assert [(r["channel_id"], r["user_id"], r["count"]) for r in rows] == [("10", "1", 2), ("10", "2", 1)]
    assert rows[0]["date"] == "2026-11-30"
    # deuxième vidage : cumul
    module.record_message(10, 1, when)
    await module.flush()
    assert (await core.db.fetchone("SELECT count FROM stats_messages_daily WHERE user_id='1'"))["count"] == 3
    hourly = await core.db.fetchone("SELECT * FROM stats_messages_hourly")
    assert hourly["hour"] == 9 and hourly["count"] == 4
    assert await module.flush() == 0


async def test_flush_keeps_buffer_on_error(core):
    module = core.modules["stats"]
    module.record_message(10, 1)
    original = module.repo.__class__.add_messages
    module.repo.__class__.add_messages = AsyncMock(side_effect=RuntimeError("disque plein"))
    try:
        with pytest.raises(RuntimeError):
            await module.flush()
        assert module.pending_messages == 1
    finally:
        module.repo.__class__.add_messages = original
    assert await module.flush() == 1


async def test_voice_and_members(core):
    module = core.modules["stats"]
    afk = SimpleNamespace(id=99, members=[_member(1)])
    v1 = SimpleNamespace(id=50, members=[_member(1), _member(2), _member(3, bot=True)])
    guild = _guild(voice=[afk, v1], afk=afk)
    assert await module.voice_tick(guild) == 0  # inactif
    await _enable(core)
    now = datetime(2026, 11, 30, 12, tzinfo=UTC)
    assert await module.voice_tick(guild, now) == 2
    await module.voice_tick(guild, now)
    rows = await core.db.fetchall("SELECT * FROM stats_voice_daily ORDER BY user_id")
    assert [(r["channel_id"], r["user_id"], r["minutes"]) for r in rows] == [("50", "1", 2), ("50", "2", 2)]

    member = SimpleNamespace(id=7, bot=False, guild=SimpleNamespace(id=GUILD, member_count=17))
    assert await module.member_event(member, "join", now)
    assert await module.member_event(member, "leave", now)
    assert await module.member_event(member, "join", now)
    assert not await module.member_event(SimpleNamespace(id=8, bot=True, guild=member.guild), "join", now)
    row = await core.db.fetchone("SELECT * FROM stats_members_daily")
    assert (row["joins"], row["leaves"], row["total"]) == (2, 1, 17)


async def test_snapshot_and_purge(core):
    module = core.modules["stats"]
    await _enable(core)
    guild = _guild()
    now = datetime(2026, 11, 30, 12, tzinfo=UTC)
    module._online = 5
    await module.hourly_tick(guild, now, fetch_online=False)
    snap = await core.db.fetchone("SELECT * FROM stats_snapshots")
    assert (snap["members"], snap["humans"], snap["bots"], snap["online"], snap["boosts"]) == (3, 2, 1, 5, 2)
    # données anciennes : purgées selon la rétention
    old = (date(2026, 11, 30) - timedelta(days=400)).isoformat()
    keep = (date(2026, 11, 30) - timedelta(days=100)).isoformat()
    for d in (old, keep):
        await core.db.execute("INSERT INTO stats_messages_daily VALUES (?, '1', '1', 1)", (d,))
        await core.db.execute("INSERT INTO stats_voice_daily VALUES (?, '1', '1', 1)", (d,))
        await core.db.execute("INSERT INTO stats_members_daily(date, joins) VALUES (?, 1)", (d,))
    assert await module.purge(date(2026, 11, 30)) == 3
    assert len(await core.db.fetchall("SELECT * FROM stats_messages_daily")) == 1
    await module.update_config(retention_days=30)
    assert await module.purge(date(2026, 11, 30)) == 3
    assert await core.db.fetchall("SELECT * FROM stats_voice_daily") == []
    # la purge quotidienne n'a lieu qu'une fois par jour
    module._last_purge = "2026-11-30"
    await core.db.execute("INSERT INTO stats_messages_daily VALUES (?, '1', '1', 1)", (old,))
    await module.hourly_tick(guild, now, fetch_online=False)
    assert len(await core.db.fetchall("SELECT * FROM stats_messages_daily")) == 1


async def test_period_data(core):
    module = core.modules["stats"]
    today = date(2026, 11, 30)
    for d, n in (("2026-11-28", 4), ("2026-11-30", 6)):
        await core.db.execute("INSERT INTO stats_messages_daily VALUES (?, '10', '1', ?)", (d, n))
    await core.db.execute("INSERT INTO stats_messages_daily VALUES ('2026-11-30', '11', '2', 1)")
    await core.db.execute("INSERT INTO stats_voice_daily VALUES ('2026-11-29', '50', '3', 30)")
    await core.db.execute("INSERT INTO stats_members_daily VALUES ('2026-11-20', 0, 0, 10)")
    await core.db.execute("INSERT INTO stats_members_daily VALUES ('2026-11-29', 3, 1, 12)")
    data = await module.period_data(7, today)
    assert len(data["messages"]) == 7 and data["messages"][-1] == ("2026-11-30", 7)
    assert data["total_messages"] == 11 and data["total_voice"] == 30
    assert data["active_members"] == 3 and data["joins"] == 3 and data["leaves"] == 1
    assert data["members"][0] == ("2026-11-24", 10) and data["members_now"] == 12 and data["members_delta"] == 2
    assert data["top_channels"][0] == ("10", 10)
    assert data["top_members"][0] == ("1", 10)
    assert data["top_voice"] == [("3", 30)]


# --- salons compteurs -----------------------------------------------------------------------------------------
def test_protected_category(monkeypatch):
    monkeypatch.setattr(stats_module, "PROTECTED_CHANNEL_IDS", frozenset({"201"}))
    category = SimpleNamespace(name="Alertes", channels=[SimpleNamespace(id=201), SimpleNamespace(id=203)])
    module = stats_module.StatsModule
    assert module.category_protected(category) and not module.category_protected(None)
    assert not module.category_protected(SimpleNamespace(name="Stats", channels=[SimpleNamespace(id=204)]))
    assert module.channel_protected(SimpleNamespace(id=203, category=category))  # voisin d'un salon protégé
    assert not module.channel_protected(SimpleNamespace(id=204, category=None))


async def test_counters_tick(core, monkeypatch):
    monkeypatch.setattr(stats_module, "PROTECTED_CHANNEL_IDS", frozenset({"201"}))
    module = core.modules["stats"]
    await _enable(core)
    counter = FakeChannel(200, "ancien nom")
    protected = FakeChannel(201, "alertes")
    guild = _guild(channels=[counter, protected])
    c1 = await module.repo.add_counter("200", "👥 Membres : {members}", created=False)
    c2 = await module.repo.add_counter("201", "{members}", created=False)
    c3 = await module.repo.add_counter("202", "{members}", created=False)  # salon disparu
    now = datetime(2026, 11, 30, 12, tzinfo=UTC)

    assert await module.counters_tick(guild, now) == 1
    assert counter.name == "👥 Membres : 3"
    protected.edit.assert_not_awaited()
    assert "protégé" in (await module.repo.counter(c2))["last_error"]
    assert "introuvable" in (await module.repo.counter(c3))["last_error"]

    # valeur inchangée : pas de renommage même après l'intervalle
    assert await module.counters_tick(guild, now + timedelta(minutes=30)) == 0
    assert counter.edit.await_count == 1
    # valeur changée mais trop tôt : attente
    guild.members.append(_member(4))
    guild.member_count = 4
    assert await module.counters_tick(guild, now + timedelta(minutes=5)) == 0
    assert await module.counters_tick(guild, now + timedelta(minutes=10)) == 1
    assert counter.name == "👥 Membres : 4"
    row = await module.repo.counter(c1)
    assert row["last_name"] == "👥 Membres : 4" and row["last_error"] == ""

    # erreur Discord : enregistrée, la boucle ne lève pas
    guild.member_count = 5
    counter.edit.side_effect = discord.Forbidden(MagicMock(status=403), "non")
    assert await module.counters_tick(guild, now + timedelta(minutes=30)) == 0
    assert "Gérer les salons" in (await module.repo.counter(c1))["last_error"]


async def test_delete_counter_channel_only_if_created(core):
    module = core.modules["stats"]
    existing = await module.repo.add_counter("300", "{members}", created=False)
    ok, text = await module.delete_counter_channel(existing)
    assert not ok and "pas été créé" in text
    created = await module.repo.add_counter("301", "{members}", created=True)
    ok, text = await module.delete_counter_channel(created)
    assert not ok and "hors ligne" in text
    assert await module.repo.counter(created)


# --- /stats --------------------------------------------------------------------------------------------------
def _interaction():
    response = SimpleNamespace(send_message=AsyncMock(), is_done=MagicMock(return_value=False))
    return SimpleNamespace(guild=SimpleNamespace(id=GUILD), user=_member(1), response=response)


async def test_stats_command(core):
    module = core.modules["stats"]
    cog = StatsCog(module)
    inter = _interaction()
    await cog.stats.callback(cog, inter)
    assert "désactivé" in inter.response.send_message.await_args.args[0]

    await _enable(core)
    today = module.today().isoformat()
    await core.db.execute("INSERT INTO stats_messages_daily VALUES (?, '10', '1', 5)", (today,))
    await core.db.execute("INSERT INTO stats_voice_daily VALUES (?, '50', '2', 125)", (today,))
    await core.db.execute("INSERT INTO stats_members_daily VALUES (?, 2, 1, 16)", (today,))
    module.record_message(11, 3)  # encore dans le tampon : doit être compté
    inter = _interaction()
    await cog.stats.callback(cog, inter)
    embed = inter.response.send_message.await_args.kwargs["embed"]
    fields = {f.name: f.value for f in embed.fields}
    assert fields["💬 Messages"] == "6"
    assert fields["🙋 Membres actifs"] == "3"
    assert fields["🔊 Vocal"] == "2 h 05"
    assert fields["📥 Arrivées"] == "2" and fields["📤 Départs"] == "1"
    assert "<#10>" in fields["🏆 Salon le plus actif"]
    assert "16 membres" in embed.footer.text


# --- web ----------------------------------------------------------------------------------------------------------
def test_dashboard_pages(client_factory):
    with client_factory(["stats"]) as c:
        r = c.get("/modules/stats")
        assert r.status_code == 200
        assert "Statistiques du serveur" in r.text and "<svg" in r.text
        assert "Créer un salon compteur" in r.text
        for p in ("7", "30", "90", "365", "abc"):
            r = c.get(f"/modules/stats?period={p}")
            assert r.status_code == 200
        assert 'class="btn small active" href="?period=90"' in c.get("/modules/stats?period=90").text

        r = c.get("/modules/stats/export.csv?period=7")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/csv")
        assert "attachment" in r.headers["content-disposition"]
        lines = r.content.decode("utf-8-sig").strip().splitlines()
        assert lines[0].startswith("date;membres") and len(lines) == 8

        r = c.post("/modules/stats/config", data={"retention_days": "3", "counter_interval_minutes": "10"},
                   follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].endswith("#reglages")
        r = c.post("/modules/stats/config", data={"retention_days": "180", "counter_interval_minutes": "5"})
        assert "Intervalle" in r.text
        r = c.post("/modules/stats/config", data={"retention_days": "180", "counter_interval_minutes": "15"})
        assert "Réglages enregistrés" in r.text and 'value="180"' in r.text

        # bot hors ligne : ni ajout ni création de compteur
        r = c.post("/modules/stats/counters/add", data={"channel_id": "123", "template": "{members}"})
        assert "hors ligne" in r.text
        r = c.post("/modules/stats/counters/create", data={"category_id": "", "template": "{members}"})
        assert "hors ligne" in r.text
        r = c.post("/modules/stats/counters/create", data={"category_id": "", "template": "{oups}"})
        assert "Variable inconnue" in r.text
        r = c.post("/modules/stats/counters/999/remove")
        assert "introuvable" in r.text


def test_dashboard_with_data_and_counter(client_factory):
    with client_factory(["stats"]) as c:
        module = c.core.modules["stats"]
        today = module.today().isoformat()

        async def seed():
            await c.core.db.execute("INSERT INTO stats_messages_daily VALUES (?, '10', '42', 9)", (today,))
            await c.core.db.execute("INSERT INTO stats_messages_hourly VALUES (?, 21, 9)", (today,))
            await c.core.db.execute("INSERT INTO stats_members_daily VALUES (?, 1, 0, 16)", (today,))
            return await module.repo.add_counter("777", "<b>{members}</b>", created=True)

        cid = c.portal.call(seed)  # exécuté dans la boucle du TestClient (connexion à la base)
        r = c.get("/modules/stats?period=7")
        assert r.status_code == 200
        assert "#10" in r.text and ">42<" in r.text  # salon et membre (id, bot hors ligne)
        assert "&lt;b&gt;{members}&lt;/b&gt;" in r.text  # modèle échappé
        assert "Supprimer le salon" in r.text and "créé par le bot" in r.text
        lines = c.get("/modules/stats/export.csv?period=7").content.decode("utf-8-sig").splitlines()
        assert lines[-1].startswith(f"{today};16;1;0;9;0;1;")
        r = c.post(f"/modules/stats/counters/{cid}/template", data={"template": "Membres {members}"})
        assert "Modèle enregistré" in r.text
        r = c.post(f"/modules/stats/counters/{cid}/remove")
        assert "conservé" in r.text


def test_counter_voice_variable():
    """{voice} : humains en vocal, hors bots et hors salon AFK."""
    from types import SimpleNamespace
    from discordiabot.modules.stats import StatsModule
    from discordiabot.modules.stats import logic as slogic

    human = lambda i: SimpleNamespace(id=i, bot=False)
    bot = SimpleNamespace(id=99, bot=True)
    afk = SimpleNamespace(id=3, members=[human(5)])
    guild = SimpleNamespace(
        members=[human(1), human(2), human(4), human(5), bot], member_count=5, channels=[], roles=[],
        premium_subscription_count=0, afk_channel=afk,
        voice_channels=[SimpleNamespace(id=1, members=[human(1), human(2), bot]), afk],
        stage_channels=[SimpleNamespace(id=2, members=[human(4)])],
    )
    mod = StatsModule.__new__(StatsModule)
    mod._online = None
    counts = StatsModule.guild_counts(mod, guild)
    assert counts["voice"] == 3
    assert "voice" in slogic.COUNTER_VARS
    assert slogic.render_counter_name("🔊 En vocal : {voice}", counts) == "🔊 En vocal : 3"
