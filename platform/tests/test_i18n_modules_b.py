"""Traduction des modules du lot L5b : sondages, menus de rôles, messages programmés, giveaways."""
from __future__ import annotations

import asyncio
import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import discord
import pytest
from discord import app_commands

from discordiabot import i18n
from discordiabot.modules.giveaways import logic as gw_logic
from discordiabot.modules.rolemenus import logic as rm_logic
from discordiabot.modules.scheduler import logic as sc_logic, status_label

_spec = importlib.util.spec_from_file_location("i18n_tool", Path(__file__).resolve().parents[1] / "scripts" / "i18n.py")
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)

MODULES = ["polls", "rolemenus", "scheduler", "giveaways"]


@pytest.fixture(autouse=True)
def _clean_i18n():
    i18n.set_locale("fr")
    yield
    i18n.set_default_locale("fr")
    i18n.set_locale("fr")


def test_catalogues_anglais_presents():
    for name in MODULES:
        assert name in tool.domains() and "en" in tool.languages(name)


def test_titres_traduits(core):
    expected = {"polls": "Polls", "rolemenus": "Self-service roles", "scheduler": "Scheduled messages",
                "giveaways": "Giveaways"}
    for name, en in expected.items():
        with i18n.using("en"):
            assert str(core.modules[name].title) == en


def test_pluriels_menus_de_roles():
    assert rm_logic.summary_message(["A"], []) == "✅ Rôle ajouté : A"
    assert rm_logic.summary_message(["A", "B"], []) == "✅ Rôles ajoutés : A, B"
    with i18n.using("en"):
        assert rm_logic.summary_message(["A"], []) == "✅ Role added: A"
        assert rm_logic.summary_message(["A", "B"], []) == "✅ Roles added: A, B"


def test_statut_et_dates_du_planificateur():
    assert status_label("envoyé") == "envoyé"
    with i18n.using("en"):
        assert status_label("envoyé") == "sent"
        assert status_label("erreur : boom") == "error : boom"
        out = sc_logic.format_local("2026-11-29T13:30:00+00:00", "UTC")
        assert out.startswith("Sun 29 Nov 2026") and "at 13:30" in out


def test_textes_giveaways_en_anglais():
    assert "Vous remportez" in gw_logic.announce_text("Lot", ["1", "2"])
    with i18n.using("en"):
        assert gw_logic.announce_text("Lot", ["1"]) == "🎉 Congratulations <@1>! You win **Lot**!"
        assert gw_logic.winners_text([]) == "No winners"
        ok, reason = gw_logic.check_eligibility(member_role_ids=[], required_role_id="5", required_role_name="VIP")
        assert not ok and "VIP" in reason and "You need" in reason
        ok, reason = gw_logic.check_eligibility(
            member_role_ids=[], min_account_age_days=2, account_created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            now=datetime(2026, 1, 2, tzinfo=timezone.utc))
        assert "2 days" in reason and "1 day" in reason
        with pytest.raises(gw_logic.DurationError, match="Enter a duration"):
            gw_logic.parse_end("", "", datetime.now(timezone.utc), "UTC")


def test_commandes_slash_traduites():
    tr = i18n.make_command_translator()
    ctx = app_commands.TranslationContext
    loc = app_commands.TranslationContextLocation

    async def t(text, kind):
        return await tr.translate(app_commands.locale_str(text), discord.Locale.american_english,
                                  ctx(location=getattr(loc, kind), data=None))

    from discordiabot.modules import giveaways, polls  # noqa: F401
    for name in ("polls", "giveaways"):
        mod = __import__(f"discordiabot.modules.{name}", fromlist=["x"])
        i18n.register_domain(name, Path(mod.__file__).parent / "locales")
    assert asyncio.run(t("sondage", "command_name")) == "poll"
    assert asyncio.run(t("créer", "command_name")) == "create"
    assert asyncio.run(t("rôle_requis", "parameter_name")) == "required_role"
    assert asyncio.run(t("Gérer les giveaways", "command_description")) == "Manage giveaways"


@pytest.mark.parametrize("path,fr_marker,en_marker", [
    ("/modules/polls", "Nouveau sondage", "New poll"),
    ("/modules/rolemenus", "Menus de rôles", "Role menus"),
    ("/modules/scheduler", "Aucun message programmé", "No scheduled messages"),
    ("/modules/giveaways", "Nouveau giveaway", "New giveaway"),
])
def test_pages_web_francais_et_anglais(client, path, fr_marker, en_marker):
    fr = client.get(f"{path}?lang=fr")
    assert fr.status_code == 200 and fr_marker in fr.text
    en = client.get(f"{path}?lang=en")
    assert en.status_code == 200 and en_marker in en.text and fr_marker not in en.text
