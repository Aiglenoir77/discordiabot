"""Tests du module rolemenus (sans Discord)."""
from __future__ import annotations

import re
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from discordiabot.modules.rolemenus import PublishError
from discordiabot.modules.rolemenus.logic import (
    compute_role_changes,
    emoji_key,
    parse_emoji,
    reaction_role_changes,
    summary_message,
    validate_menu,
)
from discordiabot.modules.rolemenus.views import (
    BUTTON_TEMPLATE,
    SELECT_TEMPLATE,
    RoleMenuButton,
    RoleMenuSelect,
    build_embed,
    build_view,
)
from discordiabot.modules.rolemenus.web import menu_from_form

MENU = [1, 2, 3]


# --- compute_role_changes ----------------------------------------------------------------------
@pytest.mark.parametrize("current, selected, expected", [
    ([], [1, 2], ([1, 2], [])),
    ([1], [1, 2], ([2], [])),
    ([1, 2], [2], ([], [1])),
    ([1, 2, 3], [], ([], [1, 2, 3])),
    ([1, 99], [3], ([3], [1])),           # rôle hors menu (99) jamais touché
    ([], [], ([], [])),
    ([2], [2], ([], [])),
    ([], [42], ([], [])),                 # sélection hors menu ignorée
    ([], [3, 1], ([1, 3], [])),           # ordre du menu
])
def test_normal_sync(current, selected, expected):
    assert compute_role_changes("normal", current, MENU, selected) == expected


@pytest.mark.parametrize("current, clicked, expected", [
    ([], [1], ([1], [])),
    ([1], [1], ([], [1])),
    ([1], [2], ([2], [])),                # normal : n'enlève pas les autres
    ([1, 2, 3], [3], ([], [3])),
    ([99], [99], ([], [])),
])
def test_normal_toggle(current, clicked, expected):
    assert compute_role_changes("normal", current, MENU, clicked, toggle=True) == expected


@pytest.mark.parametrize("current, selected, expected", [
    ([], [2], ([2], [])),
    ([1], [2], ([2], [1])),
    ([1, 3], [2], ([2], [1, 3])),
    ([2], [2], ([], [])),
    ([2], [], ([], [2])),
    ([], [3, 1], ([3], [])),              # plusieurs cochés : le premier choisi seulement
    ([1, 99], [], ([], [1])),
])
def test_unique_sync(current, selected, expected):
    assert compute_role_changes("unique", current, MENU, selected) == expected


@pytest.mark.parametrize("current, clicked, expected", [
    ([], [1], ([1], [])),
    ([1], [2], ([2], [1])),
    ([1, 3], [2], ([2], [1, 3])),
    ([2], [2], ([], [2])),                # reclic : retire
    ([2, 99], [1], ([1], [2])),
    ([], [], ([], [])),
])
def test_unique_toggle(current, clicked, expected):
    assert compute_role_changes("unique", current, MENU, clicked, toggle=True) == expected


@pytest.mark.parametrize("toggle", [False, True])
@pytest.mark.parametrize("current, selected, expected", [
    ([], [1], ([1], [])),
    ([1], [1], ([], [])),                 # jamais de retrait
    ([1, 2], [], ([], [])),
    ([1], [2, 3], ([2, 3], [])),
])
def test_verify(toggle, current, selected, expected):
    assert compute_role_changes("verify", current, MENU, selected, toggle=toggle) == expected


@pytest.mark.parametrize("toggle", [False, True])
@pytest.mark.parametrize("current, selected, expected", [
    ([1], [1], ([], [1])),
    ([], [1], ([], [])),                  # jamais d'ajout
    ([1, 2, 3], [2, 3], ([], [2, 3])),
    ([1, 2], [], ([], [])),
])
def test_drop(toggle, current, selected, expected):
    assert compute_role_changes("drop", current, MENU, selected, toggle=toggle) == expected


def test_unknown_mode_falls_back_to_normal():
    assert compute_role_changes("???", [1], MENU, [2]) == ([2], [1])


