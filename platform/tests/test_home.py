"""Accueil du tableau de bord : contenu par module, droits de chacun, repères du menu, pannes de module."""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone

import pytest

from discordiabot import home, i18n
from discordiabot.api import HomeEvent, HomePanel, HomeTask, Module
from discordiabot.web import icons

NAMES = ["tickets", "scheduler", "alerts", "automod", "sessions", "giveaways", "birthdays", "stats", "moderation"]
NOW = datetime.now(timezone.utc)


def run(coro):
    return asyncio.run(coro)


def sql(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


async def fill(core, only=None):
    for name in only or NAMES:
        await core.db.set_module_enabled(name, True)
    db = core.db
    if only is None or "tickets" in only:
        for number, age, claimed in ((41, 5, "9"), (42, 180, ""), (43, 10, "")):
            await db.execute("INSERT INTO tickets(number, category_label, author_id, author_name, claimed_by, opened_at) "
                             "VALUES (?, 'support', '1', 'Basile <b>', ?, ?)", (number, claimed, sql(NOW - timedelta(minutes=age))))


@pytest.fixture
def web(client_factory):
    with client_factory(NAMES) as c:
        run(c.core.db.execute("DELETE FROM dashboard_audit"))
        yield c


def main_of(html):
    return html.split('<main class="content">')[1]


def as_staff(client, monkeypatch, allowed):
    """La session devient celle d'un membre du staff limité à ``allowed``."""
    from discordiabot.web import auth

    async def modules(core, user):
        return set(allowed)

    monkeypatch.setattr(auth, "allowed_modules", modules)
    monkeypatch.setattr(auth, "is_manager", lambda user: False)


def test_accueil_vide(web):
    html = main_of(web.get("/").text)
    assert "Rien de prévu dans les sept prochains jours" in html
    assert 'class="hero"' not in html and "Commandes slash" not in html


def test_tickets_sans_reponse(web):
    run(fill(web.core, ["tickets"]))
    page = web.get("/").text
    html = main_of(page)
    assert "Ticket 0042, support" in html and "Ticket 0043, support" in html and "Ticket 0041" not in html
    assert html.index("0042") < html.index("0043")  # le plus ancien (et urgent) d'abord
    assert "Basile &lt;b&gt;" in html and "Basile <b>" not in html
    assert "il y a 3 heures" in html and "2 points" in html
    assert re.search(r'aria-label="2 points à traiter">2<', page)
    assert 'class="n"' in web.get("/modules/stats").text  # le repère suit sur les autres pages


def test_messages_programmes(web):
    core = web.core

    async def seed():
        await fill(core, ["scheduler"])
        for title, kind, enabled, status, nxt, ran in (
                ("Panne", "daily", 1, "erreur : salon introuvable", NOW + timedelta(days=1), NOW),
                ("Coupé exprès", "daily", 0, "erreur : x", None, NOW),
                ("Unique raté", "once", 0, "manqué : trop tard", None, NOW - timedelta(days=1)),
                ("Unique ancien", "once", 0, "erreur : x", None, NOW - timedelta(days=9)),
                ("Lointain", "once", 1, "", NOW + timedelta(days=20), None)):
            mid = await core.db.execute(
                "INSERT INTO scheduler_messages(title, schedule_type, enabled, last_status, next_run_utc) VALUES (?,?,?,?,?)",
                (title, kind, enabled, status, nxt and nxt.isoformat()))
            if ran:
                await core.db.execute("INSERT INTO scheduler_runs(message_id, ts, status) VALUES (?, ?, 'x')", (mid, ran.isoformat()))
    run(seed())
    html = main_of(web.get("/").text)
    assert "« Panne » : salon introuvable" in html and "a manqué son heure" in html
    assert "Coupé exprès" not in html and "Unique ancien" not in html and "Lointain" not in html
    assert "Demain" in html and "Programmer un message" in html


def test_flux_et_automod(web):
    core = web.core

    async def seed():
        await fill(core, ["alerts", "automod"])
        for name, errors in (("Flux cassé", 5), ("Flux hésitant", 1)):
            await core.db.execute("INSERT INTO alerts_feeds(type, source, name, last_check, last_error, error_count) "
                                  "VALUES ('rss', 'x', ?, ?, 'HTTP 404', ?)", (name, NOW.isoformat(), errors))
        for _ in range(4):
            await core.db.execute("INSERT INTO automod_hits(ts, user_id, filter, actions) VALUES (?, '1', 'links', '')", (sql(NOW),))
    run(seed())
    html = main_of(web.get("/").text)
    assert "Le flux « Flux cassé » ne répond plus" in html and "5 échecs de suite." in html and "hésitant" not in html
    assert "AutoMod a" not in html  # 4 messages relevés sans sanction : rien à signaler
    run(core.db.execute("INSERT INTO automod_hits(ts, user_id, filter, actions) VALUES (?, '1', 'links', '')", (sql(NOW),)))
    assert "AutoMod a relevé 5 messages" in main_of(web.get("/").text)


def test_a_venir(web):
    core = web.core

    async def seed():
        await fill(core, ["sessions", "giveaways", "birthdays"])
        for game, when, status in (("Valorant", NOW + timedelta(days=2), "planned"), ("Passée", NOW - timedelta(hours=9), "planned"),
                                   ("Commencée", NOW - timedelta(hours=1), "live"), ("Lointaine", NOW + timedelta(days=9), "planned")):
            await core.db.execute("INSERT INTO sessions(game, starts_at_utc, status, created_at) VALUES (?, ?, ?, ?)",
                                  (game, when.isoformat(), status, sql(NOW)))
        await core.db.execute("INSERT INTO giveaways(prize, ends_at_utc) VALUES ('Une clé', ?)", ((NOW + timedelta(days=1)).isoformat(),))
        day = (NOW + timedelta(days=3)).date()
        await core.db.execute("INSERT INTO birthdays(user_id, username, day, month) VALUES (5, 'Fabien', ?, ?)", (day.day, day.month))
    run(seed())
    html = main_of(web.get("/").text)
    assert "En ce moment" in html and html.index("Commencée") < html.index("Une clé") < html.index("Valorant")
    assert "Anniversaire : Fabien" in html and "0 inscrit" in html and "0 / 5 places" in html
    assert "Passée" not in html and "Lointaine" not in html


def test_activite_de_la_semaine(web):
    core = web.core
    run(fill(core, ["stats"]))
    assert "Messages des sept derniers jours" not in web.get("/").text  # rien de compté : pas de graphique vide
    today = core.modules["stats"].today()

    async def seed():
        for back, n in ((0, 999), (1, 30), (8, 20)):
            await core.db.execute("INSERT INTO stats_messages_daily VALUES (?, '1', '1', ?)", ((today - timedelta(days=back)).isoformat(), n))
        await core.db.execute("INSERT INTO stats_members_daily VALUES (?, 2, 1, 10)", ((today - timedelta(days=1)).isoformat(),))
    run(seed())
    html = main_of(web.get("/").text)
    assert "Messages des sept derniers jours" in html and "<dd>30</dd>" in html and "999" not in html
    assert re.search(r"\+50\s%", html) and "1 départ" in html


def test_chacun_ne_voit_que_ses_modules(web, monkeypatch):
    run(fill(web.core))
    run(web.core.db.execute("INSERT INTO sessions(game, starts_at_utc, created_at) VALUES ('Valorant', ?, ?)",
                            ((NOW + timedelta(days=1)).isoformat(), sql(NOW))))
    run(web.core.db.execute("INSERT INTO dashboard_audit(action, details, actor) VALUES ('locale', 'en', 'Aurore')"))
    assert "Aurore a changé la langue du serveur" in web.get("/").text
    as_staff(web, monkeypatch, ["sessions"])
    page = web.get("/").text
    assert "Valorant" in page and "Créer une session" in page
    for hidden in ("Ticket 0042", "Programmer un message", "Derniers changements", "Première configuration", 'class="n"'):
        assert hidden not in page
    other = web.get("/modules/sessions").text
    assert 'class="n"' not in other and "Tickets" not in other.split("</nav>")[0]


def test_module_coupe_absent(web):
    run(fill(web.core, ["tickets"]))
    run(web.core.db.set_module_enabled("tickets", False))
    assert "Ticket 0042" not in web.get("/").text


def test_un_module_en_panne_ou_lent_ne_bloque_pas(web, monkeypatch):
    run(fill(web.core))
    monkeypatch.setattr(home, "TIMEOUT", 0.05)
    mods = web.core.modules

    async def boom():
        raise RuntimeError("panne")

    async def slow():
        await asyncio.sleep(5)

    monkeypatch.setattr(mods["alerts"], "home_tasks", boom)
    monkeypatch.setattr(mods["stats"], "home_panel", slow)
    r = web.get("/")
    assert r.status_code == 200 and "Ticket 0042" in r.text


def test_reperes_recalcules_apres_une_action(web):
    core = web.core
    run(fill(core, ["tickets"]))
    assert 'class="n"' in web.get("/modules/stats").text
    run(core.db.execute("UPDATE tickets SET claimed_by = '9'"))
    assert 'class="n"' in web.get("/modules/stats").text  # gardé quelques secondes
    web.post("/modules/moderation/toggle", follow_redirects=False)
    assert 'class="n"' not in web.get("/modules/stats").text


def test_premiere_configuration_avec_ses_etapes(web):
    run(web.core.db.execute("DELETE FROM web_meta WHERE key = 'setup_done'"))
    html = main_of(web.get("/").text)
    assert "Première configuration" in html and 'href="/setup#' in html and "étapes prêtes sur" in html
    assert "Rien ne vous attend" not in html
    from discordiabot.web import auth, setup
    run(auth.set_meta(web.core.db, setup.DONE_KEY, "1"))
    html = main_of(web.get("/").text)
    assert "Première configuration" not in html and "Rien ne vous attend" in html


def test_changements_en_phrases(web):
    core = web.core

    def say(action, details="", actor="Aurore"):
        return home.describe_change(core, {"action": action, "details": details, "actor": actor})
    assert say("module_toggle", "tickets -> on") == f"Aurore a activé {core.modules['tickets'].title}"
    assert say("module_toggle", "tickets -> off").startswith("Aurore a coupé")
    assert say("scheduler_create", actor="mot de passe").startswith("Propriétaire a fait un ajout dans")
    assert say("scheduler_delete").startswith("Aurore a fait une suppression")
    for quiet in (("login",), ("POST", "/modules/tickets/test → 303"), ("module_toggle", "inconnu -> on"), ("locale", "", "anonyme")):
        assert say(*quiet) is None


def test_liste_longue_repliee(web, monkeypatch):
    run(fill(web.core, ["tickets"]))

    async def many():
        return [HomeTask(f"Point {i}", href="/x", action="Ouvrir") for i in range(9)] + [HomeTask("Grave", level="bad")]
    monkeypatch.setattr(web.core.modules["tickets"], "home_tasks", many)
    html = main_of(web.get("/").text)
    assert "Afficher les 4 autres points" in html and html.index("Grave") < html.index("Point 0")


def test_module_tiers_garde_son_emoji_et_les_methodes_ont_un_defaut(core):
    class Tiers(Module):
        name, title, icon = "tiers", "Tiers", "<x>"
    m = Tiers(core)
    assert icons.module_icon(m) == "&lt;x&gt;"
    assert run(m.home_tasks()) == [] and run(m.home_events()) == [] and run(m.home_panel()) is None
    assert HomeEvent(NOW, "x").live is False and HomePanel("x", "y").context == {}


def test_icones(core):
    from discordiabot.core import discover_modules
    for cls in discover_modules(core.settings):
        assert cls.external or cls.glyph in icons.ICONS, cls.name


def test_dates_dans_la_langue():
    when = datetime(2026, 12, 26, 20, 30, tzinfo=timezone.utc)
    with i18n.using("fr"):
        assert i18n.format_day(when) == "Samedi 26 décembre" and i18n.format_clock(when, timezone.utc) == "20:30"
        assert i18n.format_ago("2026-12-26 17:30:00", when) == "il y a 3 heures"
    with i18n.using("en"):
        assert i18n.format_day(when) == "Saturday, December 26"
        assert i18n.format_ago(when - timedelta(hours=3), when) == "3 hours ago"
