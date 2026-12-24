"""Tests du module Musique & radios (sans Discord, sans ffmpeg, sans réseau)."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
import pytest_asyncio

from discordiabot.core import Core
from discordiabot.db import Database
from discordiabot.modules.music import MODULE, MusicModule, logic
from discordiabot.modules.music import icy
from discordiabot.modules.music import module as music_module
from discordiabot.modules.music.cog import MusicCog
from discordiabot.modules.music.repo import MusicRepo
from discordiabot.modules.music.sources import FileSource, RadioSource, SourceError, Track
from discordiabot.modules.music.views import (
    BUTTON_RE, SELECT_RE, ControlButton, StationSelect, build_controls_view, now_playing_embed,
    parse_custom_id, stations_embed,
)

from conftest import make_settings

DJ_ROLE = 1700000000000000001
VOICE = 800000000000003003


# =====================================================================================
# Logique pure
# =====================================================================================
def test_module_metadata():
    assert MODULE is MusicModule
    assert MusicModule.name == "music" and MusicModule.icon == "🎵"
    assert MusicModule.title == "Musique & radios"


def test_default_stations_shape():
    names = [s[0] for s in logic.DEFAULT_STATIONS]
    assert 15 <= len(names) <= 25
    assert len(set(names)) == len(names)
    cats = {s[1] for s in logic.DEFAULT_STATIONS}
    assert cats == set(logic.CATEGORIES)
    for name, cat, url, home in logic.DEFAULT_STATIONS:
        logic.validate_station(name, cat, url, home)


def test_validate_station_ok():
    d = logic.validate_station("  FIP  ", "", "https://icecast.radiofrance.fr/fip-midfi.mp3", "", "")
    assert d == {"name": "FIP", "category": "Divers", "stream_url": "https://icecast.radiofrance.fr/fip-midfi.mp3",
                 "homepage": "", "logo_url": ""}


@pytest.mark.parametrize("name, url, home, logo, msg", [
    ("", "https://a.fr/x.mp3", "", "", "nom"),
    ("A", "", "", "", "obligatoire"),
    ("A", "ftp://a.fr/x", "", "", "http"),
    ("A", "javascript:alert(1)", "", "", "http"),
    ("A", "https://a.fr/x y", "", "", "http"),
    ("A", "https://" + "a" * 600, "", "", "http"),
    ("A", "https://a.fr/x.mp3", "nope", "", "site"),
    ("A", "https://a.fr/x.mp3", "", "file:///etc/passwd", "logo"),
])
def test_validate_station_errors(name, url, home, logo, msg):
    with pytest.raises(logic.ValidationError, match=msg):
        logic.validate_station(name, "Rock", url, home, logo)


@pytest.mark.parametrize("value, expected", [
    (50, 50), ("150", 150), (200, 150), (-1, 0), ("x", 50), (None, 50), (" 75 ", 75),
])
def test_clamp_volume(value, expected):
    assert logic.clamp_volume(value) == expected


@pytest.mark.parametrize("ct, ok", [
    ("audio/mpeg", True), ("audio/aacp; charset=x", True), ("application/vnd.apple.mpegurl", True),
    ("application/ogg", True), ("text/html", False), ("", False), (None, False),
])
def test_stream_content_type(ct, ok):
    assert logic.is_stream_content_type(ct) is ok


# --- permissions ---------------------------------------------------------------------
CFG = {"dj_role_id": str(DJ_ROLE), "dj_only": False}
CFG_DJ_ONLY = {"dj_role_id": str(DJ_ROLE), "dj_only": True}


@pytest.mark.parametrize("roles, perms, cfg, expected", [
    ([], None, {}, True),
    ([], None, CFG, True),
    ([], None, CFG_DJ_ONLY, False),
    ([DJ_ROLE], None, CFG_DJ_ONLY, True),
    ([], discord.Permissions(move_members=True), CFG_DJ_ONLY, True),
    ([], {"administrator": True}, CFG_DJ_ONLY, True),
    ([], None, {"dj_role_id": "", "dj_only": True}, True),  # pas de rôle choisi : réglage ignoré
])
def test_can_start(roles, perms, cfg, expected):
    assert logic.can_start(roles, perms, cfg) is expected


@pytest.mark.parametrize("user, roles, perms, cfg, starter, others, expected", [
    (1, [], None, CFG, 2, 0, True),          # seul : libre
    (1, [], None, CFG, 2, 3, False),         # d'autres écoutent, pas lanceur
    (1, [], None, CFG, 1, 3, True),          # lanceur
    ("1", [], None, CFG, 1, 3, True),
    (1, [DJ_ROLE], None, CFG, 2, 3, True),   # DJ
    (1, [], discord.Permissions(manage_channels=True), CFG, 2, 3, True),  # modérateur
    (1, [], None, CFG_DJ_ONLY, 1, 0, False),  # DJ exigé
    (1, [], None, {}, None, 2, False),       # lancée depuis le web, d'autres écoutent
])
def test_can_control(user, roles, perms, cfg, starter, others, expected):
    assert logic.can_control(user, roles, perms, cfg, starter, others) is expected


# --- départ automatique -----------------------------------------------------------------------
def test_empty_tracker_clock():
    now = [1000.0]
    t = logic.EmptyTracker(clock=lambda: now[0])
    assert t.update(2, 2) is False and t.empty_since is None
    assert t.update(0, 2) is False and t.empty_since == 1000.0
    now[0] += 60
    assert t.update(0, 2) is False
    assert t.remaining(2) == 60
    now[0] += 30
    assert t.update(1, 2) is False and t.empty_since is None  # quelqu'un revient : on repart à zéro
    assert t.update(0, 2) is False
    now[0] += 119
    assert t.update(0, 2) is False
    now[0] += 1
    assert t.update(0, 2) is True
    t.reset()
    assert t.remaining(2) is None
    assert logic.EmptyTracker(clock=lambda: 0.0).update(0, 0) is True


# --- autocomplétion -------------------------------------------------------------------------
STATIONS = [
    {"id": 1, "name": "NRJ", "category": "Hits FR", "enabled": 1},
    {"id": 2, "name": "FIP Électro", "category": "Électro", "enabled": 1},
    {"id": 3, "name": "SomaFM Beat Blender", "category": "Électro", "enabled": 1},
    {"id": 4, "name": "FIP", "category": "Jazz / Classique", "enabled": 1},
    {"id": 5, "name": "Ancienne", "category": "Rock", "enabled": 0},
]


def test_match_stations():
    assert [s["id"] for s in logic.match_stations(STATIONS, "")] == [1, 2, 3, 4]
    assert [s["id"] for s in logic.match_stations(STATIONS, "fip")] == [2, 4]
    assert [s["id"] for s in logic.match_stations(STATIONS, "electro")] == [2, 3]
    assert [s["id"] for s in logic.match_stations(STATIONS, "ÉLEC")] == [2, 3]
    assert logic.match_stations(STATIONS, "ancienne") == []
    assert logic.match_stations(STATIONS, "zzz") == []
    assert len(logic.match_stations(STATIONS * 10, "", limit=25)) == 25
    assert logic.choice_label(STATIONS[1]) == "FIP Électro · Électro"


def test_group_by_category_order():
    groups = logic.group_by_category(STATIONS + [{"id": 9, "name": "X", "category": "Zouk"}])
    assert [g for g, _ in groups] == ["Hits FR", "Électro", "Rock", "Jazz / Classique", "Zouk"]


@pytest.mark.parametrize("s, expected", [(10, "moins d'une minute"), (125, "2 min"), (3725, "1 h 02")])
def test_format_duration(s, expected):
    assert logic.format_duration(s) == expected


# =====================================================================================
# Métadonnées ICY
# =====================================================================================
def meta_block(text: str) -> bytes:
    raw = text.encode("utf-8")
    n = -(-len(raw) // 16)
    return bytes([n]) + raw.ljust(n * 16, b"\x00")


def test_parse_metadata():
    m = icy.parse_metadata(b"StreamTitle='Daft Punk - One More Time';StreamUrl='';\x00\x00")
    assert m == {"StreamTitle": "Daft Punk - One More Time", "StreamUrl": ""}
    assert icy.parse_metadata("StreamTitle='L'été indien';StreamUrl='';")["StreamTitle"] == "L'été indien"
    assert icy.parse_metadata(b"StreamTitle='\xe9t\xe9';")["StreamTitle"] == "été"  # repli latin-1


@pytest.mark.parametrize("raw, expected", [
    ("Artiste - Titre", "Artiste - Titre"), ("  a   b ", "a b"), ("", None), ("-", None),
    ("Now Playing info goes here", None), ("nrjaudio_418859 - nrjaudio_418859", None), (None, None),
])
def test_clean_title(raw, expected):
    assert icy.clean_title(raw) == expected


def test_icy_parser_split_chunks():
    metaint = 8
    stream = (b"A" * 8 + meta_block("StreamTitle='Un';") + b"B" * 8 + b"\x00" + b"C" * 8
              + meta_block("StreamTitle='Deux - Trois';"))
    p = icy.IcyParser(metaint)
    found = []
    for i in range(0, len(stream), 3):  # morceaux de 3 octets : coupures n'importe où
        found += p.feed(stream[i:i + 3])
    assert [f["StreamTitle"] for f in found] == ["Un", "Deux - Trois"]


def test_icy_parser_one_shot_and_invalid():
    p = icy.IcyParser(4)
    assert p.feed(b"xxxx" + meta_block("StreamTitle='Z';") + b"yy") == [{"StreamTitle": "Z"}]
    with pytest.raises(ValueError):
        icy.IcyParser(0)


@pytest.mark.asyncio
async def test_probe_stream_invalid_url_no_network():
    res = await icy.probe_stream("pas une url")
    assert res["ok"] is False and res["error"] == "adresse invalide"


class FakeContent:
    def __init__(self, data: bytes):
        self.data = data

    async def iter_chunked(self, n):
        for i in range(0, len(self.data), n):
            yield self.data[i:i + n]


class FakeResp:
    def __init__(self, status, headers, body=b""):
        self.status, self.headers, self.content = status, headers, FakeContent(body)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class FakeSession:
    def __init__(self, resp):
        self.resp, self.calls = resp, []

    def get(self, url, **kw):
        self.calls.append((url, kw))
        return self.resp


@pytest.mark.asyncio
async def test_probe_stream_reads_title():
    body = b"\x01" * 16 + meta_block("StreamTitle='Artiste - Chanson';") + b"\x02" * 100
    sess = FakeSession(FakeResp(200, {"Content-Type": "audio/mpeg", "icy-metaint": "16", "icy-name": "Radio X"}, body))
    res = await icy.probe_stream("https://radio.example/stream", session=sess)
    assert res["ok"] and res["title"] == "Artiste - Chanson" and res["name"] == "Radio X"
    assert sess.calls[0][1]["headers"]["Icy-MetaData"] == "1"


@pytest.mark.asyncio
@pytest.mark.parametrize("status, headers, error", [
    (404, {"Content-Type": "text/html"}, "HTTP 404"),
    (200, {"Content-Type": "text/html"}, "type inattendu"),
])
async def test_probe_stream_errors(status, headers, error):
    res = await icy.probe_stream("https://radio.example/x", session=FakeSession(FakeResp(status, headers)))
    assert res["ok"] is False and error in res["error"]


@pytest.mark.asyncio
async def test_probe_stream_without_metaint():
    sess = FakeSession(FakeResp(200, {"Content-Type": "application/vnd.apple.mpegurl"}, b"#EXTM3U"))
    res = await icy.probe_stream("https://radio.example/live.m3u8", session=sess)
    assert res["ok"] and res["title"] is None and res["error"] is None


# =====================================================================================
# Base, sources, module (objets factices)
# =====================================================================================
@pytest_asyncio.fixture
async def mod(tmp_path):
    core = Core(make_settings(tmp_path), Database(tmp_path / "m.db"))
    await core.start([MusicModule], with_bot=False)
    m: MusicModule = core.modules["music"]
    await core.db.set_module_enabled("music", True)
    m.audio_factory = lambda track, vol: FakeAudio(track, vol)
    m.title_fetcher = AsyncMock(return_value="Artiste - Titre")
    core.emit_log = AsyncMock()
    yield m
    await m.stop()
    await core.db.close()


@pytest.mark.asyncio
async def test_seed_once(mod):
    repo = mod.repo
    assert await repo.count() == len(logic.DEFAULT_STATIONS)
    for s in await repo.list():
        await repo.delete(s["id"])
    await mod.setup()  # déjà semé : l'admin a tout supprimé, on ne remet rien
    assert await repo.count() == 0
    assert (await mod.get_config())["stations_seeded"] is True


@pytest.mark.asyncio
async def test_repo_crud_and_move(mod):
    repo: MusicRepo = mod.repo
    a = await repo.add(logic.validate_station("A", "Zouk", "https://a.fr/a.mp3"))
    b = await repo.add(logic.validate_station("B", "Zouk", "https://a.fr/b.mp3"))
    zouk = lambda rows: [s["name"] for s in rows if s["category"] == "Zouk"]
    assert zouk(await repo.list()) == ["A", "B"]
    assert await repo.move(b, "up") is True
    assert zouk(await repo.list()) == ["B", "A"]
    assert await repo.move(b, "up") is False
    await repo.update(a, logic.validate_station("A2", "Zouk", "https://a.fr/a2.mp3"))
    assert (await repo.get(a))["name"] == "A2"
    await repo.set_enabled(a, False)
    assert all(s["id"] != a for s in await repo.list(enabled_only=True))
    assert (await repo.find("a2"))["id"] == a
    assert (await repo.find(str(b)))["id"] == b
    assert await repo.find("inconnue") is None
    assert await repo.get("x") is None


@pytest.mark.asyncio
async def test_radio_source_resolve(mod):
    src = mod.sources["radio"]
    t = await src.resolve("fip")
    assert isinstance(t, Track) and t.title == "FIP" and t.source == "radio" and t.station_id
    assert t.url_flux.startswith("https://")
    t2 = await src.resolve(str(t.station_id))
    assert t2.title == "FIP"
    with pytest.raises(SourceError, match="/radio url"):
        await src.resolve("https://flux.example/live.mp3")
    with pytest.raises(SourceError):
        await src.resolve("introuvable")
    with pytest.raises(SourceError):
        await src.resolve("")
    await mod.repo.set_enabled(t.station_id, False)
    with pytest.raises(SourceError, match="désactivée"):
        await src.resolve("FIP")


@pytest.mark.asyncio
async def test_file_source(tmp_path):
    folder = tmp_path / "music"
    folder.mkdir()
    name = "0123456789abcdef0123456789abcdef.mp3"
    (folder / name).write_bytes(b"x")
    rows = {"1": {"id": 1, "filename": name, "original_name": "Générique.mp3", "title": "Générique",
                  "artist": "Moi", "album": "", "duration": 61.0, "cover": ""},
            "2": {"id": 2, "filename": "../../etc/passwd", "original_name": "x", "title": "x",
                  "artist": "", "album": "", "duration": None, "cover": ""},
            "3": {"id": 3, "filename": "fedcba9876543210fedcba9876543210.mp3", "original_name": "absent",
                  "title": "absent", "artist": "", "album": "", "duration": None, "cover": ""}}

    async def lookup(q):
        return rows.get(q)

    src = FileSource(folder, lookup)
    t = await src.resolve("t:1")
    assert t.source == "file" and t.icy is False and t.url_flux.endswith(name) and t.track_id == 1
    assert t.label == "Moi – Générique" and not t.is_live
    for bad in ("2", "3", "", "t:9"):
        with pytest.raises(SourceError):
            await src.resolve(bad)


@pytest.mark.asyncio
async def test_radio_source_custom_lookup():
    src = RadioSource(AsyncMock(return_value=None))
    with pytest.raises(SourceError):
        await src.resolve("x")


# --- objets factices Discord -------------------------------------------------------------
class FakeAudio:
    def __init__(self, track, vol):
        self.track, self.volume = track, vol / 100


class FakeVC:
    def __init__(self, channel):
        self.channel = channel
        self.connected = True
        self.playing = False
        self.source = None
        self.after = None
        self.plays = 0

    def is_connected(self):
        return self.connected

    def is_playing(self):
        return self.playing

    def is_paused(self):
        return getattr(self, "paused", False)

    def pause(self):
        self.paused, self.playing = True, False

    def resume(self):
        self.paused, self.playing = False, True

    def play(self, source, after=None):
        self.source, self.after, self.playing, self.paused = source, after, True, False
        self.plays += 1

    def stop(self):
        self.playing = False

    async def move_to(self, channel):
        self.channel = channel

    async def disconnect(self, force=False):
        self.connected = False
        self.playing = False


def member(mid, *, roles=(), perms=None, bot=False, channel=None):
    return SimpleNamespace(id=mid, bot=bot, display_name=f"M{mid}", mention=f"<@{mid}>",
                           roles=[SimpleNamespace(id=r) for r in roles],
                           guild_permissions=perms or discord.Permissions.none(),
                           voice=SimpleNamespace(channel=channel) if channel else None)


class FakeVoiceChannel:
    def __init__(self, cid=VOICE, name="🔊│Général"):
        self.id, self.name, self.mention = cid, name, f"<#{cid}>"
        self.members: list = []
        self.vc = None
        self.guild = SimpleNamespace(voice_client=None)

    async def connect(self, timeout=None, self_deaf=False):
        self.vc = FakeVC(self)
        return self.vc


class FakeResponse:
    def __init__(self):
        self.messages, self._done = [], False

    def is_done(self):
        return self._done

    async def send_message(self, text=None, **kw):
        self._done = True
        self.messages.append((text, kw))

    async def defer(self, **kw):
        self._done = True


def interaction(user, values=None):
    resp = FakeResponse()
    followup = SimpleNamespace(send=AsyncMock(side_effect=lambda text=None, **kw: resp.messages.append((text, kw))))
    return SimpleNamespace(user=user, response=resp, followup=followup, data={"values": values or []},
                           client=None, guild=None)


def last_text(inter):
    return inter.response.messages[-1][0]


# --- lecture -----------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_play_stop_and_volume(mod):
    ch = FakeVoiceChannel()
    user = member(1, channel=ch)
    ch.members = [user]
    track = await mod.resolve("FIP")
    st = await mod.play(ch, track, user)
    assert st.volume == 20 and st.started_by_id == 1 and mod.vc.plays == 1
    assert mod.vc.source.volume == 0.2
    d = mod.state_dict()
    assert d["playing"] and d["station"] == "FIP" and d["listeners"] == ["M1"] and d["volume"] == 20
    assert await mod.set_volume(140) == 140 and mod.vc.source.volume == 1.4
    assert await mod.set_volume(999) == 150
    # changement de station : même connexion, volume conservé
    vc = mod.vc
    await mod.play(ch, await mod.resolve("NRJ"), user)
    assert mod.vc is vc and vc.plays == 2 and mod.state.volume == 150 and mod.state.track.title == "NRJ"
    assert await mod.stop(by=user) is True
    assert mod.state is None and vc.connected is False
    assert mod.state_dict()["playing"] is False
    assert mod.core.emit_log.await_count == 3
    assert all(c.args[1] == "music" for c in mod.core.emit_log.await_args_list)
    with pytest.raises(music_module.MusicError):
        await mod.set_volume(10)


@pytest.mark.asyncio
async def test_play_disabled_module(mod):
    await mod.core.db.set_module_enabled("music", False)
    with pytest.raises(music_module.MusicError, match="désactivé"):
        await mod.play(FakeVoiceChannel(), Track("x", "https://x.fr/a"), None)


@pytest.mark.asyncio
async def test_ffmpeg_missing_message(mod, monkeypatch):
    mod.audio_factory = music_module.default_audio_factory
    monkeypatch.setattr(music_module.shutil, "which", lambda name: None)
    ch = FakeVoiceChannel()
    with pytest.raises(music_module.MusicError, match="ffmpeg n'est pas installé sur la machine"):
        await mod.play(ch, Track("x", "https://x.fr/a"), None)
    assert ch.vc is None  # n'a même pas rejoint le salon
    with pytest.raises(music_module.MusicError, match="ffmpeg n'est pas installé"):
        music_module.default_audio_factory(Track("x", "https://x.fr/a"), 50)


def test_check_audio_stack_opus(monkeypatch):
    monkeypatch.setattr(music_module.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    monkeypatch.setattr(discord.opus, "is_loaded", lambda: False)
    monkeypatch.setattr(discord.opus, "_load_default", lambda: False)
    assert "Opus" in music_module.check_audio_stack()


@pytest.mark.asyncio
async def test_reconnect_three_times_then_stop(mod, monkeypatch):
    monkeypatch.setattr(music_module.asyncio, "sleep", AsyncMock())
    ch = FakeVoiceChannel()
    await mod.play(ch, await mod.resolve("FIP"), None)
    vc = mod.vc
    for i in range(3):
        await mod._on_audio_end(mod._gen, Exception("coupure"))
        assert mod.state is not None and mod.state.retries == i + 1
    assert vc.plays == 4
    await mod._on_audio_end(mod._gen, None)
    assert mod.state is None and vc.connected is False


@pytest.mark.asyncio
async def test_after_callback_ignored_after_stop(mod):
    ch = FakeVoiceChannel()
    await mod.play(ch, await mod.resolve("FIP"), None)
    old = mod._gen
    await mod.play(ch, await mod.resolve("NRJ"), None)  # changement : l'ancien rappel est ignoré
    await mod._on_audio_end(old, None)
    assert mod.state.track.title == "NRJ" and mod.state.retries == 0


@pytest.mark.asyncio
async def test_auto_leave_with_clock(mod):
    now = [0.0]
    mod.tracker = logic.EmptyTracker(clock=lambda: now[0])
    ch = FakeVoiceChannel()
    user = member(1)
    ch.members = [user, member(99, bot=True)]
    await mod.play(ch, await mod.resolve("FIP"), user)
    assert await mod.tick() is False
    ch.members = [member(99, bot=True)]  # seul le bot reste
    assert await mod.tick() is False
    now[0] = 119
    assert await mod.tick() is False
    now[0] = 120
    assert await mod.tick() is True
    assert mod.state is None


@pytest.mark.asyncio
async def test_always_on_channel_never_left(mod):
    now = [0.0]
    mod.tracker = logic.EmptyTracker(clock=lambda: now[0])
    ch = FakeVoiceChannel()
    await mod.update_config(always_on=True, always_on_channel_id=str(VOICE), leave_after=0)
    await mod.play(ch, await mod.resolve("FIP"), None)
    now[0] = 10_000
    assert await mod.tick() is False and mod.state is not None


@pytest.mark.asyncio
async def test_start_always_on(mod):
    ch = FakeVoiceChannel()
    fip = await mod.repo.find("FIP")
    mod.core.channel = lambda cid: ch if str(cid) == str(VOICE) else None
    assert await mod.start_always_on() is None and mod.state is None  # désactivé
    await mod.update_config(always_on=True, always_on_channel_id=str(VOICE), always_on_station_id=str(fip["id"]))
    assert await mod.start_always_on() is None
    assert mod.state.track.title == "FIP" and mod.state.started_by_name == "" and mod.state_dict()["started_by"] == "tableau de bord"
    await mod.update_config(always_on_channel_id="123")
    await mod.stop()
    assert await mod.start_always_on() == "Salon 24/7 introuvable."


@pytest.mark.asyncio
async def test_kicked_bot_clears_state(mod):
    ch = FakeVoiceChannel()
    await mod.play(ch, await mod.resolve("FIP"), None)
    mod.core.bot = SimpleNamespace(user=SimpleNamespace(id=42))
    await mod.handle_voice_state(SimpleNamespace(id=42), SimpleNamespace(channel=ch), SimpleNamespace(channel=None))
    assert mod.state is None and mod.vc is None


@pytest.mark.asyncio
async def test_icy_loop_updates_title(mod):
    ch = FakeVoiceChannel()
    await mod.play(ch, await mod.resolve("RFM"), None)
    for _ in range(100):
        if mod.state.title:
            break
        await asyncio.sleep(0.01)
    assert mod.state.title == "Artiste - Titre"
    mod.title_fetcher.assert_awaited()


# --- commandes (interactions factices) ---------------------------------------------------------------
@pytest.mark.asyncio
async def test_command_play_requires_voice(mod):
    inter = interaction(member(1))
    await mod.command_play(inter, "FIP")
    assert "Rejoins d'abord" in last_text(inter)


@pytest.mark.asyncio
async def test_command_play_and_permissions(mod):
    ch = FakeVoiceChannel()
    starter = member(1, channel=ch)
    other = member(2, channel=ch)
    dj = member(3, roles=[DJ_ROLE], channel=ch)
    mod_user = member(4, perms=discord.Permissions(move_members=True), channel=ch)
    ch.members = [starter, other, dj, mod_user]
    await mod.update_config(dj_role_id=str(DJ_ROLE))

    inter = interaction(starter)
    await mod.command_play(inter, "fip")
    assert "FIP" in last_text(inter) and mod.state.started_by_id == 1

    inter = interaction(other)
    await mod.command_stop(inter)
    assert "D'autres membres écoutent" in last_text(inter) and mod.state is not None
    inter = interaction(other)
    await mod.command_volume(inter, level=10)
    assert mod.state.volume == 20
    inter = interaction(other)
    await mod.command_play(inter, "NRJ")
    assert mod.state.track.title == "FIP"

    inter = interaction(dj)
    await mod.command_volume(inter, delta=10)
    assert mod.state.volume == 30 and "30 %" in last_text(inter)
    inter = interaction(mod_user)
    await mod.command_switch(inter, (await mod.repo.find("NRJ"))["id"])
    assert mod.state.track.title == "NRJ" and "NRJ" in last_text(inter)
    inter = interaction(starter)
    await mod.command_stop(inter)
    assert "D'autres" in last_text(inter)  # mod_user a relancé : starter n'est plus lanceur
    inter = interaction(mod_user)
    await mod.command_stop(inter)
    assert mod.state is None and "arrêtée" in last_text(inter)

    inter = interaction(other)
    await mod.command_stop(inter)
    assert "Aucune lecture" in last_text(inter)


@pytest.mark.asyncio
async def test_command_dj_only(mod):
    ch = FakeVoiceChannel()
    user = member(1, channel=ch)
    ch.members = [user]
    await mod.update_config(dj_role_id=str(DJ_ROLE), dj_only=True)
    inter = interaction(user)
    await mod.command_play(inter, "FIP")
    assert "rôle DJ" in last_text(inter) and mod.state is None


@pytest.mark.asyncio
async def test_command_alone_can_stop_web_session(mod):
    ch = FakeVoiceChannel()
    user = member(5, channel=ch)
    ch.members = [user]
    await mod.play(ch, await mod.resolve("FIP"), None)  # lancée depuis le web
    inter = interaction(user)
    await mod.command_stop(inter)
    assert mod.state is None


@pytest.mark.asyncio
async def test_command_play_unknown_and_disabled(mod):
    ch = FakeVoiceChannel()
    user = member(1, channel=ch)
    inter = interaction(user)
    await mod.command_play(inter, "Station fantôme")
    assert "introuvable" in last_text(inter)
    await mod.core.db.set_module_enabled("music", False)
    inter = interaction(user)
    await mod.command_play(inter, "FIP")
    assert "désactivé" in last_text(inter)


@pytest.mark.asyncio
async def test_command_play_ffmpeg_missing(mod, monkeypatch):
    mod.audio_factory = music_module.default_audio_factory
    monkeypatch.setattr(music_module.shutil, "which", lambda name: None)
    ch = FakeVoiceChannel()
    inter = interaction(member(1, channel=ch))
    await mod.command_play(inter, "FIP")
    assert "ffmpeg n'est pas installé sur la machine" in last_text(inter)


@pytest.mark.asyncio
async def test_autocomplete(mod):
    cog = MusicCog(mod)
    choices = await cog.station_autocomplete(interaction(member(1)), "jazz")
    names = [c.name for c in choices]
    assert {"FIP Jazz · Jazz / Classique", "TSF Jazz · Jazz / Classique"} <= set(names)
    assert all(c.value.isdigit() for c in choices)
    assert len(await cog.station_autocomplete(interaction(member(1)), "")) == 25
    assert [c.name for c in await cog.station_autocomplete(interaction(member(1)), "lofi")][0].startswith("Lofi")


@pytest.mark.asyncio
async def test_info_payload(mod):
    payload = await mod.info_payload()
    assert payload["view"] is None and "Aucune radio" in payload["embed"].description
    ch = FakeVoiceChannel()
    await mod.play(ch, await mod.resolve("FIP"), member(1))
    mod.title_fetcher.return_value = "Un titre"
    mod.state.title = "Un titre"
    payload = await mod.info_payload()
    assert payload["embed"].title == "🎵 FIP" and "Un titre" in payload["embed"].description
    ids = [getattr(i, "custom_id", None) for i in payload["view"].children]
    assert ids == ["rbot:music:stop", "rbot:music:voldown", "rbot:music:volup", "rbot:music:switch"]


def test_regex_dynamic_items():
    for action in ("stop", "voldown", "volup"):
        assert BUTTON_RE.fullmatch(f"rbot:music:{action}")
        assert parse_custom_id(f"rbot:music:{action}") == action
    assert SELECT_RE.fullmatch("rbot:music:switch") and parse_custom_id("rbot:music:switch") == "switch"
    for bad in ("rbot:music:play", "rbot:music:stop:1", "rbot:tv:lock:1", "", "xrbot:music:stop"):
        assert parse_custom_id(bad) is None
    assert ControlButton.__discord_ui_compiled_template__.pattern == BUTTON_RE.pattern
    assert StationSelect.__discord_ui_compiled_template__.pattern == SELECT_RE.pattern


def test_controls_view_limits():
    many = [{"id": i, "name": f"S{i}", "category": "Rock"} for i in range(40)]
    view = build_controls_view(many)
    select = view.children[-1]
    assert len(select.item.options) == 25
    assert len(build_controls_view([]).children) == 3


@pytest.mark.asyncio
async def test_dynamic_items_callbacks(mod):
    ch = FakeVoiceChannel()
    user = member(1, channel=ch)
    ch.members = [user]
    await mod.play(ch, await mod.resolve("FIP"), user)
    client = SimpleNamespace(core=mod.core)
    inter = interaction(user)
    inter.client = client
    await ControlButton("volup").callback(inter)
    assert mod.state.volume == 30
    nrj = await mod.repo.find("NRJ")
    inter = interaction(user, values=[str(nrj["id"])])
    inter.client = client
    await StationSelect().callback(inter)
    assert mod.state.track.title == "NRJ"
    inter = interaction(user)
    inter.client = client
    await ControlButton("stop").callback(inter)
    assert mod.state is None


def test_embeds():
    e = now_playing_embed({"playing": False})
    assert "Aucune radio" in e.description
    e = stations_embed(STATIONS)
    assert [f.name for f in e.fields] == ["Hits FR", "Électro", "Jazz / Classique"]
    assert "Aucune station" in stations_embed([]).description


# =====================================================================================
# Pages web
# =====================================================================================
def test_web_pages(client_factory):
    with client_factory(["music"]) as c:
        r = c.get("/modules/music")
        assert r.status_code == 200
        html = r.text
        for text in ("Musique &amp; radios", "Lecteur", "Stations", "Réglages", "Aucune lecture en cours", "Bibliothèque", "Déposez vos fichiers",
                     "Tester le flux", "Lancer la radio", "Enregistrer les réglages", "Radio Classique"):
            assert text in html
        assert c.get("/modules/music/state").json()["playing"] is False


def test_web_play_offline_flash(client_factory):
    with client_factory(["music"]) as c:
        c.post("/modules/music/toggle")
        r = c.post("/modules/music/play", data={"channel_id": str(VOICE), "station_id": "1"})
        assert r.status_code == 200 and "hors ligne" in r.text
        r = c.post("/modules/music/stop")
        assert "Aucune lecture en cours" in r.text
        r = c.post("/modules/music/volume", data={"volume": "30"})
        assert "Aucune lecture en cours" in r.text


def test_web_station_crud(client_factory):
    with client_factory(["music"]) as c:
        r = c.post("/modules/music/stations/add", data={"name": "Ma radio", "category": "Zouk",
                                                         "stream_url": "https://flux.example/live.mp3"})
        assert "Station ajoutée : Ma radio" in r.text and "Zouk" in r.text
        r = c.post("/modules/music/stations/add", data={"name": "X", "stream_url": "ftp://bad"})
        assert "http://" in r.text
        import asyncio as aio
        rows = aio.run(_rows(c))
        sid = next(s["id"] for s in rows if s["name"] == "Ma radio")
        r = c.post(f"/modules/music/stations/{sid}", data={"name": "Ma radio 2", "category": "Zouk",
                                                            "stream_url": "https://flux.example/2.mp3"})
        assert "Station enregistrée : Ma radio 2" in r.text
        r = c.post(f"/modules/music/stations/{sid}/toggle")
        assert "désactivée" in r.text
        r = c.post(f"/modules/music/stations/{sid}/move", data={"dir": "up"})
        assert r.status_code == 200
        r = c.post(f"/modules/music/stations/{sid}/delete")
        assert "Station supprimée" in r.text
        r = c.post("/modules/music/stations/99999/delete")
        assert "introuvable" in r.text


async def _rows(c):
    db = Database(c.core.db.path)
    await db.connect()
    try:
        return await db.fetchall("SELECT * FROM music_stations")
    finally:
        await db.close()


def test_web_station_test(client_factory, monkeypatch):
    from discordiabot.modules.music import web as music_web

    async def fake_probe(url, **kw):
        if "fip" in url:
            return {"ok": True, "status": 200, "content_type": "audio/mpeg", "title": "Chanson", "error": None}
        return {"ok": False, "status": 404, "content_type": "text/html", "title": None,
                "error": "le serveur a répondu HTTP 404"}

    monkeypatch.setattr(music_web.icy, "probe_stream", fake_probe)
    with client_factory(["music"]) as c:
        rows = asyncio.run(_rows(c))
        fip = next(s["id"] for s in rows if s["name"] == "FIP")
        nrj = next(s["id"] for s in rows if s["name"] == "NRJ")
        r = c.post(f"/modules/music/stations/{fip}/test")
        assert "flux joignable (HTTP 200 · audio/mpeg · « Chanson »)" in r.text
        r = c.post(f"/modules/music/stations/{nrj}/test")
        assert "flux injoignable" in r.text and "404" in r.text


def test_web_settings(client_factory):
    with client_factory(["music"]) as c:
        r = c.post("/modules/music/settings", data={
            "dj_role_id": str(DJ_ROLE), "dj_only": "on", "leave_after": "500", "default_volume": "300",
            "always_on": "on", "always_on_channel_id": "", "announce_channel_id": "abc",
            "icy_interval": "1",
        })
        assert r.status_code == 200 and "Choisissez un salon" in r.text
        cfg = asyncio.run(_cfg(c))
        assert cfg["dj_role_id"] == str(DJ_ROLE) and cfg["dj_only"] is True
        assert cfg["leave_after"] == 120 and cfg["default_volume"] == 150
        assert cfg["announce_channel_id"] == "" and cfg["icy_enabled"] is False and cfg["icy_interval"] == 10
        r = c.post("/modules/music/settings", data={"leave_after": "3", "icy_enabled": "on"})
        assert "Réglages enregistrés." in r.text


async def _cfg(c):
    db = Database(c.core.db.path)
    await db.connect()
    try:
        return (await db.get_module_row("music"))["config"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_cog_registers_radio_group(mod):
    from discord.ext import commands

    bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
    await bot.add_cog(MusicCog(mod))
    group = bot.tree.get_command("radio")
    assert group is not None
    assert sorted(c.name for c in group.commands) == ["info", "jouer", "liste", "stop", "url", "volume"]
    musique = bot.tree.get_command("musique")
    assert sorted(c.name for c in musique.commands) == ["boucle", "file", "jouer", "melanger", "pause",
                                                         "reprendre", "suivant"]
    vol = next(c for c in group.commands if c.name == "volume")
    p = vol.parameters[0]
    assert (p.min_value, p.max_value) == (0, 150)
    await bot.close()


# =====================================================================================
# Liens libres : anti-SSRF, listes m3u/pls
# =====================================================================================
from discordiabot.modules.music import library, netguard  # noqa: E402


def resolver_for(mapping):
    async def resolver(host, port):
        if host not in mapping:
            raise OSError("introuvable")
        return mapping[host]
    return resolver


PUBLIC = resolver_for({"radio.example": ["93.184.216.34"], "cdn.example": ["2606:2800:220:1::1"],
                       "evil.example": ["93.184.216.34", "10.0.0.5"], "rebind.example": ["127.0.0.1"],
                       "meta.example": ["169.254.169.254"]})


@pytest.mark.parametrize("ip, ok", [
    ("93.184.216.34", True), ("2606:2800:220:1::1", True), ("127.0.0.1", False), ("10.1.2.3", False),
    ("172.16.0.1", False), ("172.31.255.255", False), ("192.168.1.10", False), ("::1", False),
    ("fe80::1", False), ("fc00::1", False), ("169.254.169.254", False), ("0.0.0.0", False),
    ("100.64.0.1", False), ("224.0.0.1", False), ("::ffff:127.0.0.1", False), ("pas-une-ip", False),
])
def test_is_public_ip(ip, ok):
    assert netguard.is_public_ip(ip) is ok


@pytest.mark.asyncio
@pytest.mark.parametrize("url", [
    "http://127.0.0.1/stream", "http://localhost:8000/x", "http://10.0.0.1/x", "http://192.168.1.2/x",
    "http://172.20.0.3/x", "http://[::1]/x", "http://[fe80::1]/x", "http://rebind.example/x",
    "http://evil.example/x", "http://meta.example/latest", "ftp://radio.example/x", "file:///etc/passwd",
    "http://user:pass@radio.example/x", "http://radio.example:22/x", "http://inconnu.example/x",
    "http://box.local/x", "", "javascript:alert(1)",
])
async def test_check_url_refuses(url):
    with pytest.raises(netguard.UnsafeUrl):
        await netguard.check_url(url, PUBLIC)


@pytest.mark.asyncio
async def test_check_url_accepts_public():
    assert await netguard.check_url("https://radio.example/live.mp3", PUBLIC) == "https://radio.example/live.mp3"
    assert await netguard.check_url("http://cdn.example:8000/a", PUBLIC)
    assert await netguard.check_url("http://93.184.216.34/a", PUBLIC)


def test_parse_playlist():
    m3u = "#EXTM3U\n#EXTINF:-1,Radio\nhttp://radio.example/a.mp3\n\nhttps://radio.example/b.mp3\n"
    assert netguard.parse_playlist(m3u) == ["http://radio.example/a.mp3", "https://radio.example/b.mp3"]
    pls = "[playlist]\nNumberOfEntries=2\nFile1=http://radio.example/1\nTitle1=Un\nFile2=http://radio.example/2\n"
    assert netguard.parse_playlist(pls) == ["http://radio.example/1", "http://radio.example/2"]
    assert netguard.parse_playlist("relatif.mp3\n", "http://radio.example/dir/list.m3u") == \
        ["http://radio.example/dir/relatif.mp3"]
    assert netguard.parse_playlist("file:///etc/passwd\nftp://x/y") == []
    assert netguard.is_hls("#EXTM3U\n#EXT-X-VERSION:3\nseg.ts")
    assert netguard.looks_like_playlist("http://a/b.pls", "text/plain")
    assert netguard.looks_like_playlist("http://a/b", "audio/x-scpls")
    assert not netguard.looks_like_playlist("http://a/b.mp3", "audio/mpeg")


class _Body:
    def __init__(self, data):
        self.data = data

    async def read(self, n=-1):
        return self.data if n < 0 else self.data[:n]


class RouteResp:
    def __init__(self, status, headers=None, body=b""):
        self.status, self.headers, self.content = status, headers or {}, _Body(body)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class RouteSession:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, **kw):
        self.calls.append(url)
        assert kw.get("allow_redirects") is False
        return self.routes[url]


@pytest.mark.asyncio
async def test_resolve_stream_playlist_and_redirects():
    sess = RouteSession({
        "http://radio.example/list.pls": RouteResp(200, {"Content-Type": "audio/x-scpls"},
                                                   b"[playlist]\nFile1=http://radio.example/go\n"),
        "http://radio.example/go": RouteResp(302, {"Location": "https://cdn.example/live.mp3"}),
        "https://cdn.example/live.mp3": RouteResp(200, {"Content-Type": "audio/mpeg", "icy-name": "Ma Radio"}),
    })
    res = await netguard.resolve_stream("http://radio.example/list.pls", session=sess, resolver=PUBLIC)
    assert res.url == "https://cdn.example/live.mp3" and res.name == "Ma Radio" and not res.hls
    assert netguard.describe(res) == "Ma Radio"


@pytest.mark.asyncio
async def test_resolve_stream_refusals():
    # redirection vers une adresse privée
    sess = RouteSession({"http://radio.example/a": RouteResp(301, {"Location": "http://127.0.0.1:8080/admin"})})
    with pytest.raises(netguard.UnsafeUrl, match="privées"):
        await netguard.resolve_stream("http://radio.example/a", session=sess, resolver=PUBLIC)
    assert sess.calls == ["http://radio.example/a"]  # jamais contactée
    # liste m3u dont l'entrée est privée
    sess = RouteSession({"http://radio.example/l.m3u": RouteResp(200, {"Content-Type": "audio/x-mpegurl"},
                                                                 b"http://192.168.0.10/stream\n")})
    with pytest.raises(netguard.UnsafeUrl, match="privées"):
        await netguard.resolve_stream("http://radio.example/l.m3u", session=sess, resolver=PUBLIC)
    # pas un flux audio
    sess = RouteSession({"http://radio.example/page": RouteResp(200, {"Content-Type": "text/html"})})
    with pytest.raises(netguard.UnsafeUrl, match="pas un flux audio"):
        await netguard.resolve_stream("http://radio.example/page", session=sess, resolver=PUBLIC)
    # boucle de redirections
    loop_routes = {f"http://radio.example/{i}": RouteResp(302, {"Location": f"http://radio.example/{i + 1}"})
                   for i in range(10)}
    with pytest.raises(netguard.UnsafeUrl, match="redirections"):
        await netguard.resolve_stream("http://radio.example/0", session=RouteSession(loop_routes), resolver=PUBLIC)
    # liste vide, HTTP 404
    sess = RouteSession({"http://radio.example/v.m3u": RouteResp(200, {"Content-Type": "audio/x-mpegurl"}, b"#EXTM3U\n"),
                         "http://radio.example/404": RouteResp(404)})
    with pytest.raises(netguard.UnsafeUrl, match="aucun flux"):
        await netguard.resolve_stream("http://radio.example/v.m3u", session=sess, resolver=PUBLIC)
    with pytest.raises(netguard.UnsafeUrl, match="404"):
        await netguard.resolve_stream("http://radio.example/404", session=sess, resolver=PUBLIC)


@pytest.mark.asyncio
async def test_resolve_stream_hls_kept():
    sess = RouteSession({"https://cdn.example/live.m3u8": RouteResp(
        200, {"Content-Type": "application/vnd.apple.mpegurl"}, b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nlow.m3u8\n")})
    res = await netguard.resolve_stream("https://cdn.example/live.m3u8", session=sess, resolver=PUBLIC)
    assert res.hls and res.url == "https://cdn.example/live.m3u8"


@pytest.mark.parametrize("roles, perms, mode, expected", [
    ([], None, "dj", False), ([DJ_ROLE], None, "dj", True), ([], discord.Permissions(manage_guild=True), "dj", True),
    ([], None, "all", True), ([DJ_ROLE], None, "mods", False), ([], {"administrator": True}, "mods", True),
    ([], None, None, False),
])
def test_can_use_url(roles, perms, mode, expected):
    assert logic.can_use_url(roles, perms, {"dj_role_id": str(DJ_ROLE), "free_urls": mode}) is expected


def fake_stream(url="https://cdn.example/live.mp3", name="Flux test"):
    async def resolver(u):
        if "prive" in u:
            raise netguard.UnsafeUrl("Les adresses locales ou privées sont refusées.")
        return netguard.ResolvedStream(url, "audio/mpeg", name)
    return resolver


@pytest.mark.asyncio
async def test_command_url_permissions_and_history(mod):
    mod.url_resolver = fake_stream()
    ch = FakeVoiceChannel()
    user, dj = member(1, channel=ch), member(2, roles=[DJ_ROLE], channel=ch)
    ch.members = [user]
    await mod.update_config(dj_role_id=str(DJ_ROLE))
    inter = interaction(user)
    await mod.command_url(inter, "https://radio.example/x")
    assert "réservés" in last_text(inter) and mod.state is None
    inter = interaction(dj)
    await mod.command_url(inter, "http://prive.example/x")
    assert "privées" in last_text(inter) and mod.state is None
    inter = interaction(dj)
    await mod.command_url(inter, "https://radio.example/x")
    assert mod.state.track.source == "url" and mod.state.track.title == "Flux test"
    hist = await mod.repo.list_history()
    assert hist[0]["url"] == "https://cdn.example/live.mp3" and hist[0]["played_by"] == "M2"
    await mod.update_config(free_urls="all")
    for i in range(25):
        await mod.repo.add_history(f"https://radio.example/{i}", "x", "y")
    assert len(await mod.repo.list_history()) == 20


# =====================================================================================
# Bibliothèque : envoi, tags, file d'attente
# =====================================================================================
def make_wav(path, seconds=1, title=None, artist=None, album=None, cover=None):
    import wave

    from mutagen.id3 import APIC, TALB, TIT2, TPE1
    from mutagen.wave import WAVE

    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * 8000 * seconds)
    a = WAVE(str(path))
    a.add_tags()
    for frame, value in ((TIT2, title), (TPE1, artist), (TALB, album)):
        if value:
            a.tags.add(frame(encoding=3, text=value))
    if cover:
        a.tags.add(APIC(encoding=3, mime="image/png", type=3, desc="", data=cover))
    a.save()
    return path


def test_read_tags_wav(tmp_path):
    p = make_wav(tmp_path / "a.wav", 2, "Titre é", "Artiste", "Album", cover=b"\x89PNG data")
    tags = library.read_tags(p)
    assert tags == {"title": "Titre é", "artist": "Artiste", "album": "Album", "duration": 2.0,
                    "cover": (b"\x89PNG data", "image/png")}
    bare = library.read_tags(make_wav(tmp_path / "b.wav"))
    assert bare["title"] is None and bare["cover"] is None and bare["duration"] == 1.0
    (tmp_path / "c.mp3").write_bytes(b"ceci n'est pas de l'audio" * 10)
    with pytest.raises(library.LibraryError, match="illisible"):
        library.read_tags(tmp_path / "c.mp3")


def test_read_tags_simulated_mutagen(monkeypatch, tmp_path):
    import mutagen

    class FakeMP4Cover(bytes):
        imageformat = 14

    class Fake:
        tags = {"\xa9nam": ["Chanson"], "\xa9ART": ["Groupe"], "\xa9alb": ["Disque"], "covr": [FakeMP4Cover(b"img")]}
        info = SimpleNamespace(length=183.4)

    monkeypatch.setattr(mutagen, "File", lambda path: Fake())
    tags = library.read_tags(tmp_path / "x.m4a")
    assert tags["title"] == "Chanson" and tags["artist"] == "Groupe" and tags["album"] == "Disque"
    assert tags["duration"] == 183.4 and tags["cover"] == (b"img", "image/png")


@pytest.mark.parametrize("raw, expected", [
    ("chanson.mp3", "chanson.mp3"), ("../../etc/passwd", "passwd"), ("C:\\Users\\x\\a b.flac", "a b.flac"),
    ("a\x00b\nc.ogg", "abc.ogg"), ("", "fichier"), ("...", "fichier"), ("x" * 300 + ".mp3", "x" * 120),
])
def test_safe_display_name(raw, expected):
    assert library.safe_display_name(raw) == expected


@pytest.mark.parametrize("name, ok", [
    ("a.mp3", True), ("a.OGG", True), ("a.opus", True), ("a.flac", True), ("a.m4a", True), ("a.wav", True),
    ("a.exe", False), ("a.mp3.php", False), ("a", False), ("a.html", False), (".mp3", False),
])
def test_extension_of(name, ok):
    if ok:
        assert library.extension_of(name) == "." + name.rsplit(".", 1)[1].lower()
    else:
        with pytest.raises(library.LibraryError):
            library.extension_of(name)


def test_save_stream_limits(tmp_path):
    import io

    name, size = library.save_stream(io.BytesIO(b"x" * 1000), tmp_path, ".mp3", 2000)
    assert size == 1000 and (tmp_path / name).is_file()
    assert len(name) == 36 and name.endswith(".mp3")
    with pytest.raises(library.LibraryError, match="trop volumineux"):
        library.save_stream(io.BytesIO(b"x" * 3000), tmp_path, ".mp3", 2000)
    with pytest.raises(library.LibraryError, match="vide"):
        library.save_stream(io.BytesIO(b""), tmp_path, ".mp3", 2000)
    assert sorted(p.name for p in tmp_path.iterdir()) == [name]  # pas de fichier temporaire laissé
    for bad in ("../x.mp3", "abc.mp3", name.replace(".mp3", "/.mp3")):
        with pytest.raises(library.LibraryError):
            library.resolve_in(tmp_path, bad)


@pytest.mark.parametrize("seconds, expected", [(None, "—"), (0, "—"), (61, "1:01"), (3725.4, "1:02:05")])
def test_format_length(seconds, expected):
    assert library.format_length(seconds) == expected


def test_queue_logic():
    q = logic.Queue()
    assert q.advance() is None and q.current is None
    assert q.reset(["a", "b", "c"]) == "a"
    assert q.advance() == "b" and q.advance() == "c" and q.advance() is None
    q.reset(["a", "b"])
    q.loop = "track"
    assert q.advance() == "a" and q.advance(manual=True) == "b"
    q.loop = "queue"
    assert q.advance() == "a"
    assert q.cycle_loop() == "off" and q.cycle_loop() == "track" and q.cycle_loop() == "queue"
    q.loop = "off"
    q.reset(["a", "b", "c", "d"])
    assert q.add(["e"]) == 1 and q.upcoming == ["b", "c", "d", "e"]
    assert q.remove(0) is None  # titre en cours
    assert q.remove(2) == "c" and q.items == ["a", "b", "d", "e"]
    assert q.move(3, 1) and q.items == ["a", "e", "b", "d"] and q.current == "a"
    q.advance()
    assert q.move(1, 3) and q.current == "e" and q.index == 3
    assert not q.move(0, 9)


def test_queue_shuffle_fixed_rng():
    import random

    q = logic.Queue()
    q.reset(list(range(10)))
    q.advance()
    q.shuffle(random.Random(42))
    assert q.items[:2] == [0, 1] and sorted(q.items) == list(range(10))
    expected = list(range(2, 10))
    random.Random(42).shuffle(expected)
    assert q.items[2:] == expected


def test_parse_library_ref():
    assert logic.parse_library_ref("t:12") == ("track", 12)
    assert logic.parse_library_ref("p:3") == ("playlist", 3)
    assert logic.parse_library_ref("x:3") is None and logic.parse_library_ref("t:") is None


async def add_tracks(mod, tmp_path, n=3):
    import io

    ids = []
    for i in range(n):
        path = make_wav(tmp_path / f"src{i}.wav", 1, f"Chanson {i}", "Groupe", "Album")
        with open(path, "rb") as fh:
            row = await mod.import_upload(f"../dossier/chanson{i}.wav", io.BytesIO(fh.read()))
        ids.append(row["id"])
    return ids


@pytest.mark.asyncio
async def test_import_upload(mod, tmp_path):
    import io

    ids = await add_tracks(mod, tmp_path, 1)
    row = await mod.repo.get_track(ids[0])
    assert row["title"] == "Chanson 0" and row["artist"] == "Groupe" and row["duration"] == 1.0
    assert row["original_name"] == "chanson0.wav" and row["filename"] != "chanson0.wav"
    assert (mod.music_dir / row["filename"]).is_file()
    with pytest.raises(library.LibraryError, match="Type de fichier refusé"):
        await mod.import_upload("virus.exe", io.BytesIO(b"x"))
    with pytest.raises(library.LibraryError, match="illisible"):
        await mod.import_upload("faux.mp3", io.BytesIO(b"pas de l'audio" * 50))
    await mod.update_config(max_upload_mb=1)
    with pytest.raises(library.LibraryError, match="trop volumineux"):
        await mod.import_upload("gros.mp3", io.BytesIO(b"x" * (1024 * 1024 + 1)))
    assert sorted(p.name for p in mod.music_dir.iterdir() if p.is_file()) == [row["filename"]]
    deleted = await mod.delete_track(ids[0])
    assert deleted and not (mod.music_dir / row["filename"]).exists()


@pytest.mark.asyncio
async def test_queue_playback(mod, tmp_path, monkeypatch):
    import random

    ids = await add_tracks(mod, tmp_path, 3)
    pid = await mod.repo.create_playlist("Soirée")
    for tid in ids:
        await mod.repo.add_to_playlist(pid, tid)
    ch = FakeVoiceChannel()
    user = member(1, channel=ch)
    ch.members = [user]
    inter = interaction(user)
    await mod.command_library(inter, f"p:{pid}")
    assert mod.state.mode == "queue" and mod.state.track.title == "Chanson 0" and len(mod.queue) == 3
    inter = interaction(user)
    await mod.command_library(inter, f"t:{ids[0]}")
    assert "Ajouté" in last_text(inter) and len(mod.queue) == 4
    # fin naturelle du titre : suivant automatique
    await mod._on_audio_end(mod._gen, None)
    assert mod.state.track.title == "Chanson 1"
    # boucle sur le titre
    await mod.set_loop("track")
    await mod._on_audio_end(mod._gen, None)
    assert mod.state.track.title == "Chanson 1"
    # suivant manuel ignore la boucle titre
    inter = interaction(user)
    await mod.command_queue_action(inter, "next")
    assert mod.state.track.title == "Chanson 2" and "Chanson 2" in last_text(inter)
    # pause / reprise
    inter = interaction(user)
    await mod.command_queue_action(inter, "pause")
    assert mod.state.paused and "pause" in last_text(inter)
    await mod.command_queue_action(interaction(user), "resume")
    assert not mod.state.paused
    # mélange déterministe
    mod.rng = random.Random(1)
    await mod.command_queue_action(interaction(user), "shuffle")
    # répétition de la file : après le dernier on revient au premier
    await mod.set_loop("queue")
    await mod._on_audio_end(mod._gen, None)
    await mod._on_audio_end(mod._gen, None)
    assert mod.queue.index == 0
    # lancer une radio vide la file
    await mod.play(ch, await mod.resolve("FIP"), user)
    assert mod.state.mode == "radio" and len(mod.queue) == 0
    with pytest.raises(music_module.MusicError):
        await mod.skip()
    with pytest.raises(music_module.MusicError, match="pause"):
        await mod.set_paused(True)


@pytest.mark.asyncio
async def test_queue_end_stops(mod, tmp_path):
    ids = await add_tracks(mod, tmp_path, 1)
    ch = FakeVoiceChannel()
    tracks, label = await mod.resolve_library(f"t:{ids[0]}")
    assert "Chanson 0" in label
    await mod.play_queue(ch, tracks, None)
    await mod._on_audio_end(mod._gen, None)
    assert mod.state is None


@pytest.mark.asyncio
async def test_queue_skips_broken_files(mod, tmp_path, monkeypatch):
    ids = await add_tracks(mod, tmp_path, 2)
    ch = FakeVoiceChannel()
    tracks, _ = await mod.resolve_library(f"t:{ids[0]}")
    tracks += (await mod.resolve_library(f"t:{ids[1]}"))[0]
    await mod.play_queue(ch, tracks, None)
    await mod.set_loop("track")
    await mod._on_audio_end(mod._gen, Exception("fichier illisible"))  # erreur : on passe au suivant
    assert mod.state.track.title == "Chanson 1"


@pytest.mark.asyncio
async def test_queue_embed_and_controls(mod, tmp_path):
    from discordiabot.modules.music.views import queue_embed

    assert "vide" in queue_embed(mod.state_dict()).description
    ids = await add_tracks(mod, tmp_path, 2)
    ch = FakeVoiceChannel()
    tracks = [(await mod.resolve_library(f"t:{i}"))[0][0] for i in ids]
    await mod.play_queue(ch, tracks, member(1))
    e = queue_embed(mod.state_dict())
    assert "▶️ Groupe – Chanson 0" in e.description and "2. Groupe – Chanson 1" in e.description
    payload = await mod.info_payload()
    ids_ = [i.custom_id for i in payload["view"].children]
    assert ids_ == ["rbot:music:pause", "rbot:music:next", "rbot:music:stop", "rbot:music:loop",
                    "rbot:music:shuffle", "rbot:music:voldown", "rbot:music:volup"]
    assert "À suivre (1)" in [f.name for f in payload["embed"].fields]


@pytest.mark.asyncio
async def test_library_autocomplete(mod, tmp_path):
    ids = await add_tracks(mod, tmp_path, 2)
    await mod.repo.create_playlist("Chill du soir")
    cog = MusicCog(mod)
    choices = await cog.library_autocomplete(interaction(member(1)), "")
    assert choices[0].name.startswith("📜 Chill du soir") and choices[0].value.startswith("p:")
    assert {c.value for c in choices[1:]} == {f"t:{i}" for i in ids}
    choices = await cog.library_autocomplete(interaction(member(1)), "groupe chanson 1")
    assert [c.value for c in choices] == [f"t:{ids[1]}"]


def test_new_button_regex():
    for action in ("pause", "next", "loop", "shuffle"):
        assert parse_custom_id(f"rbot:music:{action}") == action


# =====================================================================================
# Web : bibliothèque, listes, file d'attente, historique
# =====================================================================================
def test_web_upload_and_library(client_factory, tmp_path):
    src = make_wav(tmp_path / "x.wav", 1, "Morceau web", "Artiste web", cover=b"\x89PNG img")
    with client_factory(["music"]) as c:
        with open(src, "rb") as fh:
            r = c.post("/modules/music/library/upload", files=[
                ("files", ("../../evil/Morceau.wav", fh.read(), "audio/wav")),
                ("files", ("script.php", b"<?php", "application/x-php")),
            ])
        assert "1 titre ajouté" in r.text and "script.php : Type de fichier refusé" in r.text
        assert "Morceau web" in r.text and "Artiste web" in r.text
        rows = asyncio.run(_tracks(c))
        assert len(rows) == 1 and rows[0]["original_name"] == "Morceau.wav"
        tid = rows[0]["id"]
        r = c.get(f"/modules/music/library/{tid}/cover")
        assert r.status_code == 200 and r.content == b"\x89PNG img"
        assert c.get("/modules/music/library/999/cover").status_code == 404
        r = c.post(f"/modules/music/library/{tid}", data={"title": "Nouveau titre", "artist": "X", "album": "Y"})
        assert "Titre enregistré : Nouveau titre" in r.text
        r = c.post("/modules/music/playlists/create", data={"name": "Ma liste"})
        assert "Liste créée : Ma liste" in r.text
        r = c.post(f"/modules/music/library/{tid}/to-playlist", data={"playlist_id": "1"})
        assert "ajouté à « Ma liste »" in r.text
        r = c.post("/modules/music/playlists/1/rename", data={"name": "Liste 2"})
        assert "Liste renommée" in r.text
        r = c.post("/modules/music/library/play", data={"ref": f"t:{tid}", "channel_id": str(VOICE)})
        assert "hors ligne" in r.text  # bot hors ligne en test
        r = c.post("/modules/music/playlists/items/1/remove")
        assert "retiré de la liste" in r.text
        r = c.post("/modules/music/playlists/1/delete")
        assert "Liste supprimée" in r.text
        r = c.post(f"/modules/music/library/{tid}/delete")
        assert "Titre supprimé" in r.text
        assert asyncio.run(_tracks(c)) == []


def test_web_upload_size_limit(client_factory):
    with client_factory(["music"]) as c:
        c.post("/modules/music/settings", data={"max_upload_mb": "1", "icy_enabled": "on"})
        r = c.post("/modules/music/library/upload",
                   files=[("files", ("gros.mp3", b"x" * (1024 * 1024 + 10), "audio/mpeg"))])
        assert "trop volumineux" in r.text
        r = c.post("/modules/music/library/upload", data={})
        assert "Aucun fichier reçu" in r.text


async def _tracks(c):
    db = Database(c.core.db.path)
    await db.connect()
    try:
        return await db.fetchall("SELECT * FROM music_tracks")
    finally:
        await db.close()


def test_web_queue_and_history(client_factory):
    with client_factory(["music"]) as c:
        r = c.post("/modules/music/queue/next")
        assert "Aucune lecture en cours" in r.text
        r = c.post("/modules/music/play-url", data={"channel_id": str(VOICE), "url": "http://127.0.0.1/x"})
        assert "hors ligne" in r.text
        asyncio.run(_add_history(c))
        r = c.get("/modules/music")
        assert "Derniers liens joués" in r.text and "Ajouter aux stations" in r.text
        r = c.post("/modules/music/history/1/save")
        assert "Station ajoutée : Ma webradio" in r.text
        r = c.post("/modules/music/settings", data={"free_urls": "all", "icy_enabled": "on"})
        assert asyncio.run(_cfg(c))["free_urls"] == "all"
        c.post("/modules/music/settings", data={"free_urls": "n'importe quoi"})
        assert asyncio.run(_cfg(c))["free_urls"] == "dj"


async def _add_history(c):
    db = Database(c.core.db.path)
    await db.connect()
    try:
        await MusicRepo(db).add_history("https://radio.example/live.mp3", "Ma webradio", "M1")
    finally:
        await db.close()


def test_web_queue_routes_with_state(client_factory, tmp_path):
    """Gestion de la file depuis le web, avec un lecteur simulé déjà en route."""
    with client_factory(["music"]) as c:
        m = c.core.modules["music"]
        tracks = [Track(f"T{i}", f"/x/{i}.mp3", source="file", icy=False, track_id=i) for i in range(4)]
        m.queue.reset(tracks)
        ch = FakeVoiceChannel()
        m.vc = FakeVC(ch)
        m.audio_factory = lambda track, vol: FakeAudio(track, vol)
        m.state = music_module.PlayerState(track=tracks[0], channel_id=VOICE, channel_name="Général", volume=50,
                                           started_at=music_module.datetime.now(music_module.timezone.utc),
                                           mode="queue")
        r = c.get("/modules/music")
        assert "File d'attente" in r.text and "Mélanger la file" in r.text and "T3" in r.text
        r = c.post("/modules/music/queue/move", data={"pos": "3", "dir": "up"})
        assert [t.title for t in m.queue.items] == ["T0", "T1", "T3", "T2"]
        r = c.post("/modules/music/queue/remove", data={"pos": "1"})
        assert "Retiré de la file : T1" in r.text
        r = c.post("/modules/music/queue/loop", data={"mode": "queue"})
        assert "Répéter la file" in r.text
        r = c.post("/modules/music/queue/pause")
        assert "pause" in r.text and m.state.paused
        r = c.post("/modules/music/queue/next")
        assert "Titre suivant : T3" in r.text
        r = c.post("/modules/music/queue/clear")
        assert "1 titre retiré" in r.text
        r = c.post("/modules/music/stop")
        assert "Lecture arrêtée" in r.text and m.state is None


def test_web_save_unchanged(client_factory):
    """Enregistrer la page telle quelle ne change rien ; après une action, la station reste dépliée."""
    from _forms import form_data
    with client_factory(["music"]) as c:
        module, url = c.core.modules["music"], "/modules/music/settings"
        c.post(url, data=form_data(c.get("/modules/music").text, url))
        cfg = c.portal.call(module.get_config)
        assert c.post(url, data=form_data(c.get("/modules/music").text, url)).status_code == 200
        assert c.portal.call(module.get_config) == cfg
        sid = asyncio.run(_rows(c))[0]["id"]
        page = c.get("/modules/music").text
        edit = f"/modules/music/stations/{sid}"
        r = c.post(edit, data=form_data(page, edit), follow_redirects=False)
        assert r.headers["location"].endswith(f"#station-{sid}") and f'id="station-{sid}"' in page