@pytest.mark.parametrize("mode, current, role, added, expected", [
    ("normal", [], 1, True, ([1], [])),
    ("normal", [1], 1, True, ([], [])),
    ("normal", [1], 1, False, ([], [1])),
    ("normal", [], 1, False, ([], [])),
    ("unique", [2, 3], 1, True, ([1], [2, 3])),
    ("unique", [1], 1, False, ([], [1])),
    ("verify", [], 1, True, ([1], [])),
    ("verify", [1], 1, False, ([], [])),
    ("drop", [1], 1, True, ([], [1])),
    ("drop", [], 1, True, ([], [])),
    ("drop", [1], 1, False, ([], [])),
    ("normal", [], 42, True, ([], [])),
])
def test_reaction_changes(mode, current, role, added, expected):
    assert reaction_role_changes(mode, current, MENU, role, added) == expected


def test_summary_message():
    assert "ajouté" in summary_message(["A"], [])
    assert "ajoutés" in summary_message(["A", "B"], [])
    msg = summary_message(["A"], ["B"])
    assert "A" in msg and "retiré" in msg
    assert "Aucun changement" in summary_message([], [])
    assert "déjà" in summary_message([], [], "verify")
    assert "rien à retirer" in summary_message([], [], "drop")


# --- emojis et validation ------------------------------------------------------------------------
def test_parse_emoji():
    assert parse_emoji("🎮").name == "🎮"
    assert parse_emoji("1️⃣") is not None
    custom = parse_emoji("<:pepe:123456789012345678>")
    assert custom.id == 123456789012345678 and not custom.animated
    assert parse_emoji("<a:dance:123456789012345678>").animated
    for bad in ("", "abc", ":smile:", "🎮 x", "1", "<:x:12>", "a" * 20):
        assert parse_emoji(bad) is None, bad
    assert emoji_key("❤️") == emoji_key("❤")
    assert emoji_key(discord.PartialEmoji(name="x", id=5)) == "5"
    assert emoji_key("<:pepe:123456789012345678>") == "123456789012345678"


def menu_dict(**kw):
    base = {"name": "Jeux", "style": "buttons", "mode": "normal", "max_roles": 0, "title": "", "description": "",
            "channel_id": "", "required_role_id": "", "color": "#5865F2"}
    base.update(kw)
    return base


def opt(role="111", label="A", emoji="", **kw):
    return {"role_id": role, "label": label, "emoji": emoji, "description": "", "button_style": "primary", **kw}


def test_validate_ok():
    assert validate_menu(menu_dict(), [opt()]) == []
    assert validate_menu(menu_dict(style="reactions"), [opt(emoji="🎮")]) == []
    assert validate_menu(menu_dict(style="select", max_roles=2), [opt(), opt("222", "B")]) == []


@pytest.mark.parametrize("menu_kw, options, fragment", [
    ({"name": ""}, [opt()], "nom"),
    ({"name": "x" * 101}, [opt()], "nom"),
    ({"style": "foo"}, [opt()], "Style"),
    ({"mode": "foo"}, [opt()], "Mode"),
    ({}, [], "au moins une option"),
    ({}, [opt(str(i)) for i in range(1, 27)], "Trop d'options"),
    ({"style": "reactions"}, [opt(str(i), emoji="🎮" if i == 1 else f"{i}️⃣") for i in range(1, 22)], "maximum 20"),
    ({}, [opt(""), ], "choisis un rôle"),
    ({}, [opt(), opt()], "déjà utilisé"),
    ({}, [opt(label="x" * 81)], "80"),
    ({}, [opt(emoji="pas un emoji")], "emoji invalide"),
    ({}, [opt(label="", emoji="")], "libellé ou un emoji"),
    ({"style": "select"}, [opt(label="", emoji="🎮")], "obligatoire"),
    ({"style": "reactions"}, [opt(emoji="")], "emoji est obligatoire"),
    ({"style": "reactions"}, [opt(emoji="🎮"), opt("222", emoji="🎮")], "emoji est déjà"),
    ({}, [opt(button_style="violet")], "couleur de bouton"),
    ({"max_roles": 30}, [opt()], "maximum de rôles"),
    ({"required_role_id": "abc"}, [opt()], "Rôle requis"),
    ({}, [opt(description="x" * 101)], "100"),
])
def test_validate_errors(menu_kw, options, fragment):
    errors = validate_menu(menu_dict(**menu_kw), options)
    assert any(fragment.lower() in e.lower() for e in errors), errors


