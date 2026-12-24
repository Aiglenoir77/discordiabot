"""Tests du module tickets (sans Discord)."""
from __future__ import annotations

import asyncio
import json
import re
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
import pytest_asyncio

from discordiabot.config import Settings
from discordiabot.core import Core
from discordiabot.db import Database
from discordiabot.modules.tickets import MODULE, TicketError, TicketsModule
from discordiabot.modules.tickets.logic import (
    build_overwrites_spec,
    can_close,
    check_can_open,
    closed_name,
    db_time,
    id_list,
    is_staff,
    normalize_channel_name,
    normalize_questions,
    now_utc,
    parse_categories,
    render_ticket_name,
    render_welcome,
    validate_panel,
)
from discordiabot.modules.tickets.module import overwrites_from_spec
from discordiabot.modules.tickets.transcript import message_to_dict, render_transcript_html, safe_url
from discordiabot.modules.tickets.views import (
    CONTROL_TEMPLATE,
    OPEN_BUTTON_TEMPLATE,
    OPEN_SELECT_TEMPLATE,
    TicketControlButton,
    TicketOpenButton,
    TicketOpenSelect,
    build_controls_view,
    build_panel_view,
    control_id,
    open_button_id,
    open_select_id,
)

GUILD = 800000000000002000
STAFF = 1500000000000006000
DCAT = 1500000000000008000
LOGS = 1500000000000012865
BOT_ID = 999


# =====================================================================================
# Fonctions pures
# =====================================================================================
@pytest.mark.parametrize("template, kwargs, expected", [
    ("ticket-{number}-{username}", dict(number=7, username="Jean Dupont"), "ticket-0007-jean-dupont"),
    ("{category}-{number}", dict(number=12, category="Signalement !"), "signalement-0012"),
    ("support-{user_id}", dict(number=1, user_id=42), "support-42"),
    ("  ", dict(number=3, username="bob"), "ticket-0003-bob"),
    ("ticket-{number}-{username}", dict(number=5, username="Élodie_☕"), "ticket-0005-élodie"),
    ("{inconnu}-{number}", dict(number=1), "inconnu-0001"),
    ("🎫🎫", dict(number=9), "ticket-0009"),
])
def test_render_ticket_name(template, kwargs, expected):
    assert render_ticket_name(template, **kwargs) == expected


def test_render_ticket_name_values_not_reinterpreted_and_length():
    assert render_ticket_name("t-{username}", number=1, username="{number}") == "t-number"
    name = render_ticket_name("{username}", number=1, username="a" * 300)
    assert len(name) == 100
    assert normalize_channel_name("  A   B--C__ ") == "a-b-c"
    assert normalize_channel_name("<script>") == "script"
    assert closed_name("ticket-0001-bob") == "closed-ticket-0001-bob"
    assert closed_name("closed-x") == "closed-x"


def test_render_welcome():
    text = render_welcome("Salut {user} ({username}) : {category} #{number} {autre}", user_mention="<@1>",
                          username="bob", category="Aide", number=3)
    assert text == "Salut <@1> (bob) : Aide #0003 {autre}"
    assert "<@1>" in render_welcome("", user_mention="<@1>", username="b", category="c", number=1)


def test_build_overwrites_spec():
    spec = build_overwrites_spec(everyone_id=GUILD, author_id=42, staff_role_ids=[str(STAFF), STAFF, "x"],
                                 bot_id=BOT_ID)
    by = {(e["kind"], e["id"]): e for e in spec}
    assert len(spec) == 4
    assert by[("role", GUILD)]["deny"] == ["view_channel"] and by[("role", GUILD)]["allow"] == []
    assert "view_channel" in by[("role", STAFF)]["allow"] and "manage_messages" in by[("role", STAFF)]["allow"]
    assert "view_channel" in by[("member", 42)]["allow"] and "manage_messages" not in by[("member", 42)]["allow"]
    assert "manage_channels" in by[("member", BOT_ID)]["allow"]
    # Structure purement sérialisable
    assert json.loads(json.dumps(spec)) == spec


