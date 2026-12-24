from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from discordiabot.modules.welcome.formatting import (
    build_join_message,
    member_values,
    parse_id_list,
    render_template,
)

GUILD_ID = 800000000000002000


# --- fonctions pures ---------------------------------------------------------------
def test_render_template_safe():
    vals = {"user": "<@1>", "username": "Bob", "server": "RF", "count": 17}
    assert render_template("Salut {user} sur {server} ({count})", vals) == "Salut <@1> sur RF (17)"
    # accolades inconnues, mal formées ou format() : laissées intactes, pas d'exception
    assert render_template("{inconnu} {0} { } {user.name} {{x}} {", vals) == "{inconnu} {0} { } {user.name} {{x}} {"
    assert render_template("", vals) == "" and render_template(None, vals) == ""


def test_member_values():
    guild = SimpleNamespace(name="Example Guild", member_count=16)
    member = SimpleNamespace(mention="<@5>", display_name="Ray", name="ray", guild=guild)
    assert member_values(member) == {"user": "<@5>", "username": "Ray", "server": "Example Guild", "count": "16"}


def test_parse_id_list():
    assert parse_id_list("1, 2;3 x 2") == ["1", "2", "3"]
    assert parse_id_list(["4", "", "4", "5"]) == ["4", "5"]
    assert parse_id_list(None) == []


def test_build_join_message():
    vals = {"user": "<@1>", "server": "RF"}
    content, embed = build_join_message({"join_mode": "text", "join_text": "Hey {user}"}, vals)
    assert content == "Hey <@1>" and embed is None
    cfg = {"join_mode": "embed", "join_text": "Hey {user}", "join_title": "Bienvenue sur {server}",
           "join_color": "#ff0000", "join_thumbnail": True}
    content, embed = build_join_message(cfg, vals, "https://cdn/avatar.png")
    assert content is None and embed.title == "Bienvenue sur RF" and embed.colour.value == 0xFF0000
    assert embed.thumbnail.url == "https://cdn/avatar.png"


# --- événements ----------------------------------------------------------------------
def fake_member(bot=False, guild_id=GUILD_ID):
    role = MagicMock(spec=discord.Role)
    guild = MagicMock(id=guild_id, member_count=17)
    guild.name = "Example Guild"
    guild.get_role.return_value = role
    member = MagicMock(spec=discord.Member, id=5, mention="<@5>", display_name="Ray", bot=bot, guild=guild)
    member.add_roles = AsyncMock()
    member.send = AsyncMock()
    member.display_avatar = SimpleNamespace(url="https://cdn/a.png")
    return member, role


@pytest.fixture
def channel(core):
    ch = MagicMock()
    ch.send = AsyncMock()
    core.channel = lambda cid: ch
    return ch


@pytest.mark.asyncio
async def test_join_disabled_does_nothing(core, channel):
    await core.db.set_module_enabled("welcome", False)
    member, _ = fake_member()
    await core.modules["welcome"].handle_join(member)
    channel.send.assert_not_called()


@pytest.mark.asyncio
async def test_join_full(core, channel):
    mod = core.modules["welcome"]
    await core.db.set_module_enabled("welcome", True)
    await mod.update_config(join_mode="text", join_text="Salut {user} ({count})", dm_enabled=True,
                            dm_text="MP {server}", autoroles=["77"])
    member, role = fake_member()
    await mod.handle_join(member)
    assert channel.send.call_args.kwargs["content"] == "Salut <@5> (17)"
    member.add_roles.assert_awaited_once()
    assert member.add_roles.call_args.args == (role,)
    member.send.assert_awaited_once()
    assert member.send.call_args.args[0] == "MP Example Guild"


@pytest.mark.asyncio
async def test_join_ignores_bots_and_other_guilds(core, channel):
    mod = core.modules["welcome"]
    await core.db.set_module_enabled("welcome", True)
    bot_member, _ = fake_member(bot=True)
    await mod.handle_join(bot_member)
    other, _ = fake_member(guild_id=1)
    await mod.handle_join(other)
    channel.send.assert_not_called()


@pytest.mark.asyncio
async def test_join_dm_closed_is_ignored(core, channel):
    mod = core.modules["welcome"]
    await core.db.set_module_enabled("welcome", True)
    await mod.update_config(dm_enabled=True)
    member, _ = fake_member()
    member.send.side_effect = discord.Forbidden(MagicMock(status=403, reason="x"), "closed")
    await mod.handle_join(member)  # ne lève pas
    assert channel.send.await_count == 1
    assert channel.send.call_args.kwargs["embed"] is not None


@pytest.mark.asyncio
async def test_leave(core, channel):
    mod = core.modules["welcome"]
    await core.db.set_module_enabled("welcome", True)
    member, _ = fake_member()
    await mod.handle_leave(member)
    channel.send.assert_not_called()  # départ désactivé par défaut
    await mod.update_config(leave_enabled=True)
    await mod.handle_leave(member)
    assert channel.send.call_args.args[0] == "**Ray** a quitté Example Guild. Nous sommes maintenant 17."


@pytest.mark.asyncio
async def test_send_test_offline(core):
    from discordiabot.modules.welcome import SendError

    with pytest.raises(SendError, match="hors ligne"):
        await core.modules["welcome"].send_test()


# --- web -----------------------------------------------------------------------------
def test_page_renders_with_preview(client):
    r = client.get("/modules/welcome")
    assert r.status_code == 200
    assert "Mon Serveur" in r.text  # aperçu rendu avec les valeurs d'exemple
    assert "{count}" in r.text  # liste des variables


def test_save_config(client):
    data = {
        "join_enabled": "on", "join_channel_id": "123", "join_mode": "text",
        "join_text": "Yo {user} {inconnu}", "join_title": "", "join_color": "zzz",
        "leave_channel_id": "", "leave_text": "Bye", "dm_text": "",
        "autoroles_text": "10, 20", "ignore_bots": "on",
    }
    assert client.post("/modules/welcome", data=data, follow_redirects=False).status_code == 303
    page = client.get("/modules/welcome").text
    assert "enregistrés" in page and "Yo @Raymond {inconnu}" in page
    assert "10, 20" in page and "#5865F2" in page


def test_send_test_offline_flash(client):
    r = client.post("/modules/welcome/test", data={"join_text": "x"}, follow_redirects=True)
    assert r.status_code == 200 and "hors ligne" in r.text


def test_page_one_tab_per_message(client):
    page = client.get("/modules/welcome").text
    for tab in ("arrivee", "depart", "prive", "roles"):
        assert f'data-tab="{tab}"' in page
    assert page.count('id="wl-form"') == 1  # un seul formulaire : changer d'onglet ne perd rien
    assert 'formaction="/modules/welcome/test"' in page


def test_page_warns_when_channel_missing(client):
    client.post("/modules/welcome", data={"join_enabled": "on", "join_text": "Salut {user}"})
    assert "Aucun salon choisi" in client.get("/modules/welcome").text
