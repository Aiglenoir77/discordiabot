"""Tests du module Vocaux temporaires (sans connexion Discord)."""
from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
import pytest_asyncio

from discordiabot.config import Settings
from discordiabot.core import Core
from discordiabot.db import Database
from discordiabot.modules.tempvoice import MODULE, TempVoiceModule
from discordiabot.modules.tempvoice import logic
from discordiabot.modules.tempvoice.repo import TempVoiceRepo
from discordiabot.modules.tempvoice.views import (
    ACTIONS, CUSTOM_ID_RE, PanelButton, build_panel_view, custom_id, parse_custom_id,
)

GUILD = 800000000000002000
HUB = 1600000000000000001
CAT = 1600000000000000002


# =====================================================================================
# Logique pure
# =====================================================================================
@pytest.mark.parametrize("template, kwargs, expected", [
    ("🎮│Squad de {username}", {"username": "Bob"}, "🎮│Squad de Bob"),
    ("Squad #{count}", {"count": 3}, "Squad #3"),
    ("{game} – {username}", {"username": "Al", "game": "Valorant"}, "Valorant – Al"),
    ("{game}", {"game": None}, "Squad"),
    ("{game}", {"game": "   "}, "Squad"),
    ("{username} {username}", {"username": "X"}, "X X"),
    ("{inconnu} {username}", {"username": "Bob"}, "{inconnu} Bob"),
    ("{0} {username.__class__}", {"username": "Bob"}, "{0} {username.__class__}"),
    ("", {"username": "Bob"}, "🎮│Squad de Bob"),
    (None, {"username": "Bob"}, "🎮│Squad de Bob"),
    ("Salon", {}, "Salon"),
    ("A\nB\tC", {}, "A B C"),
])
def test_render_channel_name(template, kwargs, expected):
    assert logic.render_channel_name(template, **kwargs) == expected


def test_render_values_not_reinterpreted():
    # Un pseudo contenant une variable n'est pas remplacé une seconde fois.
    assert logic.render_channel_name("{username} {count}", username="{count}", count=7) == "{count} 7"


def test_render_length_and_empty_username():
    long = logic.render_channel_name("{username}" * 10, username="x" * 64)
    assert len(long) <= 100
    assert logic.render_channel_name("Squad de {username}", username="") == "Squad de membre"
    assert len(logic.render_channel_name("a" * 500)) == 100
    assert logic.render_channel_name("   ", username="Bob") == "🎮│Squad de Bob"


@pytest.mark.parametrize("order, leaving, expected", [
    ([1, 2, 3], 1, 2),
    ([1, 2, 3], 2, 1),
    ([5], 5, None),
    ([], 1, None),
    ([4, 5], None, 4),
    ([1, 1, 2], 1, 2),
])
def test_choose_new_owner(order, leaving, expected):
    assert logic.choose_new_owner(order, leaving) == expected


@pytest.mark.parametrize("user, owner, perms, expected", [
    (1, 1, None, True),
    (1, 2, None, False),
    (1, 2, {"manage_channels": True}, True),
    (1, 2, {"administrator": True}, True),
    (1, 2, {"move_members": True}, False),
    (1, 2, SimpleNamespace(manage_channels=True, administrator=False), True),
    (1, 2, discord.Permissions(manage_channels=True), True),
    (1, 2, discord.Permissions.none(), False),
    (None, None, None, False),
    ("1", 1, None, True),
])
def test_can_control(user, owner, perms, expected):
    assert logic.can_control(user, owner, perms) is expected


@pytest.mark.parametrize("existing, expected", [
    ([], 1), ([1], 2), ([1, 2, 3], 4), ([2, 3], 1), ([1, 3], 2), ([None, 1], 2), ([3, 1, 2, 5], 4),
])
def test_next_number(existing, expected):
    assert logic.next_number(existing) == expected


@pytest.mark.parametrize("value, expected", [
    (0, 0), ("5", 5), (99, 99), (150, 99), (-3, 0), ("abc", 0), (None, 0), (" 7 ", 7),
])
def test_clamp_user_limit(value, expected):
    assert logic.clamp_user_limit(value) == expected


@pytest.mark.parametrize("value, expected", [(0, 0), (64, 64), (2, 8), (1000, 384), ("x", 0), (-5, 0)])
def test_clamp_bitrate(value, expected):
    assert logic.clamp_bitrate_kbps(value) == expected


