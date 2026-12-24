"""L4 : infrastructure i18n (catalogues gettext, langue par contexte, Jinja, commandes slash) et pages du cœur bilingues."""
from __future__ import annotations

import asyncio
import importlib.util
import re
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import discord
import pytest
from discord import app_commands
from jinja2 import DictLoader, Environment, select_autoescape

from discordiabot import i18n, testing
from discordiabot.core import RTree
from discordiabot.modules.base import Module

_spec = importlib.util.spec_from_file_location("i18n_tool", Path(__file__).resolve().parents[1] / "scripts" / "i18n.py")
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)


@pytest.fixture(autouse=True)
def _clean_i18n():
    i18n.reset()
    i18n.set_locale("fr")
    yield
    i18n.reset()
    i18n.set_locale("fr")


def write_po(root: Path, lang: str, domain: str, body: str) -> None:
    path = root / lang / "LC_MESSAGES" / f"{domain}.po"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=utf-8\\n"\n"Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n\n{body}\n',
                    encoding="utf-8")


# --- choix de la langue --------------------------------------------------------------------
def test_langues_disponibles_source_puis_catalogues():
    assert i18n.available_locales()[0] == "fr" and "en" in i18n.available_locales()


@pytest.mark.parametrize("code,expected", [("en", "en"), ("en-US", "en"), ("EN_gb", "en"), ("fr-CA", "fr"), ("de", None),
                                           ("", None), (None, None), ("../etc", None), ("x" * 40, None)])
def test_normalize(code, expected):
    assert i18n.normalize(code) == expected


@pytest.mark.parametrize("header,expected", [
    ("en-US,en;q=0.9,fr;q=0.8", "en"), ("fr;q=0.5, en;q=0.9", "en"), ("de, es;q=0.8", None), ("*", None),
    ("de;q=1, en;q=0.2", "en"), ("en;q=0", None), ("", None), (None, None),
])
def test_pick_locale(header, expected):
    assert i18n.pick_locale(header) == expected


def test_langue_courante_par_contexte():
    assert i18n.current_locale() == "fr"
    with i18n.using("en"):
        assert i18n.current_locale() == "en"
        with i18n.using("xx"):  # inconnue : langue par défaut de l'instance
            assert i18n.current_locale() == "fr"
    assert i18n.current_locale() == "fr"


def test_langue_par_defaut_de_l_instance():
    assert i18n.set_default_locale("en") == "en"
    with i18n.using(None):
        assert i18n.current_locale() == "en"
    assert i18n.set_default_locale("klingon") == "fr"


def test_langue_isolee_entre_taches():
    async def run(code):
        i18n.set_locale(code)
        await asyncio.sleep(0)
        return i18n.current_locale()

    async def main():
        return await asyncio.gather(asyncio.create_task(run("en")), asyncio.create_task(run("fr")))

    assert asyncio.run(main()) == ["en", "fr"]
    assert i18n.current_locale() == "fr"


# --- traduction ----------------------------------------------------------------------------
def test_texte_sans_traduction_repli_sur_le_msgid():
    with i18n.using("en"):
        assert i18n._("Texte jamais traduit") == "Texte jamais traduit"
        assert i18n._("Bonjour %(nom)s", nom="Zoé") == "Bonjour Zoé"


def test_traduction_du_coeur():
    assert i18n._("Mot de passe incorrect.") == "Mot de passe incorrect."
    with i18n.using("en"):
        assert i18n._("Mot de passe incorrect.") == "Wrong password."
        assert i18n._("Accès enregistrés pour %(name)s.", name="Zoé") == "Access saved for Zoé."


def test_domaine_de_module_fusionne_et_pluriel(tmp_path):
    write_po(tmp_path, "en", "demo", 'msgid "Salut"\nmsgstr "Hi"\n\nmsgid "%(n)s pomme"\nmsgid_plural "%(n)s pommes"\n'
                                      'msgstr[0] "%(n)s apple"\nmsgstr[1] "%(n)s apples"\n')
    i18n.register_domain("demo", tmp_path)
    with i18n.using("en"):
        assert i18n._("Salut") == "Hi"
        assert i18n.ngettext("%(n)s pomme", "%(n)s pommes", 1) == "1 apple"
        assert i18n.ngettext("%(n)s pomme", "%(n)s pommes", 3) == "3 apples"
        assert i18n._("Mot de passe incorrect.") == "Wrong password."  # le domaine core reste actif
    assert i18n.ngettext("%(n)s pomme", "%(n)s pommes", 2) == "2 pommes"
    i18n.unregister_domain("demo")
    with i18n.using("en"):
        assert i18n._("Salut") == "Salut"