def test_validate_publish_requires_channel():
    assert any("salon" in e for e in validate_menu(menu_dict(), [opt()], for_publish=True))
    assert validate_menu(menu_dict(channel_id="123"), [opt()], for_publish=True) == []


# --- composants ----------------------------------------------------------------------------------
def test_templates():
    assert re.fullmatch(BUTTON_TEMPLATE, "rbot:rm:12:345").groupdict() == {"menu": "12", "opt": "345"}
    assert re.fullmatch(SELECT_TEMPLATE, "rbot:rmsel:7")["menu"] == "7"
    assert re.fullmatch(BUTTON_TEMPLATE, "rbot:rmsel:7") is None
    assert re.fullmatch(SELECT_TEMPLATE, "rbot:rm:1:2") is None
    assert re.fullmatch(BUTTON_TEMPLATE, "rbot:rm:a:2") is None


@pytest.mark.asyncio
async def test_from_custom_id():
    btn = await RoleMenuButton.from_custom_id(MagicMock(), MagicMock(), re.fullmatch(BUTTON_TEMPLATE, "rbot:rm:3:9"))
    assert (btn.menu_id, btn.option_id, btn.custom_id) == (3, 9, "rbot:rm:3:9")
    sel = await RoleMenuSelect.from_custom_id(MagicMock(), MagicMock(), re.fullmatch(SELECT_TEMPLATE, "rbot:rmsel:4"))
    assert sel.menu_id == 4 and sel.custom_id == "rbot:rmsel:4"


def numbered(n, **kw):
    return [dict(opt(str(1000 + i), f"R{i}", **kw), id=i + 1) for i in range(n)]


@pytest.mark.asyncio
async def test_build_view_buttons():
    view = build_view({"id": 5, "style": "buttons"}, numbered(12, emoji="🎮"))
    assert view.timeout is None and view.is_persistent()
    ids = [c.custom_id for c in view.children]
    assert ids[0] == "rbot:rm:5:1" and ids[-1] == "rbot:rm:5:12"
    assert sorted({c.row for c in view.children}) == [0, 1, 2]
    rows = view.to_components()
    assert len(rows) == 3 and len(rows[0]["components"]) == 5 and len(rows[2]["components"]) == 2
    assert rows[0]["components"][0]["style"] == discord.ButtonStyle.primary.value


@pytest.mark.asyncio
async def test_build_view_25_buttons_and_select():
    assert len(build_view({"id": 1, "style": "buttons"}, numbered(25)).to_components()) == 5
    view = build_view({"id": 2, "style": "select", "mode": "normal", "max_roles": 3}, numbered(10))
    (select,) = view.children
    assert select.custom_id == "rbot:rmsel:2"
    assert select.item.min_values == 0 and select.item.max_values == 3
    assert [o.value for o in select.item.options][:2] == ["1", "2"]
    view = build_view({"id": 2, "style": "select", "mode": "normal", "max_roles": 0}, numbered(4))
    assert view.children[0].item.max_values == 4
    view = build_view({"id": 2, "style": "select", "mode": "unique", "max_roles": 5}, numbered(4))
    assert view.children[0].item.max_values == 1


def test_build_view_reactions_none_and_embed():
    menu = {"id": 1, "style": "reactions", "title": "T", "description": "Choisis", "color": "#FF0000"}
    options = numbered(2, emoji="🎮")
    assert build_view(menu, options) is None
    embed = build_embed(menu, options)
    assert embed.title == "T" and embed.colour.value == 0xFF0000
    assert "Choisis" in embed.description and "<@&1000>" in embed.description and "🎮" in embed.description
    embed = build_embed(dict(menu, style="buttons"), options)
    assert embed.description == "Choisis"
    assert "<@&1001>" in build_embed(dict(menu, style="buttons", description=""), options).description


