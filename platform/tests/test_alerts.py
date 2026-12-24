"""Tests du module alerts (sans réseau : flux et réponses simulés)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from discordiabot.modules.alerts import AlertsModule, logic
from discordiabot.modules.alerts.fetch import FetchError, TwitchClient
from discordiabot.modules.alerts.logic import (
    normalize_source, parse_rss, parse_twitch_streams, parse_youtube_feed, render_alert, render_live_ended,
    resolve_youtube_handle, select_new_items, validate_feed, validate_interval,
)

UTC = timezone.utc
CHAN = "1500000000000010000"
ROLE = "1500000000000005000"
UCID = "UCXuqSBlHAE6Xw-yeJA0Tunw"
NOW = datetime(2026, 11, 30, 20, 0, tzinfo=UTC)

YT_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
 <link rel="self" href="http://www.youtube.com/feeds/videos.xml?channel_id={UCID}"/>
 <id>yt:channel:XuqSBlHAE6Xw-yeJA0Tunw</id>
 <title>Linus Tech Tips</title>
 <entry>
  <id>yt:video:NEWVIDEO001</id>
  <yt:videoId>NEWVIDEO001</yt:videoId>
  <yt:channelId>{UCID}</yt:channelId>
  <title>Nouvelle vidéo &amp; test</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=NEWVIDEO001"/>
  <author><name>Linus Tech Tips</name><uri>https://www.youtube.com/channel/{UCID}</uri></author>
  <published>2026-11-30T18:33:03+00:00</published>
  <updated>2026-11-30T18:45:31+00:00</updated>
  <media:group>
   <media:title>Nouvelle vidéo</media:title>
   <media:thumbnail url="https://i2.ytimg.com/vi/NEWVIDEO001/hqdefault.jpg" width="480" height="360"/>
   <media:description>Description de la vidéo</media:description>
  </media:group>
 </entry>
 <entry>
  <id>yt:video:SHORTVID002</id>
  <yt:videoId>SHORTVID002</yt:videoId>
  <title>Un short</title>
  <link rel="alternate" href="https://www.youtube.com/shorts/SHORTVID002"/>
  <published>2026-11-30T12:00:00+00:00</published>
 </entry>
 <entry>
  <id>yt:video:OLDVIDEO0003</id>
  <yt:videoId>OLDVIDEO0003</yt:videoId>
  <title>Vieille vidéo</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=OLDVIDEO0003"/>
  <published>2026-11-20T10:00:00+00:00</published>
 </entry>
</feed>"""

RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/" xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel>
  <title>Mon blog</title>
  <item>
    <title>Article 2</title>
    <link>https://blog.example/2</link>
    <guid isPermaLink="false">post-2</guid>
    <pubDate>Mon, 30 Nov 2026 19:00:00 +0000</pubDate>
    <description>&lt;p&gt;Résumé &lt;b&gt;deux&lt;/b&gt;&lt;/p&gt;</description>
    <media:content url="https://blog.example/2.jpg" medium="image"/>
    <dc:creator>Alice</dc:creator>
  </item>
  <item>
    <title>Article 1</title>
    <link>https://blog.example/1</link>
    <pubDate>Sun, 29 Nov 2026 08:00:00 GMT</pubDate>
    <enclosure url="https://blog.example/1.png" type="image/png" length="1"/>
  </item>
</channel>
</rss>"""

ATOM_XML = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>xkcd</title>
  <entry>
    <title>Home Advice</title>
    <link href="https://xkcd.com/3331/" rel="alternate"/>
    <updated>2026-11-30T00:00:00Z</updated>
    <id>https://xkcd.com/3331/</id>
    <summary type="html">Un résumé</summary>
  </entry>
  <entry>
    <title>Sans id</title>
    <link href="https://xkcd.com/3330/"/>
    <published>2026-11-28T00:00:00Z</published>
  </entry>
</feed>"""