def test_cooldowns_injected_clock():
    now = [100.0]
    cd = logic.Cooldowns(clock=lambda: now[0])
    assert cd.remaining(1, 30) == 0
    cd.hit(1)
    assert cd.remaining(1, 30) == 30
    now[0] = 110.0
    assert cd.remaining(1, 30) == 20
    assert cd.remaining(2, 30) == 0
    assert cd.remaining(1, 0) == 0
    now[0] = 131.0
    assert cd.remaining(1, 30) == 0
    cd.hit(1)
    cd.reset(1)
    assert cd.remaining(1, 30) == 0


@pytest.mark.parametrize("kwargs, expected_part", [
    ({"cooldown_remaining": 12.2, "owned": 0, "max_owned": 1, "total": 0, "max_total": 15}, "13 s"),
    ({"cooldown_remaining": 0, "owned": 1, "max_owned": 1, "total": 0, "max_total": 15}, "déjà"),
    ({"cooldown_remaining": 0, "owned": 0, "max_owned": 1, "total": 15, "max_total": 15}, "maximal"),
    ({"cooldown_remaining": 0, "owned": 0, "max_owned": 1, "total": 14, "max_total": 15}, None),
    ({"cooldown_remaining": 0, "owned": 5, "max_owned": 0, "total": 99, "max_total": 0}, None),
])
def test_check_creation(kwargs, expected_part):
    result = logic.check_creation(**kwargs)
    if expected_part is None:
        assert result is None
    else:
        assert expected_part in result


def test_lock_targets():
    entries = [
        {"id": 1, "is_default": True, "allows": False},
        {"id": 2, "allows": True, "staff": False},   # Membre
        {"id": 3, "allows": True, "staff": True},    # Modérateur
    ]
    assert logic.lock_targets(entries) == [2]
    assert logic.lock_targets([{"id": 1, "is_default": True}, {"id": 3, "allows": True, "staff": True}]) == [1]
    assert logic.lock_targets([{"id": 1, "is_default": True, "allows": True}]) == [1]


def test_parse_int():
    assert logic.parse_int("5", 0, 0, 10) == 5
    assert logic.parse_int("50", 0, 0, 10) == 10
    assert logic.parse_int("x", 3, 0, 10) == 3


# =====================================================================================
# DynamicItem
# =====================================================================================
@pytest.mark.parametrize("action", ACTIONS)
def test_custom_id_roundtrip(action):
    cid = custom_id(action, 1500000000000002000)
    assert len(cid) <= 100
    assert parse_custom_id(cid) == (action, 1500000000000002000)
    assert CUSTOM_ID_RE.fullmatch(cid)


@pytest.mark.parametrize("bad", [
    "rbot:tv:delete:123", "rbot:tv:lock:", "rbot:tv:lock:abc", "rbot:rules:accept", "", "rbot:tv:lock:12x",
])
def test_custom_id_rejects(bad):
    assert parse_custom_id(bad) is None


def test_dynamic_item_template():
    assert PanelButton.__discord_ui_compiled_template__.pattern == CUSTOM_ID_RE.pattern
    assert re.fullmatch(PanelButton.__discord_ui_compiled_template__, "rbot:tv:claim:42")


async def test_dynamic_item_build_and_from_custom_id():
    view = build_panel_view(42, locked=True)
    ids = [item.custom_id for item in view.children]
    assert ids == [custom_id(a, 42) for a in ACTIONS]
    labels = [item.item.label for item in view.children]
    assert "🔓 Déverrouiller" in labels and "👁️ Masquer" in labels
    match = CUSTOM_ID_RE.fullmatch("rbot:tv:kick:42")
    item = await PanelButton.from_custom_id(MagicMock(), MagicMock(), match)
    assert item.action == "kick" and item.channel_id == 42


async def test_dynamic_item_callback_delegates():
    module = MagicMock()
    module.handle_button = AsyncMock()
    interaction = MagicMock()
    interaction.client.core.modules = {"tempvoice": module}
    await PanelButton("lock", 42).callback(interaction)
    module.handle_button.assert_awaited_once_with(interaction, "lock", 42)


# =====================================================================================
# Dépôt SQLite et gestion des événements vocaux
# =====================================================================================
def make_settings(tmp_path):
    return Settings(token=None, guild_id=GUILD, db_path=tmp_path / "tv.db", web_host="127.0.0.1", web_port=0,
                    dashboard_password="test", secret_key="x" * 32, timezone="Europe/Paris")