# --- dépôt SQLite --------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_repo_crud(core):
    repo = core.modules["rolemenus"].repo
    menu_id = await repo.create_menu(menu_dict(channel_id="55", enabled=1))
    ids = await repo.save_options(menu_id, [opt("1", "A"), opt("2", "B")])
    assert [o["label"] for o in await repo.options(menu_id)] == ["A", "B"]
    # réordonnancement + modification + ajout + suppression, les ids existants sont conservés
    new_ids = await repo.save_options(menu_id, [dict(opt("2", "B2"), id=ids[1]), opt("3", "C")])
    assert new_ids[0] == ids[1] and new_ids[1] not in ids
    opts = await repo.options(menu_id)
    assert [(o["id"], o["label"], o["position"]) for o in opts] == [(ids[1], "B2", 0), (new_ids[1], "C", 1)]

    menus = await repo.list_menus()
    assert menus[0]["option_count"] == 2 and menus[0]["message_id"] == ""
    await repo.set_message(menu_id, 999)
    assert (await repo.get_menu_by_message(999))["id"] == menu_id
    await repo.update_menu(menu_id, {"name": "Nouveau", "mode": "unique"})
    assert (await repo.get_menu(menu_id))["mode"] == "unique"

    copy_id = await repo.duplicate_menu(menu_id)
    copy = await repo.get_menu(copy_id)
    assert copy["name"] == "Nouveau (copie)" and copy["message_id"] == ""
    assert [o["label"] for o in await repo.options(copy_id)] == ["B2", "C"]

    await repo.clear_message(999)
    assert (await repo.get_menu(menu_id))["message_id"] == ""
    await repo.delete_menu(menu_id)
    assert await repo.get_menu(menu_id) is None and await repo.options(menu_id) == []
    assert await repo.duplicate_menu(12345) is None


# --- clics ---------------------------------------------------------------------------------------
def make_role(rid, name):
    role = MagicMock(spec=discord.Role, id=rid, mention=f"<@&{rid}>")
    role.name = name
    return role


def fake_interaction(member_roles=(), add_side_effect=None):
    roles = {1001: make_role(1001, "Valorant"), 1002: make_role(1002, "Minecraft"), 1003: make_role(1003, "LoL")}
    member = MagicMock(spec=discord.Member, id=42, mention="<@42>")
    member.roles = [roles[r] for r in member_roles]
    member.add_roles = AsyncMock(side_effect=add_side_effect)
    member.remove_roles = AsyncMock()
    guild = MagicMock()
    guild.get_role.side_effect = lambda i: roles.get(i)
    inter = MagicMock()
    inter.guild = guild
    inter.user = member
    inter.response.is_done.return_value = False
    inter.response.send_message = AsyncMock()
    return inter, member, roles


def sent(inter):
    args, kwargs = inter.response.send_message.call_args
    assert kwargs.get("ephemeral") is True
    return args[0]


async def setup_menu(core, **kw):
    mod = core.modules["rolemenus"]
    await core.db.set_module_enabled("rolemenus", True)
    menu_id = await mod.repo.create_menu(menu_dict(enabled=1, **kw))
    opt_ids = await mod.repo.save_options(menu_id, [opt("1001", "V"), opt("1002", "M"), opt("1003", "L")])
    return mod, menu_id, opt_ids


@pytest.mark.asyncio
async def test_button_disabled_module(core):
    mod, menu_id, opt_ids = await setup_menu(core)
    await core.db.set_module_enabled("rolemenus", False)
    inter, member, _ = fake_interaction()
    await mod.handle_button(inter, menu_id, opt_ids[0])
    assert "désactivés" in sent(inter)
    member.add_roles.assert_not_called()


@pytest.mark.asyncio
async def test_button_disabled_or_missing_menu(core):
    mod, menu_id, opt_ids = await setup_menu(core)
    await mod.repo.update_menu(menu_id, {"enabled": 0})
    inter, _, _ = fake_interaction()
    await mod.handle_button(inter, menu_id, opt_ids[0])
    assert "plus disponible" in sent(inter)
    inter, _, _ = fake_interaction()
    await mod.handle_button(inter, 999, 1)
    assert "plus disponible" in sent(inter)


@pytest.mark.asyncio
async def test_button_unknown_option(core):
    mod, menu_id, _ = await setup_menu(core)
    inter, _, _ = fake_interaction()
    await mod.handle_button(inter, menu_id, 9999)
    assert "n'existe plus" in sent(inter)


@pytest.mark.asyncio
async def test_button_required_role(core):
    mod, menu_id, opt_ids = await setup_menu(core, required_role_id="1003")
    inter, member, _ = fake_interaction()
    await mod.handle_button(inter, menu_id, opt_ids[0])
    assert "Il te faut le rôle" in sent(inter)
    member.add_roles.assert_not_called()