HANDLE_HTML = f"""<html><head><link rel="canonical" href="https://www.youtube.com/channel/{UCID}"></head>
<body><script>var ytInitialData = {{"other":{{"channelId":"UC0vBXGSyV14uvJ4hECDOl0Q"}},
"metadata":{{"channelMetadataRenderer":{{"title":"LTT","externalId":"{UCID}"}}}}}};</script></body></html>"""

TWITCH_LIVE = {"data": [{
    "id": "4242", "user_id": "1", "user_login": "zerator", "user_name": "ZeratoR", "game_id": "5",
    "game_name": "Minecraft", "type": "live", "title": "Live du soir", "viewer_count": 100,
    "started_at": "2026-11-30T19:00:00Z", "thumbnail_url":
    "https://static-cdn.jtvnw.net/previews-ttv/live_user_zerator-{width}x{height}.jpg",
}]}


# --- parsing ----------------------------------------------------------------------------------
def test_parse_youtube_feed():
    items = parse_youtube_feed(YT_XML)
    assert [i["id"] for i in items] == ["NEWVIDEO001", "SHORTVID002", "OLDVIDEO0003"]
    first = items[0]
    assert first["title"] == "Nouvelle vidéo & test"
    assert first["url"] == "https://www.youtube.com/watch?v=NEWVIDEO001"
    assert first["published"] == datetime(2026, 11, 30, 18, 33, 3, tzinfo=UTC)
    assert first["thumbnail"].endswith("NEWVIDEO001/hqdefault.jpg")
    assert first["author"] == "Linus Tech Tips" and first["summary"] == "Description de la vidéo"
    assert not first["is_short"] and items[1]["is_short"]
    assert items[2]["thumbnail"] == "https://i.ytimg.com/vi/OLDVIDEO0003/hqdefault.jpg"  # valeur de repli
    # bytes acceptés aussi
    assert len(parse_youtube_feed(YT_XML.encode())) == 3


def test_parse_rss_and_atom():
    items = parse_rss(RSS_XML)
    assert [i["id"] for i in items] == ["post-2", "https://blog.example/1"]  # guid sinon lien
    a = items[0]
    assert a["title"] == "Article 2" and a["url"] == "https://blog.example/2"
    assert a["summary"] == "Résumé deux" and a["thumbnail"] == "https://blog.example/2.jpg"
    assert a["author"] == "Alice" and a["published"] == datetime(2026, 11, 30, 19, tzinfo=UTC)
    assert items[1]["thumbnail"] == "https://blog.example/1.png"

    atom = parse_rss(ATOM_XML)
    assert [i["id"] for i in atom] == ["https://xkcd.com/3331/", "https://xkcd.com/3330/"]
    assert atom[0]["url"] == "https://xkcd.com/3331/" and atom[0]["summary"] == "Un résumé"
    assert atom[0]["published"] == datetime(2026, 11, 30, tzinfo=UTC)


def test_parse_errors():
    with pytest.raises(ValueError):
        parse_rss("<html><body>pas un flux</body></html>")
    with pytest.raises(ValueError):
        parse_rss("ceci n'est pas du XML <")
    bomb = """<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]>
    <rss><channel><item><title>&lol2;</title></item></channel></rss>"""
    with pytest.raises(ValueError):  # defusedxml refuse les entités
        parse_rss(bomb)


def test_resolve_youtube_handle():
    assert resolve_youtube_handle(HANDLE_HTML) == UCID  # externalId prioritaire sur le premier channelId
    canon = f'<link rel="canonical" href="https://www.youtube.com/channel/{UCID}">'
    assert resolve_youtube_handle(canon) == UCID
    assert resolve_youtube_handle(f'"channelId":"{UCID}"') == UCID
    assert resolve_youtube_handle("<html>consentement</html>") is None