def test_overwrites_from_spec_conversion():
    everyone, staff = MagicMock(id=GUILD), MagicMock(id=STAFF)
    me, author = MagicMock(id=BOT_ID), MagicMock(id=42)
    guild = MagicMock(id=GUILD, default_role=everyone, me=me)
    guild.get_role.side_effect = lambda i: staff if i == STAFF else None
    guild.get_member.side_effect = lambda i: author if i == 42 else None
    spec = build_overwrites_spec(everyone_id=GUILD, author_id=42, staff_role_ids=[STAFF, 123], bot_id=BOT_ID)
    ow = overwrites_from_spec(spec, guild)
    assert set(ow) == {everyone, staff, me, author}  # rôle 123 introuvable : ignoré
    assert ow[everyone].view_channel is False
    assert ow[author].view_channel is True and ow[author].send_messages is True
    assert ow[staff].manage_messages is True
    assert ow[me].manage_channels is True


def test_can_close_and_is_staff():
    ticket = {"status": "open", "author_id": "42"}
    assert can_close(42, [], ticket, [STAFF])
    assert can_close(7, [STAFF], ticket, [str(STAFF)])
    assert not can_close(7, [1, 2], ticket, [STAFF])
    assert can_close(7, [], ticket, [STAFF], is_admin=True)
    assert not can_close(42, [], {"status": "closed", "author_id": "42"}, [STAFF])
    assert not can_close(42, [], {}, [STAFF])
    assert is_staff([STAFF], [str(STAFF)]) and not is_staff([], [STAFF]) and is_staff([], [], is_admin=True)


def test_check_can_open():
    now = now_utc()
    assert check_can_open(open_count=0, max_open=1, last_opened_at=None, now=now, cooldown=60) is None
    assert "déjà un ticket" in check_can_open(open_count=1, max_open=1, last_opened_at=None, now=now, cooldown=0)
    assert check_can_open(open_count=5, max_open=0, last_opened_at=None, now=now, cooldown=0) is None
    assert "maximum 3" in check_can_open(open_count=3, max_open=3, last_opened_at=None, now=now, cooldown=0)
    msg = check_can_open(open_count=0, max_open=1, last_opened_at=now - timedelta(seconds=20), now=now, cooldown=60)
    assert "40 s" in msg
    assert check_can_open(open_count=0, max_open=1, last_opened_at=now - timedelta(seconds=90), now=now,
                          cooldown=60) is None


def test_questions_and_categories_parsing():
    qs = normalize_questions(json.dumps([{"label": "Pseudo ?", "long": True}, {"label": " "}, "Âge ?", 5]))
    assert qs == [{"label": "Pseudo ?", "placeholder": "", "required": True, "long": True},
                  {"label": "Âge ?", "placeholder": "", "required": True, "long": False}]
    assert normalize_questions("pas du json") == []
    assert id_list("1, 2;x 2") == ["1", "2"] and id_list('["3", 4]') == ["3", "4"] and id_list(None) == []
    cats = parse_categories(json.dumps([
        {"id": "5", "label": "Support", "staff_role_ids": [str(STAFF)], "discord_category_id": str(DCAT)},
        {"label": "", "emoji": ""},
        {"id": "abc", "label": "Autre", "discord_category_id": "pas-un-id", "name_template": ""},
    ]))
    assert len(cats) == 2
    assert cats[0]["id"] == 5 and cats[0]["staff_role_ids"] == [str(STAFF)]
    assert cats[1]["id"] is None and cats[1]["discord_category_id"] == "" and cats[1]["name_template"]
    assert parse_categories("{") == []


def _cat(**kw):
    base = {"label": "Support", "staff_role_ids": [str(STAFF)], "discord_category_id": str(DCAT),
            "name_template": "ticket-{number}", "questions": []}
    base.update(kw)
    return base


def test_validate_panel():
    panel = {"title": "Aide", "style": "buttons", "channel_id": ""}
    assert validate_panel(panel, [_cat()]) == []
    assert any("salon" in e for e in validate_panel(panel, [_cat()], for_publish=True))
    assert any("au moins une catégorie" in e for e in validate_panel(panel, []))
    errs = validate_panel({"title": "", "style": "x"}, [_cat(discord_category_id=""), _cat(staff_role_ids=[])])
    joined = " ".join(errs)
    assert "titre" in joined and "Style" in joined and "catégorie Discord" in joined and "rôle staff" in joined
    assert "libellé en double" in joined
    errs = validate_panel(panel, [_cat(name_template="t-{oops}", questions=[{"label": "x" * 50}] * 6)])
    joined = " ".join(errs)
    assert "{oops}" in joined and "5 questions" in joined and "intitulé trop long" in joined
    assert any("25" in e for e in validate_panel(panel, [_cat(label=f"C{i}") for i in range(26)]))