@pytest_asyncio.fixture
async def tv(tmp_path):
    c = Core(make_settings(tmp_path), Database(tmp_path / "tv.db"))
    await c.start([TempVoiceModule], with_bot=False)
    module = c.modules["tempvoice"]
    await c.db.set_module_enabled("tempvoice", True)
    yield module
    for task in list(module._delete_tasks.values()):
        task.cancel()
    await c.db.close()


async def test_repo(tv):
    repo = tv.repo
    hub_id = await repo.add_hub(HUB, user_limit=150, bitrate=2)
    hub = await repo.get_hub(hub_id)
    assert hub["user_limit"] == 99 and hub["bitrate"] == 8 and hub["category_id"] is None
    assert hub["name_template"] == logic.DEFAULT_TEMPLATE
    assert (await repo.hub_by_channel(HUB))["id"] == hub_id
    await repo.update_hub(hub_id, category_id=CAT, name_template="X {count}", user_limit=4, bitrate=64)
    hub = await repo.get_hub(hub_id)
    assert hub["category_id"] == str(CAT) and hub["user_limit"] == 4 and hub["bitrate"] == 64
    await repo.add_channel(11, hub_id=hub_id, owner_id=7, number=1)
    await repo.add_channel(12, hub_id=hub_id, owner_id=8, number=2)
    assert await repo.count_channels() == 2
    assert sorted(await repo.numbers_for_hub(hub_id)) == [1, 2]
    assert len(await repo.owned_by(7)) == 1
    await repo.set_owner(11, 8)
    assert len(await repo.owned_by(8)) == 2
    await repo.remove_channel(11)
    assert await repo.get_channel(11) is None
    await repo.delete_hub(hub_id)
    assert await repo.list_hubs() == []
    assert isinstance(tv.repo, TempVoiceRepo) and tv.repo.db is tv.core.db
    assert MODULE is TempVoiceModule


class FakeChannel:
    _next = 5000

    def __init__(self, guild, name="salon", category=None, cid=None):
        if cid is None:
            FakeChannel._next += 1
            cid = FakeChannel._next
        self.id = cid
        self.name = name
        self.guild = guild
        self.category = category
        self.members: list = []
        self.user_limit = 0
        self.mention = f"<#{cid}>"
        self.send = AsyncMock()
        self.delete = AsyncMock()
        self.edit = AsyncMock()
        self.set_permissions = AsyncMock()
        self.overwrites: dict = {}

    def overwrites_for(self, target):
        return self.overwrites.get(target, discord.PermissionOverwrite())


class FakeMember:
    def __init__(self, mid, name, guild, bot=False):
        self.id = mid
        self.display_name = name
        self.mention = f"<@{mid}>"
        self.bot = bot
        self.guild = guild
        self.activities = []
        self.channel = None
        self.send = AsyncMock()
        self.guild_permissions = discord.Permissions.none()
        self.move_to = AsyncMock(side_effect=self._move)

    async def _move(self, channel, reason=None):
        if self.channel is not None and self in self.channel.members:
            self.channel.members.remove(self)
        self.channel = channel
        if channel is not None:
            channel.members.append(self)

    def __str__(self):
        return self.display_name


class FakeGuild:
    def __init__(self):
        self.id = GUILD
        self.members: dict[int, FakeMember] = {}
        self.channels: dict[int, FakeChannel] = {}
        self.bitrate_limit = 96000
        self.create_voice_channel = AsyncMock(side_effect=self._create)

    async def _create(self, name, **kwargs):
        ch = FakeChannel(self, name=name, category=kwargs.get("category"))
        ch.created_kwargs = kwargs
        self.channels[ch.id] = ch
        return ch

    def get_member(self, mid):
        return self.members.get(mid)

    def get_channel(self, cid):
        return self.channels.get(cid)

    def member(self, mid, name, bot=False):
        m = FakeMember(mid, name, self, bot)
        self.members[mid] = m
        return m


def vs(channel):
    return SimpleNamespace(channel=channel)


async def move(module, member, channel):
    """Déplace le membre puis déclenche on_voice_state_update comme Discord."""
    before = member.channel
    await member._move(channel)
    await module.handle_voice_state(member, vs(before), vs(channel))
    tasks = list(module._delete_tasks.values())
    if tasks:
        await asyncio.wait(tasks, timeout=2)


