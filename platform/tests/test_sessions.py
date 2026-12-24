"""Tests du module sessions : dates FR, inscriptions, liste d'attente, boucle (horloge injectée), web."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from discordiabot.modules.sessions import dates, logic
from discordiabot.modules.sessions.dates import DateError, parse_when
from discordiabot.modules.sessions.views import TEMPLATE, SessionButton, build_embed, build_view, custom_id

UTC = timezone.utc
TZ = "Europe/Paris"
# mardi 1er décembre 2026, 16:00 à Paris
NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)


def loc(dt: datetime) -> str:
    return dt.astimezone(dates.as_tz(TZ)).strftime("%Y-%m-%d %H:%M")


# --- parseur de dates ----------------------------------------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("ce soir 21h", "2026-12-01 21:00"),
    ("Ce soir", "2026-12-01 21:00"),
    ("ce soir 9h", "2026-12-01 21:00"),
    ("aujourd'hui 18h30", "2026-12-01 18:30"),
    ("21h", "2026-12-01 21:00"),
    ("15h", "2026-12-02 15:00"),            # heure seule déjà passée : demain
    ("demain 20:30", "2026-12-02 20:30"),
    ("demain soir", "2026-12-02 21:00"),
    ("Après-demain 14h", "2026-12-03 14:00"),
    ("apres demain a 14h", "2026-12-03 14:00"),
    ("05/12 21h", "2026-12-05 21:00"),
    ("5/12 à 21h30", "2026-12-05 21:30"),
    ("05/12/2026 21:00", "2026-12-05 21:00"),
    ("le 5 décembre à 21h", "2026-12-05 21:00"),
    ("1er janvier 20h", "2027-01-01 20:00"),
    ("01/01 20h", "2027-01-01 20:00"),       # sans année, mois passé depuis longtemps : l'an prochain
    ("samedi 21h", "2026-12-05 21:00"),
    ("Samedi soir", "2026-12-05 21:00"),
    ("samedi 05/12 21h", "2026-12-05 21:00"),
    ("mardi 18h", "2026-12-01 18:00"),       # aujourd'hui, heure à venir
    ("mardi 15h", "2026-12-08 15:00"),       # aujourd'hui, heure passée : semaine prochaine
    ("mardi prochain 21h", "2026-12-08 21:00"),
    ("vendredi à 21h", "2026-12-04 21:00"),
    ("21 heures", "2026-12-01 21:00"),
    ("2026-12-05T21:00", "2026-12-05 21:00"),
    ("midi demain", "2026-12-02 12:00"),
])
def test_parse_when(text, expected):
    w = parse_when(text, NOW, TZ)
    assert loc(w.start) == expected and not w.weekly


@pytest.mark.parametrize("text,minutes", [
    ("dans 2h", 120), ("dans 30 min", 30), ("dans 1h30", 90), ("dans une heure", 60),
    ("dans une demi-heure", 30), ("dans 2 jours", 2880), ("dans 45", 45), ("Dans 2 heures", 120),
])
def test_parse_relative(text, minutes):
    assert parse_when(text, NOW, TZ).start == NOW + timedelta(minutes=minutes)


@pytest.mark.parametrize("text,expected", [
    ("tous les vendredis 21h", "2026-12-04 21:00"),
    ("chaque mardi à 21h", "2026-12-01 21:00"),
    ("Tous les samedis soir", "2026-12-05 21:00"),
])
def test_parse_weekly(text, expected):
    w = parse_when(text, NOW, TZ)
    assert w.weekly and loc(w.start) == expected


@pytest.mark.parametrize("text,fragment", [
    ("", "Indique"),
    ("ce matin 9h", "passée"),
    ("aujourd'hui 10h", "passée"),
    ("30/11 21h", "passée"),               # hier : refusé (pas de bascule à l'an prochain)
    ("2026-11-30T21:00", "passée"),
    ("25/12", "heure"),
    ("samedi", "heure"),
    ("32/12 21h", "invalide"),
    ("25h", "invalide"),
    ("bientôt", "compris"),
    ("dimanche 05/12 21h", "dimanche"),
    ("dans 0 min", "courte"),
    ("tous les jours 21h", "Récurrence"),
    ("01/01/2028 20h", "lointaine"),
    ("dans 2 semaines 3 jours bof", "Durée"),
])
def test_parse_errors(text, fragment):
    with pytest.raises(DateError) as exc:
        parse_when(text, NOW, TZ)
    assert fragment.lower() in str(exc.value).lower()


def test_dst_spring_forward():
    # passage à l'heure d'été : dimanche 28 mars 2027, 02:00 → 03:00
    before = datetime(2027, 3, 28, 0, 30, tzinfo=UTC)        # 01:30 CET
    assert loc(parse_when("dans 2h", before, TZ).start) == "2027-03-28 04:30"  # durée absolue
    sat = datetime(2027, 3, 27, 19, 0, tzinfo=UTC)          # samedi 20:00 CET
    w = parse_when("demain 21h", sat, TZ)
    assert w.start == datetime(2027, 3, 28, 19, 0, tzinfo=UTC)  # 21:00 CEST = 19:00 UTC
    # heure inexistante : décalée d'une heure
    assert loc(parse_when("28/03 02h30", sat, TZ).start) == "2027-03-28 03:30"


def test_dst_fall_back():
    # passage à l'heure d'hiver : dimanche 25 octobre 2026, 03:00 → 02:00
    now = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
    w = parse_when("25/10 02h30", now, TZ)
    assert w.start == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)  # 1re occurrence (heure d'été)
    w = parse_when("dimanche 21h", now, TZ)
    assert w.start == datetime(2026, 10, 25, 20, 0, tzinfo=UTC)  # 21:00 CET


def test_next_weekly_keeps_local_time_across_dst():
    start = datetime(2026, 10, 23, 19, 0, tzinfo=UTC)  # vendredi 21:00 CEST
    nxt = dates.next_weekly(start, TZ, after=start)
    assert nxt == datetime(2026, 10, 30, 20, 0, tzinfo=UTC) and loc(nxt) == "2026-10-30 21:00"
    # rattrapage : après une longue coupure, on saute aux semaines futures
    later = dates.next_weekly(start, TZ, after=datetime(2026, 11, 15, tzinfo=UTC))
    assert loc(later) == "2026-11-20 21:00"


def test_durations():
    assert dates.parse_duration("1h30") == timedelta(minutes=90)
    assert logic.parse_duration_minutes("2h") == 120
    assert logic.parse_duration_minutes("90") == 90
    assert logic.parse_duration_minutes("") == logic.DEFAULT_DURATION
    for bad in ("5 min", "13h", "beaucoup"):
        with pytest.raises(DateError):
            logic.parse_duration_minutes(bad)
    assert dates.format_minutes(135) == "2 h 15" and dates.format_minutes(45) == "45 min"


# --- inscriptions et liste d'attente -------------------------------------------------------------------
def _rows(*items):
    return [{"user_id": u, "status": s, "ts": f"2026-12-01T10:00:0{i}"} for i, (u, s) in enumerate(items)]


def _apply(parts, result):
    state = {p["user_id"]: dict(p) for p in parts}
    for uid, (status, ts) in result.changes.items():
        state[uid] = {"user_id": uid, "status": status, "ts": ts}
    return list(state.values())


def test_rsvp_waitlist_and_promotion():
    parts = _rows(("1", "going"), ("2", "going"))
    r = logic.apply_rsvp(parts, 3, "going", 2, NOW)
    assert r.status == "waitlist" and r.changed
    parts = _apply(parts, r)
    r = logic.apply_rsvp(parts, 4, "going", 2, NOW + timedelta(seconds=1))
    parts = _apply(parts, r)
    assert logic.ordered(parts, "waitlist") == ["3", "4"]
    # re-clic : rien ne change
    assert not logic.apply_rsvp(parts, 3, "going", 2, NOW).changed
    assert not logic.apply_rsvp(parts, 1, "going", 2, NOW).changed
    # désistement d'un inscrit : le premier de la liste d'attente est promu
    r = logic.apply_rsvp(parts, 1, "declined", 2, NOW + timedelta(minutes=1))
    assert r.promoted == ["3"] and r.changes["3"][0] == "going" and "libérée" in r.message
    parts = _apply(parts, r)
    assert logic.counts(parts) == {"going": 2, "maybe": 0, "declined": 1, "waitlist": 1}
    # passer en « peut-être » depuis la liste d'attente ne promeut personne
    r = logic.apply_rsvp(parts, 4, "maybe", 2, NOW)
    assert r.promoted == [] and r.status == "maybe"


def test_rsvp_locked_and_maybe():
    parts = _rows(("1", "going"))
    assert logic.apply_rsvp(parts, 2, "going", 5, NOW, locked=True).status is None
    assert logic.apply_rsvp(parts, 2, "maybe", 5, NOW, locked=True).status is None
    r = logic.apply_rsvp(parts, 1, "declined", 5, NOW, locked=True)  # se désister reste possible
    assert r.status == "declined" and r.changed
    r = logic.apply_rsvp(parts, 1, "maybe", 5, NOW)
    assert r.status == "maybe" and "libérée" in r.message
    assert logic.promotions(_rows(("1", "going"), ("2", "waitlist"), ("3", "waitlist")), 3) == ["2", "3"]


def test_plan_action():
    start = NOW + timedelta(hours=2)
    s = {"status": "planned", "starts_at_utc": logic.to_iso(start), "duration_min": 120, "reminders_sent": "[]"}
    assert logic.plan_action(s, NOW, [60, 15]) is None
    a = logic.plan_action(s, start - timedelta(minutes=59), [60, 15])
    assert a.kind == "remind" and a.minutes == 60 and a.mark == [60]
    # rattrapage : les deux rappels sont dus, un seul message (le plus proche), les deux marqués
    a = logic.plan_action(s, start - timedelta(minutes=10), [60, 15])
    assert a.minutes == 15 and sorted(a.mark) == [15, 60]
    s2 = {**s, "reminders_sent": "[15, 60]"}
    assert logic.plan_action(s2, start - timedelta(minutes=10), [60, 15]) is None
    assert logic.plan_action(s2, start, [15]).kind == "start"
    assert logic.plan_action(s2, start + timedelta(minutes=45), [15]).kind == "late_start"
    assert logic.plan_action(s2, start + timedelta(hours=3), [15]).kind == "expire"
    live = {**s, "status": "live"}
    assert logic.plan_action(live, start + timedelta(minutes=30), [15]) is None
    assert logic.plan_action(live, start + timedelta(hours=2), [15]).kind == "finish"
    assert logic.plan_action({**s, "status": "done"}, start + timedelta(hours=5), [15]) is None
    assert logic.voice_finished(False, True, start, start + timedelta(minutes=1))
    assert not logic.voice_finished(True, True, start, start)
    assert not logic.voice_finished(False, False, start, start + timedelta(minutes=5))
    assert logic.voice_finished(False, False, start, start + timedelta(minutes=25))


def test_validation_and_texts():
    assert logic.validate_session({"game": "Valorant", "slots": 5}) == []
    errs = logic.validate_session({"game": "", "slots": 1, "role_id": "abc"})
    assert len(errs) == 3
    assert logic.validate_session({"game": "x", "slots": 51})
    g, errs = logic.validate_game("Valorant", "ff4655", "https://exemple.fr/v.png")
    assert not errs and g["color"] == "#FF4655"
    assert logic.validate_game("", "rouge", "ftp://x")[1].__len__() == 3
    assert logic.voice_name("Valorant", "Bob") == "🎮│Valorant · Bob"
    assert logic.places_text(5, 5) == "5/5 · complet" and logic.places_text(3, 5) == "3/5 · 2 places libres"


# --- boutons et embed ------------------------------------------------------------------------------------
def test_dynamic_item_regex():
    for action in ("go", "maybe", "no", "cfg"):
        m = re.fullmatch(TEMPLATE, custom_id(42, action))
        assert m and m["id"] == "42" and m["action"] == action
    assert re.fullmatch(TEMPLATE, "rbot:ses:42:bof") is None
    assert re.fullmatch(TEMPLATE, "rbot:gw:42") is None
    assert len(custom_id(10**12, "maybe")) <= 100


def test_build_view_and_embed():
    s = {"id": 7, "game": "Valorant", "status": "planned", "starts_at_utc": logic.to_iso(NOW + timedelta(hours=1)),
         "slots": 2, "organizer_id": "1", "duration_min": 90, "locked": 0, "recurrence": "weekly", "description": "Ranked"}
    parts = _rows(("1", "going"), ("2", "going"), ("3", "waitlist"), ("4", "maybe"), ("5", "declined"))
    e = build_embed(s, parts, {"color": "#FF4655", "image_url": "https://x/y.png"}, TZ)
    fields = {f.name: f.value for f in e.fields}
    assert e.color.value == 0xFF4655 and e.thumbnail.url == "https://x/y.png"
    ts = logic.unix(s["starts_at_utc"])
    assert fields["Quand"] == f"<t:{ts}:F>\n<t:{ts}:R>"
    assert fields["Places"] == "2/2 · complet"
    assert fields["✅ Inscrits (2)"] == "<@1>\n<@2>"
    assert fields["⏳ Liste d'attente (1)"] == "<@3>" and fields["❔ Peut-être (1)"] == "<@4>"
    assert "tous les mardis à 17:00" in e.footer.text and "1 absent" in e.footer.text
    view = build_view(s)
    assert [c.item.custom_id for c in view.children] == ["rbot:ses:7:go", "rbot:ses:7:maybe", "rbot:ses:7:no",
                                                          "rbot:ses:7:cfg"]
    assert all(isinstance(c, SessionButton) for c in view.children)
    locked = build_view({**s, "locked": 1})
    assert [c.item.disabled for c in locked.children] == [True, True, False, False]
    done = build_view({**s, "status": "done"})
    assert all(c.item.disabled for c in done.children)
    e = build_embed({**s, "status": "cancelled"}, parts, None, TZ)
    assert "annulée" in e.title


# --- module avec faux Discord ----------------------------------------------------------------------------
class FakeMessage:
    def __init__(self, mid, channel):
        self.id = mid
        self.channel = channel
        self.edit = AsyncMock()
        self.delete = AsyncMock()

    async def create_thread(self, name, auto_archive_duration=1440):
        thread = FakeChannel(self.id + 500000)
        thread.thread_name = name
        self.channel.world.channels[thread.id] = thread
        return thread


class FakeChannel:
    def __init__(self, cid, world=None):
        self.id = cid
        self.world = world
        self.sent: list[tuple[str, dict]] = []
        self.members: list = []
        self.partial = None
        self.delete = AsyncMock()
        self.edit = AsyncMock()
        self.mention = f"<#{cid}>"

    async def send(self, content=None, **kwargs):
        self.sent.append((content or "", kwargs))
        msg = FakeMessage(9000 + len(self.sent) + self.id % 1000 * 100, self)
        self.partial = msg
        return msg

    def get_partial_message(self, mid):
        return self.partial or FakeMessage(mid, self)


class FakeMember:
    def __init__(self, uid, world):
        self.id = uid
        self.bot = False
        self.display_name = f"Joueur{uid}"
        self.world = world

    async def send(self, text):
        self.world.dms.append((self.id, text))


class World:
    """Faux serveur : salons, membres, vocaux créés, événements, MP reçus."""

    def __init__(self, core):
        self.channels: dict[int, FakeChannel] = {}
        self.dms: list[tuple[int, str]] = []
        self.announce = FakeChannel(1500000000000011865, self)
        self.channels[self.announce.id] = self.announce
        guild = MagicMock()
        guild.get_member.side_effect = lambda uid: FakeMember(uid, self)
        guild.get_channel.side_effect = lambda cid: None
        guild.categories = []
        self.voices: list[FakeChannel] = []

        async def create_voice_channel(name, **kwargs):
            ch = FakeChannel(7000 + len(self.voices), self)
            ch.name, ch.kwargs = name, kwargs
            self.voices.append(ch)
            self.channels[ch.id] = ch
            return ch

        guild.create_voice_channel = AsyncMock(side_effect=create_voice_channel)
        self.event = MagicMock()
        self.event.id = 4242
        self.event.status = discord.EventStatus.scheduled
        for name in ("edit", "start", "end", "cancel", "delete"):
            setattr(self.event, name, AsyncMock())
        guild.create_scheduled_event = AsyncMock(return_value=self.event)
        guild.get_scheduled_event.return_value = self.event
        self.guild = guild
        bot = MagicMock()
        bot.is_ready.return_value = True
        bot.get_channel.side_effect = lambda cid: self.channels.get(int(cid))
        bot.get_guild.return_value = guild
        bot.fetch_channel = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), "inconnu"))
        core.bot = bot

    def texts(self, channel):
        return [c for c, _ in channel.sent]


@pytest.fixture
async def sm(core):
    m = core.modules["sessions"]
    await core.db.set_module_enabled("sessions", True)
    await m.update_config(channel_id="1500000000000011865", voice_category_id="800000000000003000")
    m.clock = lambda: NOW
    return m


async def _create(m, start=None, slots=2, organizer=1, **extra):
    data = {"game": "Valorant", "starts_at_utc": logic.to_iso(start or NOW + timedelta(hours=2)), "slots": slots,
            "duration_min": 120, "description": "", "role_id": "", **extra}
    return await m.create_session(data, organizer_id=organizer)


async def test_seeded_games(sm):
    names = [g["name"] for g in await sm.repo.games()]
    assert "Valorant" in names and "Helldivers 2" in names and len(names) == len(logic.DEFAULT_GAMES)
    await sm.repo.delete_game((await sm.repo.game_by_name("Valorant"))["id"])
    await sm.setup()  # pas de re-remplissage une fois le catalogue initialisé
    assert not await sm.repo.game_by_name("Valorant")


async def test_create_requires_bot_and_enabled(sm, core):
    from discordiabot.modules.sessions import SessionError

    with pytest.raises(SessionError, match="hors ligne"):
        await _create(sm)
    World(core)
    await core.db.set_module_enabled("sessions", False)
    with pytest.raises(SessionError, match="désactivé"):
        await _create(sm)
    await core.db.set_module_enabled("sessions", True)
    with pytest.raises(SessionError, match="venir"):
        await _create(sm, start=NOW - timedelta(minutes=5))
    assert await sm.repo.upcoming() == []


async def test_publish_with_thread_role_and_event(sm, core):
    w = World(core)
    await sm.update_config(native_event=True)
    s = await _create(sm, role_id="1500000000000007000")
    content, kwargs = w.announce.sent[0]
    assert content.startswith("<@&1500000000000007000>") and kwargs["embed"].title == "🎮 Valorant"
    assert s["message_id"] and s["thread_id"] and s["event_id"] == "4242"
    assert [p["user_id"] for p in await sm.repo.participants(s["id"])] == ["1"]
    kw = w.guild.create_scheduled_event.call_args.kwargs
    assert kw["entity_type"] == discord.EntityType.external and kw["start_time"] == NOW + timedelta(hours=2)
    assert kw["end_time"] == NOW + timedelta(hours=4)


async def test_publish_failure_rolls_back(sm, core):
    from discordiabot.modules.sessions import SessionError

    w = World(core)
    w.announce.send = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "non"))
    with pytest.raises(SessionError, match="permissions"):
        await _create(sm)
    assert await sm.repo.upcoming() == []


async def test_rsvp_flow_with_promotion_dm(sm, core):
    w = World(core)
    s = await _create(sm, slots=2)
    sid = s["id"]
    assert (await sm.rsvp(sid, 2, "going")).status == "going"
    assert (await sm.rsvp(sid, 3, "going")).status == "waitlist"
    r = await sm.rsvp(sid, 2, "declined")
    assert r.promoted == ["3"]
    assert (await sm.repo.participant(sid, 3))["status"] == "going"
    assert w.dms and w.dms[-1][0] == 3 and "place s'est libérée" in w.dms[-1][1]
    thread = w.channels[int(s["thread_id"])]
    assert any("<@3> passe de la liste d'attente" in t for t in w.texts(thread))
    await sm.set_locked(sid, True)
    assert (await sm.rsvp(sid, 4, "going")).status is None


async def test_handle_rsvp_interaction(sm, core):
    World(core)
    s = await _create(sm, slots=2)
    inter = MagicMock()
    inter.user = SimpleNamespace(id=5, bot=False)
    inter.response.is_done.return_value = True
    inter.response.edit_message = AsyncMock()
    inter.followup.send = AsyncMock()
    await sm.handle_rsvp(inter, s["id"], "going")
    embed = inter.response.edit_message.call_args.kwargs["embed"]
    assert any(f.name == "✅ Inscrits (2)" for f in embed.fields)
    assert "Inscription confirmée" in inter.followup.send.call_args.args[0]
    # ⚙️ : refusé à un simple membre
    member = SimpleNamespace(id=5, guild_permissions=discord.Permissions.none())
    inter.user = member
    inter.response.send_message = AsyncMock()
    inter.response.is_done.return_value = False
    await sm.handle_manage(inter, s["id"])
    assert "Réservé" in inter.response.send_message.call_args.args[0]
    assert await sm.can_manage(SimpleNamespace(id=1), s)
    assert await sm.can_manage(SimpleNamespace(id=9, guild_permissions=discord.Permissions(manage_events=True)), s)


async def test_can_create_role(sm):
    await sm.update_config(create_role_id="77")
    nobody = SimpleNamespace(id=1, roles=[], guild_permissions=discord.Permissions.none())
    assert not await sm.can_create(nobody)
    assert await sm.can_create(SimpleNamespace(id=1, roles=[SimpleNamespace(id=77)],
                                               guild_permissions=discord.Permissions.none()))
    assert await sm.can_create(SimpleNamespace(id=1, roles=[], guild_permissions=discord.Permissions(manage_guild=True)))


async def test_tick_reminder_start_and_voice_end(sm, core):
    w = World(core)
    await sm.update_config(remind_60=True, remind_15=True, native_event=True)
    start = NOW + timedelta(hours=2)
    s = await _create(sm, start=start, slots=4)
    await sm.rsvp(s["id"], 2, "going")
    await sm.rsvp(s["id"], 3, "maybe")
    thread = w.channels[int(s["thread_id"])]

    assert await sm.tick(NOW) == []
    assert await sm.tick(start - timedelta(minutes=60)) == [(s["id"], "remind:60")]
    assert await sm.tick(start - timedelta(minutes=50)) == []          # jamais deux fois
    w.dms.clear()
    assert await sm.tick(start - timedelta(minutes=14)) == [(s["id"], "remind:15")]
    reminder = w.texts(thread)[-1]
    assert "commence dans 15 min" in reminder and "<@1>" in reminder and "<@2>" in reminder and "<@3>" not in reminder
    assert sorted(u for u, _ in w.dms) == [1, 2]

    assert await sm.tick(start) == [(s["id"], "start")]
    live = await sm.repo.get(s["id"])
    assert live["status"] == "live" and live["started_at_utc"] == logic.to_iso(start)
    voice = w.voices[0]
    assert voice.name == "🎮│Valorant · Joueur1" and voice.kwargs["user_limit"] == 4
    assert live["voice_channel_id"] == str(voice.id)
    assert "C'est l'heure" in w.texts(thread)[-1] and f"<#{voice.id}>" in w.texts(thread)[-1]
    w.event.start.assert_awaited()

    # le vocal est rejoint puis vidé : la session se termine et le vocal créé est supprimé
    member = FakeMember(2, w)
    voice.members = [member]
    await sm.handle_voice_state(member, SimpleNamespace(channel=None), SimpleNamespace(channel=voice))
    assert (await sm.repo.get(s["id"]))["voice_used"] == 1
    assert await sm.tick(start + timedelta(minutes=10)) == []
    voice.members = []
    await sm.handle_voice_state(member, SimpleNamespace(channel=voice), SimpleNamespace(channel=None))
    done = await sm.repo.get(s["id"])
    assert done["status"] == "done" and done["voice_channel_id"] is None
    voice.delete.assert_awaited()
    thread.edit.assert_awaited_with(archived=True)


async def test_voice_kept_while_occupied_then_cleaned(sm, core):
    w = World(core)
    start = NOW + timedelta(minutes=30)
    s = await _create(sm, start=start)
    await sm.tick(start)
    voice = w.voices[0]
    voice.members = [FakeMember(1, w)]
    assert await sm.tick(start + timedelta(hours=2)) == [(s["id"], "finish")]  # durée écoulée, vocal occupé
    assert (await sm.repo.get(s["id"]))["voice_channel_id"] == str(voice.id)
    voice.delete.assert_not_awaited()
    voice.members = []
    assert await sm.tick(start + timedelta(hours=2, minutes=1)) == [(s["id"], "voice_deleted")]
    voice.delete.assert_awaited()


async def test_never_touches_other_voice_channels(sm, core):
    w = World(core)
    other = FakeChannel(123, w)
    w.channels[123] = other
    member = FakeMember(2, w)
    await sm.handle_voice_state(member, SimpleNamespace(channel=other), SimpleNamespace(channel=None))
    other.delete.assert_not_awaited()


async def test_voice_never_joined_finishes_after_grace(sm, core):
    w = World(core)
    start = NOW + timedelta(minutes=30)
    s = await _create(sm, start=start)
    await sm.tick(start)
    assert await sm.tick(start + timedelta(minutes=10)) == []
    assert await sm.tick(start + timedelta(minutes=21)) == [(s["id"], "finish_voice")]
    w.voices[0].delete.assert_awaited()


async def test_catch_up_after_restart(sm, core):
    w = World(core)
    start = NOW + timedelta(minutes=30)
    late = await _create(sm, start=start)
    missed = await _create(sm, start=NOW + timedelta(minutes=40), organizer=2)
    await sm.repo.update(missed["id"], duration_min=30)
    # le bot revient 45 min après le début : démarrage silencieux (pas de vocal, pas de mention), la manquée expire
    res = dict((sid, kind) for sid, kind in await sm.tick(start + timedelta(minutes=45)))
    assert res == {late["id"]: "late_start", missed["id"]: "expire"}
    assert w.voices == []
    assert (await sm.repo.get(missed["id"]))["status"] == "done"
    assert w.dms == []


async def test_weekly_recurrence_generates_next(sm, core):
    w = World(core)
    start = datetime(2026, 12, 4, 20, 0, tzinfo=UTC)  # vendredi 21:00
    s = await _create(sm, start=start, recurrence="weekly")
    await sm.rsvp(s["id"], 2, "going")
    await sm.tick(start)
    rows = await sm.repo.upcoming()
    nxt = [r for r in rows if r["id"] != s["id"]]
    assert len(nxt) == 1 and nxt[0]["starts_at_utc"] == "2026-12-11T20:00:00+00:00"
    assert nxt[0]["recurrence"] == "weekly" and nxt[0]["parent_id"] == s["id"] and nxt[0]["message_id"]
    assert [p["user_id"] for p in await sm.repo.participants(nxt[0]["id"])] == ["1"]  # organisateur seul
    await sm.tick(start + timedelta(minutes=1))
    assert len(await sm.repo.upcoming()) == 2  # pas de doublon
    # annuler une occurrence génère la suivante ; arrêter la série non
    ok, _ = await sm.cancel(nxt[0]["id"])
    assert ok and any(r["starts_at_utc"] == "2026-12-18T20:00:00+00:00" for r in await sm.repo.upcoming())
    third = [r for r in await sm.repo.upcoming() if r["starts_at_utc"].startswith("2026-12-18")][0]
    await sm.cancel(third["id"], stop_series=True)
    assert not any(r["starts_at_utc"].startswith("2026-12-25") for r in await sm.repo.upcoming())


async def test_reschedule_and_cancel_sync(sm, core):
    w = World(core)
    await sm.update_config(native_event=True)
    s = await _create(sm)
    await sm.rsvp(s["id"], 2, "going")
    await sm.repo.update(s["id"], reminders_sent=[15])
    new = NOW + timedelta(days=1)
    ok, text = await sm.reschedule(s["id"], new, by=1)
    assert ok and "déplacée" in text
    row = await sm.repo.get(s["id"])
    assert row["starts_at_utc"] == logic.to_iso(new) and row["reminders_sent"] == "[]"
    assert w.event.edit.call_args.kwargs["start_time"] == new
    assert [u for u, _ in w.dms] == [2]  # l'auteur du changement n'est pas notifié
    assert not (await sm.reschedule(s["id"], NOW - timedelta(hours=1)))[0]
    ok, _ = await sm.cancel(s["id"], by=1)
    assert ok and (await sm.repo.get(s["id"]))["status"] == "cancelled"
    w.event.cancel.assert_awaited()
    assert "annulée" in w.dms[-1][1]
    assert not (await sm.cancel(s["id"]))[0]
    assert not (await sm.rsvp(s["id"], 5, "going")).status


async def test_tick_noop_when_disabled_or_offline(sm, core):
    w = World(core)
    s = await _create(sm, start=NOW + timedelta(minutes=10))
    await core.db.set_module_enabled("sessions", False)
    assert await sm.tick(NOW + timedelta(minutes=10)) == []
    await core.db.set_module_enabled("sessions", True)
    core.bot.is_ready.return_value = False
    assert await sm.tick(NOW + timedelta(minutes=10)) == []
    assert (await sm.repo.get(s["id"]))["status"] == "planned"
    assert w.voices == []


async def test_tick_survives_discord_errors(sm, core):
    w = World(core)
    start = NOW + timedelta(minutes=10)
    s = await _create(sm, start=start)
    w.guild.create_voice_channel.side_effect = discord.Forbidden(MagicMock(status=403), "non")
    for ch in list(w.channels.values()):
        ch.send = AsyncMock(side_effect=RuntimeError("boom"))
    assert await sm.tick(start) == [(s["id"], "start")]
    assert (await sm.repo.get(s["id"]))["status"] == "live"


async def test_for_user_and_republish(sm, core):
    w = World(core)
    s = await _create(sm)
    await sm.rsvp(s["id"], 2, "maybe")
    assert [r["id"] for r in await sm.repo.for_user(2)] == [s["id"]]
    assert await sm.repo.for_user(3) == []
    old = s["message_id"]
    ok, _ = await sm.republish(s["id"])
    assert ok and (await sm.repo.get(s["id"]))["message_id"] != old
    assert len(w.announce.sent) == 2


# --- web ---------------------------------------------------------------------------------------------------
def _seed(c, **extra):
    m = c.core.modules["sessions"]

    async def seed():
        sid = await m.repo.create({"game": "Valorant", "starts_at_utc": logic.to_iso(datetime.now(UTC) + timedelta(days=1)),
                                   "slots": 3, "organizer_id": "1", "channel_id": "555", **extra})
        await m.repo.set_participant(sid, "1", "going", "2026-12-01T10:00:00")
        await m.repo.set_participant(sid, "2", "waitlist", "2026-12-01T10:00:01")
        return sid
    return c.portal.call(seed)


def test_web_index_tabs(client_factory):
    with client_factory(["sessions"]) as c:
        r = c.get("/modules/sessions")
        assert r.status_code == 200
        for tab in ("prevues", "historique", "jeux", "reglages"):
            assert f'data-tab="{tab}"' in r.text and f'data-tab-panel="{tab}"' in r.text
        assert "Helldivers 2" in r.text and "Aucune session prévue" in r.text
        assert "Aucune session passée" in r.text and 'href="/modules/sessions/new"' in r.text
        _seed(c)
        page = c.get("/modules/sessions").text
        assert page.index("Prochaines sessions") < page.index('id="calendrier"')  # la liste avant la semaine
        r = c.get("/modules/sessions?semaine=1")
        assert "Valorant" in r.text and "1/3" in r.text


def test_web_new_page_has_defaults(client_factory):
    with client_factory(["sessions"]) as c:
        c.portal.call(lambda: c.core.modules["sessions"].update_config(default_slots=8, default_duration=90))
        r = c.get("/modules/sessions/new")
        assert r.status_code == 200 and 'class="back" href="/modules/sessions"' in r.text
        assert 'value="8"' in r.text and 'value="1h30"' in r.text and "Helldivers 2" in r.text
        assert c.core.modules["sessions"].home_action[1] == "/modules/sessions/new"


def test_web_create_errors(client_factory):
    with client_factory(["sessions"]) as c:
        r = c.post("/modules/sessions/create", data={"game": "", "when": "hier", "slots": "1"})
        assert r.status_code == 422 and 'action="/modules/sessions/create"' in r.text and 'value="hier"' in r.text
        assert "Indique le jeu" in r.text and "places" in r.text
        r = c.post("/modules/sessions/create", data={"game": "Valorant", "when": "samedi 21h", "slots": "5",
                                                     "duration": "2h"})
        assert r.status_code == 422 and ("hors ligne" in r.text or "désactivé" in r.text)


def test_web_games_and_config(client_factory):
    with client_factory(["sessions"]) as c:
        r = c.post("/modules/sessions/games", data={"name": "Deep Rock Galactic", "color": "#d98c1a",
                                                    "image_url": ""}, follow_redirects=False)
        assert r.status_code == 303
        m = c.core.modules["sessions"]
        g = c.portal.call(m.repo.game_by_name, "deep rock galactic")
        assert g["color"] == "#D98C1A"
        c.post("/modules/sessions/games", data={"name": "Deep Rock Galactic", "color": "#000000",
                                                "image_url": "https://exemple.fr/drg.png"})
        g = c.portal.call(m.repo.game_by_name, "Deep Rock Galactic")
        assert g["color"] == "#000000" and g["image_url"].endswith("drg.png")
        c.post("/modules/sessions/games", data={"name": "X", "image_url": "pas une url"})
        assert c.portal.call(m.repo.game_by_name, "X") is None
        c.post(f"/modules/sessions/games/{g['id']}/delete")
        assert c.portal.call(m.repo.game_by_name, "Deep Rock Galactic") is None

        r = c.post("/modules/sessions/config", data={"channel_id": "123", "voice_category_id": "456",
                                                     "create_role_id": "", "default_duration": "1h30",
                                                     "default_slots": "8", "remind_60": "on", "auto_thread": "on"},
                   follow_redirects=False)
        assert r.status_code == 303
        cfg = c.portal.call(m.get_config)
        assert cfg["channel_id"] == "123" and cfg["default_duration"] == 90 and cfg["default_slots"] == 8
        assert cfg["remind_60"] and not cfg["remind_15"] and not cfg["auto_voice"] and cfg["auto_thread"]
        c.post("/modules/sessions/config", data={"channel_id": "abc", "default_duration": "2h"})
        assert c.portal.call(m.get_config)["channel_id"] == "123"


def test_web_detail_and_actions(client_factory):
    with client_factory(["sessions"]) as c:
        sid = _seed(c, recurrence="weekly")
        r = c.get(f"/modules/sessions/{sid}")
        assert r.status_code == 200 and "Liste d'attente" in r.text and "Arrêter aussi les semaines suivantes" in r.text
        assert "Modifier l'heure" in r.text and "Republier l'annonce" in r.text
        r = c.post(f"/modules/sessions/{sid}/reschedule", data={"when": "n'importe quoi"}, follow_redirects=True)
        assert "Date non comprise" in r.text
        r = c.post(f"/modules/sessions/{sid}/reschedule", data={"when": "dans 3h"}, follow_redirects=True)
        assert "déplacée" in r.text
        r = c.post(f"/modules/sessions/{sid}/lock", follow_redirects=True)
        assert "Inscriptions fermées" in r.text
        r = c.post(f"/modules/sessions/{sid}/republish", follow_redirects=True)
        assert "hors ligne" in r.text
        r = c.post(f"/modules/sessions/{sid}/delete", follow_redirects=True)
        assert "avant de la retirer" in r.text
        r = c.post(f"/modules/sessions/{sid}/cancel", data={"stop_series": "on"}, follow_redirects=True)
        assert "annulée" in r.text
        m = c.core.modules["sessions"]
        row = c.portal.call(m.repo.get, sid)
        assert row["status"] == "cancelled" and row["recurrence"] == ""
        r = c.get("/modules/sessions")
        assert "Historique" in r.text
        c.post(f"/modules/sessions/{sid}/delete")
        assert c.portal.call(m.repo.get, sid) is None
        r = c.get("/modules/sessions/9999", follow_redirects=False)
        assert r.status_code == 303