# --- transcription ------------------------------------------------------------------------------
def _msg(**kw):
    base = {"id": "1", "author": "Bob", "author_tag": "bob", "author_id": "42", "bot": False,
            "avatar": "https://cdn.discordapp.com/avatars/42/a.png", "content": "Bonjour",
            "created_at": "2026-11-30T10:00:00+00:00", "edited": False, "attachments": [], "embeds": []}
    base.update(kw)
    return base


def test_transcript_escapes_script():
    html = render_transcript_html([
        _msg(content='<script>alert("x")</script> & <img src=x onerror=alert(1)>', author="<b>Méchant</b>"),
        _msg(id="2", content="lien https://exemple.fr/a?b=1&c=<x> fin", author_id="7", author="Alice",
             attachments=[{"filename": "<evil>.png", "url": "javascript:alert(1)", "size": 10},
                          {"filename": "photo.png", "url": "https://cdn.discordapp.com/x/photo.png", "size": 2048}],
             embeds=[{"title": "<i>T</i>", "description": "<script>bad()</script>", "color": 0xFF0000,
                      "fields": [{"name": "<u>n</u>", "value": "v"}]}]),
    ], info={"title": "Ticket <#1>", "fields": {"Raison": "<script>x</script>"}})
    assert "<script>" not in html
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in html
    assert "<img src=x" not in html and "onerror=alert(1)>" not in html
    assert "&lt;b&gt;Méchant&lt;/b&gt;" in html
    assert "javascript:" not in html                              # URL non http(s) jamais reprise
    assert 'href="https://cdn.discordapp.com/x/photo.png"' in html and "2 Ko" in html
    assert "&lt;evil&gt;.png" in html
    assert 'href="https://exemple.fr/a?b=1&amp;c="' in html       # lien coupé avant « < »
    assert "border-left-color:#ff0000" in html and "&lt;i&gt;T&lt;/i&gt;" in html
    assert "Content-Security-Policy" in html and "default-src &#x27;none&#x27;" in html
    assert 'src="https://cdn.discordapp.com/avatars/42/a.png"' in html
    assert html.startswith("<!doctype html>") and "2 messages" in html


def test_transcript_grouping_and_empty():
    html = render_transcript_html([_msg(), _msg(id="2", content="suite", created_at="2026-11-30T10:01:00+00:00")])
    assert html.count('class="msg first"') == 1 and "11:01" in html  # heure locale (Paris = UTC+1)
    assert "Aucun message" in render_transcript_html([])
    assert safe_url('https://a.b/x" onload="y') == "" and safe_url("HTTPS://ok.fr/a") == "HTTPS://ok.fr/a"
    assert safe_url("data:text/html,<x>") == ""


def test_message_to_dict():
    author = MagicMock(display_name="Bob", id=42, bot=False)
    author.display_avatar.url = "https://cdn/a.png"
    author.__str__.return_value = "bob"
    att = MagicMock(filename="f.txt", url="https://cdn/f.txt", size=3)
    embed = discord.Embed(title="T", description="D", colour=0x123456).add_field(name="n", value="v")
    msg = MagicMock(id=1, author=author, clean_content="salut @Alice", created_at=now_utc(), edited_at=None,
                    attachments=[att], embeds=[embed])
    d = message_to_dict(msg)
    assert d["author"] == "Bob" and d["author_tag"] == "bob" and d["content"] == "salut @Alice"
    assert d["attachments"] == [{"filename": "f.txt", "url": "https://cdn/f.txt", "size": 3}]
    assert d["embeds"][0]["color"] == 0x123456 and d["embeds"][0]["fields"] == [{"name": "n", "value": "v"}]


# --- composants persistants ---------------------------------------------------------------------
def test_dynamic_item_regex():
    assert re.fullmatch(OPEN_BUTTON_TEMPLATE, open_button_id(3, 14))
    assert re.fullmatch(OPEN_SELECT_TEMPLATE, open_select_id(3))
    assert not re.fullmatch(OPEN_BUTTON_TEMPLATE, open_select_id(3))
    assert not re.fullmatch(OPEN_SELECT_TEMPLATE, open_button_id(3, 4))
    for action in ("close", "claim", "add", "transcript", "delete"):
        m = re.fullmatch(CONTROL_TEMPLATE, control_id(action, 77))
        assert m and m["action"] == action and m["ticket"] == "77"
    for bad in ("rbot:tkc:nuke:1", "rbot:tk:1", "rbot:tk:a:b", "rbot:tkc:close:", "rbot:rm:1:2"):
        assert not any(re.fullmatch(t, bad) for t in (OPEN_BUTTON_TEMPLATE, OPEN_SELECT_TEMPLATE, CONTROL_TEMPLATE))