@pytest_asyncio.fixture
async def world(tv):
    guild = FakeGuild()
    category = SimpleNamespace(id=CAT, name="──[ SALONS VOCAUX ]──", overwrites={})
    hub_ch = FakeChannel(guild, name=logic.DEFAULT_HUB_NAME, category=category, cid=HUB)
    guild.channels[HUB] = hub_ch
    tv._get_channel = lambda cid: guild.channels.get(int(cid))
    tv.core.emit_log = AsyncMock()
    hub_id = await tv.repo.add_hub(HUB, user_limit=5, bitrate=64)
    return SimpleNamespace(module=tv, guild=guild, hub=hub_ch, hub_id=hub_id, category=category)


async def test_join_hub_creates_and_moves(world):
    m, g = world.module, world.guild
    alice = g.member(1, "Alice")
    await move(m, alice, world.hub)
    g.create_voice_channel.assert_awaited_once()
    args, kwargs = g.create_voice_channel.call_args
    assert args[0] == "🎮│Squad de Alice"
    assert kwargs["category"] is world.category
    assert kwargs["user_limit"] == 5 and kwargs["bitrate"] == 64000
    ow = kwargs["overwrites"][alice]
    assert ow.manage_channels is True and ow.move_members is True and ow.connect is True
    rows = await m.repo.list_channels()
    assert len(rows) == 1 and rows[0]["owner_id"] == "1" and rows[0]["number"] == 1
    temp = g.channels[int(rows[0]["channel_id"])]
    assert alice in temp.members and alice not in world.hub.members
    temp.send.assert_awaited_once()  # panneau de contrôle
    assert "view" in temp.send.call_args.kwargs
    m.core.emit_log.assert_awaited()
    assert m.core.emit_log.call_args.args[1] == "tempvoice"


async def test_name_uses_game_and_count(world):
    m, g = world.module, world.guild
    await m.repo.update_hub(world.hub_id, category_id=None, name_template="{game} #{count}", user_limit=0, bitrate=0)
    a = g.member(1, "A")
    a.activities = [SimpleNamespace(type=discord.ActivityType.playing, name="Warzone")]
    b = g.member(2, "B")
    await move(m, a, world.hub)
    await move(m, b, world.hub)
    names = [c.args[0] for c in g.create_voice_channel.call_args_list]
    assert names == ["Warzone #1", "Squad #2"]
    assert "bitrate" not in g.create_voice_channel.call_args.kwargs


async def test_empty_channel_deleted(world):
    m, g = world.module, world.guild
    alice = g.member(1, "Alice")
    await move(m, alice, world.hub)
    temp = alice.channel
    await move(m, alice, None)
    temp.delete.assert_awaited_once()
    assert await m.repo.list_channels() == []
    assert m.core.emit_log.await_count == 2


async def test_delete_delay_cancelled_on_rejoin(world):
    m, g = world.module, world.guild
    await m.update_config(delete_delay=60)
    alice = g.member(1, "Alice")
    await move(m, alice, world.hub)
    temp = alice.channel
    before = temp
    await alice._move(None)
    await m.handle_voice_state(alice, vs(before), vs(None))
    assert temp.id in m._delete_tasks
    await alice._move(temp)
    await m.handle_voice_state(alice, vs(None), vs(temp))
    assert temp.id not in m._delete_tasks
    temp.delete.assert_not_awaited()


async def test_owner_leaves_transfer_to_oldest(world):
    m, g = world.module, world.guild
    alice, bob, carl = g.member(1, "Alice"), g.member(2, "Bob"), g.member(3, "Carl")
    await move(m, alice, world.hub)
    temp = alice.channel
    await move(m, bob, temp)
    await move(m, carl, temp)
    await move(m, alice, None)
    row = await m.repo.get_channel(temp.id)
    assert row["owner_id"] == "2"
    temp.delete.assert_not_awaited()
    calls = temp.set_permissions.call_args_list
    assert any(c.args[0] is alice and c.kwargs.get("overwrite") is None for c in calls)
    assert any(c.args[0] is bob and c.kwargs["overwrite"].manage_channels for c in calls)


async def test_owner_leaves_no_transfer_when_disabled(world):
    m, g = world.module, world.guild
    await m.update_config(auto_transfer=False)
    alice, bob = g.member(1, "Alice"), g.member(2, "Bob")
    await move(m, alice, world.hub)
    temp = alice.channel
    await move(m, bob, temp)
    await move(m, alice, None)
    assert (await m.repo.get_channel(temp.id))["owner_id"] == "1"


