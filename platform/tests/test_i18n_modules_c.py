"""Traduction des modules du lot L5c (moderation, puis les suivants)."""
from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import discord
import pytest
from discord import app_commands

from discordiabot import i18n
from discordiabot.modules.moderation import logic as mod_logic
from discordiabot.modules.customcmds import logic as cc_logic
from discordiabot.modules.customcmds.slash import build_slash_command
from discordiabot.modules.moderation.embeds import log_embed
from discordiabot.modules.tempvoice import logic as tv_logic
from discordiabot.modules.tempvoice.views import button_look

_spec = importlib.util.spec_from_file_location("i18n_tool", Path(__file__).resolve().parents[1] / "scripts" / "i18n.py")
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)

MODULES = ["moderation", "tempvoice", "customcmds", "embeds", "alerts", "stats", "sessions", "tickets", "levels", "economy", "music", "automod", "lol"]


@pytest.fixture(autouse=True)
def _clean_i18n():
    i18n.set_locale("fr")
    yield
    i18n.set_default_locale("fr")
    i18n.set_locale("fr")


def test_catalogues_anglais_presents():
    for name in MODULES:
        assert name in tool.domains() and "en" in tool.languages(name)


def test_titre_moderation(core):
    with i18n.using("en"):
        assert str(core.modules["moderation"].title) == "Moderation"


def test_durees_et_erreurs_moderation():
    assert mod_logic.format_duration(5400) == "1 h 30 min"
    with i18n.using("en"):
        assert mod_logic.format_duration(90000) == "1 d 1 h"
        with pytest.raises(mod_logic.DurationError, match="Empty duration"):
            mod_logic.parse_duration("")
        with pytest.raises(mod_logic.DurationError, match="Unknown unit"):
            mod_logic.parse_duration("5x")
        assert mod_logic.check_target(actor_id=1, target_id=1, owner_id=None) == "You can't sanction yourself."
        with pytest.raises(ValueError, match="Tier 1"):
            mod_logic.normalize_steps([{"warns": 0, "action": "kick"}])


def test_modele_de_mp_par_defaut():
    fr = mod_logic.render_dm(None, server="S", action="ban", reason=None, duration=3600)
    assert "Tu as reçu une sanction" in fr and "Bannissement" in fr and "Aucune raison précisée" in fr
    with i18n.using("en"):
        en = mod_logic.render_dm(None, server="S", action="ban", reason=None, duration=3600)
        assert "You received a sanction on **S**: **Ban**" in en and "No reason given" in en and "1 h" in en
        assert mod_logic.audit_reason("mod", None) == "mod: No reason given" or "No reason given" in mod_logic.audit_reason("mod", None)


def test_embed_de_log_en_anglais():
    with i18n.using("en"):
        e = log_embed(action="timeout", target="t", moderator="m", reason="r", duration=600, infraction_id=7,
                      source="auto", extra={i18n.lazy_gettext("Avertissements actifs"): "3"})
    assert e.title == "🛡️ Timeout (automatic)"
    assert [f.name for f in e.fields] == ["Target", "Moderator", "Duration", "Reason", "Active warnings"]
    assert e.footer.text == "Source: Automatic · no. 7"


def test_commandes_slash_moderation(core):
    cog = core.modules["moderation"].cog()
    cmds = {c.name: c for c in cog.get_app_commands()}
    assert {"warn", "timeout", "untimeout", "kick", "ban", "unban", "clear", "infractions", "slowmode"} <= set(cmds)
    assert [str(p.display_name) for p in cmds["timeout"].parameters] == ["membre", "durée", "raison"]
    tr = i18n.make_command_translator()
    ctx = app_commands.TranslationContext
    loc = app_commands.TranslationContextLocation
    i18n.register_domain("moderation", Path(__file__).resolve().parents[1] / "discordiabot" / "modules" / "moderation" / "locales")

    async def t(text, kind):
        return await tr.translate(app_commands.locale_str(text), discord.Locale.american_english,
                                  ctx(location=getattr(loc, kind), data=None))

    assert asyncio.run(t("durée", "parameter_name")) == "duration"
    assert asyncio.run(t("supprimer_messages", "parameter_name")) == "delete_messages"
    assert asyncio.run(t("Avertir un membre", "command_description")) == "Warn a member"