def test_parse_twitch_streams():
    streams = parse_twitch_streams(TWITCH_LIVE)
    s = streams["zerator"]
    assert s["id"] == "4242" and s["game"] == "Minecraft" and s["url"] == "https://www.twitch.tv/zerator"
    assert "1280x720" in s["thumbnail"] and s["thumbnail"].endswith("?t=4242")
    assert parse_twitch_streams({"data": []}) == {} and parse_twitch_streams(None) == {}


# --- sélection --------------------------------------------------------------------------------
def test_select_new_items():
    items = parse_youtube_feed(YT_XML)
    # trop vieille vidéo écartée, ordre chronologique
    new = select_new_items(items, set(), NOW, max_age=timedelta(hours=24))
    assert [i["id"] for i in new] == ["SHORTVID002", "NEWVIDEO001"]
    # déjà vus
    assert [i["id"] for i in select_new_items(items, {"NEWVIDEO001"}, NOW, timedelta(hours=24))] == ["SHORTVID002"]
    assert select_new_items(items, {"NEWVIDEO001", "SHORTVID002", "OLDVIDEO0003"}, NOW) == []
    # sans limite d'âge, au plus N (les plus récents)
    assert [i["id"] for i in select_new_items(items, set(), NOW, max_age=None, limit=2)] == ["SHORTVID002", "NEWVIDEO001"]
    # éléments sans date : ordre du flux inversé, limite 5
    undated = [{"id": f"x{i}", "published": None} for i in range(8)]
    out = select_new_items(undated, set(), NOW)
    assert [i["id"] for i in out] == ["x4", "x3", "x2", "x1", "x0"]
    # doublons dans le flux
    assert len(select_new_items([{"id": "a", "published": None}] * 3, set(), NOW)) == 1


# --- rendu ------------------------------------------------------------------------------------
def test_render_alert_youtube_default_and_embed():
    item = parse_youtube_feed(YT_XML)[0]
    feed = {"type": "youtube", "name": "LTT", "source": UCID, "mention": "here", "template": "", "embed_enabled": 1}
    content, embed, allowed = render_alert(feed, item)
    assert content.startswith("@here **LTT** a publié une nouvelle vidéo")
    assert content.endswith("https://www.youtube.com/watch?v=NEWVIDEO001")
    assert allowed.everyone is True and allowed.roles is False
    assert embed.color.value == 0xFF0000 and embed.title == "Nouvelle vidéo & test"
    assert embed.image.url.endswith("hqdefault.jpg") and embed.url == item["url"]


def test_render_alert_twitch_rss_templates():
    stream = parse_twitch_streams(TWITCH_LIVE)["zerator"]
    feed = {"type": "twitch", "name": "ZeratoR", "source": "zerator", "mention": ROLE,
            "template": "{name} joue à {game} : {title} {url}", "embed_enabled": 1}
    content, embed, allowed = render_alert(feed, stream)
    # la mention est ajoutée en tête si le modèle n'a pas {mention}
    assert content == f"<@&{ROLE}> ZeratoR joue à Minecraft : Live du soir https://www.twitch.tv/zerator"
    assert [r.id for r in allowed.roles] == [int(ROLE)] and allowed.everyone is False
    assert embed.color.value == 0x9146FF and embed.fields[0].value == "Minecraft"

    item = parse_rss(RSS_XML)[0]
    feed = {"type": "rss", "name": "Blog", "source": "https://blog.example/rss", "mention": "",
            "template": "{mention}Nouveau : {title} {inconnu}", "embed_enabled": 0}
    content, embed, allowed = render_alert(feed, item)
    assert content == "Nouveau : Article 2 {inconnu}" and embed is None
    assert allowed.everyone is False and allowed.roles is False
    feed["embed_enabled"] = 1
    _, embed, _ = render_alert(feed, item)
    assert embed.color.value == 0xF26522 and embed.thumbnail.url == "https://blog.example/2.jpg"
    assert embed.description == "Résumé deux"

    content, embed = render_live_ended({"type": "twitch", "name": "ZeratoR", "source": "zerator",
                                        "embed_enabled": 1}, "Live du soir")
    assert "Le live est terminé" in content and embed.title == "Le live est terminé"


