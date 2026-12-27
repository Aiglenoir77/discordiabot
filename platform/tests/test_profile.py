"""Tests de la commande joueur /profil (niveaux, anniversaire, droits RGPD)."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from discordiabot.modules.birthdays.cog import BirthdaysCog
from discordiabot.modules.levels.cog import LevelsCog
from discordiabot.privacy import PrivacyCog
from discordiabot.profile_cog import BirthdayActionsView, BirthdayModal, PrivacyActionsView, ProfileCog, ProfileView


def _inter(uid: int = 10, name: str = "Ray", locale: str = "fr", guild=None):
    resp = SimpleNamespace(send_message=AsyncMock(), send_modal=AsyncMock(), edit_message=AsyncMock(),
                           defer=AsyncMock(), is_done=MagicMock(return_value=False))
    follow = SimpleNamespace(send=AsyncMock())
    avatar = SimpleNamespace(with_size=lambda *a, **k: SimpleNamespace(with_format=lambda *a2, **k2: SimpleNamespace(read=AsyncMock(return_value=None))),
                           read=AsyncMock(return_value=None))
    user = SimpleNamespace(id=uid, name=name, display_name=name, mention=f"<@{uid}>", bot=False, display_avatar=avatar)
    return SimpleNamespace(user=user, guild=guild or SimpleNamespace(id=1, get_member=lambda _id: user),
                           locale=locale, response=resp, followup=follow)


def test_profile_cog_replaces_separate_commands(core):
    assert LevelsCog(core.modules["levels"]).get_app_commands() == []
    assert BirthdaysCog(core.modules["birthdays"]).get_app_commands() == []
    assert PrivacyCog(core).get_app_commands() == []
    cmds = ProfileCog(core).get_app_commands()
    assert [c.name for c in cmds] == ["profil"]


@pytest.mark.asyncio
async def test_profil_command_and_buttons(core):
    await core.db.set_module_enabled("levels", True)
    await core.db.set_module_enabled("birthdays", True)
    await core.modules["levels"].repo.add_xp(10, 250, username="Ray")
    await core.modules["birthdays"].set_birthday(10, "Ray", 15, 3, 1995)

    cog = ProfileCog(core)
    inter = _inter(uid=10)
    await cog.profil.callback(cog, inter, None)

    inter.response.defer.assert_awaited_once()
    kw = inter.followup.send.await_args.kwargs
    assert kw["files"][0].filename == "rang.png"
    assert "15 mars" in kw["embed"].fields[0].value
    view = kw["view"]
    assert isinstance(view, ProfileView)
    labels = [c.label for c in view.children]
    assert any("Classement" in lbl for lbl in labels)
    assert any("Anniversaires" in lbl for lbl in labels)
    assert any("données" in lbl for lbl in labels)

    # Bouton Classement
    lb_inter = _inter(uid=20)
    await view._on_leaderboard(lb_inter)
    assert "Classement" in lb_inter.response.send_message.await_args.kwargs["embed"].title

    # Bouton Anniversaires (propriétaire -> boutons gérer)
    bd_inter = _inter(uid=10)
    await view._on_birthdays(bd_inter)
    bd_kw = bd_inter.response.send_message.await_args.kwargs
    assert "Prochains anniversaires" in bd_kw["embed"].title
    assert isinstance(bd_kw["view"], BirthdayActionsView)

    # Bouton Mes données -> export JSON
    data_inter = _inter(uid=10)
    await view._on_data(data_inter)
    pview = data_inter.response.send_message.await_args.kwargs["view"]
    assert isinstance(pview, PrivacyActionsView)
    exp_inter = _inter(uid=10)
    await pview.export_btn.callback(exp_inter)
    payload = json.loads(exp_inter.followup.send.await_args.kwargs["file"].fp.read().decode("utf-8"))
    assert payload["user_id"] == "10" and "levels" in payload["modules"]


@pytest.mark.asyncio
async def test_birthday_modal_saves_and_validates(core):
    await core.db.set_module_enabled("birthdays", True)
    modal = BirthdayModal(core, "fr")
    modal.jour._value = "20"
    modal.mois._value = "7"
    modal.annee._value = "1999"
    inter = _inter(uid=42, name="Alex")
    await modal.on_submit(inter)
    assert "20 juillet 1999" in inter.response.send_message.await_args.args[0]
    row = await core.modules["birthdays"].repo.get(42)
    assert (row["day"], row["month"], row["year"]) == (20, 7, 1999)


@pytest.mark.asyncio
async def test_bot_exposes_only_three_player_commands(core):
    from discord.ext import commands
    from discordiabot.privacy import PrivacyCog
    from discordiabot.profile_cog import ProfileCog

    bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
    for module in core.modules.values():
        cog = module.cog()
        if cog is not None:
            await bot.add_cog(cog)
    await bot.add_cog(PrivacyCog(core))
    await bot.add_cog(ProfileCog(core))

    top_names = sorted(c.name for c in bot.tree.get_commands())
    assert top_names == ["eco", "lol", "profil"]
    lol_group = bot.tree.get_command("lol")
    assert sorted(c.name for c in lol_group.commands) == [
        "classement", "duo", "equipes", "live", "partie", "profil", "semaine",
    ]
    await bot.close()