def test_catalogue_illisible_ignore(tmp_path, caplog):
    path = tmp_path / "en" / "LC_MESSAGES" / "bad.po"
    path.parent.mkdir(parents=True)
    path.write_bytes(b'msgid "a"\nmsgstr "\xff\xfe" "\n')
    i18n.register_domain("bad", tmp_path)
    with i18n.using("en"):
        assert i18n._("Mot de passe incorrect.") == "Wrong password."


def test_message_fuzzy_ou_vide_non_utilise(tmp_path):
    write_po(tmp_path, "en", "demo", '#, fuzzy\nmsgid "Flou"\nmsgstr "Fuzzy"\n\nmsgid "Vide"\nmsgstr ""\n')
    i18n.register_domain("demo", tmp_path)
    with i18n.using("en"):
        assert i18n._("Flou") == "Flou" and i18n._("Vide") == "Vide"


def test_lazy_gettext_suit_la_langue_courante():
    lazy = i18n.lazy_gettext("Mot de passe incorrect.")
    assert str(lazy) == "Mot de passe incorrect."
    with i18n.using("en"):
        assert str(lazy) == "Wrong password."


def test_nombres_et_dates():
    assert i18n.format_number(12345, "en") == "12,345"
    assert i18n.format_number(12345, "fr").replace("\u202f", " ").replace("\u00a0", " ") == "12 345"
    when = datetime(2026, 11, 30, 19, 8, tzinfo=timezone.utc)
    paris = ZoneInfo("Europe/Paris")
    assert i18n.format_datetime(when, paris, "fr") == "30/11/2026 20:08"
    assert "20:08" in i18n.format_datetime(when, paris, "en") or "8:08" in i18n.format_datetime(when, paris, "en")
    assert i18n.format_datetime(datetime(2026, 11, 30, 19, 8), paris, "fr") == "30/11/2026 20:08"  # naïf = UTC


def test_nom_de_langue():
    assert i18n.locale_name("en") == "English" and i18n.locale_name("fr") == "Français"


# --- Jinja ---------------------------------------------------------------------------------------
def make_env(**templates) -> Environment:
    env = Environment(loader=DictLoader(templates), autoescape=select_autoescape(["html"]))
    i18n.install_jinja(env)
    return env


def test_jinja_gettext_et_trans_echappent_les_variables():
    env = make_env(**{
        "a.html": '{{ _("Mot de passe incorrect.") }}|{% trans name=who %}Votre compte Discord ({{ name }}) n\'a aucun droit sur le tableau '
                  'de bord. Demandez à un administrateur du serveur de vous en donner, puis reconnectez-vous.{% endtrans %}',
    })
    tpl = env.get_template("a.html")
    out_fr = tpl.render(who="<b>x</b>")
    assert out_fr.startswith("Mot de passe incorrect.|Votre compte Discord (&lt;b&gt;x&lt;/b&gt;)")
    with i18n.using("en"):
        out_en = tpl.render(who="<b>x</b>")
    assert out_en.startswith("Wrong password.|Your Discord account (&lt;b&gt;x&lt;/b&gt;) has no rights")


def test_jinja_filtre_number_et_variable_de_langue():
    env = make_env(**{"n.html": "{{ n|number }} {{ current_locale() }}"})
    assert env.get_template("n.html").render(n=12345).replace("\u202f", " ").replace("\u00a0", " ") == "12 345 fr"
    with i18n.using("en"):
        assert env.get_template("n.html").render(n=12345) == "12,345 en"


# --- commandes slash --------------------------------------------------------------------------------
def _ctx(kind: str) -> app_commands.TranslationContext:
    return app_commands.TranslationContext(location=getattr(app_commands.TranslationContextLocation, kind), data=None)


def test_translator_slash(tmp_path):
    write_po(tmp_path, "en", "demo", 'msgid "salut"\nmsgstr "hello"\n\nmsgid "Dire bonjour"\nmsgstr "Say hello"\n\n'
                                      'msgid "mauvais"\nmsgstr "Mauvais Nom Avec Espaces"\n')
    i18n.register_domain("demo", tmp_path)
    tr = i18n.make_command_translator()

    async def go():
        en = discord.Locale.american_english
        return [
            await tr.translate(app_commands.locale_str("salut"), en, _ctx("command_name")),
            await tr.translate(app_commands.locale_str("Dire bonjour"), en, _ctx("command_description")),
            await tr.translate(app_commands.locale_str("mauvais"), en, _ctx("command_name")),  # nom invalide ignoré
            await tr.translate(app_commands.locale_str("inconnu"), en, _ctx("command_name")),
            await tr.translate(app_commands.locale_str("salut"), discord.Locale.french, _ctx("command_name")),
            await tr.translate(app_commands.locale_str("salut"), discord.Locale.german, _ctx("command_name")),
        ]

    assert asyncio.run(go()) == ["hello", "Say hello", None, None, None, None]