# --- validation -------------------------------------------------------------------------------
def test_normalize_source():
    assert normalize_source("youtube", UCID) == (UCID, "id", None)
    assert normalize_source("youtube", f"https://www.youtube.com/channel/{UCID}/videos")[:2] == (UCID, "id")
    assert normalize_source("youtube", "@LinusTechTips")[:2] == ("@LinusTechTips", "handle")
    assert normalize_source("youtube", "https://www.youtube.com/@LinusTechTips/videos")[:2] == ("@LinusTechTips", "handle")
    assert normalize_source("youtube", "youtube.com/c/Truc")[:2] == ("https://www.youtube.com/c/Truc", "page")
    assert normalize_source("youtube", "n'importe quoi")[2]
    assert normalize_source("twitch", "https://www.twitch.tv/ZeratoR")[:2] == ("zerator", "login")
    assert normalize_source("twitch", "pas valide!")[2]
    assert normalize_source("rss", "https://x.fr/feed")[:2] == ("https://x.fr/feed", "url")
    assert normalize_source("rss", "ftp://x.fr/feed")[2]


def test_validate_feed_and_interval():
    data, errors, kind = validate_feed({"type": "twitch", "source": "ZeratoR", "channel_id": CHAN,
                                        "mention_kind": "role", "mention_role": ROLE, "embed_enabled": "on",
                                        "edit_on_end": "on", "ignore_shorts": "on", "enabled": "on"})
    assert errors == [] and kind == "login"
    assert data["source"] == "zerator" and data["name"] == "zerator" and data["mention"] == ROLE
    assert data["edit_on_end"] == 1 and data["ignore_shorts"] == 0 and data["enabled"] == 1
    _, errors, _ = validate_feed({"type": "rss", "source": "x", "channel_id": "", "mention_kind": "role"})
    assert len(errors) == 3
    assert validate_interval("5") == (5, None)
    assert validate_interval("1")[1] and validate_interval("abc")[1]


# --- Twitch (réponses simulées) ---------------------------------------------------------------
async def test_twitch_client_token_cache_and_retry():
    http = MagicMock()
    http.request_json = AsyncMock(side_effect=[
        (200, {"access_token": "tok1", "expires_in": 5000}),   # jeton
        (200, TWITCH_LIVE),                                      # en ligne
        (200, {"data": []}),                                     # hors ligne (jeton en cache)
        (401, {"message": "invalid"}),                           # jeton révoqué…
        (200, {"access_token": "tok2", "expires_in": 5000}),   # …renouvelé
        (200, TWITCH_LIVE),
    ])
    tc = TwitchClient(http)
    assert "zerator" in await tc.streams("cid", "sec", ["ZeratoR"])
    assert await tc.streams("cid", "sec", ["zerator"]) == {}
    assert "zerator" in await tc.streams("cid", "sec", ["zerator"])
    calls = http.request_json.await_args_list
    assert calls[0].args[1].startswith("https://id.twitch.tv/oauth2/token")
    assert calls[1].kwargs["headers"] == {"Client-Id": "cid", "Authorization": "Bearer tok1"}
    assert ("user_login", "zerator") in calls[1].kwargs["params"]
    assert calls[5].kwargs["headers"]["Authorization"] == "Bearer tok2"

    bad = MagicMock(request_json=AsyncMock(return_value=(400, {"message": "invalid client"})))
    with pytest.raises(FetchError, match="refusés"):
        await TwitchClient(bad).streams("cid", "sec", ["zerator"])


# --- boucle -----------------------------------------------------------------------------------
def fake_bot(core, channel):
    bot = MagicMock()
    bot.is_ready.return_value = True
    bot.get_channel.return_value = channel
    bot.fetch_channel = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), "inconnu"))
    core.bot = bot
    return bot


