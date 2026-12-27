"""Tests unitaires et d'intégration des clips Discord pour les temps forts LoL."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from discordiabot.modules.lol.clips import (
    clip_file_path,
    is_video_attachment,
    parse_clip_filename_ts,
    parse_clip_note,
    parse_message_ref,
)
from discordiabot.modules.lol.views import ClipAttachButton, ClipIgnoreButton
from tests.conftest import _make_client


def _sample_match(match_id: str, puuid: str, *, champion: str = "Ahri", champ_id: int = 103,
                  win: bool = True, end_ts: int = 1798360000) -> dict:
    return {
        "metadata": {"matchId": match_id},
        "info": {
            "gameCreation": (end_ts - 1800) * 1000,
            "gameDuration": 1800,
            "gameEndTimestamp": end_ts * 1000,
            "queueId": 420,
            "participants": [
                {
                    "puuid": puuid,
                    "summonerName": "Player",
                    "championName": champion,
                    "championId": champ_id,
                    "teamId": 100,
                    "win": win,
                    "kills": 8,
                    "deaths": 2,
                    "assists": 10,
                    "totalMinionsKilled": 180,
                    "neutralMinionsKilled": 10,
                    "goldEarned": 13500,
                    "totalDamageDealtToChampions": 24000,
                    "visionScore": 28,
                    "teamPosition": "MIDDLE",
                    "champLevel": 16,
                }
            ],
        },
    }


def test_parse_clip_note_and_attachment():
    title, sec = parse_clip_note("Gros fight baron à 14:32 avec <@123456> https://example.com")
    assert sec == 14 * 60 + 32
    assert title == "Gros fight baron à 14:32 avec"

    title2, sec2 = parse_clip_note("Quadra 1m05s")
    assert sec2 == 65
    assert "Quadra" in title2

    title3, sec3 = parse_clip_note("Action propre sans temps 99:99")
    assert sec3 is None
    assert title3 == "Action propre sans temps 99:99"

    att_ok = SimpleNamespace(filename="clip_123.mp4", content_type="video/mp4")
    assert is_video_attachment(att_ok) == ("mp4", "video/mp4")
    att_webm = SimpleNamespace(filename="clip.WEBM", content_type="")
    assert is_video_attachment(att_webm) == ("webm", "video/webm")
    att_img = SimpleNamespace(filename="screen.png", content_type="image/png")
    assert is_video_attachment(att_img) is None
    att_flag = SimpleNamespace(filename="clip_no_ext", content_type="", flags=SimpleNamespace(clip=True))
    assert is_video_attachment(att_flag) == ("mp4", "video/mp4")

    assert parse_message_ref("") is None
    assert parse_message_ref("123456789012345678", "555001") == 123456789012345678
    assert parse_message_ref(
        "https://discord.com/channels/800000000000002000/555001/123456789012345678",
        "555001",
    ) == 123456789012345678
    with pytest.raises(ValueError):
        parse_message_ref("https://discord.com/channels/800000000000002000/555999/123456789012345678", "555001")
    with pytest.raises(ValueError, match="Copier le lien du message"):
        parse_message_ref("https://media.discordapp.net/attachments/555001/999/clip.mp4", "555001")
    with pytest.raises(ValueError):
        parse_message_ref("not-a-valid-ref", "555001")


def test_clip_file_path_rejects_traversal(tmp_path: Path):
    f = tmp_path / "1.mp4"
    f.write_bytes(b"ftypmp42")
    assert clip_file_path("1.mp4", tmp_path) == f.resolve()
    assert clip_file_path("../1.mp4", tmp_path) is None
    assert clip_file_path("1.exe", tmp_path) is None
    assert clip_file_path("999.mp4", tmp_path) is None


class _FakeAttachment:
    def __init__(self, filename: str, content_type: str, payload: bytes, size: int | None = None):
        self.filename = filename
        self.content_type = content_type
        self._payload = payload
        self.size = len(payload) if size is None else size

    async def read(self) -> bytes:
        return self._payload


class _FakeReply:
    def __init__(self):
        self.calls: list[dict] = []

    async def __call__(self, content=None, **kwargs):
        self.calls.append({"content": content, **kwargs})


class _FakeInteractionResponse:
    def __init__(self):
        self.edited: list[dict] = []
        self.sent: list[dict] = []

    async def edit_message(self, **kwargs):
        self.edited.append(kwargs)

    async def send_message(self, content=None, **kwargs):
        self.sent.append({"content": content, **kwargs})


class _FakeInteraction:
    def __init__(self, module, user_id: int, *, manage_messages: bool = False):
        self.client = SimpleNamespace(core=module.core)
        self.user = SimpleNamespace(
            id=user_id,
            guild_permissions=SimpleNamespace(manage_messages=manage_messages, moderate_members=False, manage_guild=False, administrator=False),
        )
        self.response = _FakeInteractionResponse()


@pytest.mark.asyncio
async def test_clip_capture_attach_ignore_and_gdpr(core, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DISCORDIABOT_CLIPS_DIR", str(tmp_path / "clips"))
    lol = core.modules["lol"]
    await core.db.set_module_enabled("lol", True)
    await lol.update_config(
        clips_enabled=True,
        clips_channel="555001",
        clips_max_mb=5,
        public_url="https://lol.example.test",
    )

    uid = 420001
    puuid = "puuid-clip-1"
    await lol.repo.upsert(uid, puuid=puuid, game_name="Kuro", tag_line="EUW", platform="euw1", linked_at=1000.0, display_name="Kuro")
    m1 = _sample_match("EUW1_1001", puuid, champion="Ahri", end_ts=1798360100)
    m2 = _sample_match("EUW1_1002", puuid, champion="Lux", win=False, end_ts=1798350100)
    for m in (m1, m2):
        mid = m["metadata"]["matchId"]
        await core.db.execute(
            "INSERT INTO lol_matches(match_id, data, queue_id, game_end, fetched_at) VALUES (?,?,?,?,?)",
            (mid, json.dumps(m), 420, m["info"]["gameEndTimestamp"] / 1000.0, 1000.0),
        )
        await core.db.execute(
            "INSERT INTO lol_matches_seen(match_id, user_id, seen_at, puuid) VALUES (?,?,?,?)",
            (mid, str(uid), 1000.0, puuid),
        )

    # Mauvais salon -> ignoré
    msg_wrong = SimpleNamespace(
        id=9001,
        author=SimpleNamespace(id=uid, bot=False),
        guild=SimpleNamespace(id=800000000000002000),
        channel=SimpleNamespace(id=555999),
        content="Mon clip 10:15",
        attachments=[_FakeAttachment("clip.mp4", "video/mp4", b"0000ftypmp42")],
        reply=_FakeReply(),
    )
    assert await lol.handle_clip_message(msg_wrong) == 0

    # Trop volumineux (> 5 Mo) -> refusé
    msg_big = SimpleNamespace(
        id=9002,
        author=SimpleNamespace(id=uid, bot=False),
        guild=SimpleNamespace(id=800000000000002000),
        channel=SimpleNamespace(id=555001),
        content="Trop lourd",
        attachments=[_FakeAttachment("big.mp4", "video/mp4", b"x", size=6 * 1024 * 1024)],
        reply=_FakeReply(),
    )
    assert await lol.handle_clip_message(msg_big) == 0

    # Clip valide dans le bon salon
    reply = _FakeReply()
    msg_ok = SimpleNamespace(
        id=9003,
        author=SimpleNamespace(id=uid, bot=False),
        guild=SimpleNamespace(id=800000000000002000),
        channel=SimpleNamespace(id=555001),
        content="Vol de baron à 14:32",
        attachments=[_FakeAttachment("clip_baron.mp4", "video/mp4", b"0000ftypmp42video")],
        reply=reply,
    )
    assert await lol.handle_clip_message(msg_ok) == 1
    assert len(reply.calls) == 1
    row = await core.db.fetchone("SELECT * FROM lol_clips WHERE message_id = ?", ("9003",))
    assert row is not None
    assert row["status"] == "pending"
    assert row["t_sec"] == 14 * 60 + 32
    assert row["title"] == "Vol de baron à 14:32"
    clip_id = int(row["id"])
    disk_file = clip_file_path(row["filename"], tmp_path / "clips")
    assert disk_file is not None and disk_file.is_file()

    # Un autre joueur ne peut pas classer ce clip
    inter_other = _FakeInteraction(lol, 999999)
    btn_attach = await ClipAttachButton.from_custom_id(
        inter_other, SimpleNamespace(label="Associer"), {"clip": str(clip_id), "match": "EUW1_1001"}
    )
    await btn_attach.callback(inter_other)
    assert inter_other.response.sent and not inter_other.response.edited
    assert (await lol.clip_get(clip_id))["status"] == "pending"

    # L'auteur associe le clip à EUW1_1001
    inter_ok = _FakeInteraction(lol, uid)
    await btn_attach.callback(inter_ok)
    assert inter_ok.response.edited
    attached = await lol.clip_get(clip_id)
    assert attached["status"] == "attached"
    assert attached["match_id"] == "EUW1_1001"
    assert "EUW1_1001" in inter_ok.response.edited[0]["content"]

    # RGPD : erase_member supprime la ligne SQLite ET le fichier sur disque
    await lol.erase_member(uid)
    assert await lol.clip_get(clip_id) is None
    assert not disk_file.exists()

    # Test du bouton Ignorer (DynamicItem)
    clip2 = await lol.clip_create(
        guild_id=1, channel_id="555001", message_key="9004", user_id=uid,
        ext="mp4", mime="video/mp4", size_bytes=12, title="Test ignore", t_sec=None,
    )
    f2 = tmp_path / "clips" / clip2["filename"]
    f2.parent.mkdir(parents=True, exist_ok=True)
    f2.write_bytes(b"0000ftypmp42")
    inter_ign = _FakeInteraction(lol, uid)
    btn_ign = await ClipIgnoreButton.from_custom_id(inter_ign, SimpleNamespace(), {"clip": str(clip2["id"])})
    await btn_ign.callback(inter_ign)
    assert inter_ign.response.edited
    assert (await lol.clip_get(clip2["id"]))["status"] == "ignored"
    assert not f2.exists()


def test_public_match_clips_streaming_privacy_and_admin(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DISCORDIABOT_CLIPS_DIR", str(tmp_path / "clips"))
    with _make_client(tmp_path, names=["lol"]) as tc:
        lol = tc.core.modules["lol"]
        uid = "420002"
        puuid = "puuid-clip-web"
        match_id = "EUW1_2001"
        m = _sample_match(match_id, puuid, champion="Jinx", champ_id=222, win=True, end_ts=1798360200)

        async def _seed():
            await tc.core.db.set_module_enabled("lol", True)
            await lol.repo.upsert(uid, puuid=puuid, game_name="JinxClip", tag_line="EUW", platform="euw1", linked_at=1000.0, display_name="JinxClip")
            await tc.core.db.execute(
                "INSERT INTO lol_matches(match_id, data, queue_id, game_end, fetched_at) VALUES (?,?,?,?,?)",
                (match_id, json.dumps(m), 420, m["info"]["gameEndTimestamp"] / 1000.0, 1000.0),
            )
            await tc.core.db.execute(
                "INSERT INTO lol_matches_seen(match_id, user_id, seen_at, puuid) VALUES (?,?,?,?)",
                (match_id, uid, 1000.0, puuid),
            )
            payload = b"0123456789ABCDEF"
            clip = await lol.clip_create(
                guild_id=1, channel_id="555001", message_key="9100", user_id=uid,
                ext="mp4", mime="video/mp4", size_bytes=len(payload),
                title="Pentakill dragon", t_sec=872, now=1798360300.0,
            )
            dest = lol.clips_folder() / clip["filename"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(payload)
            await lol.clip_attach(int(clip["id"]), match_id)
            return clip

        clip = tc.portal.call(_seed)
        fn = clip["filename"]

        # Fiche partie publique : onglet Temps forts + balise <video> + pastille sur l'accueil
        r_page = tc.get(f"/public/lol/partie/{match_id}")
        assert r_page.status_code == 200
        assert "Pentakill dragon" in r_page.text
        assert f"/public/lol/clips/{fn}" in r_page.text
        assert "14:32" in r_page.text

        r_home = tc.get("/public/lol")
        assert r_home.status_code == 200
        assert "🎬 1" in r_home.text

        # Flux vidéo HTTP 200 + 206 Range
        r_vid = tc.get(f"/public/lol/clips/{fn}")
        assert r_vid.status_code == 200
        assert r_vid.content == b"0123456789ABCDEF"
        r_range = tc.get(f"/public/lol/clips/{fn}", headers={"Range": "bytes=0-3"})
        assert r_range.status_code == 206
        assert r_range.content == b"0123"

        # Confidentialité (/lol prive) : membre masqué -> clip invisible et 404
        tc.portal.call(lambda: tc.core.db.execute("INSERT OR REPLACE INTO lol_privacy(user_id, hidden) VALUES (?, 1)", (uid,)))
        assert tc.get(f"/public/lol/clips/{fn}").status_code == 404
        tc.portal.call(lambda: tc.core.db.execute("DELETE FROM lol_privacy WHERE user_id = ?", (uid,)))

        # Formulaire admin tracking : sauvegarde clips_enabled, clips_channel et clips_max_mb
        r_save = tc.post(
            "/modules/lol/tracking",
            data={
                "news_form": "1",
                "recap_channel": "",
                "live_channel": "",
                "news_channel": "",
                "status_channel": "",
                "clips_channel": "555777",
                "clips_enabled": "1",
                "clips_max_mb": "35",
            },
            follow_redirects=False,
        )
        assert r_save.status_code == 303
        cfg = tc.portal.call(lol.get_config)
        assert cfg["clips_enabled"] is True
        assert cfg["clips_channel"] == "555777"
        assert cfg["clips_max_mb"] == 35

        # Suppression depuis l'admin
        r_del = tc.post(f"/modules/lol/clips/{clip['id']}/delete", follow_redirects=False)
        assert r_del.status_code == 303
        assert tc.get(f"/public/lol/clips/{fn}").status_code == 404


class _FakeChannel:
    def __init__(self, cid: int, messages: list):
        self.id = cid
        self._messages = messages

    async def history(self, limit: int = 100):
        for m in self._messages[:limit]:
            yield m

    async def fetch_message(self, msg_id: int):
        for m in self._messages:
            if m.id == msg_id:
                return m
        raise LookupError(msg_id)


def test_clip_history_import_snapshots_and_admin_attach(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DISCORDIABOT_CLIPS_DIR", str(tmp_path / "clips"))
    with _make_client(tmp_path, names=["lol"]) as tc:
        lol = tc.core.modules["lol"]
        uid = "420003"
        puuid = "puuid-clip-hist"
        match_id = "EUW1_3001"
        m = _sample_match(match_id, puuid, champion="Lux", champ_id=99, win=True, end_ts=1798360000)

        async def _seed():
            await tc.core.db.set_module_enabled("lol", True)
            await lol.update_config(clips_enabled=True, clips_channel="555001", clips_max_mb=10)
            await lol.repo.upsert(uid, puuid=puuid, game_name="LuxClip", tag_line="EUW", platform="euw1", linked_at=1000.0, display_name="LuxClip")
            await tc.core.db.execute(
                "INSERT INTO lol_matches(match_id, data, queue_id, game_end, fetched_at) VALUES (?,?,?,?,?)",
                (match_id, json.dumps(m), 420, m["info"]["gameEndTimestamp"] / 1000.0, 1000.0),
            )
            await tc.core.db.execute(
                "INSERT INTO lol_matches_seen(match_id, user_id, seen_at, puuid) VALUES (?,?,?,?)",
                (match_id, uid, 1000.0, puuid),
            )

        tc.portal.call(_seed)

        clip_ts = 1798360900.0
        reply_hist = _FakeReply()
        msg_snap = SimpleNamespace(
            id=9201,
            author=SimpleNamespace(id=int(uid), bot=False),
            guild=SimpleNamespace(id=800000000000002000),
            channel=SimpleNamespace(id=555001),
            content="",
            attachments=[],
            message_snapshots=[
                SimpleNamespace(
                    content="Clip transféré 12:10",
                    attachments=[SimpleNamespace(
                        filename="clip_fwd", content_type="", size=15,
                        flags=SimpleNamespace(clip=True),
                        read=_FakeAttachment("clip_fwd", "", b"0000ftypmp42fwd").read,
                    )],
                )
            ],
            created_at=datetime.fromtimestamp(clip_ts, tz=timezone.utc),
            reply=reply_hist,
        )
        msg_url = SimpleNamespace(
            id=9202,
            author=SimpleNamespace(id=int(uid), bot=False),
            guild=SimpleNamespace(id=800000000000002000),
            channel=SimpleNamespace(id=555001),
            content="Snipe ult 08:45",
            attachments=[_FakeAttachment("ult.mp4", "video/mp4", b"0000ftypmp42ult")],
            created_at=datetime.fromtimestamp(clip_ts + 60, tz=timezone.utc),
            reply=reply_hist,
        )
        fake_chan = _FakeChannel(555001, [msg_snap])
        all_msgs = {9201: msg_snap, 9202: msg_url}
        fake_chan._messages = [msg_snap, msg_url]

        class _FakeBot:
            def is_ready(self):
                return True

            def get_guild(self, gid: int):
                return None

            def get_channel(self, cid: int):
                return fake_chan if cid == 555001 else None

            async def fetch_channel(self, cid: int):
                return fake_chan if cid == 555001 else None

        tc.core.bot = _FakeBot()
        # Import ciblé par URL Discord
        res_one = tc.portal.call(
            lambda: lol.import_clips_history(
                message_ref=f"https://discord.com/channels/800000000000002000/555001/{max(all_msgs)}"
            )
        )
        assert res_one["scanned"] == 1 and res_one["imported"] == 1
        assert reply_hist.calls == []

        # Import de l'historique via la route admin (bot connecté)
        r_imp = tc.post("/modules/lol/clips/import", data={"message_ref": ""}, follow_redirects=False)
        assert r_imp.status_code == 303

        clips = tc.portal.call(lambda: lol.recent_clips(10))
        assert len(clips) == 2
        by_title = {c["title"]: c for c in clips}
        assert "Clip transféré 12:10" in by_title
        assert "Snipe ult 08:45" in by_title
        assert by_title["Clip transféré 12:10"]["games"][0]["match_id"] == match_id

        # Association manuelle depuis l'admin puis visibilité sur la fiche partie
        cid = by_title["Clip transféré 12:10"]["id"]
        r_att = tc.post(f"/modules/lol/clips/{cid}/attach", data={"match_id": match_id}, follow_redirects=False)
        assert r_att.status_code == 303
        r_page = tc.get(f"/public/lol/partie/{match_id}")
        assert r_page.status_code == 200
        assert "Clip transféré 12:10" in r_page.text


def test_clip_size_limit_clamp_and_import_feedback(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DISCORDIABOT_CLIPS_DIR", str(tmp_path / "clips"))
    from discordiabot.modules.lol.clips import clamp_clips_max_mb

    assert clamp_clips_max_mb(None) == 100
    assert clamp_clips_max_mb("2") == 5
    assert clamp_clips_max_mb("200") == 200
    assert clamp_clips_max_mb("999") == 250

    with _make_client(tmp_path, names=["lol"]) as tc:
        lol = tc.core.modules["lol"]
        uid = "420004"

        async def _seed():
            await tc.core.db.set_module_enabled("lol", True)
            await lol.repo.upsert(uid, puuid="puuid-fb", game_name="Fb", tag_line="EUW", platform="euw1", linked_at=1000.0, display_name="Fb")

        tc.portal.call(_seed)

        r_cfg = tc.post(
            "/modules/lol/tracking",
            data={
                "news_form": "1",
                "news_channel": "555000",
                "clips_enabled": "1",
                "clips_channel": "555001",
                "clips_max_mb": "200",
            },
            follow_redirects=False,
        )
        assert r_cfg.status_code == 303
        cfg = tc.portal.call(lol.get_config)
        assert cfg["clips_max_mb"] == 200

        tc.portal.call(lambda: lol.update_config(clips_max_mb=5))
        big_att = SimpleNamespace(
            filename="heavy.mp4",
            content_type="video/mp4",
            size=75 * 1024 * 1024,
            flags=SimpleNamespace(clip=True),
            read=_FakeAttachment("heavy.mp4", "video/mp4", b"x").read,
        )
        msg_big = SimpleNamespace(
            id=9301,
            author=SimpleNamespace(id=int(uid), bot=False),
            guild=SimpleNamespace(id=800000000000002000),
            channel=SimpleNamespace(id=555001),
            content="Gros clip",
            attachments=[big_att],
            created_at=datetime.fromtimestamp(1798361000.0, tz=timezone.utc),
            reply=_FakeReply(),
        )
        msg_unlinked = SimpleNamespace(
            id=9302,
            author=SimpleNamespace(id=999888, bot=False),
            guild=SimpleNamespace(id=800000000000002000),
            channel=SimpleNamespace(id=555001),
            content="Sans compte",
            attachments=[_FakeAttachment("nolink.mp4", "video/mp4", b"0000ftypmp42")],
            created_at=datetime.fromtimestamp(1798361010.0, tz=timezone.utc),
            reply=_FakeReply(),
        )
        fake_chan = _FakeChannel(555001, [msg_big, msg_unlinked])

        class _FakeBot:
            def is_ready(self):
                return True

            def get_guild(self, gid: int):
                return None

            def get_channel(self, cid: int):
                return fake_chan if cid == 555001 else None

            async def fetch_channel(self, cid: int):
                return fake_chan if cid == 555001 else None

        tc.core.bot = _FakeBot()
        res = tc.portal.call(lambda: lol.import_clips_history())
        assert res == {
            "scanned": 2,
            "max_mb": 5,
            "imported": 0,
            "auto_attached": 0,
            "too_large": 1,
            "unlinked": 1,
            "already_saved": 0,
            "failed": 0,
        }
        # Aucun ID gaspillé dans lol_clips lors du rejet avant téléchargement
        cnt = tc.portal.call(lambda: tc.core.db.fetchone("SELECT COUNT(*) AS n FROM lol_clips"))
        assert cnt["n"] == 0

        r_imp = tc.post("/modules/lol/clips/import", data={"message_ref": ""}, follow_redirects=True)
        assert r_imp.status_code == 200
        assert "trop volumineux (max 5 Mo)" in r_imp.text
        assert "sans compte LoL lié" in r_imp.text


def test_parse_clip_filename_ts():
    # Format Clip Discord (heure locale Europe/Paris : UTC+1 en hiver)
    ts_discord = parse_clip_filename_ts("Clip_-_26122026_194325.mp4", tz="Europe/Paris")
    assert ts_discord == datetime(2026, 12, 26, 18, 43, 25, tzinfo=timezone.utc).timestamp()

    # Formats ISO et ShadowPlay
    assert parse_clip_filename_ts("2026-12-26_19-43-25.mp4", tz="Europe/Paris") == ts_discord
    assert parse_clip_filename_ts("League of Legends 2026.12.26 - 19.43.25.02.mp4", tz="Europe/Paris") == ts_discord
    assert parse_clip_filename_ts("Replay_20261226_194325.webm", tz="Europe/Paris") == ts_discord

    # Rejets : date invalide, identifiant Discord, date future par rapport au message
    assert parse_clip_filename_ts("Clip_-_31022026_120000.mp4", tz="Europe/Paris") is None
    assert parse_clip_filename_ts("800000000000009999.mp4", tz="Europe/Paris") is None
    assert parse_clip_filename_ts("Clip_-_26122026_194325.mp4", tz="Europe/Paris", max_ts=ts_discord - 3600) is None


@pytest.mark.asyncio
async def test_clip_auto_attach_filename_thread_and_deferred(core, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DISCORDIABOT_CLIPS_DIR", str(tmp_path / "clips"))
    lol = core.modules["lol"]
    await core.db.set_module_enabled("lol", True)
    await lol.update_config(
        clips_enabled=True,
        clips_channel="555001",
        clips_max_mb=20,
        clips_auto_attach=True,
        public_url="https://lol.example.test",
    )

    uid = "420005"
    puuid = "puuid-clip-auto"
    await lol.repo.upsert(uid, puuid=puuid, game_name="Auto", tag_line="EUW", platform="euw1", linked_at=1000.0, display_name="Auto")

    # Partie du 26/12/2026 terminée à 19:43:00 Europe/Paris (18:43:00 UTC)
    end_dec26 = int(datetime(2026, 12, 26, 18, 43, 0, tzinfo=timezone.utc).timestamp())
    # Partie plus récente du 27/12/2026 terminée à 15:00:00 UTC
    end_dec27 = int(datetime(2026, 12, 27, 15, 0, 0, tzinfo=timezone.utc).timestamp())
    # Partie suivante très récente à 17:00:00 UTC
    end_dec27_2 = int(datetime(2026, 12, 27, 17, 0, 0, tzinfo=timezone.utc).timestamp())

    m_dec26 = _sample_match("EUW1_DEC26", puuid, champion="MissFortune", champ_id=21, win=True, end_ts=end_dec26)
    m_dec27 = _sample_match("EUW1_DEC27", puuid, champion="Ahri", champ_id=103, win=False, end_ts=end_dec27)
    for m in (m_dec26, m_dec27):
        mid = m["metadata"]["matchId"]
        await core.db.execute(
            "INSERT INTO lol_matches(match_id, data, queue_id, game_end, fetched_at) VALUES (?,?,?,?,?)",
            (mid, json.dumps(m), 420, m["info"]["gameEndTimestamp"] / 1000.0, 1000.0),
        )
        await core.db.execute(
            "INSERT INTO lol_matches_seen(match_id, user_id, seen_at, puuid) VALUES (?,?,?,?)",
            (mid, uid, 1000.0, puuid),
        )

    # 1. Clip posté le lendemain (27/12) dans un fil du salon clips, avec la date du 26/12 dans le nom du fichier
    reply_auto = _FakeReply()
    msg_filename = SimpleNamespace(
        id=9501,
        author=SimpleNamespace(id=int(uid), bot=False),
        guild=SimpleNamespace(id=800000000000002000),
        channel=SimpleNamespace(id=555999, parent_id=555001),
        content="Joli ulti",
        attachments=[_FakeAttachment("Clip_-_26122026_194325.mp4", "video/mp4", b"0000ftypmp42auto")],
        created_at=datetime.fromtimestamp(end_dec27 + 600, tz=timezone.utc),
        reply=reply_auto,
    )
    assert await lol.handle_clip_message(msg_filename) == 1
    row_auto = await core.db.fetchone("SELECT * FROM lol_clips WHERE message_id = ?", ("9501",))
    assert row_auto["status"] == "attached"
    assert row_auto["match_id"] == "EUW1_DEC26"
    assert row_auto["recorded_at"] == pytest.approx(
        datetime(2026, 12, 26, 18, 43, 25, tzinfo=timezone.utc).timestamp()
    )
    assert len(reply_auto.calls) == 1
    assert "associé automatiquement" in reply_auto.calls[0]["content"]
    assert "EUW1_DEC26" in reply_auto.calls[0]["content"]

    # 2. Option désactivée -> reste en attente même si une partie correspond
    await lol.update_config(clips_auto_attach=False)
    reply_manual = _FakeReply()
    msg_manual = SimpleNamespace(
        id=9502,
        author=SimpleNamespace(id=int(uid), bot=False),
        guild=SimpleNamespace(id=800000000000002000),
        channel=SimpleNamespace(id=555001),
        content="Clip manuel",
        attachments=[_FakeAttachment("manual.mp4", "video/mp4", b"0000ftypmp42man")],
        created_at=datetime.fromtimestamp(end_dec27 + 120, tz=timezone.utc),
        reply=reply_manual,
    )
    assert await lol.handle_clip_message(msg_manual) == 1
    row_manual = await core.db.fetchone("SELECT * FROM lol_clips WHERE message_id = ?", ("9502",))
    assert row_manual["status"] == "pending"
    assert row_manual["match_id"] is None

    # 3. Clip posté avant que la partie suivante arrive en base -> associé ensuite via auto_attach_pending_clips
    await lol.update_config(clips_auto_attach=True)
    msg_early = SimpleNamespace(
        id=9503,
        author=SimpleNamespace(id=int(uid), bot=False),
        guild=SimpleNamespace(id=800000000000002000),
        channel=SimpleNamespace(id=555001),
        content="Posté juste à la fin",
        attachments=[_FakeAttachment("early.mp4", "video/mp4", b"0000ftypmp42early")],
        created_at=datetime.fromtimestamp(end_dec27_2 + 90, tz=timezone.utc),
        reply=_FakeReply(),
    )
    assert await lol.handle_clip_message(msg_early) == 1
    row_early = await core.db.fetchone("SELECT * FROM lol_clips WHERE message_id = ?", ("9503",))
    assert row_early["status"] == "pending"

    m_dec27_2 = _sample_match("EUW1_DEC27_2", puuid, champion="Jinx", champ_id=222, win=True, end_ts=end_dec27_2)
    await core.db.execute(
        "INSERT INTO lol_matches(match_id, data, queue_id, game_end, fetched_at) VALUES (?,?,?,?,?)",
        ("EUW1_DEC27_2", json.dumps(m_dec27_2), 420, m_dec27_2["info"]["gameEndTimestamp"] / 1000.0, 1000.0),
    )
    await core.db.execute(
        "INSERT INTO lol_matches_seen(match_id, user_id, seen_at, puuid) VALUES (?,?,?,?)",
        ("EUW1_DEC27_2", uid, 1000.0, puuid),
    )
    assert await lol.auto_attach_pending_clips(uid, now=end_dec27_2 + 120) >= 1
    row_early_after = await core.db.fetchone("SELECT * FROM lol_clips WHERE message_id = ?", ("9503",))
    assert row_early_after["status"] == "attached"
    assert row_early_after["match_id"] == "EUW1_DEC27_2"


def test_clip_auto_attach_setting_form(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DISCORDIABOT_CLIPS_DIR", str(tmp_path / "clips"))
    with _make_client(tmp_path, names=["lol"]) as tc:
        tc.portal.call(lambda: tc.core.db.set_module_enabled("lol", True))
        r1 = tc.post(
            "/modules/lol/tracking",
            data={
                "news_form": "1",
                "recap_channel": "",
                "live_channel": "",
                "news_channel": "",
                "status_channel": "",
                "clips_channel": "555001",
                "clips_enabled": "1",
                "clips_max_mb": "100",
                "clips_auto_attach": "1",
            },
            follow_redirects=False,
        )
        assert r1.status_code == 303
        assert tc.portal.call(tc.core.modules["lol"].get_config)["clips_auto_attach"] is True