def test_arbre_de_commandes_utilise_la_langue_du_serveur():
    core = SimpleNamespace(locale="en")
    tree = SimpleNamespace(client=SimpleNamespace(core=core))

    async def go():
        ok = await RTree.interaction_check(tree, SimpleNamespace())
        return ok, i18n.current_locale()

    assert asyncio.run(go()) == (True, "en")


# --- Core : langue du serveur --------------------------------------------------------------------------
class Dummy(Module):
    name = "dummy"
    title = "Dummy"


def test_langue_du_serveur_enregistree(tmp_path):
    async def go():
        core = await testing.make_core(tmp_path, [Dummy], default_locale="en")
        first = core.locale
        assert await core.set_locale("de") is None and core.locale == "en"
        assert await core.set_locale("fr") == "fr"
        await core.db.close()
        core2 = await testing.make_core(tmp_path, [Dummy], default_locale="en")  # le réglage enregistré l'emporte
        second = core2.locale
        await core2.db.close()
        return first, second

    assert asyncio.run(go()) == ("en", "fr")


def test_module_avec_catalogues_enregistre_son_domaine(tmp_path):
    folder = tmp_path / "mod"
    (folder / "locales").mkdir(parents=True)
    write_po(folder / "locales", "en", "withloc", 'msgid "Coucou"\nmsgstr "Howdy"\n')

    class WithLoc(Module):
        name = "withloc"
        title = "WithLoc"

        @property
        def locales_dir(self) -> Path:
            return folder / "locales"

    async def go():
        core = await testing.make_core(tmp_path, [WithLoc])
        await core.db.close()

    asyncio.run(go())
    with i18n.using("en"):
        assert i18n._("Coucou") == "Howdy"


# --- pages web du cœur -------------------------------------------------------------------------------------
def test_login_francais_par_defaut(client_factory):
    with client_factory(["levels"]) as c:
        c.cookies.clear()
        html = c.get("/login").text
        assert '<html lang="fr"' in html and "Tableau de bord du serveur, réservé au staff." in html


def test_login_en_anglais_via_accept_language(client_factory):
    with client_factory(["levels"]) as c:
        c.cookies.clear()
        html = c.get("/login", headers={"Accept-Language": "en-GB,en;q=0.9"}).text
        assert '<html lang="en"' in html and "Server dashboard, staff only." in html and "Sign in" in html
        assert "discordiabot_lang" not in c.cookies  # l'en-tête seul ne pose pas de cookie


def test_choix_de_langue_memorise_en_cookie(client_factory):
    with client_factory(["levels"]) as c:
        c.cookies.clear()
        r = c.get("/login?lang=en")
        assert "Server dashboard, staff only." in r.text
        cookie = r.headers["set-cookie"].lower()
        assert "discordiabot_lang=en" in cookie and "samesite=lax" in cookie and "httponly" in cookie
        again = c.get("/login")  # sans paramètre : le cookie suffit
        assert "Server dashboard, staff only." in again.text and "discordiabot_lang" not in again.headers.get("set-cookie", "")
        back = c.get("/login?lang=fr")
        assert "Tableau de bord du serveur, réservé au staff." in back.text
        assert "discordiabot_lang=fr" in back.headers["set-cookie"].lower()


def test_langue_invalide_ignoree(client_factory):
    with client_factory(["levels"]) as c:
        c.cookies.clear()
        r = c.get("/login?lang=<script>", headers={"Accept-Language": "en"})
        assert "Server dashboard, staff only." in r.text and "discordiabot_lang" not in r.headers.get("set-cookie", "")
        assert "<script>" not in r.text.split("<body>")[1]


def test_selecteur_de_langue_present(client_factory):
    with client_factory(["levels"]) as c:
        c.cookies.clear()
        html = c.get("/login").text
        assert 'class="lang-switch"' in html and 'href="?lang=en"' in html and 'href="?lang=fr"' in html
        assert 'aria-current="true"' in html