def fake_channel():
    ch = MagicMock()
    ch.send = AsyncMock(side_effect=lambda **kw: MagicMock(id=987654321))
    partial = MagicMock(edit=AsyncMock())
    ch.get_partial_message.return_value = partial
    return ch


async def add_feed(m, **kw):
    data = {"type": "youtube", "source": UCID, "name": "LTT", "channel_id": CHAN, "mention": "", "template": "",
            "embed_enabled": 1, "ignore_shorts": 0, "edit_on_end": 0, "enabled": 1}
    data.update(kw)
    return await m.repo.create(data)


async def test_tick_youtube_first_pass_then_new(core, monkeypatch):
    m: AlertsModule = core.modules["alerts"]
    await core.db.set_module_enabled("alerts", True)
    ch = fake_channel()
    fake_bot(core, ch)
    core.emit_log = AsyncMock()
    fid = await add_feed(m)
    feed_xml = {"xml": YT_XML}
    m.fetch_items = AsyncMock(side_effect=lambda feed: parse_youtube_feed(feed_xml["xml"]))

    # premier contrôle : tout est marqué vu, rien n'est publié
    assert await m.tick(NOW) == 0
    ch.send.assert_not_called()
    row = await m.repo.get(fid)
    assert row["initialized"] == 1 and row["last_item_id"] == "NEWVIDEO001" and row["last_check"]
    assert await m.repo.seen_ids(fid) == {"NEWVIDEO001", "SHORTVID002", "OLDVIDEO0003"}

    # intervalle non écoulé : pas de contrôle
    assert await m.tick(NOW + timedelta(minutes=1)) == 0
    assert m.fetch_items.await_count == 1

    # nouvelle vidéo
    feed_xml["xml"] = YT_XML.replace("NEWVIDEO001", "BRANDNEW004").replace("2026-11-30T18:33:03", "2026-11-30T20:01:00")
    later = NOW + timedelta(minutes=6)
    assert await m.tick(later) == 1
    kwargs = ch.send.await_args.kwargs
    assert "BRANDNEW004" in kwargs["content"] and kwargs["embed"].color.value == 0xFF0000
    row = await m.repo.get(fid)
    assert row["last_item_id"] == "BRANDNEW004" and row["last_seen"]
    posts = await m.repo.posts()
    assert posts[0]["status"] == "publié" and posts[0]["item_id"] == "BRANDNEW004"
    core.emit_log.assert_awaited()
    assert core.emit_log.await_args.args[1] == "alerts"

    # jamais republié
    assert await m.tick(later + timedelta(minutes=6)) == 0
    assert ch.send.await_count == 1


async def test_tick_ignore_shorts(core):
    m: AlertsModule = core.modules["alerts"]
    await core.db.set_module_enabled("alerts", True)
    ch = fake_channel()
    fake_bot(core, ch)
    fid = await add_feed(m, ignore_shorts=1)
    await m.repo.set_fields(fid, initialized=1)
    m.fetch_items = AsyncMock(return_value=parse_youtube_feed(YT_XML))
    m.http.head_status = AsyncMock(return_value=303)  # NEWVIDEO001 n'est pas un short
    assert await m.tick(NOW, force=True) == 1
    assert "NEWVIDEO001" in ch.send.await_args.kwargs["content"]
    m.http.head_status.assert_awaited_once()  # le lien /shorts/ suffit pour SHORTVID002
    assert "SHORTVID002" in await m.repo.seen_ids(fid)  # ignoré mais marqué vu
    await m.close()