@pytest.mark.asyncio
async def test_button_toggle_and_log(core):
    mod, menu_id, opt_ids = await setup_menu(core)
    core.emit_log = AsyncMock()
    inter, member, roles = fake_interaction()
    await mod.handle_button(inter, menu_id, opt_ids[0])
    member.add_roles.assert_awaited_once_with(roles[1001], reason="Menu de rôles « Jeux »")
    assert "Valorant" in sent(inter) and "ajouté" in sent(inter)
    assert core.emit_log.call_args.args[1] == "rolemenus"

    inter, member, roles = fake_interaction([1001])
    await mod.handle_button(inter, menu_id, opt_ids[0])
    member.remove_roles.assert_awaited_once()
    assert "retiré" in sent(inter)


@pytest.mark.asyncio
async def test_button_unique(core):
    mod, menu_id, opt_ids = await setup_menu(core, mode="unique")
    inter, member, roles = fake_interaction([1001, 1003])
    await mod.handle_button(inter, menu_id, opt_ids[1])
    member.remove_roles.assert_awaited_once_with(roles[1001], roles[1003], reason="Menu de rôles « Jeux »")
    member.add_roles.assert_awaited_once_with(roles[1002], reason="Menu de rôles « Jeux »")


@pytest.mark.asyncio
async def test_button_verify_no_change(core):
    mod, menu_id, opt_ids = await setup_menu(core, mode="verify")
    core.emit_log = AsyncMock()
    inter, member, _ = fake_interaction([1001])
    await mod.handle_button(inter, menu_id, opt_ids[0])
    member.remove_roles.assert_not_called()
    assert "déjà" in sent(inter)
    core.emit_log.assert_not_called()


@pytest.mark.asyncio
async def test_button_forbidden(core):
    mod, menu_id, opt_ids = await setup_menu(core)
    forbidden = discord.Forbidden(MagicMock(status=403, reason="Forbidden"), "nope")
    inter, _, _ = fake_interaction(add_side_effect=forbidden)
    await mod.handle_button(inter, menu_id, opt_ids[0])
    assert "permission" in sent(inter) and "au-dessus" in sent(inter)


@pytest.mark.asyncio
async def test_select_sync(core):
    mod, menu_id, opt_ids = await setup_menu(core, style="select")
    inter, member, roles = fake_interaction([1001])
    await mod.handle_select(inter, menu_id, [str(opt_ids[1]), str(opt_ids[2]), "abc"])
    member.add_roles.assert_awaited_once_with(roles[1002], roles[1003], reason="Menu de rôles « Jeux »")
    member.remove_roles.assert_awaited_once_with(roles[1001], reason="Menu de rôles « Jeux »")


# --- réactions -----------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_reaction_add_remove(core):
    mod = core.modules["rolemenus"]
    await core.db.set_module_enabled("rolemenus", True)
    menu_id = await mod.repo.create_menu(menu_dict(style="reactions", enabled=1))
    await mod.repo.save_options(menu_id, [opt("1001", emoji="🎮"), opt("1002", emoji="<:pepe:123456789012345678>")])
    await mod.repo.set_message(menu_id, 777)
    _, member, roles = fake_interaction()
    member.bot = False
    guild = MagicMock()
    guild.get_role.side_effect = lambda i: roles.get(i)
    guild.get_member.return_value = member
    core.bot = MagicMock()
    core.bot.user.id = 1
    core.bot.get_guild.return_value = guild

    payload = MagicMock(guild_id=5, user_id=42, message_id=777, member=member,
                        emoji=discord.PartialEmoji(name="pepe", id=123456789012345678))
    await mod.handle_reaction(payload, added=True)
    member.add_roles.assert_awaited_once_with(roles[1002], reason="Menu de rôles « Jeux »")

    member.roles = [roles[1001]]
    payload = MagicMock(guild_id=5, user_id=42, message_id=777, member=None, emoji=discord.PartialEmoji(name="🎮"))
    await mod.handle_reaction(payload, added=False)
    member.remove_roles.assert_awaited_once_with(roles[1001], reason="Menu de rôles « Jeux »")

    # autre message : ignoré
    member.add_roles.reset_mock()
    payload = MagicMock(guild_id=5, user_id=42, message_id=1, member=member, emoji=discord.PartialEmoji(name="🎮"))
    await mod.handle_reaction(payload, added=True)
    member.add_roles.assert_not_called()


