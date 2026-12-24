from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from discordiabot.modules.rules import (
    DEFAULT_LABEL,
    PublishError,
    build_embed,
    clean_id,
    normalize_color,
    parse_color,
)
from discordiabot.modules.rules.views import CUSTOM_ID, RulesView


# --- fonctions pures ---------------------------------------------------------------
def test_colors_and_ids():
    assert parse_color("#ff0000") == 0xFF0000
    assert parse_color("00ff00") == 0x00FF00
    assert parse_color("pas une couleur") == 0x5865F2
    assert normalize_color("abcdef") == "#ABCDEF"
    assert clean_id(" 123 ") == "123"
    assert clean_id("abc") == "" and clean_id(None) == ""


def test_build_embed():
    e = build_embed({"title": "Règles", "text": "x" * 5000, "color": "#112233"})
    assert e.title == "Règles" and len(e.description) == 4096 and e.colour.value == 0x112233


@pytest.mark.asyncio
async def test_view_is_persistent(core):
    view = RulesView(core.modules["rules"], "OK")
    assert view.timeout is None and view.is_persistent()
    assert view.children[0].custom_id == CUSTOM_ID and view.children[0].label == "OK"
    assert RulesView(core.modules["rules"], "").children[0].label == DEFAULT_LABEL


# --- clic sur le bouton --------------------------------------------------------------
def fake_interaction(has_role=False, add_side_effect=None):
    role = MagicMock(spec=discord.Role, id=1500000000000007000, mention="@Membre")
    role.name = "🎮 ・ Membre"
    member = MagicMock(spec=discord.Member, id=42, mention="<@42>")
    member.__str__ = lambda self: "raymond"
    member.roles = [role] if has_role else []
    member.add_roles = AsyncMock(side_effect=add_side_effect)
    member.remove_roles = AsyncMock()
    guild = MagicMock()
    guild.get_role.return_value = role
    inter = MagicMock()
    inter.guild = guild
    inter.user = member
    inter.response.is_done.return_value = False
    inter.response.send_message = AsyncMock()
    return inter, member, role


def sent(inter):
    args, kwargs = inter.response.send_message.call_args
    assert kwargs.get("ephemeral") is True
    return args[0]


@pytest.mark.asyncio
async def test_accept_disabled(core):
    mod = core.modules["rules"]
    await core.db.set_module_enabled("rules", False)
    inter, member, _ = fake_interaction()
    await mod.handle_accept(inter)
    assert "désactivée" in sent(inter)
    member.add_roles.assert_not_called()


@pytest.mark.asyncio
async def test_accept_gives_role_and_logs(core):
    mod = core.modules["rules"]
    await core.db.set_module_enabled("rules", True)
    await mod.update_config(channel_id="1500000000000009000", role_id="1500000000000007000")
    core.emit_log = AsyncMock()
    inter, member, role = fake_interaction()
    await mod.handle_accept(inter)
    member.add_roles.assert_awaited_once()
    assert sent(inter) == mod.default_config["confirm_message"]
    core.emit_log.assert_awaited_once()
    assert core.emit_log.call_args.args[1] == "rules"
    count, recent = await mod.acceptance_stats()
    assert count == 1 and recent[0]["user_id"] == "42"


@pytest.mark.asyncio
async def test_accept_already_and_toggle(core):
    mod = core.modules["rules"]
    await core.db.set_module_enabled("rules", True)
    await mod.update_config(channel_id="1500000000000009000", role_id="1500000000000007000")
    inter, member, _ = fake_interaction(has_role=True)
    await mod.handle_accept(inter)
    assert "déjà" in sent(inter)
    member.remove_roles.assert_not_called()

    await mod.update_config(toggle_remove=True)
    inter, member, _ = fake_interaction(has_role=True)
    await mod.handle_accept(inter)
    member.remove_roles.assert_awaited_once()
    assert "retiré" in sent(inter)