async def test_tick_rss_limit_and_errors(core):
    m: AlertsModule = core.modules["alerts"]
    await core.db.set_module_enabled("alerts", True)
    ch = fake_channel()
    fake_bot(core, ch)
    core.emit_log = AsyncMock()
    fid = await add_feed(m, type="rss", source="https://blog.example/rss", name="Blog")
    await m.repo.set_fields(fid, initialized=1)
    many = [{"id": f"p{i}", "title": f"T{i}", "url": f"https://b/{i}", "published": None, "thumbnail": "",
             "summary": "", "game": "", "is_short": False} for i in range(8)]
    m.fetch_items = AsyncMock(return_value=many)
    assert await m.tick(NOW, force=True) == 5  # max 5 par passage
    assert len(await m.repo.seen_ids(fid)) == 8  # le reste n'est pas publié plus tard (pas de rafale)
    assert await m.tick(NOW, force=True) == 0

    # 3 échecs consécutifs → une seule entrée de log
    core.emit_log.reset_mock()
    m.fetch_items = AsyncMock(side_effect=FetchError("le serveur a répondu HTTP 500"))
    for _ in range(4):
        await m.tick(NOW, force=True)
    row = await m.repo.get(fid)
    assert row["error_count"] == 4 and "HTTP 500" in row["last_error"]
    assert core.emit_log.await_count == 1
    assert "échec" in core.emit_log.await_args.args[0].title
    # une exception inattendue n'arrête pas la boucle
    m.fetch_items = AsyncMock(side_effect=RuntimeError("boom"))
    assert await m.tick(NOW, force=True) == 0
    # retour à la normale
    m.fetch_items = AsyncMock(return_value=many)
    await m.tick(NOW, force=True)
    row = await m.repo.get(fid)
    assert row["error_count"] == 0 and row["last_error"] == ""


async def test_tick_send_failure_not_reposted(core):
    m: AlertsModule = core.modules["alerts"]
    await core.db.set_module_enabled("alerts", True)
    ch = fake_channel()
    ch.send = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "non"))
    fake_bot(core, ch)
    fid = await add_feed(m, type="rss", source="https://blog.example/rss")
    await m.repo.set_fields(fid, initialized=1)
    m.fetch_items = AsyncMock(return_value=parse_rss(RSS_XML))
    assert await m.tick(NOW, force=True) == 0
    posts = await m.repo.posts()
    assert posts[0]["status"] == "erreur" and "permissions" in posts[0]["error"]
    await m.tick(NOW, force=True)
    assert ch.send.await_count == 2  # 2 articles, une seule tentative chacun


async def test_tick_inactive_or_offline(core):
    m: AlertsModule = core.modules["alerts"]
    await add_feed(m)
    m.fetch_items = AsyncMock(return_value=[])
    await core.db.set_module_enabled("alerts", True)
    assert await m.tick(NOW, force=True) == 0  # hors ligne
    fake_bot(core, fake_channel())
    await core.db.set_module_enabled("alerts", False)
    assert await m.tick(NOW, force=True) == 0  # module inactif
    m.fetch_items.assert_not_called()


async def test_twitch_online_offline_cycle(core):
    m: AlertsModule = core.modules["alerts"]
    await core.db.set_module_enabled("alerts", True)
    ch = fake_channel()
    fake_bot(core, ch)
    fid = await add_feed(m, type="twitch", source="zerator", name="ZeratoR", edit_on_end=1, mention="everyone")

    # sans identifiants : inactif, message clair
    await m.tick(NOW, force=True)
    assert (await m.repo.get(fid))["last_error"].startswith("identifiants Twitch manquants")
    await m.update_config(twitch_client_id="cid", twitch_client_secret="sec")

    live = {"zerator": parse_twitch_streams(TWITCH_LIVE)["zerator"]}
    state = {"streams": {}}
    m.twitch.streams = AsyncMock(side_effect=lambda cid, sec, logins: state["streams"])

    # premier contrôle hors ligne : initialisation
    assert await m.tick(NOW, force=True) == 0
    assert (await m.repo.get(fid))["initialized"] == 1
    # passage en ligne → une annonce
    state["streams"] = live
    assert await m.tick(NOW, force=True) == 1
    assert ch.send.await_args.kwargs["content"].startswith("@everyone **ZeratoR** est en live")
    row = await m.repo.get(fid)
    assert row["live_stream_id"] == "4242" and row["live_message_id"] == "987654321"
    # toujours en ligne : pas de doublon
    assert await m.tick(NOW, force=True) == 0
    assert ch.send.await_count == 1
    # fin du live : message modifié
    state["streams"] = {}
    await m.tick(NOW, force=True)
    ch.get_partial_message.assert_called_with(987654321)
    edit_kwargs = ch.get_partial_message.return_value.edit.await_args.kwargs
    assert "Le live est terminé" in edit_kwargs["content"]
    row = await m.repo.get(fid)
    assert row["live_stream_id"] is None and row["live_message_id"] is None
    # même live (id déjà vu) qui réapparaît : pas de nouvelle annonce
    state["streams"] = live
    assert await m.tick(NOW, force=True) == 0
    # nouveau live → nouvelle annonce
    state["streams"] = {"zerator": {**live["zerator"], "id": "5555"}}
    assert await m.tick(NOW, force=True) == 1
    # erreur API : comptée
    m.twitch.streams = AsyncMock(side_effect=FetchError("API Twitch : HTTP 500"))
    await m.tick(NOW, force=True)
    assert (await m.repo.get(fid))["error_count"] == 1