def test_accueil_et_acces_en_anglais(client):
    client.cookies.set("discordiabot_lang", "en")
    home = client.get("/").text
    assert "Coming up" in home and "Create a session" not in home and 'aria-label="Navigation"' in home
    access = client.get("/access").text
    assert "Dashboard access" in access and "Server language" in access and "Full access" in access
    assert "Accès complet" not in access


def test_langue_du_serveur_modifiable_par_un_gestionnaire(client):
    page = client.get("/access").text
    assert 'action="/access/locale"' in page and 'value="en"' in page
    r = client.post("/access/locale", data={"locale": "en"}, follow_redirects=False)
    assert r.status_code == 303
    assert client.core.locale == "en"
    assert asyncio.run(_stored(client.core)) == "en"
    client.cookies.clear()
    client.post("/login", data={"password": "test"}, follow_redirects=False)
    assert "Dashboard access" in client.get("/access").text  # nouvelle langue par défaut sans cookie
    bad = client.post("/access/locale", data={"locale": "xx"}, follow_redirects=False)
    assert bad.status_code == 303 and client.core.locale == "en"


async def _stored(core):
    from discordiabot.db import Database
    db = Database(core.db.path)
    await db.connect()
    try:
        return await db.get_setting("locale")
    finally:
        await db.close()


def test_horodatage_suit_la_langue():
    from discordiabot.web.app import _localtime_filter
    f = _localtime_filter("Europe/Paris")
    assert f("2026-11-30 19:08:00") == "30/11/2026 20:08"
    assert f("2026-11-30 19:08:00", "%H:%M") == "20:08"
    with i18n.using("en"):
        assert f("2026-11-30 19:08:00") != "30/11/2026 20:08" and "8:08" in f("2026-11-30 19:08:00")


# --- outil de traduction ----------------------------------------------------------------------------------------
def test_catalogues_du_depot_a_jour_et_complets():
    """Equivalent du contrôle CI : modèle .pot à jour, catalogue « en » complet, variables cohérentes."""
    assert tool.cmd_check(["en"]) == 0


def test_aucun_msgid_ne_contient_de_pourcent_isole():
    for domain in tool.domains():
        for message in tool.extract(domain):
            for text in ([message.id] if isinstance(message.id, str) else message.id):
                assert not text or "%" not in re.sub(r"%\(\w+\)[sd]|%%", "", text), text


def test_check_detecte_les_ecarts(tmp_path, monkeypatch, capsys):
    root = tmp_path / "discordiabot"
    (root / "locales" / "en" / "LC_MESSAGES").mkdir(parents=True)
    (root / "a.py").write_text('from discordiabot.i18n import _\nx = _("Bonjour %(nom)s")\ny = _("Au revoir")\n')
    (root / "modules").mkdir()
    monkeypatch.setattr(tool, "PLATFORM", tmp_path)
    tool.cmd_update("en")
    po = root / "locales" / "en" / "LC_MESSAGES" / "core.po"
    text = po.read_text()
    po.write_text(text.replace('msgid "Bonjour %(nom)s"\nmsgstr ""', 'msgid "Bonjour %(nom)s"\nmsgstr "Hello %(name)s"'))
    assert tool.cmd_check(["en"]) == 1
    out = capsys.readouterr().out
    assert "variables différentes" in out and "n'est pas traduit" in out
    po.write_text(po.read_text().replace('msgstr "Hello %(name)s"', 'msgstr "Hello %(nom)s"').replace(
        'msgid "Au revoir"\nmsgstr ""', 'msgid "Au revoir"\nmsgstr "Bye"'))
    assert tool.cmd_check(["en"]) == 0
    (root / "a.py").write_text('from discordiabot.i18n import _\nx = _("Bonjour %(nom)s")\nz = _("Nouveau")\n')
    assert tool.cmd_check(["en"]) == 1
    assert "n'est pas à jour" in capsys.readouterr().out


def test_traductions_sans_guillemet_droit_a_la_place_des_guillemets_francais():
    """Un " droit fermerait l'attribut HTML (title, data-confirm…) où le texte est placé : utiliser “ ”."""
    from babel.messages.pofile import read_po

    root = Path(i18n.__file__).parent
    bad = []
    for path in root.rglob("en/LC_MESSAGES/*.po"):
        with path.open("rb") as fh:
            for entry in read_po(fh, locale="en"):
                ids = entry.id if isinstance(entry.id, tuple) else (entry.id,)
                texts = entry.string if isinstance(entry.string, (tuple, list)) else (entry.string,)
                if any("«" in i for i in ids) and any('"' in re.sub(r"<[^>]*>", "", t or "") for t in texts):
                    bad.append((path.name, ids[0]))
    assert not bad, bad