async def test_dynamic_items_from_custom_id_and_views():
    item = await TicketOpenButton.from_custom_id(MagicMock(), MagicMock(), re.fullmatch(OPEN_BUTTON_TEMPLATE, "rbot:tk:2:9"))
    assert (item.panel_id, item.category_id) == (2, 9) and item.item.custom_id == "rbot:tk:2:9"
    sel = await TicketOpenSelect.from_custom_id(MagicMock(), MagicMock(), re.fullmatch(OPEN_SELECT_TEMPLATE, "rbot:tksel:4"))
    assert sel.panel_id == 4
    ctl = await TicketControlButton.from_custom_id(MagicMock(), MagicMock(), re.fullmatch(CONTROL_TEMPLATE, "rbot:tkc:claim:5"))
    assert (ctl.action, ctl.ticket_id) == ("claim", 5)
    cats = [{"id": i, "label": f"C{i}", "emoji": "🎫", "description": ""} for i in range(1, 8)]
    view = build_panel_view({"id": 1, "style": "buttons"}, cats)
    assert len(view.children) == 7 and view.timeout is None
    view = build_panel_view({"id": 1, "style": "select"}, cats)
    assert len(view.children) == 1 and len(view.children[0].item.options) == 7
    assert build_panel_view({"id": 1, "style": "buttons"}, []) is None
    assert [c.custom_id for c in build_controls_view(8).children] == [
        "rbot:tkc:close:8", "rbot:tkc:claim:8", "rbot:tkc:add:8", "rbot:tkc:transcript:8"]


# =====================================================================================
# Ouverture / fermeture avec objets factices
# =====================================================================================
def make_settings(tmp_path):
    return Settings(token=None, guild_id=GUILD, db_path=tmp_path / "tk.db", web_host="127.0.0.1", web_port=0,
                    dashboard_password="test", secret_key="x" * 32, timezone="Europe/Paris")


class FakeRole:
    def __init__(self, rid, name="rôle"):
        self.id = rid
        self.name = name

    def __hash__(self):
        return hash(("role", self.id))

    def __eq__(self, other):
        return isinstance(other, FakeRole) and other.id == self.id


class FakeMember:
    def __init__(self, mid, name, roles=(), admin=False):
        self.id = mid
        self.name = name
        self.display_name = name
        self.mention = f"<@{mid}>"
        self.bot = False
        self.roles = [FakeRole(r) for r in roles]
        self.guild_permissions = discord.Permissions(administrator=admin)
        self.send = AsyncMock()
        self.display_avatar = MagicMock(url=f"https://cdn.discordapp.com/avatars/{mid}/x.png")

    def __str__(self):
        return self.name


class FakeMessage:
    def __init__(self, mid, author, content):
        self.id = mid
        self.author = author
        self.content = content
        self.clean_content = content
        self.created_at = now_utc()
        self.edited_at = None
        self.attachments = []
        self.embeds = []


class FakeTextChannel:
    def __init__(self, cid, name, overwrites=None):
        self.id = cid
        self.name = name
        self.mention = f"<#{cid}>"
        self.overwrites = overwrites or {}
        self.messages: list[FakeMessage] = []
        self.send = AsyncMock()
        self.delete = AsyncMock()
        self.edit = AsyncMock()
        self.set_permissions = AsyncMock()

    async def _history(self):
        for m in self.messages:
            yield m

    def history(self, limit=None, oldest_first=False):
        assert limit is None and oldest_first is True
        return self._history()


class FakeCategory:
    def __init__(self, guild, cid):
        self.id = cid
        self.guild = guild
        self.create_text_channel = AsyncMock(side_effect=self._create)

    async def _create(self, name, **kwargs):
        cid = 7000 + len(self.guild.channels)
        ch = FakeTextChannel(cid, name, kwargs.get("overwrites"))
        ch.created_kwargs = kwargs
        self.guild.channels[cid] = ch
        return ch


class FakeGuild:
    def __init__(self):
        self.id = GUILD
        self.default_role = FakeRole(GUILD, "@everyone")
        self.me = FakeMember(BOT_ID, "DiscordiaBot")
        self.roles = {STAFF: FakeRole(STAFF, "Modérateur")}
        self.members: dict[int, FakeMember] = {}
        self.channels: dict[int, object] = {}
        self.channels[DCAT] = FakeCategory(self, DCAT)
        self.channels[LOGS] = FakeTextChannel(LOGS, "logs")

    def get_role(self, rid):
        return self.roles.get(rid)

    def get_member(self, mid):
        return self.members.get(mid)

    def get_channel(self, cid):
        return self.channels.get(cid)

    def member(self, mid, name, roles=(), admin=False):
        m = FakeMember(mid, name, roles, admin)
        self.members[mid] = m
        return m