async def test_twitch_live_at_first_add_not_announced(core):
    m: AlertsModule = core.modules["alerts"]
    await core.db.set_module_enabled("alerts", True)
    ch = fake_channel()
    fake_bot(core, ch)
    await m.update_config(twitch_client_id="cid", twitch_client_secret="sec")
    fid = await add_feed(m, type="twitch", source="zerator")
    m.twitch.streams = AsyncMock(return_value=parse_twitch_streams(TWITCH_LIVE))
    assert await m.tick(NOW, force=True) == 0
    ch.send.assert_not_called()
    assert (await m.repo.get(fid))["live_stream_id"] == "4242"


# --- pages web --------------------------------------------------------------------------------
def _run(client, coro):
    return client.portal.call(lambda: coro)


def test_pages_crud_and_config(client_factory):
    with client_factory(["alerts"]) as client:
        m = client.core.modules["alerts"]
        r = client.get("/modules/alerts")
        assert r.status_code == 200 and "Aucun abonnement" in r.text and 'class="empty-icon"><svg' in r.text
        for t in ("youtube", "twitch", "rss"):
            assert client.get(f"/modules/alerts/new?type={t}").status_code == 200

        # erreurs
        r = client.post("/modules/alerts/save", data={"type": "rss", "source": "pas-une-url", "channel_id": CHAN})
        assert r.status_code == 422 and "http://" in r.text

        # YouTube via @nom : résolution simulée
        m.resolve_youtube = AsyncMock(return_value=UCID)
        r = client.post("/modules/alerts/save", data={
            "type": "youtube", "source": "@LinusTechTips", "channel_id": CHAN, "mention_kind": "here",
            "embed_enabled": "on", "ignore_shorts": "on", "enabled": "on"}, follow_redirects=False)
        assert r.status_code == 303
        rows = _run(client, m.repo.list())
        assert rows[0]["source"] == UCID and rows[0]["name"] == "LinusTechTips" and rows[0]["ignore_shorts"] == 1
        fid = rows[0]["id"]
        r = client.get("/modules/alerts")
        assert "LinusTechTips" in r.text and "en attente du premier contrôle" in r.text

        # handle introuvable
        m.resolve_youtube = AsyncMock(side_effect=FetchError("délai dépassé (15 s)"))
        r = client.post("/modules/alerts/save", data={"type": "youtube", "source": "@inconnu", "channel_id": CHAN})
        assert r.status_code == 422 and "Impossible de trouver la chaîne" in r.text

        # Twitch sans identifiants : avertissement
        r = client.post("/modules/alerts/save", data={"type": "twitch", "source": "zerator", "channel_id": CHAN,
                                                      "enabled": "on"})
        assert "Renseignez les identifiants Twitch" in r.text
        assert "identifiants Twitch manquants" in r.text

        # édition : changement de source → réinitialisation
        _run(client, m.repo.set_fields(fid, initialized=1))
        r = client.post("/modules/alerts/save", data={"id": str(fid), "type": "youtube", "source": "UC" + "a" * 22,
                                                      "name": "Autre", "channel_id": CHAN}, follow_redirects=False)
        assert r.status_code == 303
        row = _run(client, m.repo.get(fid))
        assert row["name"] == "Autre" and row["initialized"] == 0 and row["enabled"] == 0
        assert client.get(f"/modules/alerts/{fid}/edit").status_code == 200

        # activer
        client.post(f"/modules/alerts/{fid}/toggle")
        assert _run(client, m.repo.get(fid))["enabled"] == 1

        # réglages : intervalle et identifiants Twitch jamais réaffichés
        r = client.post("/modules/alerts/config", data={"interval_minutes": "1"})
        assert "entre 2 et" in r.text
        r = client.post("/modules/alerts/config", data={"interval_minutes": "10", "twitch_client_id": "monid",
                                                        "twitch_client_secret": "secret-tres-prive"})
        assert "Réglages enregistrés" in r.text and "•••• enregistré" in r.text
        assert "secret-tres-prive" not in r.text and "monid" not in r.text
        cfg = _run(client, m.get_config())
        assert cfg["interval_minutes"] == 10 and cfg["twitch_client_secret"] == "secret-tres-prive"
        client.post("/modules/alerts/config", data={"interval_minutes": "10"})  # champs vides : conservés
        assert _run(client, m.get_config())["twitch_client_id"] == "monid"
        client.post("/modules/alerts/config", data={"interval_minutes": "10", "twitch_clear": "on"})
        assert _run(client, m.get_config())["twitch_client_id"] == ""

        # suppression
        client.post(f"/modules/alerts/{fid}/delete")
        assert _run(client, m.repo.get(fid)) is None
        assert "introuvable" in client.post("/modules/alerts/999/delete").text