async def test_non_owner_leaving_keeps_owner(world):
    m, g = world.module, world.guild
    alice, bob = g.member(1, "Alice"), g.member(2, "Bob")
    await move(m, alice, world.hub)
    temp = alice.channel
    await move(m, bob, temp)
    await move(m, bob, None)
    assert (await m.repo.get_channel(temp.id))["owner_id"] == "1"
    temp.delete.assert_not_awaited()


async def test_cooldown_and_max_owned(world):
    m, g = world.module, world.guild
    now = [1000.0]
    m.cooldowns = logic.Cooldowns(clock=lambda: now[0])
    alice = g.member(1, "Alice")
    await move(m, alice, world.hub)
    temp = alice.channel
    # Rejoint le hub en possédant déjà un salon (non vide grâce à Bob) : renvoyée dans son salon.
    bob = g.member(2, "Bob")
    await move(m, bob, temp)
    await m.update_config(auto_transfer=False)
    now[0] += 100
    await move(m, alice, world.hub)
    assert g.create_voice_channel.await_count == 1
    assert alice.channel is temp
    alice.send.assert_awaited()
    # Cooldown : Carl crée, supprime, recrée trop vite.
    carl = g.member(3, "Carl")
    await move(m, carl, world.hub)
    carl_temp = carl.channel
    await move(m, carl, None)
    carl_temp.delete.assert_awaited_once()
    await move(m, carl, world.hub)
    assert g.create_voice_channel.await_count == 2
    assert carl.channel is None and "Patiente" in carl.send.call_args.args[0]
    now[0] += 31
    await move(m, carl, world.hub)
    assert g.create_voice_channel.await_count == 3


async def test_global_limit(world):
    m, g = world.module, world.guild
    await m.update_config(max_channels=1)
    a, b = g.member(1, "A"), g.member(2, "B")
    await move(m, a, world.hub)
    await move(m, b, world.hub)
    assert g.create_voice_channel.await_count == 1
    assert b.channel is None


async def test_disabled_does_nothing(world):
    m, g = world.module, world.guild
    await m.core.db.set_module_enabled("tempvoice", False)
    a = g.member(1, "A")
    await move(m, a, world.hub)
    g.create_voice_channel.assert_not_awaited()


async def test_bots_and_mute_ignored(world):
    m, g = world.module, world.guild
    robot = g.member(9, "Robot", bot=True)
    await move(m, robot, world.hub)
    a = g.member(1, "A")
    await m.handle_voice_state(a, vs(world.hub), vs(world.hub))
    g.create_voice_channel.assert_not_awaited()


async def test_unregistered_channel_never_deleted(world):
    m, g = world.module, world.guild
    other = FakeChannel(g, name="🎮│Squad 1", cid=1500000000000002000)
    g.channels[other.id] = other
    a = g.member(1, "A")
    await move(m, a, other)
    await move(m, a, None)
    other.delete.assert_not_awaited()
    assert await m.delete_temp(other, "test") is False
    other.delete.assert_not_awaited()


async def test_move_failure_deletes_new_channel(world):
    m, g = world.module, world.guild
    a = g.member(1, "A")
    await a._move(world.hub)
    a.move_to = AsyncMock(side_effect=discord.HTTPException(MagicMock(status=400), "parti"))
    await m.handle_voice_state(a, vs(None), vs(world.hub))
    created = list(g.channels.values())[-1]
    created.delete.assert_awaited_once()
    assert await m.repo.list_channels() == []


async def test_cleanup_on_ready(world):
    m, g = world.module, world.guild
    empty = FakeChannel(g, name="vide")
    busy = FakeChannel(g, name="occupé")
    g.channels[empty.id] = empty
    g.channels[busy.id] = busy
    bob = g.member(2, "Bob")
    busy.members.append(bob)
    await m.repo.add_channel(empty.id, hub_id=world.hub_id, owner_id=1, number=1)
    await m.repo.add_channel(busy.id, hub_id=world.hub_id, owner_id=1, number=2)  # propriétaire absent
    await m.repo.add_channel(999, hub_id=world.hub_id, owner_id=3, number=3)      # disparu
    stats = await m.cleanup()
    assert stats == {"forgotten": 1, "deleted": 1, "kept": 1}
    empty.delete.assert_awaited_once()
    busy.delete.assert_not_awaited()
    assert [r["channel_id"] for r in await m.repo.list_channels()] == [str(busy.id)]
    assert (await m.repo.get_channel(busy.id))["owner_id"] == "2"