@pytest_asyncio.fixture
async def tk(tmp_path):
    c = Core(make_settings(tmp_path), Database(tmp_path / "tk.db"))
    await c.start([TicketsModule], with_bot=False)
    await c.db.set_module_enabled("tickets", True)
    module = c.modules["tickets"]
    guild = FakeGuild()
    bot = MagicMock()
    bot.get_guild.side_effect = lambda gid: guild if gid == GUILD else None
    bot.get_channel.side_effect = guild.get_channel
    bot.is_ready.return_value = True
    c.bot = bot
    await module.update_config(delete_delay=0, cooldown=0, transcript_channel_id=str(LOGS))
    panel_id = await module.repo.create_panel({"title": "Aide", "channel_id": "1", "style": "buttons", "enabled": 1})
    [cat_id] = await module.repo.save_categories(panel_id, [_cat(id=None, name_template="ticket-{number}-{username}")])
    module.test_guild = guild
    module.test_panel = await module.repo.get_panel(panel_id)
    module.test_cat = await module.repo.get_category(cat_id)
    yield module
    for task in list(module._tasks):
        task.cancel()
    await c.db.close()


async def _drain(module):
    while module._tasks:
        await asyncio.gather(*list(module._tasks))


async def test_open_and_close_ticket(tk, tmp_path):
    guild = tk.test_guild
    author = guild.member(42, "Bob Léponge")
    answers = [{"question": "Pseudo ?", "answer": "<b>bob</b>"}]
    channel, ticket = await tk.create_ticket(guild, author, tk.test_panel, tk.test_cat, answers)
    assert channel.name == "ticket-0001-bob-léponge"
    assert ticket["number"] == 1 and ticket["status"] == "open" and ticket["channel_id"] == str(channel.id)
    assert ticket["answers"] == answers and ticket["staff_role_ids"] == [str(STAFF)]
    ow = channel.created_kwargs["overwrites"]
    assert ow[guild.default_role].view_channel is False
    assert ow[author].view_channel is True and ow[guild.roles[STAFF]].view_channel is True
    assert ow[guild.me].manage_channels is True
    welcome = channel.send.await_args.kwargs
    assert "<@42>" in welcome["content"] and f"<@&{STAFF}>" in welcome["content"]
    assert welcome["embed"].fields[0].value == "<b>bob</b>"
    assert [c.custom_id for c in welcome["view"].children][0] == f"rbot:tkc:close:{ticket['id']}"

    # Limite : un seul ticket ouvert par catégorie
    with pytest.raises(TicketError, match="déjà un ticket"):
        await tk.create_ticket(guild, author, tk.test_panel, tk.test_cat, [])
    assert len([c for c in guild.channels.values() if isinstance(c, FakeTextChannel)]) == 2  # logs + ticket

    # Fermeture : transcription écrite, envoyée, salon supprimé
    channel.messages = [FakeMessage(1, author, "<script>alert(1)</script>"), FakeMessage(2, guild.me, "Réponse")]
    msg = await tk.close_ticket(ticket["id"], closer_id=42, closer_name="Bob", reason="Résolu")
    assert "fermé" in msg and "⚠️" not in msg
    path = tmp_path / "transcripts" / f"{ticket['id']}.html"
    assert path.is_file()
    html = path.read_text(encoding="utf-8")
    assert "<script>alert" not in html and "&lt;script&gt;" in html and "Résolu" in html
    closed = await tk.repo.get_ticket(ticket["id"])
    assert closed["status"] == "closed" and closed["close_reason"] == "Résolu" and closed["transcript_path"] == str(path)
    logs = guild.channels[LOGS]
    assert logs.send.await_args.kwargs["file"].filename == "transcription-ticket-0001.html"
    assert author.send.await_count == 1  # MP à l'auteur
    await _drain(tk)
    channel.delete.assert_awaited_once()

    # Déjà fermé
    with pytest.raises(TicketError):
        await tk.close_ticket(ticket["id"])
    # Nouveau ticket possible après fermeture ; numérotation globale
    _, t2 = await tk.create_ticket(guild, author, tk.test_panel, tk.test_cat, [])
    assert t2["number"] == 2


