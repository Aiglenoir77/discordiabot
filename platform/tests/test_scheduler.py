"""Tests du module scheduler (aucune connexion Discord)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import discord
import pytest

from discordiabot.modules.scheduler import logic
from discordiabot.modules.scheduler.logic import build_payload, compute_next_run, validate_config, validate_message

TZ = ZoneInfo("Europe/Paris")
UTC = timezone.utc
CHAN = "1500000000000010000"
ROLE = "1500000000000005000"


def utc(*a) -> datetime:
    return datetime(*a, tzinfo=UTC)


def paris(*a) -> datetime:
    return datetime(*a, tzinfo=TZ)


# --- compute_next_run -----------------------------------------------------------------------
def test_once_future_and_past():
    msg = {"schedule_type": "once", "run_at": "2026-12-24T18:30"}
    assert compute_next_run(msg, utc(2026, 12, 1), TZ) == utc(2026, 12, 24, 17, 30)  # hiver : UTC+1
    assert compute_next_run(msg, utc(2026, 12, 24, 17, 30), TZ) is None  # strictement après
    assert compute_next_run(msg, utc(2027, 1, 1), TZ) is None
    assert compute_next_run({"schedule_type": "once", "run_at": ""}, utc(2026, 1, 1), TZ) is None


def test_once_summer_offset():
    msg = {"schedule_type": "once", "run_at": "2027-07-14T22:00"}
    assert compute_next_run(msg, utc(2027, 1, 1), TZ) == utc(2027, 7, 14, 20, 0)  # été : UTC+2


def test_daily_same_day_and_next_day():
    msg = {"schedule_type": "daily", "time_of_day": "09:00"}
    assert compute_next_run(msg, paris(2026, 11, 29, 8, 0), TZ) == paris(2026, 11, 29, 9, 0)
    assert compute_next_run(msg, paris(2026, 11, 29, 9, 0), TZ) == paris(2026, 11, 30, 9, 0)
    assert compute_next_run(msg, paris(2026, 11, 29, 23, 59), TZ) == paris(2026, 11, 30, 9, 0)


def test_daily_around_midnight_utc():
    # 00:30 à Paris en hiver = 23:30 UTC la veille
    msg = {"schedule_type": "daily", "time_of_day": "00:30"}
    assert compute_next_run(msg, utc(2026, 11, 29, 23, 0), TZ) == utc(2026, 11, 29, 23, 30)
    assert compute_next_run(msg, utc(2026, 11, 29, 23, 30), TZ) == utc(2026, 11, 30, 23, 30)


def test_daily_keeps_local_hour_across_dst():
    msg = {"schedule_type": "daily", "time_of_day": "09:00"}
    # passage à l'heure d'été le 28/03/2027 : 09:00 reste 09:00 à Paris
    before = compute_next_run(msg, paris(2027, 3, 27, 10, 0), TZ)
    assert before == utc(2027, 3, 28, 7, 0)
    assert before.astimezone(TZ).hour == 9
    assert compute_next_run(msg, paris(2027, 3, 26, 10, 0), TZ) == utc(2027, 3, 27, 8, 0)
    # passage à l'heure d'hiver le 25/10/2026
    assert compute_next_run(msg, paris(2026, 10, 24, 10, 0), TZ) == utc(2026, 10, 25, 8, 0)
    assert compute_next_run(msg, paris(2026, 10, 24, 10, 0), TZ).astimezone(TZ).hour == 9


def test_nonexistent_local_time_spring_forward():
    # 02:30 n'existe pas le 28/03/2027 : envoyé à 03:30 (heure d'été)
    msg = {"schedule_type": "daily", "time_of_day": "02:30"}
    nxt = compute_next_run(msg, utc(2027, 3, 27, 12, 0), TZ)
    assert nxt == utc(2027, 3, 28, 1, 30)
    assert nxt.astimezone(TZ).strftime("%H:%M") == "03:30"
    # le lendemain : retour à 02:30
    assert compute_next_run(msg, nxt, TZ).astimezone(TZ).strftime("%d %H:%M") == "29 02:30"


def test_ambiguous_local_time_fall_back_sent_once():
    # 02:30 existe deux fois le 25/10/2026 : une seule occurrence (la première)
    msg = {"schedule_type": "daily", "time_of_day": "02:30"}
    first = compute_next_run(msg, utc(2026, 10, 24, 12, 0), TZ)
    assert first == utc(2026, 10, 25, 0, 30)
    second = compute_next_run(msg, first, TZ)
    assert second == utc(2026, 10, 26, 1, 30)


def test_weekly():
    msg = {"schedule_type": "weekly", "time_of_day": "18:00", "weekdays": "0,2,4"}  # lun, mer, ven
    # dimanche 29/11/2026 → lundi 30/11
    assert compute_next_run(msg, paris(2026, 11, 29, 12, 0), TZ) == paris(2026, 11, 30, 18, 0)
    assert compute_next_run(msg, paris(2026, 11, 30, 18, 0), TZ) == paris(2026, 12, 2, 18, 0)
    assert compute_next_run(msg, paris(2026, 12, 4, 18, 1), TZ) == paris(2026, 12, 7, 18, 0)
    assert compute_next_run({**msg, "weekdays": ""}, paris(2026, 11, 29), TZ) is None


def test_weekly_single_day_same_day_later():
    msg = {"schedule_type": "weekly", "time_of_day": "20:00", "weekdays": "6"}
    assert compute_next_run(msg, paris(2026, 11, 29, 19, 0), TZ) == paris(2026, 11, 29, 20, 0)
    assert compute_next_run(msg, paris(2026, 11, 29, 20, 0), TZ) == paris(2026, 12, 6, 20, 0)


def test_monthly_and_last_day():
    msg = {"schedule_type": "monthly", "time_of_day": "10:00", "day_of_month": 31}
    assert compute_next_run(msg, paris(2026, 11, 15), TZ) == paris(2026, 11, 30, 10, 0)
    assert compute_next_run(msg, paris(2026, 11, 30, 10, 0), TZ) == paris(2026, 12, 31, 10, 0)
    assert compute_next_run(msg, paris(2027, 1, 31, 11, 0), TZ) == paris(2027, 2, 28, 10, 0)
    assert compute_next_run(msg, paris(2028, 2, 1), TZ) == paris(2028, 2, 29, 10, 0)  # bissextile
    assert compute_next_run({**msg, "day_of_month": 1}, paris(2026, 12, 31, 12), TZ) == paris(2027, 1, 1, 10, 0)
    assert compute_next_run({**msg, "day_of_month": 0}, paris(2026, 12, 1), TZ) is None


def test_monthly_across_dst():
    msg = {"schedule_type": "monthly", "time_of_day": "10:00", "day_of_month": 1}
    nxt = compute_next_run(msg, paris(2027, 3, 15), TZ)
    assert nxt == utc(2027, 4, 1, 8, 0)


def test_interval():
    msg = {"schedule_type": "interval", "interval_minutes": 90}
    now = utc(2026, 11, 29, 12, 0)
    assert compute_next_run(msg, now, TZ) == now + timedelta(minutes=90)
    assert compute_next_run({**msg, "interval_minutes": 4}, now, TZ) is None
    anchored = {**msg, "run_at": "2026-11-29T10:00"}  # 09:00 UTC
    assert compute_next_run(anchored, now, TZ) == utc(2026, 11, 29, 13, 30)
    assert compute_next_run(anchored, utc(2026, 11, 29, 13, 30), TZ) == utc(2026, 11, 29, 15, 0)
    assert compute_next_run(anchored, utc(2026, 11, 29, 8, 0), TZ) == utc(2026, 11, 29, 9, 0)


def test_unknown_type_and_bad_time():
    assert compute_next_run({"schedule_type": "x"}, utc(2026, 1, 1), TZ) is None
    assert compute_next_run({"schedule_type": "daily", "time_of_day": "25:00"}, utc(2026, 1, 1), TZ) is None


def test_describe_and_format():
    assert logic.describe_schedule({"schedule_type": "weekly", "time_of_day": "18:00", "weekdays": "0,4"}) == \
        "Chaque lundi, vendredi à 18:00"
    assert logic.format_local("2026-11-29T13:30:00+00:00", TZ) == "dim. 29 nov. 2026 à 14:30"
    assert logic.format_local(None, TZ) == "—"


# --- build_payload --------------------------------------------------------------------------
def test_payload_text_without_mention():
    content, embed, allowed = build_payload({"content": "Salut @everyone", "mention": ""})
    assert content == "Salut @everyone" and embed is None
    assert allowed.everyone is False and allowed.roles is False


def test_payload_everyone_here_role():
    c, _, a = build_payload({"content": "Annonce", "mention": "everyone"})
    assert c == "@everyone\nAnnonce" and a.everyone is True
    c, _, a = build_payload({"content": "", "mention": "here"})
    assert c == "@here" and a.everyone is True
    c, _, a = build_payload({"content": "Go", "mention": ROLE})
    assert c == f"<@&{ROLE}>\nGo" and a.everyone is False
    assert [r.id for r in a.roles] == [int(ROLE)]


def test_payload_embed():
    content, embed, _ = build_payload({
        "content": "", "mention": "", "embed_enabled": 1, "embed_title": "Titre", "embed_description": "Desc",
        "embed_color": "#ff0000", "embed_image_url": "https://exemple.fr/a.png", "embed_footer": "Pied",
    })
    assert content is None
    assert isinstance(embed, discord.Embed)
    assert embed.title == "Titre" and embed.description == "Desc" and embed.color.value == 0xFF0000
    assert embed.image.url == "https://exemple.fr/a.png" and embed.footer.text == "Pied"
    _, embed, _ = build_payload({"content": "x", "embed_enabled": 0, "embed_title": "T"})
    assert embed is None
    _, embed, _ = build_payload({"embed_enabled": 1, "embed_title": "T", "embed_color": "nope"})
    assert embed.color.value == 0x5865F2


# --- validation -----------------------------------------------------------------------------
NOW = utc(2026, 11, 29, 12, 0)


def base_form(**kw):
    form = {"title": "Rappel", "channel_id": CHAN, "content": "Bonjour", "mention_kind": "",
            "schedule_type": "daily", "time_of_day": "09:00", "enabled": "on"}
    form.update(kw)
    return form


def test_validate_ok_daily():
    data, errors = validate_message(base_form(), TZ, NOW)
    assert errors == []
    assert data["time_of_day"] == "09:00" and data["enabled"] == 1 and data["mention"] == ""
    assert data["run_at"] is None and data["weekdays"] is None


def test_validate_required_fields():
    data, errors = validate_message({"schedule_type": "daily", "time_of_day": "9h"}, TZ, NOW)
    joined = " ".join(errors)
    assert "titre interne est obligatoire" in joined
    assert "Choisissez un salon" in joined
    assert "message est vide" in joined
    assert "HH:MM" in joined


def test_validate_once_past_and_future():
    _, errors = validate_message(base_form(schedule_type="once", run_at="2026-11-29T12:30"), TZ, NOW)
    assert any("déjà passée" in e for e in errors)  # 12:30 Paris = 11:30 UTC < 12:00 UTC
    data, errors = validate_message(base_form(schedule_type="once", run_at="2026-11-29T13:30"), TZ, NOW)
    assert errors == [] and data["run_at"] == "2026-11-29T13:30"
    # inactif : une date passée est tolérée (brouillon)
    _, errors = validate_message(base_form(schedule_type="once", run_at="2020-01-01T10:00", enabled=None), TZ, NOW)
    assert errors == []
    _, errors = validate_message(base_form(schedule_type="once", run_at=""), TZ, NOW)
    assert any("date et l'heure" in e for e in errors)


def test_validate_weekly_monthly_interval():
    _, errors = validate_message(base_form(schedule_type="weekly"), TZ, NOW)
    assert any("jour de la semaine" in e for e in errors)
    data, errors = validate_message(base_form(schedule_type="weekly", weekdays=["4", "0", "9"]), TZ, NOW)
    assert errors == [] and data["weekdays"] == "0,4"
    _, errors = validate_message(base_form(schedule_type="monthly", day_of_month="32"), TZ, NOW)
    assert any("entre 1 et 31" in e for e in errors)
    data, errors = validate_message(base_form(schedule_type="monthly", day_of_month="31"), TZ, NOW)
    assert errors == [] and data["day_of_month"] == 31
    _, errors = validate_message(base_form(schedule_type="interval", interval_minutes="3"), TZ, NOW)
    assert any("minimal est de 5" in e for e in errors)
    data, errors = validate_message(base_form(schedule_type="interval", interval_minutes="5"), TZ, NOW)
    assert errors == [] and data["interval_minutes"] == 5
    _, errors = validate_message(base_form(schedule_type="nope"), TZ, NOW)
    assert any("inconnu" in e for e in errors)


def test_validate_mention_and_embed():
    data, errors = validate_message(base_form(mention_kind="role", mention_role=ROLE), TZ, NOW)
    assert errors == [] and data["mention"] == ROLE
    _, errors = validate_message(base_form(mention_kind="role", mention_role=""), TZ, NOW)
    assert any("rôle à mentionner" in e for e in errors)
    data, _ = validate_message(base_form(mention_kind="here"), TZ, NOW)
    assert data["mention"] == "here"
    _, errors = validate_message(base_form(content="", embed_enabled="on"), TZ, NOW)
    assert any("au moins un titre" in e for e in errors)
    _, errors = validate_message(base_form(embed_enabled="on", embed_title="T", embed_color="rouge",
                                           embed_image_url="ftp://x"), TZ, NOW)
    assert any("#RRGGBB" in e for e in errors) and any("http" in e for e in errors)
    _, errors = validate_message(base_form(content="x" * 1901), TZ, NOW)
    assert any("1900" in e for e in errors)
    _, errors = validate_message(base_form(channel_id="abc"), TZ, NOW)
    assert any("salon est invalide" in e for e in errors)


def test_validate_config():
    data, errors = validate_config({"catch_up_minutes": "30", "default_channel_id": CHAN})
    assert errors == [] and data == {"catch_up_minutes": 30, "default_channel_id": CHAN}
    _, errors = validate_config({"catch_up_minutes": "-1", "default_channel_id": "x"})
    assert len(errors) == 2


# --- dépôt SQLite et boucle -----------------------------------------------------------------
async def make_msg(module, now, **kw):
    data, errors = validate_message(base_form(**kw), TZ, now)
    assert errors == [], errors
    return await module.repo.create(data, module.next_run_iso(data, now)), data


def fake_bot(core, channel):
    bot = MagicMock()
    bot.is_ready.return_value = True
    bot.get_channel.return_value = channel
    bot.fetch_channel = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), "inconnu"))
    core.bot = bot
    return bot


@pytest.mark.asyncio
async def test_repo_crud(core):
    m = core.modules["scheduler"]
    now = utc(2026, 11, 29, 7, 0)
    mid, data = await make_msg(m, now)
    row = await m.repo.get(mid)
    assert row["title"] == "Rappel" and row["next_run_utc"] == "2026-11-29T08:00:00+00:00"
    await m.repo.update(mid, {**data, "title": "Autre"}, None)
    assert (await m.repo.get(mid))["title"] == "Autre"
    assert len(await m.repo.list()) == 1
    await m.repo.record_run(mid, "2026-11-29T08:00:00+00:00", "envoyé")
    runs = await m.repo.runs()
    assert runs[0]["title"] == "Autre"
    await m.repo.delete(mid)
    assert await m.repo.get(mid) is None
    assert (await m.repo.runs())[0]["title"] is None  # historique conservé


@pytest.mark.asyncio
async def test_tick_sends_due_message(core):
    m = core.modules["scheduler"]
    await core.db.set_module_enabled("scheduler", True)
    channel = MagicMock()
    channel.send = AsyncMock()
    fake_bot(core, channel)
    core.emit_log = AsyncMock()

    created = utc(2026, 11, 29, 7, 0)
    mid, _ = await make_msg(m, created, mention_kind="everyone")
    # pas encore dû
    assert await m.tick(utc(2026, 11, 29, 7, 59)) == 0
    channel.send.assert_not_called()
    # dû (09:00 Paris = 08:00 UTC)
    assert await m.tick(utc(2026, 11, 29, 8, 0, 20)) == 1
    channel.send.assert_awaited_once()
    kwargs = channel.send.await_args.kwargs
    assert kwargs["content"] == "@everyone\nBonjour" and kwargs["allowed_mentions"].everyone is True
    row = await m.repo.get(mid)
    assert row["next_run_utc"] == "2026-11-30T08:00:00+00:00"
    assert row["last_status"] == "envoyé" and row["last_run_utc"].startswith("2026-11-29T08:00")
    assert row["enabled"] == 1
    runs = await m.repo.runs()
    assert runs[0]["status"] == "envoyé"
    core.emit_log.assert_awaited()
    assert core.emit_log.await_args.args[1] == "scheduler"
    # pas de double envoi
    assert await m.tick(utc(2026, 11, 29, 8, 0, 50)) == 0
    assert channel.send.await_count == 1


@pytest.mark.asyncio
async def test_tick_once_disabled_after_send(core):
    m = core.modules["scheduler"]
    await core.db.set_module_enabled("scheduler", True)
    channel = MagicMock(send=AsyncMock())
    fake_bot(core, channel)
    now = utc(2026, 11, 29, 12, 0)
    mid, _ = await make_msg(m, now, schedule_type="once", run_at="2026-11-29T14:00")
    await m.tick(utc(2026, 11, 29, 13, 0, 10))
    row = await m.repo.get(mid)
    assert row["enabled"] == 0 and row["next_run_utc"] is None and row["last_status"] == "envoyé"


@pytest.mark.asyncio
async def test_tick_catch_up_and_missed(core):
    m = core.modules["scheduler"]
    await core.db.set_module_enabled("scheduler", True)
    channel = MagicMock(send=AsyncMock())
    fake_bot(core, channel)
    created = utc(2026, 11, 29, 7, 0)
    recent, _ = await make_msg(m, created, title="Récent")           # dû à 08:00 UTC
    old, _ = await make_msg(m, created, title="Ancien", time_of_day="07:00")  # dû à 06:00 UTC… demain
    # forcer l'échéance de « Ancien » loin dans le passé (bot hors ligne 3 h)
    await core.db.execute("UPDATE scheduler_messages SET next_run_utc = ? WHERE id = ?",
                          ("2026-11-29T05:30:00+00:00", old))
    await m.tick(utc(2026, 11, 29, 8, 40))  # 40 min de retard pour « Récent » (< 60)
    assert channel.send.await_count == 1
    r_recent, r_old = await m.repo.get(recent), await m.repo.get(old)
    assert r_recent["last_status"] == "envoyé"
    assert r_old["last_status"].startswith("manqué") and r_old["last_run_utc"] is None
    assert r_old["next_run_utc"] == "2026-11-30T06:00:00+00:00"  # passe à la suivante
    # catch_up réduit : un retard de 40 min devient « manqué »
    await m.update_config(catch_up_minutes=10)
    await core.db.execute("UPDATE scheduler_messages SET next_run_utc = ? WHERE id = ?",
                          ("2026-11-30T08:00:00+00:00", recent))
    await m.tick(utc(2026, 11, 30, 8, 40))
    assert channel.send.await_count == 1
    assert (await m.repo.get(recent))["last_status"].startswith("manqué")


@pytest.mark.asyncio
async def test_tick_errors_never_raise(core, monkeypatch):
    m = core.modules["scheduler"]
    await core.db.set_module_enabled("scheduler", True)
    channel = MagicMock(send=AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "non")))
    fake_bot(core, channel)
    now = utc(2026, 11, 29, 7, 0)
    mid, _ = await make_msg(m, now)
    missing, _ = await make_msg(m, now, title="Sans salon", channel_id="1000000000000000000")
    core.bot.get_channel.side_effect = lambda cid: channel if cid == int(CHAN) else None
    await m.tick(utc(2026, 11, 29, 8, 0, 5))
    row = await m.repo.get(mid)
    assert row["last_status"] == "erreur : permissions insuffisantes dans le salon"
    assert row["next_run_utc"] == "2026-11-30T08:00:00+00:00"  # pas de nouvelle tentative en boucle
    assert (await m.repo.get(missing))["last_status"] == "erreur : salon introuvable"
    # même une base cassée ne fait pas planter la boucle
    from discordiabot.modules.scheduler.repo import Repo

    monkeypatch.setattr(Repo, "due", AsyncMock(side_effect=RuntimeError("boom")))
    assert await m.tick(utc(2026, 11, 29, 9)) == 0


@pytest.mark.asyncio
async def test_tick_inactive_or_offline(core):
    m = core.modules["scheduler"]
    channel = MagicMock(send=AsyncMock())
    now = utc(2026, 11, 29, 7, 0)
    await make_msg(m, now)
    # hors ligne
    await core.db.set_module_enabled("scheduler", True)
    assert await m.tick(utc(2026, 11, 29, 8, 1)) == 0
    # module inactif
    fake_bot(core, channel)
    await core.db.set_module_enabled("scheduler", False)
    assert await m.tick(utc(2026, 11, 29, 8, 1)) == 0
    channel.send.assert_not_called()


# --- pages web --------------------------------------------------------------------------------
def _run(client, coro):
    return client.portal.call(lambda: coro)


def test_pages_and_crud(client):
    r = client.get("/modules/scheduler")
    assert r.status_code == 200 and "Aucun message programmé" in r.text
    r = client.get("/modules/scheduler/new")
    assert r.status_code == 200 and "Aperçu" in r.text

    # erreurs de validation : formulaire réaffiché
    r = client.post("/modules/scheduler/save", data={"title": "", "schedule_type": "daily"})
    assert r.status_code == 422 and "titre interne est obligatoire" in r.text

    r = client.post("/modules/scheduler/save", data={
        "title": "Annonce hebdo", "channel_id": CHAN, "content": "Hello", "mention_kind": "here",
        "schedule_type": "weekly", "time_of_day": "18:00", "weekdays": ["0", "4"], "enabled": "on",
        "embed_enabled": "on", "embed_title": "Titre", "embed_color": "#00ff00",
    }, follow_redirects=False)
    assert r.status_code == 303
    r = client.get("/modules/scheduler")
    assert "Annonce hebdo" in r.text and "Chaque lundi, vendredi à 18:00" in r.text and "créé" in r.text

    m = client.core.modules["scheduler"]
    rows = _run(client, m.repo.list())
    mid = rows[0]["id"]
    assert rows[0]["weekdays"] == "0,4" and rows[0]["mention"] == "here" and rows[0]["next_run_utc"]

    r = client.get(f"/modules/scheduler/{mid}/edit")
    assert r.status_code == 200 and "Annonce hebdo" in r.text
    # dupliquer et supprimer sont sur la page du message, pas dans la liste ; aucun fuseau écrit en dur
    listing = client.get("/modules/scheduler").text
    for action in ("duplicate", "delete"):
        assert f'action="/modules/scheduler/{mid}/{action}"' in r.text and f"/{mid}/{action}" not in listing
    assert f"/{mid}/send" in listing and "/duplicate" not in client.get("/modules/scheduler/new").text
    assert "Paris" not in r.text.replace(client.core.settings.timezone, "")

    # édition
    r = client.post("/modules/scheduler/save", data={
        "id": str(mid), "title": "Annonce modifiée", "channel_id": CHAN, "content": "Hello",
        "schedule_type": "interval", "interval_minutes": "60",
    }, follow_redirects=False)
    assert r.status_code == 303
    row = _run(client, m.repo.get(mid))
    assert row["title"] == "Annonce modifiée" and row["enabled"] == 0 and row["next_run_utc"] is None

    # activer / désactiver
    client.post(f"/modules/scheduler/{mid}/toggle")
    row = _run(client, m.repo.get(mid))
    assert row["enabled"] == 1 and row["next_run_utc"]
    client.post(f"/modules/scheduler/{mid}/toggle")
    assert _run(client, m.repo.get(mid))["enabled"] == 0

    # duplication
    r = client.post(f"/modules/scheduler/{mid}/duplicate", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/edit")
    rows = _run(client, m.repo.list())
    assert len(rows) == 2 and any(x["title"] == "Annonce modifiée (copie)" for x in rows)

    # suppression
    client.post(f"/modules/scheduler/{mid}/delete")
    assert _run(client, m.repo.get(mid)) is None
    assert client.get("/modules/scheduler/999/edit").status_code == 200  # redirigé vers la liste


def test_toggle_refuses_past_once(client):
    m = client.core.modules["scheduler"]
    data, errors = validate_message(base_form(schedule_type="once", run_at="2020-01-01T10:00", enabled=None),
                                    TZ, NOW)
    assert errors == []
    mid = _run(client, m.repo.create(data, None))
    r = client.post(f"/modules/scheduler/{mid}/toggle")
    assert "Impossible d" in r.text and "aucune échéance à venir" in r.text
    assert _run(client, m.repo.get(mid))["enabled"] == 0


def test_send_now(client):
    m = client.core.modules["scheduler"]
    data, _ = validate_message(base_form(), TZ, NOW)
    mid = _run(client, m.repo.create(data, None))

    # hors ligne
    r = client.post(f"/modules/scheduler/{mid}/send")
    assert "hors ligne" in r.text

    channel = MagicMock(send=AsyncMock())
    fake_bot(client.core, channel)
    # module inactif
    r = client.post(f"/modules/scheduler/{mid}/send")
    assert "module est désactivé" in r.text
    channel.send.assert_not_called()

    _run(client, client.core.db.set_module_enabled("scheduler", True))
    r = client.post(f"/modules/scheduler/{mid}/send")
    assert "envoyé" in r.text
    channel.send.assert_awaited_once()
    row = _run(client, m.repo.get(mid))
    assert row["last_status"] == "envoyé (manuel)"
    assert "envoyé (manuel)" in client.get("/modules/scheduler").text  # historique


def test_config(client):
    m = client.core.modules["scheduler"]
    r = client.post("/modules/scheduler/config", data={"catch_up_minutes": "15", "default_channel_id": CHAN})
    assert "Réglages enregistrés" in r.text
    assert _run(client, m.get_config())["catch_up_minutes"] == 15
    r = client.post("/modules/scheduler/config", data={"catch_up_minutes": "abc", "default_channel_id": ""})
    assert "entre 0 et 1440" in r.text
    assert _run(client, m.get_config())["catch_up_minutes"] == 15