# --- publication ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_publish_offline(core):
    mod, menu_id, _ = await setup_menu(core, channel_id="55")
    with pytest.raises(PublishError, match="hors ligne"):
        await mod.publish(menu_id)


def online(core, channel):
    core.bot = MagicMock()
    core.bot.is_ready.return_value = True
    core.channel = lambda cid: channel


@pytest.mark.asyncio
async def test_publish_requires_channel(core):
    mod, menu_id, _ = await setup_menu(core)
    online(core, MagicMock())
    with pytest.raises(PublishError, match="salon"):
        await mod.publish(menu_id)


@pytest.mark.asyncio
async def test_publish_buttons_send_then_edit(core):
    mod, menu_id, _ = await setup_menu(core, channel_id="55")
    channel = MagicMock()
    channel.send = AsyncMock(return_value=MagicMock(id=999, reactions=[]))
    message = MagicMock(edit=AsyncMock(), reactions=[])
    channel.fetch_message = AsyncMock(return_value=message)
    online(core, channel)

    assert "publié" in await mod.publish(menu_id)
    assert (await mod.repo.get_menu(menu_id))["message_id"] == "999"
    assert len(channel.send.call_args.kwargs["view"].children) == 3
    core.bot.add_dynamic_items.assert_called_once_with(RoleMenuButton, RoleMenuSelect)

    assert "mis à jour" in await mod.publish(menu_id)
    channel.fetch_message.assert_awaited_with(999)
    message.edit.assert_awaited_once()
    assert channel.send.await_count == 1
    core.bot.add_dynamic_items.assert_called_once()  # pas de double enregistrement


@pytest.mark.asyncio
async def test_publish_reactions_adds_missing(core):
    mod = core.modules["rolemenus"]
    menu_id = await mod.repo.create_menu(menu_dict(style="reactions", channel_id="55"))
    await mod.repo.save_options(menu_id, [opt("1001", emoji="🎮"), opt("1002", emoji="⚽")])
    await mod.repo.set_message(menu_id, 10)
    existing = MagicMock(me=True, emoji="🎮")
    message = MagicMock(edit=AsyncMock(), add_reaction=AsyncMock(), reactions=[existing])
    channel = MagicMock(fetch_message=AsyncMock(return_value=message))
    online(core, channel)
    await mod.publish(menu_id)
    assert message.edit.call_args.kwargs["view"] is None
    message.add_reaction.assert_awaited_once()
    assert emoji_key(message.add_reaction.call_args.args[0]) == "⚽"


@pytest.mark.asyncio
async def test_publish_forbidden(core):
    mod, menu_id, _ = await setup_menu(core, channel_id="55")
    channel = MagicMock()
    channel.send = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403, reason="F"), "no"))
    online(core, channel)
    with pytest.raises(PublishError, match="Permission"):
        await mod.publish(menu_id)


@pytest.mark.asyncio
async def test_delete_with_message(core):
    mod, menu_id, _ = await setup_menu(core, channel_id="55")
    await mod.repo.set_message(menu_id, 10)
    message = MagicMock(delete=AsyncMock())
    online(core, MagicMock(fetch_message=AsyncMock(return_value=message)))
    assert await mod.delete(menu_id, delete_message=True) == []
    message.delete.assert_awaited_once()
    assert await mod.repo.get_menu(menu_id) is None


@pytest.mark.asyncio
async def test_on_ready_registers_once(core):
    mod = core.modules["rolemenus"]
    core.bot = MagicMock()
    await mod.on_ready()
    await mod.on_ready()
    core.bot.add_dynamic_items.assert_called_once_with(RoleMenuButton, RoleMenuSelect)


# --- web -----------------------------------------------------------------------------------------
class FakeForm(dict):
    def __init__(self, data):
        super().__init__({k: v[0] if isinstance(v, list) else v for k, v in data.items()})
        self._lists = {k: v if isinstance(v, list) else [v] for k, v in data.items()}

    def getlist(self, key):
        return self._lists.get(key, [])


