"""Traduction des modules (lot L5a : règlement, bienvenue, journal, anniversaires) : langue du serveur, du membre, du visiteur."""
from __future__ import annotations

import importlib.util
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest
from discord import app_commands

from discordiabot import i18n
from discordiabot.modules.birthdays import logic
from discordiabot.modules.birthdays.cog import BirthdaysCog

_spec = importlib.util.spec_from_file_location("i18n_tool", Path(__file__).resolve().parents[1] / "scripts" / "i18n.py")
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)

TRANSLATED = ["rules", "welcome", "logs", "birthdays"]


@pytest.fixture(autouse=True)
def _clean_i18n():
    i18n.set_locale("fr")
    yield
    i18n.set_default_locale("fr")
    i18n.set_locale("fr")


def test_sans_contexte_la_langue_du_serveur_s_applique():
    i18n.reset()
    i18n._current.set(None)
    i18n.set_default_locale("en")
    assert i18n.current_locale() == "en"
    with i18n.using("fr"):
        assert i18n.current_locale() == "fr"


def test_les_quatre_modules_ont_leur_catalogue_anglais():
    assert set(TRANSLATED) <= set(tool.domains())
    for name in TRANSLATED:
        assert "en" in tool.languages(name)


def test_titre_et_description_suivent_la_langue(core):
    mod = core.modules["birthdays"]
    assert str(mod.title) == "Anniversaires"
    with i18n.using("en"):
        assert str(mod.title) == "Birthdays"
        assert "birthday" in str(mod.description).lower()
    # tri alphabétique possible (menu du tableau de bord)
    assert sorted([core.modules[n].title for n in TRANSLATED]) == sorted(core.modules[n].title for n in TRANSLATED)


def test_config_par_defaut_resolue_dans_la_langue_du_serveur(core):
    mod = core.modules["birthdays"]
    fr = mod.resolved_default_config()
    assert "Joyeux anniversaire" in fr["embed_title"]
    json.dumps(fr)  # sérialisable (pas de LazyString)
    core.locale = "en"
    en = mod.resolved_default_config()
    assert en["embed_title"] == "🎉 Happy birthday!"
    json.dumps(en)


def test_logique_des_anniversaires_en_anglais():
    with i18n.using("en"):
        assert logic.format_date(1, 3) == "March 1st"
        assert logic.format_date(14, 7, 1990) == "July 14, 1990"
        assert logic.days_text(0) == "today 🎉"
        assert logic.days_text(1) == "tomorrow"
        assert logic.days_text(5) == "in 5 days"
        assert logic.validate_birthday(31, 4, None, date(2026, 1, 1)) == ["April 31 does not exist."]
    assert logic.format_date(14, 7, 1990) == "14 juillet 1990"
    assert logic.days_text(5) == "dans 5 jours"


def _inter(locale: str | None):
    response = SimpleNamespace(send_message=AsyncMock(), is_done=lambda: False)
    user = SimpleNamespace(id=10, name="Ray", display_name="Ray", mention="<@10>",
                           guild_permissions=SimpleNamespace(manage_guild=False))
    return SimpleNamespace(user=user, guild=None, response=response, locale=locale)


@pytest.mark.asyncio
async def test_reponse_privee_dans_la_langue_du_membre(core):
    await core.db.set_module_enabled("birthdays", True)
    cog = BirthdaysCog(core.modules["birthdays"])
    choice = app_commands.Choice(name="mars", value=3)
    en = _inter(discord.Locale.american_english)
    await cog.definir.callback(cog, en, 15, choice, 1990)
    assert "March 15, 1990" in en.response.send_message.await_args.args[0]
    fr = _inter(None)  # pas de langue client : langue du serveur
    await cog.definir.callback(cog, fr, 15, choice, 1990)
    assert "15 mars 1990" in fr.response.send_message.await_args.args[0]
    core.locale = "en"
    srv = _inter(None)
    await cog.supprimer.callback(cog, srv, )
    assert "deleted" in srv.response.send_message.await_args.args[0]