@pytest.mark.parametrize("path,fr_marker,en_marker", [
    ("/modules/moderation", "Ajouter une entrée", "Add an entry"),
    ("/modules/tempvoice", "Créer un hub", "Create a hub"),
    ("/modules/customcmds", "Créer une commande", "Create a command"),
    ("/modules/customcmds/new", "Déclenchement", "Trigger"),
    ("/modules/embeds", "Modèles enregistrés", "Saved templates"),
    ("/modules/alerts", "Abonnements", "Subscriptions"),
    ("/modules/stats", "Salons compteurs", "Counter channels"),
    ("/modules/sessions", "Prochaines sessions", "Upcoming sessions"),
    ("/modules/tickets", "Aucun panneau", "No panels"),
    ("/modules/tickets/panels/new", "Catégories de tickets", "Ticket categories"),
    ("/modules/tickets/tickets", "Aucun ticket ne correspond", "No matching tickets"),
    ("/modules/levels", "Derniers passages de niveau", "Latest level-ups"),
    ("/modules/economy", "Table de la machine à sous", "Slot machine paytable"),
])
def test_pages_web_francais_et_anglais(client, path, fr_marker, en_marker):
    fr = client.get(f"{path}?lang=fr")
    assert fr.status_code == 200 and fr_marker in fr.text
    en = client.get(f"{path}?lang=en")
    assert en.status_code == 200 and en_marker in en.text and fr_marker not in en.text


def test_tempvoice_textes_logiques():
    msg = tv_logic.check_creation(cooldown_remaining=3.2, owned=0, max_owned=1, total=0, max_total=0)
    assert msg == "Patiente encore 4 s avant de créer un nouveau salon."
    with i18n.using("en"):
        assert tv_logic.check_creation(cooldown_remaining=3.2, owned=0, max_owned=1, total=0, max_total=0) == \
            "Wait another 4 s before creating a new channel."
        assert tv_logic.check_creation(cooldown_remaining=0, owned=1, max_owned=1, total=0, max_total=0) == \
            "You already own a temporary voice channel."
        assert button_look("lock", locked=True)[0] == "🔓 Unlock"
        assert button_look("kick")[0] == "👢 Kick"
    assert button_look("lock")[0] == "🔒 Verrouiller"


def test_customcmds_validation_et_durees():
    base = {"name": "Bad Name", "trigger_type": "prefix", "response_type": "text", "content": "x"}
    fr = cc_logic.validate_command(base)
    assert fr and fr[0].startswith("Nom invalide")
    with i18n.using("en"):
        en = cc_logic.validate_command({**base, "name": "warn"})
        assert en == ['The name “warn” is already used by a bot command.']
        assert cc_logic.format_seconds(90) == "1 min 30 s" and cc_logic.format_seconds(3700) == "1 h 01 min"
        assert str(cc_logic.TRIGGER_TYPES["both"]) == "Prefix + slash"
        assert str(cc_logic.VARIABLES["user"]) == "author mention"


def test_customcmds_slash_dynamique():
    async def handler(interaction, name, texte):
        return None

    cmd = build_slash_command("regles", "", handler)
    (param,) = cmd.parameters
    assert str(param.display_name) == "texte" and "{args}" in str(param.description)
    tr = i18n.make_command_translator()
    ctx = app_commands.TranslationContext
    loc = app_commands.TranslationContextLocation
    i18n.register_domain("customcmds", Path(__file__).resolve().parents[1] / "discordiabot" / "modules" / "customcmds" / "locales")

    async def t(text, kind):
        return await tr.translate(app_commands.locale_str(text), discord.Locale.american_english,
                                  ctx(location=getattr(loc, kind), data=None))

    assert asyncio.run(t("texte", "parameter_name")) == "text"
    assert asyncio.run(t("Texte transmis à la commande (variable {args})", "parameter_description")).startswith("Text passed")