async def test_cooldown_and_missing_category(tk):
    guild = tk.test_guild
    await tk.update_config(cooldown=600, max_open_per_category=0)
    author = guild.member(43, "alice")
    await tk.create_ticket(guild, author, tk.test_panel, tk.test_cat, [])
    with pytest.raises(TicketError, match="Patiente"):
        await tk.create_ticket(guild, author, tk.test_panel, tk.test_cat, [])
    other = guild.member(44, "carl")
    del guild.channels[DCAT]
    with pytest.raises(TicketError, match="catégorie Discord"):
        await tk.create_ticket(guild, other, tk.test_panel, tk.test_cat, [])
    assert await tk.repo.count_open(44) == 0  # aucun ticket fantôme


async def test_create_forbidden_rolls_back(tk):
    guild = tk.test_guild
    guild.channels[DCAT].create_text_channel = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "non"))
    with pytest.raises(TicketError, match="Gérer les salons"):
        await tk.create_ticket(guild, guild.member(45, "dan"), tk.test_panel, tk.test_cat, [])
    assert await tk.repo.list_tickets() == []


async def test_archive_mode(tk):
    guild = tk.test_guild
    await tk.update_config(close_mode="archive", dm_transcript=False)
    author = guild.member(46, "eve")
    channel, ticket = await tk.create_ticket(guild, author, tk.test_panel, tk.test_cat, [])
    await tk.close_ticket(ticket["id"], closer_id=STAFF, closer_name="modo")
    await _drain(tk)
    channel.delete.assert_not_awaited()
    channel.set_permissions.assert_awaited_once()
    assert channel.set_permissions.await_args.args[0] is author
    assert channel.edit.await_args.kwargs["name"] == "closed-ticket-0001-eve"
    assert author.send.await_count == 0


async def test_channel_deleted_marks_closed(tk):
    guild = tk.test_guild
    channel, ticket = await tk.create_ticket(guild, guild.member(47, "fay"), tk.test_panel, tk.test_cat, [])
    await tk.channel_deleted(channel.id)
    assert (await tk.repo.get_ticket(ticket["id"]))["status"] == "closed"
    await tk.channel_deleted(123456)  # salon inconnu : rien


def _interaction(user, channel_id=None):
    inter = MagicMock()
    inter.user = user
    inter.channel_id = channel_id
    inter.response.is_done.return_value = False
    inter.response.send_message = AsyncMock()
    inter.response.send_modal = AsyncMock()
    inter.response.defer = AsyncMock()
    inter.followup.send = AsyncMock()
    return inter


async def test_controls_permissions(tk):
    guild = tk.test_guild
    author = guild.member(48, "gus")
    channel, ticket = await tk.create_ticket(guild, author, tk.test_panel, tk.test_cat, [])
    stranger = guild.member(49, "hal")
    staff = guild.member(50, "modo", roles=[STAFF])

    inter = _interaction(stranger)
    await tk.handle_control(inter, "close", ticket["id"])
    assert "Seuls" in inter.response.send_message.await_args.args[0]

    inter = _interaction(author)
    await tk.handle_control(inter, "claim", ticket["id"])
    assert "staff" in inter.response.send_message.await_args.args[0]

    inter = _interaction(staff)
    await tk.handle_control(inter, "claim", ticket["id"])
    assert "prend en charge" in inter.response.send_message.await_args.args[0]
    assert (await tk.repo.get_ticket(ticket["id"]))["claimed_by"] == "50"

    inter = _interaction(author)
    await tk.handle_control(inter, "close", ticket["id"])
    assert inter.response.send_message.await_args.kwargs["view"] is not None  # confirmation

    # /ticket ajouter par le staff, refusé à l'auteur
    target = guild.member(51, "ivy")
    inter = _interaction(author)
    await tk.member_action(inter, ticket["id"], "add", target)
    channel.set_permissions.assert_not_awaited()
    inter = _interaction(staff)
    await tk.member_action(inter, ticket["id"], "add", target)
    assert channel.set_permissions.await_args.args[0] is target
    inter = _interaction(staff)
    await tk.member_action(inter, ticket["id"], "remove", author)
    assert "auteur" in inter.response.send_message.await_args.args[0]