def test_commandes_slash_traduites():
    tr = i18n.make_command_translator()
    ctx = app_commands.TranslationContext
    loc = app_commands.TranslationContextLocation

    async def t(text, kind):
        return await tr.translate(app_commands.locale_str(text), discord.Locale.american_english,
                                  ctx(location=getattr(loc, kind), data=None))

    import asyncio
    from discordiabot.modules import birthdays  # noqa: F401  (enregistre le domaine à l'import du module)
    from discordiabot.modules.birthdays import __file__ as init_file
    i18n.register_domain("birthdays", Path(init_file).parent / "locales")
    assert asyncio.run(t("anniversaire", "command_name")) == "birthday"
    assert asyncio.run(t("définir", "command_name")) == "set"
    assert asyncio.run(t("Enregistrer ta date d'anniversaire", "command_description")) == "Save your birthday"
    assert asyncio.run(t("mars", "choice_name")) == "March"


@pytest.mark.parametrize("path,fr_marker,en_marker", [
    ("/modules/birthdays", "Annonce du jour", "Today's announcement"),
    ("/modules/rules", "Publier le règlement", "Publish the rules"),
    ("/modules/welcome", "Message d'arrivée", "Arrival message"),
    ("/modules/logs", "Salon de logs", "Log channel"),
])
def test_pages_web_francais_et_anglais(client, path, fr_marker, en_marker):
    fr = client.get(f"{path}?lang=fr")
    assert fr.status_code == 200 and fr_marker in fr.text
    en = client.get(f"{path}?lang=en")
    assert en.status_code == 200 and en_marker in en.text and fr_marker not in en.text


def test_lint_du_depot_propre():
    assert tool.cmd_lint() == 0


def test_lint_detecte_du_francais(tmp_path, capsys):
    py = tmp_path / "m.py"
    py.write_text('"""Docstring en français, ignorée."""\nfrom discordiabot.i18n import _\n'
                  'a = _("Bonjour à tous")\nb = "Aucun salon trouvé"\nc = "annoncé"  # i18n: ok\n'
                  'log.info("message de journal en français")\nd = "ok"\n', encoding="utf-8")
    found = tool.lint_python(py)
    assert len(found) == 1 and "Aucun salon trouvé" in found[0]
    html = tmp_path / "t.html"
    html.write_text('<p>Bonjour tout le monde, voici le règlement</p>\n<input placeholder="Entrez le nom">\n'
                    '<p>{{ _("Salut à tous") }}</p>\n{% trans %}Texte traduit{% endtrans %}\n<code>/help</code>\n',
                    encoding="utf-8")
    found = tool.lint_template(html)
    assert len(found) == 2 and ":1:" in found[0] and ":2:" in found[1]
    html.write_text("<b>{{ 'la victoire' if x else _('la défaite') }}</b>\n", encoding="utf-8")
    found = tool.lint_template(html)  # texte français caché dans une expression Jinja
    assert len(found) == 1 and "la victoire" in found[0]


def test_meme_texte_sens_differents_entre_modules(monkeypatch, tmp_path):
    """Les domaines sont fusionnés : « Jeu » doit valoir Thu dans les graphiques et Game dans les alertes."""
    from discordiabot.modules.lol import statcharts
    base = Path(i18n.__file__).parent / "modules"
    for name in ("alerts", "lol", "sessions"):
        i18n.register_domain(name, base / name / "locales")
    with i18n.using("en"):
        assert [str(d) for d in statcharts.DAYS] == ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        assert i18n._("Jeu") == "Game"
    assert tool.conflicts() == []
    head = 'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n\nmsgid "Jeu"\nmsgstr "%s"\n'
    for name, text in (("a", "Game"), ("b", "Thu")):
        (tmp_path / f"{name}.po").write_text(head % text, encoding="utf-8")
    monkeypatch.setattr(tool, "domains", lambda: ["a", "b"])
    monkeypatch.setattr(tool, "languages", lambda domain: ["en"])
    monkeypatch.setattr(tool, "po_path", lambda domain, lang: tmp_path / f"{domain}.po")
    assert len(tool.conflicts()) == 1