def test_embeds_et_alertes_textes_logiques():
    from discordiabot.modules.alerts import logic as al_logic
    from discordiabot.modules.embeds import logic as em_logic
    assert em_logic.validate_name("") == ["Le nom du modèle est obligatoire."]
    with i18n.using("en"):
        assert em_logic.validate_name("") == ["The template name is required."]
        assert em_logic.validate_payload({"embeds": [{"title": "x" * 300}]})[0].startswith("Embed 1:")
        assert str(al_logic.status_label(al_logic.STATUS_POSTED)) != al_logic.STATUS_POSTED


def test_stats_textes_et_jours():
    from discordiabot.modules.stats import logic as st_logic
    from discordiabot.modules.stats import svg as st_svg
    assert st_logic.validate_template("")[1] == "Le modèle de nom est vide."
    assert st_logic.weekday_short(3) == "Jeu" and str(st_logic.PERIODS[7]) == "7 jours"
    with i18n.using("en"):
        assert st_logic.validate_template("")[1] == "The name template is empty."
        assert st_logic.validate_template("{x}")[1] == "Unknown variable: {x}"
        # « Jeu » = jeudi (contexte) et non « Game » (module alerts)
        assert st_logic.weekday_short(3) == "Thu" and st_logic.weekday_short(0) == "Mon"
        assert str(st_logic.PERIODS[365]) == "1 year"
        assert "No data yet" in st_svg.svg_bar_chart([], "t")


def test_sessions_textes_dates_et_inscriptions():
    from datetime import datetime, timezone
    from discordiabot.modules.sessions import dates as se_dates
    from discordiabot.modules.sessions import logic as se_logic
    now = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    start = datetime(2026, 12, 5, 20, 0, tzinfo=timezone.utc)  # samedi 5 décembre, 21:00 à Paris
    assert se_dates.format_local(start, "Europe/Paris") == "sam. 5 déc. à 21:00"
    assert se_logic.places_text(3, 5) == "3/5 · 2 places libres" and se_logic.places_text(1, 2) == "1/2 · 1 place libre"
    assert se_dates.describe_recurrence(start, "Europe/Paris") == "tous les samedis à 21:00"
    # la saisie reste en français, seules les erreurs et les sorties sont traduites
    assert se_dates.parse_when("samedi 21h", now, "Europe/Paris").start == start
    with i18n.using("en"):
        assert se_dates.format_local(start, "Europe/Paris") == "Sat Dec 5 at 21:00"
        assert se_dates.format_local(datetime(2026, 3, 7, 12, tzinfo=timezone.utc), "UTC") == "Sat Mar 7 at 12:00"
        assert se_logic.places_text(3, 5) == "3/5 · 2 spots left" and se_logic.places_text(5, 5) == "5/5 · full"
        assert se_dates.describe_recurrence(start, "Europe/Paris") == "every Saturday at 21:00"
        assert str(se_logic.STATUSES["planned"]) == "Scheduled" and str(se_logic.RSVP_LABELS["waitlist"]) == "Waitlist"
        with pytest.raises(se_dates.DateError, match="Duration not understood"):
            se_dates.parse_duration("bof")
        with pytest.raises(se_dates.DateError, match="Date not understood"):
            se_dates.parse_when("blabla 21h", now, "Europe/Paris")
        res = se_logic.apply_rsvp([], 1, "going", 2, now)
        assert res.message == "✅ Sign-up confirmed, see you soon."
        assert se_logic.validate_session({"game": "", "slots": 1}) == [
            "Enter the game.", "Number of spots between 2 and 50."]
    assert se_logic.apply_rsvp([], 1, "going", 2, now).message.startswith("✅ Inscription confirmée")