async def test_handle_open_shows_modal_or_refuses(tk):
    guild = tk.test_guild
    inter = _interaction(guild.member(52, "jo"))
    inter.guild = guild
    # Pas un discord.Member réel → refus propre
    await tk.handle_open(inter, tk.test_panel["id"], tk.test_cat["id"])
    assert "serveur" in inter.response.send_message.await_args.args[0]
    # Catégorie d'un autre panneau / inconnue
    inter = _interaction(guild.member(53, "kim"))
    await tk.handle_open(inter, tk.test_panel["id"], 999)
    assert "plus disponible" in inter.response.send_message.await_args.args[0]
    # Module désactivé
    await tk.core.db.set_module_enabled("tickets", False)
    inter = _interaction(guild.member(54, "lou"))
    await tk.handle_open(inter, tk.test_panel["id"], tk.test_cat["id"])
    assert "désactivés" in inter.response.send_message.await_args.args[0]


async def test_stats(tk):
    guild = tk.test_guild
    _, t = await tk.create_ticket(guild, guild.member(55, "max"), tk.test_panel, tk.test_cat, [])
    await tk.repo.claim(t["id"], 50, "modo")
    stats = await tk.repo.stats()
    assert stats["open"] == 1 and stats["claimed_30d"] == 1 and stats["avg_claim_seconds"] is not None
    await tk.close_ticket(t["id"])
    await _drain(tk)
    stats = await tk.repo.stats()
    assert stats["open"] == 0 and stats["closed_30d"] == 1
    assert MODULE is TicketsModule and tk.repo.db is tk.core.db


# =====================================================================================
# Pages web
# =====================================================================================
def _form_categories(**kw):
    return json.dumps([_cat(**kw)])


def test_web_pages_and_panel_crud(client_factory):
    with client_factory(["tickets"]) as c:
        assert c.get("/modules/tickets").status_code == 200
        assert "Tickets de support" in c.get("/modules/tickets").text
        assert c.get("/modules/tickets/panels/new").status_code == 200
        assert c.get("/modules/tickets/tickets").status_code == 200
        assert c.get("/modules/tickets/tickets?status=closed&category=1&q=bob").status_code == 200

        # Catégorie Discord manquante → refus
        r = c.post("/modules/tickets/panels/new", data={
            "title": "Aide", "style": "buttons", "enabled": "on",
            "categories_json": _form_categories(discord_category_id="")}, follow_redirects=False)
        assert r.status_code == 400 and "catégorie Discord" in r.text

        r = c.post("/modules/tickets/panels/new", data={
            "title": "Aide <script>", "style": "select", "enabled": "on", "color": "#ff0000",
            "categories_json": _form_categories(questions=[{"label": "Pseudo ?"}])}, follow_redirects=False)
        assert r.status_code == 303
        url = r.headers["location"]
        page = c.get(url)
        assert page.status_code == 200 and "Aide &lt;script&gt;" in page.text and "Pseudo ?" in page.text

        panel_id = int(url.rsplit("/", 1)[1])
        cats = json.loads(re.search(r'id="tk-json" value="([^"]*)"', page.text).group(1).replace("&#34;", '"')
                          .replace("&quot;", '"'))
        cat_id = cats[0]["id"]
        # Mise à jour en conservant l'id de catégorie
        r = c.post(url, data={"title": "Aide 2", "style": "buttons", "enabled": "on",
                              "categories_json": json.dumps([_cat(id=cat_id, label="Support +")])},
                   follow_redirects=False)
        assert r.status_code == 303
        assert "Support +" in c.get(url).text
        # Publication impossible hors ligne
        r = c.post(f"/modules/tickets/panels/{panel_id}/publish", follow_redirects=True)
        assert "hors ligne" in r.text
        # Réglages
        r = c.post("/modules/tickets/settings", data={"max_open_per_category": "2", "cooldown": "-5",
                                                      "close_mode": "pirate", "delete_delay": "9999",
                                                      "transcript_channel_id": str(LOGS), "ping_staff": "on"},
                   follow_redirects=False)
        assert r.status_code == 303
        cfg = asyncio.run(_get_cfg(c))
        assert cfg["max_open_per_category"] == 2 and cfg["cooldown"] == 0 and cfg["close_mode"] == "delete"
        assert cfg["delete_delay"] == 300 and cfg["dm_transcript"] is False and cfg["ping_staff"] is True
        # Suppression
        r = c.post(f"/modules/tickets/panels/{panel_id}/delete", follow_redirects=False)
        assert r.status_code == 303
        assert c.get(url, follow_redirects=False).status_code == 303


async def _get_cfg(c):
    db = Database(c.core.db.path)
    await db.connect()
    try:
        return (await db.get_module_row("tickets"))["config"]
    finally:
        await db.close()