def test_test_and_publish_buttons(client_factory):
    with client_factory(["alerts"]) as client:
        m = client.core.modules["alerts"]
        fid = _run(client, add_feed(m))
        m.fetch_items = AsyncMock(return_value=parse_youtube_feed(YT_XML))

        r = client.post(f"/modules/alerts/{fid}/test")
        assert r.status_code == 200
        assert "Nouvelle vidéo &amp; test" in r.text and "Vieille vidéo" in r.text and "Aperçu du message" in r.text
        assert _run(client, m.repo.seen_ids(fid)) == set()  # rien de marqué vu

        m.fetch_items = AsyncMock(side_effect=FetchError("le serveur a répondu HTTP 404"))
        assert "HTTP 404" in client.post(f"/modules/alerts/{fid}/test").text
        m.fetch_items = AsyncMock(return_value=parse_youtube_feed(YT_XML))

        # bot hors ligne
        r = client.post(f"/modules/alerts/{fid}/publish")
        assert "hors ligne" in r.text
        ch = fake_channel()
        fake_bot(client.core, ch)
        r = client.post(f"/modules/alerts/{fid}/publish")
        assert "module est désactivé" in r.text
        _run(client, client.core.db.set_module_enabled("alerts", True))
        r = client.post(f"/modules/alerts/{fid}/publish")
        assert "publié" in r.text
        assert "NEWVIDEO001" in ch.send.await_args.kwargs["content"]
        assert "NEWVIDEO001" in _run(client, m.repo.seen_ids(fid))
        assert "publié (test)" in client.get("/modules/alerts").text  # historique

        # Twitch hors ligne : rien à publier
        tid = _run(client, add_feed(m, type="twitch", source="zerator"))
        _run(client, m.update_config(twitch_client_id="cid", twitch_client_secret="sec"))
        m.twitch.streams = AsyncMock(return_value={})
        assert "pas en live" in client.post(f"/modules/alerts/{tid}/publish").text
        assert "pas en live actuellement" in client.post(f"/modules/alerts/{tid}/test").text
