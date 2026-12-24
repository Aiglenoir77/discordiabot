"""Tests du constructeur d'embeds (aucune connexion Discord)."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from discordiabot.modules.embeds import PublishError, logic
from discordiabot.modules.embeds.logic import (
    parse_json_text, parse_message_link, payload_to_discord, total_length, validate_payload,
)
from discordiabot.modules.embeds.repo import Repo

GUILD = 800000000000002000
CHAN = 1500000000000010000
MSG = 1500000000000010865
BOT_ID = 1500000000000003000
LINK = f"https://discord.com/channels/{GUILD}/{CHAN}/{MSG}"


def full_payload() -> dict:
    return {
        "content": "Bonjour **tout le monde**",
        "embeds": [{
            "author": {"name": "Exampleplayer", "url": "https://example.com", "icon_url": "https://example.com/a.png"},
            "title": "Titre", "url": "https://example.com/t", "description": "Desc\nligne 2",
            "color": "#5865f2",
            "fields": [{"name": "A", "value": "1", "inline": True}, {"name": "B", "value": "2", "inline": False}],
            "image": {"url": "https://example.com/i.png"}, "thumbnail": {"url": "https://example.com/th.png"},
            "footer": {"text": "Pied", "icon_url": "https://example.com/f.png"}, "timestamp": "now",
        }],
        "components": [{"type": 1, "components": [{"type": 2, "style": 5, "label": "Site", "url": "https://example.com"}]}],
    }


def has_error(errors: list[str], pattern: str) -> bool:
    return any(re.search(pattern, e) for e in errors)


# --- validation ---------------------------------------------------------------------------------
def test_valid_full_payload():
    assert validate_payload(full_payload()) == []


def test_not_a_dict_and_empty():
    assert validate_payload([]) and validate_payload("x")
    assert has_error(validate_payload({}), "vide")
    assert has_error(validate_payload({"content": "   ", "embeds": []}), "vide")
    assert has_error(validate_payload({"embeds": [{}]}), "Embed 1 : il est vide")


def test_content_limit():
    assert validate_payload({"content": "x" * 2000}) == []
    assert has_error(validate_payload({"content": "x" * 2001}), "2000 caractères")
    assert has_error(validate_payload({"content": 12}), "chaîne")


def test_embed_count_limit():
    assert validate_payload({"embeds": [{"title": "t"}] * 10}) == []
    assert has_error(validate_payload({"embeds": [{"title": "t"}] * 11}), "plus de 10 embeds")
    assert has_error(validate_payload({"embeds": "x"}), "liste")


@pytest.mark.parametrize("key,limit", [("title", 256), ("description", 4096)])
def test_text_limits(key, limit):
    assert validate_payload({"embeds": [{key: "x" * limit}]}) == []
    assert has_error(validate_payload({"embeds": [{key: "x" * (limit + 1)}]}), f"{limit} caractères")


def test_author_footer_limits_and_dependencies():
    assert has_error(validate_payload({"embeds": [{"author": {"name": "x" * 257}}]}), "auteur.*256")
    assert has_error(validate_payload({"embeds": [{"title": "t", "author": {"url": "https://a.b"}}]}), "auteur doit avoir un nom")
    assert has_error(validate_payload({"embeds": [{"footer": {"text": "x" * 2049}}]}), "2048")
    assert has_error(validate_payload({"embeds": [{"title": "t", "footer": {"icon_url": "https://a.b/i.png"}}]}), "nécessite un texte")
    assert has_error(validate_payload({"embeds": [{"title": "t", "author": "x"}]}), "objet JSON")


def test_fields_limits():
    f = {"name": "n", "value": "v"}
    assert validate_payload({"embeds": [{"fields": [f] * 25}]}) == []
    assert has_error(validate_payload({"embeds": [{"fields": [f] * 26}]}), "25 champs")
    errs = validate_payload({"embeds": [{"title": "t", "fields": [{"name": "", "value": " "}]}]})
    assert has_error(errs, "champ 1 : le nom est obligatoire") and has_error(errs, "valeur est obligatoire")
    assert has_error(validate_payload({"embeds": [{"fields": [{"name": "x" * 257, "value": "v"}]}]}), "256")
    assert has_error(validate_payload({"embeds": [{"fields": [{"name": "n", "value": "x" * 1025}]}]}), "1024")
    assert has_error(validate_payload({"embeds": [{"title": "t", "fields": "x"}]}), "liste")


def test_total_length_limit():
    # 2 embeds de 4000 caractères chacun : chacun est valide, mais le total dépasse 6000
    p = {"embeds": [{"description": "x" * 4000}, {"description": "y" * 2001}]}
    assert total_length(p) == 6001
    assert has_error(validate_payload(p), "6000 caractères au total")
    p = {"embeds": [{"title": "ab", "description": "c", "author": {"name": "d"}, "footer": {"text": "e"},
                     "fields": [{"name": "fg", "value": "h"}]}], "content": "ignoré"}
    assert total_length(p) == 8
    assert total_length({}) == 0 and total_length({"embeds": "x"}) == 0


@pytest.mark.parametrize("color,expected", [
    ("#5865f2", 0x5865F2), ("5865F2", 0x5865F2), (0x5865F2, 0x5865F2), (0, 0), (16777215, 16777215),
    ("16711680", 0xFF0000), (None, None), ("", None),
])
def test_colors_ok(color, expected):
    assert logic.parse_color(color) == expected
    assert validate_payload({"embeds": [{"title": "t", "color": color}]}) == []


@pytest.mark.parametrize("color", ["#58f", "rouge", -1, 16777216, True, "#GGGGGG"])
def test_colors_invalid(color):
    assert has_error(validate_payload({"embeds": [{"title": "t", "color": color}]}), "couleur")


@pytest.mark.parametrize("path", [
    ("url",), ("image", "url"), ("thumbnail", "url"), ("author", "url"), ("author", "icon_url"), ("footer", "icon_url"),
])
def test_urls(path):
    def build(value):
        e = {"title": "t", "author": {"name": "a"}, "footer": {"text": "f"}}
        if len(path) == 1:
            e[path[0]] = value
        else:
            e.setdefault(path[0], {})[path[1]] = value
        return {"embeds": [e]}
    assert validate_payload(build("https://example.com/x.png")) == []
    assert validate_payload(build("http://example.com/x.png")) == []
    for bad in ("javascript:alert(1)", "example.com", "ftp://x.y", "https://a b"):
        assert has_error(validate_payload(build(bad)), "http:// ou https://"), bad


def test_timestamp():
    assert validate_payload({"embeds": [{"title": "t", "timestamp": "2026-11-30T12:00:00Z"}]}) == []
    assert has_error(validate_payload({"embeds": [{"title": "t", "timestamp": "demain"}]}), "horodatage")


def test_buttons():
    def p(buttons):
        return {"content": "x", "components": [{"type": 1, "components": buttons}]}
    b = {"type": 2, "style": 5, "label": "Ok", "url": "https://example.com"}
    assert validate_payload(p([b] * 5)) == []
    assert has_error(validate_payload(p([b] * 6)), "5 boutons")
    assert has_error(validate_payload(p([{**b, "url": "http://example.com"}])), "https://")
    assert has_error(validate_payload(p([{**b, "label": ""}])), "libellé est obligatoire")
    assert has_error(validate_payload(p([{**b, "label": "x" * 81}])), "80")
    assert has_error(validate_payload(p([{"type": 2, "style": 1, "label": "x", "custom_id": "c"}])), "boutons-liens")


# --- conversion vers discord.py -------------------------------------------------------------------
def test_payload_to_discord_full():
    now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
    content, embeds, view = payload_to_discord(full_payload(), now=now)
    assert content == "Bonjour **tout le monde**"
    assert len(embeds) == 1
    e = embeds[0]
    assert isinstance(e, discord.Embed)
    assert e.title == "Titre" and e.url == "https://example.com/t" and e.description == "Desc\nligne 2"
    assert e.color.value == 0x5865F2
    assert e.author.name == "Exampleplayer" and e.author.url == "https://example.com" and e.author.icon_url == "https://example.com/a.png"
    assert [(f.name, f.value, f.inline) for f in e.fields] == [("A", "1", True), ("B", "2", False)]
    assert e.image.url == "https://example.com/i.png" and e.thumbnail.url == "https://example.com/th.png"
    assert e.footer.text == "Pied" and e.footer.icon_url == "https://example.com/f.png"
    assert e.timestamp == now
    assert isinstance(view, discord.ui.View)
    (button,) = view.children
    assert button.style == discord.ButtonStyle.link and button.label == "Site" and button.url == "https://example.com"


def test_payload_to_discord_minimal():
    content, embeds, view = payload_to_discord({"content": "  ", "embeds": [{"description": "d", "timestamp": "2026-01-02T03:04:05Z"}]})
    assert content is None and view is None
    e = embeds[0]
    assert e.title is None and e.color is None and e.description == "d"
    assert e.timestamp == datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    assert e.to_dict().get("fields") is None
    content, embeds, view = payload_to_discord({"content": "texte"})
    assert content == "texte" and embeds == [] and view is None


def test_allowed_mentions():
    none = logic.allowed_mentions()
    assert none.everyone is False and none.roles is False and none.users is False
    am = logic.allowed_mentions(everyone=True, roles=True)
    assert am.everyone is True and am.roles is True and am.users is False and am.replied_user is False


# --- liens de messages ----------------------------------------------------------------------------
def test_parse_message_link():
    assert parse_message_link(LINK) == (GUILD, CHAN, MSG)
    for prefix in ("https://ptb.discord.com", "https://canary.discord.com", "https://discordapp.com", "http://discord.com"):
        assert parse_message_link(f"{prefix}/channels/{GUILD}/{CHAN}/{MSG}") == (GUILD, CHAN, MSG)
    assert parse_message_link(f"  {LINK}/  ") == (GUILD, CHAN, MSG)
    for bad in ("", None, f"https://discord.com/channels/{GUILD}/{CHAN}", f"https://discord.com/channels/@me/{CHAN}/{MSG}",
                f"https://evil.com/channels/{GUILD}/{CHAN}/{MSG}", f"https://discord.com.evil.com/channels/{GUILD}/{CHAN}/{MSG}",
                "pas un lien"):
        assert parse_message_link(bad) is None, bad
    assert logic.message_link(GUILD, CHAN, MSG) == LINK


# --- import / export JSON -------------------------------------------------------------------------
def test_json_round_trip():
    original = full_payload()
    exported = logic.export_json(original)
    data = json.loads(exported)
    assert data["embeds"][0]["color"] == 0x5865F2  # couleur normalisée en entier (format Discord)
    imported, errors = parse_json_text(exported)
    assert errors == []
    assert imported == data
    assert json.loads(logic.export_json(imported)) == data  # stable


def test_import_variants():
    p, errors = parse_json_text('{"title": "Seul", "description": "embed"}')
    assert errors == [] and p["embeds"] == [{"title": "Seul", "description": "embed"}]
    p, errors = parse_json_text('[{"title": "a"}, {"title": "b"}]')
    assert errors == [] and [e["title"] for e in p["embeds"]] == ["a", "b"]
    p, errors = parse_json_text(json.dumps({"messages": [{"data": {"content": "dh", "embeds": None}}]}))
    assert errors == [] and p == {"content": "dh", "embeds": []}
    # clés inconnues ignorées
    p, errors = parse_json_text('{"content": "x", "username": "Hook", "embeds": [{"title": "t", "type": "rich", "foo": 1}]}')
    assert errors == [] and p == {"content": "x", "embeds": [{"title": "t"}]}


def test_import_errors():
    assert parse_json_text("")[1] == ["Collez un JSON à importer."]
    p, errors = parse_json_text('{"content": "x",}')
    assert p is None and errors[0].startswith("JSON invalide (ligne 1")
    p, errors = parse_json_text('{"embeds": [{"title": "' + "x" * 300 + '"}]}')
    assert p is None and has_error(errors, "256")
    assert parse_json_text('{"messages": []}')[1]


def test_message_to_payload():
    embed = discord.Embed(title="T", description="D", color=0x123456)
    embed.add_field(name="n", value="v", inline=False)
    button = SimpleNamespace(url="https://example.com", label="Site")
    msg = SimpleNamespace(content="c", embeds=[embed], components=[SimpleNamespace(children=[button])])
    p = logic.message_to_payload(msg)
    assert p == {
        "content": "c",
        "embeds": [{"title": "T", "description": "D", "color": 0x123456, "fields": [{"name": "n", "value": "v", "inline": False}]}],
        "components": [{"type": 1, "components": [{"type": 2, "style": 5, "label": "Site", "url": "https://example.com"}]}],
    }
    assert validate_payload(p) == []


def test_summary():
    assert logic.summary(full_payload()) == "Titre"
    assert logic.summary({"content": "Hello\nworld", "embeds": []}) == "Hello"
    assert logic.summary({}) == ""


# --- dépôt SQLite -----------------------------------------------------------------------------------
async def test_repo_templates_and_posts(core):
    repo = Repo(core.db)
    tid = await repo.create_template("Annonce", {"content": "é"})
    tpl = await repo.get_template(tid)
    assert tpl["name"] == "Annonce" and tpl["payload"] == {"content": "é"}
    await repo.update_template(tid, "Annonce 2", {"embeds": [{"title": "t"}]})
    assert (await repo.get_template(tid))["payload"] == {"embeds": [{"title": "t"}]}
    pid = await repo.add_post(tid, CHAN, MSG)
    assert (await repo.find_post(CHAN, MSG))["id"] == pid
    (t,) = await repo.list_templates()
    assert t["posts"] == 1 and t["name"] == "Annonce 2"
    posts = await repo.posts(tid)
    assert posts[0]["template_name"] == "Annonce 2" and posts[0]["message_id"] == str(MSG)
    await repo.delete_template(tid)
    assert await repo.get_template(tid) is None
    post = await repo.get_post(pid)
    assert post is not None and post["template_id"] is None  # ON DELETE SET NULL
    await repo.delete_post(pid)
    assert await repo.get_post(pid) is None


# --- publication (bot simulé) -----------------------------------------------------------------------
def fake_bot(core, channel):
    bot = MagicMock()
    bot.is_ready.return_value = True
    bot.get_channel.return_value = channel
    bot.user = SimpleNamespace(id=BOT_ID)
    core.bot = bot
    return bot


def fake_channel(author_id=BOT_ID):
    channel = MagicMock()
    channel.id = CHAN
    channel.name = "annonces"
    channel.guild = SimpleNamespace(id=GUILD)
    channel.send = AsyncMock(return_value=SimpleNamespace(id=MSG))
    message = MagicMock()
    message.author = SimpleNamespace(id=author_id)
    message.edit = AsyncMock()
    channel.fetch_message = AsyncMock(return_value=message)
    return channel, message


async def test_publish_and_update(core):
    module = core.modules["embeds"]
    await core.db.set_module_enabled("embeds", True)
    core.emit_log = AsyncMock()
    tid = await module.repo.create_template("Annonce", full_payload())
    tpl = await module.repo.get_template(tid)

    with pytest.raises(PublishError, match="hors ligne"):
        await module.publish(tpl, CHAN)

    channel, message = fake_channel()
    fake_bot(core, channel)
    text = await module.publish(tpl, CHAN)
    assert "publié" in text
    kwargs = channel.send.await_args.kwargs
    assert kwargs["content"] == "Bonjour **tout le monde**"
    assert kwargs["embeds"][0].title == "Titre"
    assert isinstance(kwargs["view"], discord.ui.View)
    am = kwargs["allowed_mentions"]
    assert am.everyone is False and am.roles is False and am.users is False
    assert (await module.repo.find_post(CHAN, MSG))["template_id"] == tid
    core.emit_log.assert_awaited()
    assert core.emit_log.await_args.args[1] == "embeds"

    text = await module.update_message(tpl, CHAN, MSG, logic.allowed_mentions(everyone=True))
    assert "mis à jour" in text
    ekw = message.edit.await_args.kwargs
    assert ekw["embeds"][0].title == "Titre" and ekw["allowed_mentions"].everyone is True
    assert len(await module.repo.posts(tid)) == 1  # même message : pas de doublon
    assert core.emit_log.await_count == 2


async def test_update_refuses_foreign_message_and_disabled(core):
    module = core.modules["embeds"]
    tpl = {"id": None, "name": "x", "payload": {"content": "x"}}
    channel, _ = fake_channel(author_id=42)
    fake_bot(core, channel)
    await core.db.set_module_enabled("embeds", False)
    with pytest.raises(PublishError, match="désactivé"):
        await module.publish(tpl, CHAN)
    await core.db.set_module_enabled("embeds", True)
    with pytest.raises(PublishError, match="pas été envoyé par le bot"):
        await module.update_message(tpl, CHAN, MSG)
    with pytest.raises(PublishError, match="invalide"):
        await module.publish({"id": None, "name": "x", "payload": {}}, CHAN)
    other = MagicMock(guild=SimpleNamespace(id=1))
    core.bot.get_channel.return_value = other
    with pytest.raises(PublishError, match="serveur"):
        await module.publish(tpl, CHAN)


async def test_import_message(core):
    module = core.modules["embeds"]
    channel, message = fake_channel()
    message.content = "importé"
    message.embeds = [discord.Embed(title="E")]
    message.components = []
    fake_bot(core, channel)
    assert await module.import_message(CHAN, MSG) == {"content": "importé", "embeds": [{"title": "E"}]}


# --- pages web ---------------------------------------------------------------------------------------
def save(c, **data):
    form = {"name": "Mon modèle", "payload": json.dumps(full_payload()), "action": "save", **data}
    return c.post("/modules/embeds/save", data=form, follow_redirects=False)


def test_web_pages_and_crud(client_factory):
    with client_factory(["embeds"]) as c:
        r = c.get("/modules/embeds")
        assert r.status_code == 200 and "Constructeur d" in r.text and "Aucun modèle" in r.text
        r = c.get("/modules/embeds/new")
        assert r.status_code == 200 and "Exporter JSON" in r.text and "Importer JSON" in r.text

        r = save(c)
        assert r.status_code == 303
        m = re.match(r"/modules/embeds/(\d+)/edit", r.headers["location"])
        assert m
        tid = m.group(1)
        r = c.get(f"/modules/embeds/{tid}/edit")
        assert r.status_code == 200 and "Mon modèle" in r.text and "enregistré" in r.text
        assert '"title": "Titre"' in r.text or '"title":"Titre"' in r.text

        # mise à jour
        r = save(c, id=tid, name="Renommé", payload=json.dumps({"content": "nouveau"}))
        assert r.status_code == 303
        r = c.get("/modules/embeds")
        assert "Renommé" in r.text and "nouveau" in r.text

        # dupliquer
        r = c.post(f"/modules/embeds/{tid}/duplicate", follow_redirects=False)
        assert r.status_code == 303
        assert "Renommé (copie)" in c.get("/modules/embeds").text

        # supprimer
        r = c.post(f"/modules/embeds/{tid}/delete", follow_redirects=True)
        assert "supprimé" in r.text
        assert c.get(f"/modules/embeds/{tid}/edit", follow_redirects=True).text.count("Modèle introuvable") == 1


def test_web_save_errors(client_factory):
    with client_factory(["embeds"]) as c:
        r = save(c, name="", payload=json.dumps({"embeds": [{"title": "x" * 300}]}))
        assert r.status_code == 422
        assert "nom du modèle est obligatoire" in r.text and "256 caractères" in r.text
        r = save(c, payload="{pas du json")
        assert r.status_code == 422 and "illisible" in r.text
        assert "Aucun modèle" in c.get("/modules/embeds").text


def test_web_publish_offline_flashes_error(client_factory):
    with client_factory(["embeds"]) as c:
        r = save(c, action="publish", channel_id=str(CHAN))
        assert r.status_code == 303
        page = c.get(r.headers["location"]).text
        assert "enregistré" in page and "hors ligne" in page
        r = save(c, action="link", message_link="https://example.com/x")
        assert "Lien de message invalide" in c.get(r.headers["location"]).text
        r = save(c, action="link", message_link=f"https://discord.com/channels/1234567890123456/{CHAN}/{MSG}")
        assert "serveur géré" in c.get(r.headers["location"]).text
        r = c.post("/modules/embeds/import-message", data={"message_link": LINK}, follow_redirects=True)
        assert "hors ligne" in r.text


def test_web_api_validate(client_factory):
    with client_factory(["embeds"]) as c:
        r = c.post("/modules/embeds/api/validate", content=logic.export_json(full_payload()))
        data = r.json()
        assert data["ok"] is True and data["errors"] == [] and data["payload"]["embeds"][0]["title"] == "Titre"
        r = c.post("/modules/embeds/api/validate", content='{"embeds": [{"title": "t", "color": "violet"}]}')
        data = r.json()
        assert data["ok"] is False and has_error(data["errors"], "couleur")
        assert c.post("/modules/embeds/api/validate", content="{").json()["errors"][0].startswith("JSON invalide")


def test_web_publish_with_fake_bot(client_factory):
    with client_factory(["embeds"]) as c:
        core = c.core
        channel, message = fake_channel()
        fake_bot(core, channel)
        c.post("/modules/embeds/toggle", follow_redirects=False)
        assert c.get("/modules/embeds").status_code == 200
        r = save(c, action="publish", channel_id=str(CHAN), allow_roles="on")
        page = c.get(r.headers["location"]).text
        assert "publié dans #annonces" in page and "Mettre à jour le message publié" in page
        assert channel.send.await_args.kwargs["allowed_mentions"].roles is True
        tid = r.headers["location"].split("/")[3]
        post_id = re.search(r'value="update:(\d+)"', page).group(1)
        r = save(c, id=tid, action=f"update:{post_id}")
        assert "Message mis à jour" in c.get(r.headers["location"]).text
        message.edit.assert_awaited()
        # oublier la publication
        r = c.post(f"/modules/embeds/posts/{post_id}/forget", data={"back": "editor"}, follow_redirects=False)
        assert r.headers["location"] == f"/modules/embeds/{tid}/edit"
        # importer un message existant du bot
        message.content = "ancien"
        message.embeds = []
        message.components = []
        r = c.post("/modules/embeds/import-message", data={"message_link": LINK}, follow_redirects=False)
        assert re.match(r"/modules/embeds/\d+/edit", r.headers["location"])
        page = c.get(r.headers["location"]).text
        assert "Message importé" in page and "ancien" in page