@pytest.mark.asyncio
async def test_accept_already_has_role_is_recorded_once(core):
    """Un membre qui avait déjà le rôle (donné à la main) apparaît quand même, une seule fois."""
    mod = core.modules["rules"]
    await core.db.set_module_enabled("rules", True)
    await mod.update_config(channel_id="1500000000000009000", role_id="1500000000000007000")
    core.emit_log = AsyncMock()
    for _ in range(3):
        inter, member, _ = fake_interaction(has_role=True)
        await mod.handle_accept(inter)
        assert "déjà" in sent(inter)
        member.add_roles.assert_not_called()
    count, recent = await mod.acceptance_stats()
    assert count == 1 and len(recent) == 1 and recent[0]["user_id"] == "42"
    core.emit_log.assert_awaited_once()


@pytest.mark.asyncio
async def test_accept_forbidden(core):
    mod = core.modules["rules"]
    await core.db.set_module_enabled("rules", True)
    await mod.update_config(channel_id="1500000000000009000", role_id="1500000000000007000")
    forbidden = discord.Forbidden(MagicMock(status=403, reason="Forbidden"), "nope")
    inter, _, _ = fake_interaction(add_side_effect=forbidden)
    await mod.handle_accept(inter)
    assert "permission" in sent(inter)
    count, _ = await mod.acceptance_stats()
    assert count == 0


# --- publication ---------------------------------------------------------------------
@pytest.mark.asyncio
async def test_publish_offline(core):
    with pytest.raises(PublishError, match="hors ligne"):
        await core.modules["rules"].publish()


@pytest.mark.asyncio
async def test_publish_send_then_edit(core):
    mod = core.modules["rules"]
    core.bot = MagicMock()
    core.bot.is_ready.return_value = True
    channel = MagicMock()
    channel.send = AsyncMock(return_value=MagicMock(id=999))
    message = MagicMock(edit=AsyncMock())
    channel.fetch_message = AsyncMock(return_value=message)
    core.channel = lambda cid: channel

    assert "publié" in await mod.publish()
    assert (await mod.get_config())["message_id"] == "999"
    assert "view" in channel.send.call_args.kwargs

    assert "mis à jour" in await mod.publish()
    channel.fetch_message.assert_awaited_with(999)
    message.edit.assert_awaited_once()
    assert channel.send.await_count == 1

    # message supprimé entre-temps → nouvel envoi
    channel.fetch_message = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404, reason="nf"), "x"))
    channel.send = AsyncMock(return_value=MagicMock(id=1000))
    assert "publié" in await mod.publish()
    assert (await mod.get_config())["message_id"] == "1000"


# --- web -----------------------------------------------------------------------------
def test_page_renders(client):
    r = client.get("/modules/rules")
    assert r.status_code == 200
    assert "Règlement du serveur" in r.text and "Validations" in r.text


def test_save_config(client):
    data = {
        "channel_id": "111", "role_id": "222", "title": "Titre", "text": "Ligne 1\r\nLigne 2",
        "color": "#00ff00", "button_label": "", "confirm_message": "Merci", "toggle_remove": "on",
        "message_id": "abc",
    }
    r = client.post("/modules/rules", data=data, follow_redirects=False)
    assert r.status_code == 303
    page = client.get("/modules/rules").text
    assert "enregistrés" in page
    assert "Ligne 1\nLigne 2" in page and str(DEFAULT_LABEL).replace("'", "&#39;") in page


def test_publish_offline_flash(client):
    r = client.post("/modules/rules/publish", data={"text": "x", "channel_id": "1"}, follow_redirects=True)
    assert r.status_code == 200 and "hors ligne" in r.text


def test_page_preview_and_missing_choices(client):
    page = client.get("/modules/rules").text
    for field in ("title", "text", "button_label"):
        assert f'data-preview="{field}"' in page
    assert "Il reste à choisir le salon du règlement et le rôle" in page and "Non publié" in page
    client.post("/modules/rules", data={"channel_id": "5", "role_id": "6", "message_id": "7", "text": "x"})
    page = client.get("/modules/rules").text
    assert "Il reste à choisir" not in page and "/5/7" in page and "Mettre à jour le règlement" in page