async def test_on_ready_registers_items_once(world):
    m = world.module
    m.core.bot = MagicMock()
    await m.on_ready()
    await m.on_ready()
    m.core.bot.add_dynamic_items.assert_called_once_with(PanelButton)
    m.core.bot = None


# --- actions (panneau / commandes) --------------------------------------------------------
def fake_interaction(guild, user):
    inter = MagicMock()
    inter.guild = guild
    inter.user = user
    done = [False]
    inter.response.is_done = lambda: done[0]

    async def _defer(**kw):
        done[0] = True
    inter.response.defer = AsyncMock(side_effect=_defer)
    inter.response.send_message = AsyncMock()
    inter.response.send_modal = AsyncMock()
    inter.followup.send = AsyncMock()
    inter.message = None
    return inter


def last_reply(inter):
    if inter.followup.send.await_count:
        return inter.followup.send.call_args.args[0]
    return inter.response.send_message.call_args.args[0]


async def test_actions_permissions_and_effects(world):
    m, g = world.module, world.guild
    alice, bob, carl = g.member(1, "Alice"), g.member(2, "Bob"), g.member(3, "Carl")
    await move(m, alice, world.hub)
    temp = alice.channel
    await move(m, bob, temp)

    # Bob n'est pas propriétaire : refus.
    inter = fake_interaction(g, bob)
    await m.run_action(inter, "rename", temp.id, value="Chez Bob")
    assert "Seul le propriétaire" in last_reply(inter)
    temp.edit.assert_not_awaited()

    # Un modérateur (Gérer les salons) peut agir.
    carl.guild_permissions = discord.Permissions(manage_channels=True)
    inter = fake_interaction(g, carl)
    await m.run_action(inter, "limit", temp.id, value=4)
    temp.edit.assert_awaited_with(user_limit=4, reason="Limite modifiée par Carl")
    assert "4 place" in last_reply(inter)

    inter = fake_interaction(g, alice)
    await m.run_action(inter, "rename", temp.id, value="Chez\nAlice")
    assert temp.edit.call_args.kwargs["name"] == "Chez Alice"

    # Expulsion : déconnexion + interdiction de revenir.
    inter = fake_interaction(g, alice)
    await m.run_action(inter, "kick", temp.id, value=bob.id)
    assert bob.channel is None
    temp.set_permissions.assert_awaited_with(bob, connect=False, reason="Expulsé par Alice")
    inter = fake_interaction(g, alice)
    await m.run_action(inter, "kick", temp.id, value=alice.id)
    assert "toi-même" in last_reply(inter)

    # Transfert puis réclamation.
    await move(m, bob, temp)
    inter = fake_interaction(g, alice)
    await m.run_action(inter, "transfer", temp.id, value=bob.id)
    assert (await m.repo.get_channel(temp.id))["owner_id"] == "2"
    inter = fake_interaction(g, alice)
    await m.run_action(inter, "claim", temp.id)
    assert "toujours présent" in last_reply(inter)
    await m.update_config(auto_transfer=False)
    await move(m, bob, None)
    inter = fake_interaction(g, alice)
    await m.run_action(inter, "claim", temp.id)
    assert (await m.repo.get_channel(temp.id))["owner_id"] == "1"
    inter = fake_interaction(g, carl)
    await m.run_action(inter, "claim", temp.id)
    assert "Rejoins" in last_reply(inter)


async def test_action_unknown_channel_and_disabled(world):
    m, g = world.module, world.guild
    a = g.member(1, "A")
    inter = fake_interaction(g, a)
    await m.run_action(inter, "lock", 424242)
    assert "pas (ou plus)" in last_reply(inter)
    await m.core.db.set_module_enabled("tempvoice", False)
    inter = fake_interaction(g, a)
    await m.run_action(inter, "lock", 424242)
    assert "désactivé" in last_reply(inter)