def test_web_open_tickets_waiting_first(client_factory):
    with client_factory(["tickets"]) as c:
        assert 'data-default="panneaux"' in c.get("/modules/tickets").text  # rien encore : on commence par le panneau

        async def seed():
            db = Database(c.core.db.path)
            await db.connect()
            try:
                for number, name, who, age in ((1, "alice", "staff", 5), (2, "bruno", "", 1), (3, "chloe", "", 3)):
                    await db.execute("INSERT INTO tickets(number, author_id, author_name, category_label, channel_id, claimed_by_name,"
                                     " opened_at) VALUES (?, '42', ?, 'Support', '777', ?, datetime('now', ?))",
                                     (number, name, who, f"-{age} hours"))
            finally:
                await db.close()

        asyncio.run(seed())
        page = c.get("/modules/tickets").text
        assert "data-default" not in page
        assert page.index("chloe") < page.index("bruno") < page.index("alice")  # en attente d'abord, le plus ancien en tête
        assert "3 h 00" in page and "/777" in page
        r = c.post("/modules/tickets/tickets/1/close", data={"from": "index"}, follow_redirects=False)
        assert r.headers["location"] == "/modules/tickets"


def test_age_of_unreadable_date_is_unknown():
    from discordiabot.modules.tickets.web import age_seconds
    assert age_seconds(None) is None and age_seconds("?") is None and age_seconds("2999-01-01 00:00:00") == 0


def test_web_transcript_route(client_factory, tmp_path):
    with client_factory(["tickets"]) as c:
        async def seed():
            db = Database(c.core.db.path)
            await db.connect()
            try:
                return await db.execute(
                    "INSERT INTO tickets(number, author_id, author_name, category_label, status, transcript_path)"
                    " VALUES (1, '42', 'bob', 'Support', 'closed', '/etc/passwd')")
            finally:
                await db.close()

        tid = asyncio.run(seed())
        # Inconnu → 404 ; connu sans fichier → 404 (le chemin stocké n'est jamais utilisé)
        assert c.get("/modules/tickets/tickets/999/transcript").status_code == 404
        assert c.get(f"/modules/tickets/tickets/{tid}/transcript").status_code == 404
        # Traversée de chemin / id non entier → 404
        for bad in ("../../etc/passwd", "..%2F..%2Fetc%2Fpasswd", "1.html", "-1", "abc"):
            assert c.get(f"/modules/tickets/tickets/{bad}/transcript").status_code == 404
        folder = tmp_path / "transcripts"
        folder.mkdir(exist_ok=True)
        (folder / f"{tid}.html").write_text("<!doctype html><p>Bonjour</p>", encoding="utf-8")
        r = c.get(f"/modules/tickets/tickets/{tid}/transcript")
        assert r.status_code == 200 and "Bonjour" in r.text
        assert "default-src 'none'" in r.headers["content-security-policy"]
        assert r.headers["x-content-type-options"] == "nosniff"
        page = c.get("/modules/tickets/tickets?status=closed")
        assert f"/modules/tickets/tickets/{tid}/transcript" in page.text and "#0001" in page.text
        # Fermeture web : bot hors ligne → message d'erreur, pas de crash
        r = c.post(f"/modules/tickets/tickets/{tid}/close", data={"reason": "x"}, follow_redirects=True)
        assert r.status_code == 200 and "hors ligne" in r.text


def test_web_requires_login(client_factory):
    with client_factory(["tickets"]) as c:
        c.post("/logout")
        r = c.get("/modules/tickets/tickets/1/transcript", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login"


@pytest.mark.asyncio
async def test_effacement_membre_supprime_les_transcriptions_mais_garde_le_ticket(tk):
    mod = tk
    core = mod.core
    mod.transcripts_dir.mkdir(parents=True, exist_ok=True)
    t1 = await core.db.execute("INSERT INTO tickets(number, author_id) VALUES (9001, '77')")
    t2 = await core.db.execute("INSERT INTO tickets(number, author_id) VALUES (9002, '88')")
    mod.transcript_file(t1).write_text("<p>x</p>")
    mod.transcript_file(t2).write_text("<p>y</p>")
    assert await mod.erase_member(77) == {"tickets_transcriptions": 1}
    assert not mod.transcript_file(t1).exists() and mod.transcript_file(t2).exists()
    assert (await core.db.fetchone("SELECT COUNT(*) n FROM tickets WHERE author_id = '77'"))["n"] == 1
    assert await mod.erase_member(77) == {}