def test_menu_from_form():
    menu, options = menu_from_form(FakeForm({
        "name": " Jeux ", "style": "select", "mode": "unique", "max_roles": "2", "color": "zzz", "enabled": "on",
        "opt_id": ["", "4", ""], "opt_role_id": ["1", "2", ""], "opt_label": ["A", "B", ""],
        "opt_emoji": ["🎮", "", ""], "opt_description": ["", "", ""], "opt_button_style": ["primary", "", "danger"],
    }))
    assert menu["name"] == "Jeux" and menu["max_roles"] == 2 and menu["enabled"] == 1 and menu["color"] == "#5865F2"
    assert len(options) == 2 and options[1]["id"] == "4" and options[1]["button_style"] == "secondary"


FORM = {
    "name": "Jeux", "channel_id": "55", "title": "Rôles", "description": "Choisis", "color": "#00FF00",
    "style": "buttons", "mode": "normal", "max_roles": "0", "enabled": "on",
    "opt_id": ["", ""], "opt_role_id": ["1001", "1002"], "opt_label": ["Valorant", "Minecraft"],
    "opt_emoji": ["🎮", ""], "opt_description": ["", ""], "opt_button_style": ["primary", "success"],
}


def test_web_pages(client_factory):
    with client_factory(["rolemenus"]) as c:
        r = c.get("/modules/rolemenus")
        assert r.status_code == 200 and "Rôles en libre-service" in r.text and "Aucun menu" in r.text
        r = c.get("/modules/rolemenus/new")
        assert r.status_code == 200 and "Ajouter un rôle" in r.text and "Aperçu" in r.text

        r = c.post("/modules/rolemenus/new", data=FORM, follow_redirects=False)
        assert r.status_code == 303
        url = r.headers["location"]
        menu_id = int(url.rsplit("/", 1)[1])
        r = c.get(url)
        assert r.status_code == 200 and "Valorant" in r.text and "créé" in r.text

        r = c.get("/modules/rolemenus")
        assert "Jeux" in r.text and "non publié" in r.text and "Boutons" in r.text

        # édition : on retire une option, on garde l'id de l'autre
        data = dict(FORM, name="Jeux 2", opt_id=["", ""], opt_role_id=["1002", ""], opt_label=["Mine", ""])
        r = c.post(url, data=data, follow_redirects=True)
        assert r.status_code == 200 and "enregistré" in r.text and "Mine" in r.text

        # publication bot hors ligne → flash d'erreur
        r = c.post(url, data=dict(data, action="publish"), follow_redirects=True)
        assert "hors ligne" in r.text
        r = c.post(f"{url}/publish", follow_redirects=True)
        assert "hors ligne" in r.text

        r = c.post(f"{url}/duplicate", follow_redirects=True)
        assert "Jeux 2 (copie)" in r.text

        r = c.post(f"{url}/delete", data={"delete_message": "on"}, follow_redirects=True)
        assert "supprimé" in r.text
        assert c.get(f"/modules/rolemenus/{menu_id}", follow_redirects=True).text.count("Menu introuvable") == 1


def test_web_validation_errors(client_factory):
    with client_factory(["rolemenus"]) as c:
        data = dict(FORM, name="", opt_emoji=["pas valide", ""])
        r = c.post("/modules/rolemenus/new", data=data)
        assert r.status_code == 400
        assert "nom du menu est obligatoire" in r.text and "emoji invalide" in r.text
        assert "Valorant" in r.text  # saisie conservée
        assert "Aucun menu" in c.get("/modules/rolemenus").text


def test_web_unknown_menu(client_factory):
    with client_factory(["rolemenus"]) as c:
        r = c.get("/modules/rolemenus/42", follow_redirects=True)
        assert "Menu introuvable" in r.text
        r = c.post("/modules/rolemenus/42/duplicate", follow_redirects=True)
        assert "Menu introuvable" in r.text


def test_web_form_layout(client_factory):
    with client_factory(["rolemenus"]) as c:
        new = c.get("/modules/rolemenus/new").text
        for tab in ("roles", "message", "regles"):
            assert f'data-tab="{tab}"' in new
        assert "/duplicate" not in new and "/delete" not in new  # rien à dupliquer ni supprimer avant l'enregistrement
        url = c.post("/modules/rolemenus/new", data=FORM, follow_redirects=False).headers["location"]
        page = c.get(url).text
        head = page[:page.index('data-tab="roles"')]
        assert f"{url}/duplicate" in head and f"{url}/delete" in head