async def test_button_rename_opens_modal_and_kick_select(world):
    m, g = world.module, world.guild
    alice, bob = g.member(1, "Alice"), g.member(2, "Bob")
    await move(m, alice, world.hub)
    temp = alice.channel
    inter = fake_interaction(g, alice)
    await m.handle_button(inter, "rename", temp.id)
    inter.response.send_modal.assert_awaited_once()
    inter = fake_interaction(g, alice)
    await m.handle_button(inter, "kick", temp.id)
    assert "Personne" in last_reply(inter)
    await move(m, bob, temp)
    inter = fake_interaction(g, alice)
    await m.handle_button(inter, "transfer", temp.id)
    assert "view" in inter.response.send_message.call_args.kwargs


async def test_lock_toggle(world, monkeypatch):
    m, g = world.module, world.guild
    alice = g.member(1, "Alice")
    await move(m, alice, world.hub)
    temp = alice.channel
    class Role:
        id = 77
    role = Role()
    monkeypatch.setattr(m, "target_roles", lambda ch: [role])

    async def set_perms(target, overwrite=None, reason=None, **kw):
        if overwrite is None:
            temp.overwrites.pop(target, None)
        else:
            temp.overwrites[target] = overwrite
    temp.set_permissions = AsyncMock(side_effect=set_perms)
    temp.category = SimpleNamespace(overwrites_for=lambda r: discord.PermissionOverwrite(connect=True))
    assert not m.is_locked(temp)
    inter = fake_interaction(g, alice)
    await m.run_action(inter, "lock", temp.id)
    assert m.is_locked(temp) and "verrouillé" in last_reply(inter)
    inter = fake_interaction(g, alice)
    await m.run_action(inter, "lock", temp.id)
    assert not m.is_locked(temp)
    assert temp.overwrites[role].connect is True  # valeur de la catégorie restaurée
    inter = fake_interaction(g, alice)
    await m.run_action(inter, "hide", temp.id, value=True)
    assert m.is_hidden(temp)


# =====================================================================================
# Pages web
# =====================================================================================
def test_web_pages(client_factory):
    with client_factory(["tempvoice"]) as c:
        r = c.get("/modules/tempvoice")
        assert r.status_code == 200
        assert "Vocaux temporaires" in r.text and "Aucun hub" in r.text
        assert "hors ligne" in r.text

        # Création d'un hub : bot hors ligne → erreur affichée.
        r = c.post("/modules/tempvoice/hubs/create", data={"category_id": str(CAT), "name": "➕ Créer une Squad"})
        assert r.status_code == 200 and "hors ligne" in r.text

        # Association d'un salon existant (bot hors ligne : id accepté).
        r = c.post("/modules/tempvoice/hubs/link", data={"channel_id": "abc"})
        assert "invalide" in r.text
        r = c.post("/modules/tempvoice/hubs/link", data={"channel_id": str(HUB)})
        assert "Salon associé" in r.text and str(HUB) in r.text
        r = c.post("/modules/tempvoice/hubs/link", data={"channel_id": str(HUB)})
        assert "déjà un hub" in r.text

        # Édition du hub.
        r = c.post("/modules/tempvoice/hubs/1", data={"category_id": str(CAT), "name_template": "Squad {count}",
                                                      "user_limit": "200", "bitrate": "64"})
        assert "Hub enregistré" in r.text and "Squad {count}" in r.text and 'value="99"' in r.text
        r = c.post("/modules/tempvoice/hubs/99", data={"name_template": "x"})
        assert "introuvable" in r.text

        # Réglages généraux.
        r = c.post("/modules/tempvoice/settings", data={"delete_delay": "10", "create_cooldown": "5",
                                                        "max_owned": "2", "max_channels": "999",
                                                        "auto_transfer": "on"})
        assert "Réglages enregistrés" in r.text
        assert 'name="delete_delay" value="10"' in r.text and 'name="max_channels" value="200"' in r.text

        # Fermeture d'un salon inconnu.
        r = c.post("/modules/tempvoice/channels/123/close")
        assert "inconnu" in r.text

        # Suppression du hub avec le salon : impossible hors ligne ; sans : OK.
        r = c.post("/modules/tempvoice/hubs/1/delete", data={"delete_channel": "on"})
        assert "hors ligne" in r.text
        r = c.post("/modules/tempvoice/hubs/1/delete", data={})
        assert "Hub supprimé" in r.text and "Aucun hub" in r.text


def test_web_requires_login(client_factory):
    with client_factory(["tempvoice"]) as c:
        c.post("/logout")
        r = c.get("/modules/tempvoice", follow_redirects=False)
        assert r.status_code == 303