def test_tickets_textes_et_durees():
    from datetime import datetime, timedelta, timezone
    from discordiabot.modules.tickets import logic as tk_logic
    from discordiabot.modules.tickets.transcript import render_transcript_html
    now = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    assert tk_logic.format_duration(3 * 3600 + 5 * 60) == "3 h 05" and tk_logic.format_duration(90) == "1 min"
    assert tk_logic.check_can_open(open_count=1, max_open=1, last_opened_at=None, now=now, cooldown=0).startswith(
        "Tu as déjà un ticket ouvert")
    with i18n.using("en"):
        assert tk_logic.format_duration(3 * 86400 + 3600 * 5) == "3 d 5 h"
        assert tk_logic.check_can_open(open_count=2, max_open=2, last_opened_at=None, now=now, cooldown=0) == (
            "You already have 2 open tickets in this category (maximum 2).")
        assert tk_logic.check_can_open(open_count=0, max_open=0, last_opened_at=now - timedelta(seconds=10),
                                       now=now, cooldown=60) == "Wait 50 more s before opening a new ticket."
        assert tk_logic.validate_panel({"title": "", "style": "buttons", "channel_id": ""}, []) == [
            "The panel title is required.", "Add at least one ticket category."]
        assert str(tk_logic.STYLES["select"]) == "Dropdown menu"
        html = render_transcript_html([], info={"title": "T"})
        assert '<html lang="en">' in html and "No messages." in html and "0 messages" in html
    assert 'lang="fr"' in render_transcript_html([], info={"title": "T"})


def test_levels_textes_et_nombres():
    from discordiabot.modules.levels import logic as lv_logic
    from discordiabot.modules.levels import web as lv_web
    assert lv_logic.format_xp(12345) == "12,3 k" and lv_logic.format_factor(1.5) == "×1,5"
    assert lv_web.ago(0, 30) == "à l'instant" and lv_web.ago(0, 600) == "il y a 10 min"
    assert lv_logic.render_levelup(None, user="@a", username="a", level=3, xp=1) == (
        "🎉 Bravo @a, tu passes au **niveau 3** !")
    with i18n.using("en"):
        assert lv_logic.format_xp(12345) == "12.3 k" and lv_logic.format_factor(1.5) == "×1.5"
        assert lv_logic.format_factor(2.0) == "×2"
        assert lv_web.ago(0, 30) == "just now" and lv_web.ago(0, 7200) == "2 h ago"
        assert str(lv_logic.LEVELUP_TARGETS["channel"]) == "Fixed channel"
        assert str(lv_logic.CARD_BACKGROUNDS["foret"]["label"]) == "Forest"
        assert lv_logic.render_levelup(None, user="@a", username="a", level=3, xp=1) == (
            "🎉 Congrats @a, you reached **level 3**!")
        # le message enregistré par défaut (français) est lui aussi traduit ; un message personnalisé ne l'est jamais
        assert lv_logic.levelup_messages({"levelup_message": lv_logic.DEFAULT_LEVELUP_MESSAGE}) == [
            "🎉 Congrats {user}, you reached **level {level}**!"]
        assert lv_logic.levelup_messages({"levelup_message": "GG {user}"}) == ["GG {user}"]
        assert str(lv_web.fmt_date(0, lv_web.ZoneInfo("UTC"))) == "01/01 at 00:00"
    assert lv_web.fmt_date(0, lv_web.ZoneInfo("UTC")) == "01/01 à 00:00"


def test_levels_public_et_carte_en_anglais(client_factory):
    from discordiabot.modules.levels.card import render_rank_card
    with client_factory(["levels"]) as c:
        module = c.core.modules["levels"]
        c.app.include_router(module.public_router(), prefix="/public/levels")
        fr = c.get("/public/levels?lang=fr")
        assert 'lang="fr"' in fr.text and "Membres classés" in fr.text
        en = c.get("/public/levels?lang=en")
        assert 'lang="en"' in en.text and "Ranked members" in en.text and "Membres classés" not in en.text
    with i18n.using("en"):
        assert render_rank_card({"username": "", "level": 2, "rank": 1, "xp": 5, "xp_required": 100}).startswith(b"\x89PNG")


def test_economy_textes_et_nombres():
    from discordiabot.modules.economy import logic as ec_logic
    from discordiabot.modules.economy import web as ec_web
    assert ec_logic.fmt_decimal(1.5) == "1,5" and ec_logic.fmt_mult2(2.5) == "2,50"
    assert str(ec_logic.ITEM_KINDS["role"]) == "Rôle permanent"
    assert ec_web.ago(0, 600) == "il y a 10 min"
    with i18n.using("en"):
        assert ec_logic.fmt_decimal(1.5) == "1.5" and ec_logic.fmt_mult2(2.5) == "2.50"
        assert "1,234" in ec_logic.fmt_amount(1234)
        assert str(ec_logic.ITEM_KINDS["role"]) == "Permanent role"
        assert str(ec_logic.GAMES["coinflip"]) == "Coin flip"
        assert ec_web.ago(0, 7200) == "2 h ago"
        assert all(str(x).startswith("You ") for x in ec_logic.WORK_LINES)


def test_economy_page_publique_en_anglais(client_factory):
    with client_factory(["economy"]) as c:
        c.post("/modules/economy/settings/gains", data={"public_enabled": "on", "currency_name": "Pièces"})
        c.post("/logout")
        fr = c.get("/public/economy?lang=fr")
        assert 'lang="fr"' in fr.text and "Portefeuilles" in fr.text
        en = c.get("/public/economy?lang=en")
        assert 'lang="en"' in en.text and "Wallets" in en.text and "Portefeuilles" not in en.text


def test_music_textes_en_anglais():
    from discordiabot.modules.music import logic as mu_logic
    assert mu_logic.format_duration(30) == "moins d'une minute"
    with i18n.using("en"):
        assert mu_logic.format_duration(30) == "less than a minute"
        with pytest.raises(mu_logic.ValidationError, match="station name is required"):
            mu_logic.validate_station("", "", "https://x.fr/a.mp3")
        assert str(mu_logic.LOOP_LABELS["queue"]) == "Repeat the queue"


def test_music_page_en_anglais(client):
    fr = client.get("/modules/music?lang=fr")
    en = client.get("/modules/music?lang=en")
    assert fr.status_code == en.status_code == 200
    assert "Bibliothèque" in fr.text
    assert "Library" in en.text and "Bibliothèque" not in en.text


def test_automod_textes_en_anglais():
    from discordiabot.modules.automod import engine
    from discordiabot.modules.automod.repo import _DELETED, _like_patterns
    from discordiabot.modules.automod.web import run_test
    cfg = engine.default_config()
    assert str(engine.ACTIONS["delete"]) == "Supprimer le message"
    with i18n.using("en"):
        assert str(engine.ACTIONS["delete"]) == "Delete the message"
        assert str(engine.FILTERS["words"]["title"]) == "Banned words"
        found = run_test(cfg, "free nitro ici : https://dlscord-gift.com/claim")
        assert found and all(v.title and "filtre" not in v.title for v in found)
        assert "https://" not in str(engine.DEFAULT_NOTIFY_TEMPLATE) and "{user}" in str(engine.DEFAULT_NOTIFY_TEMPLATE)
    # le journal garde un motif par langue pour compter les actions déjà écrites
    patterns = _like_patterns(_DELETED)
    assert "%message supprimé%" in patterns and "%message deleted%" in patterns


def test_automod_page_en_anglais(client):
    fr = client.get("/modules/automod?lang=fr")
    en = client.get("/modules/automod?lang=en")
    assert fr.status_code == en.status_code == 200
    assert "Vue d'ensemble" in fr.text
    assert "Overview" in en.text and "Vue d'ensemble" not in en.text


def test_lol_durees_relatives_traduites():
    from discordiabot.modules.lol import coach, logic as lol_logic

    i18n.set_locale("fr")
    assert lol_logic.ago(1000, 1000 + 3 * 3600) == "il y a 3 h"
    assert lol_logic.ago(None, 5) == "jamais"
    i18n.set_locale("en")
    assert lol_logic.ago(1000, 1000 + 3 * 3600) == "3 h ago"
    assert lol_logic.ago(1000, 1000 + 2 * 86400) == "2 d ago"
    assert lol_logic.ago(None, 5) == "never"
    assert coach.ago_minutes(0, 600) == "10 min ago"
