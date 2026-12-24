"""Tests de la recherche rapide du tableau de bord (/search.json et palette)."""
from __future__ import annotations

import asyncio

from discordiabot.web import auth

ALL_MODULES = [
    "logs", "moderation", "automod", "rules", "welcome", "levels", "economy",
    "rolemenus", "giveaways", "polls", "birthdays", "customcmds", "embeds",
    "scheduler", "alerts", "tempvoice", "tickets", "sessions", "music", "stats", "lol",
]


def _enable_all(core, names):
    async def run():
        for name in names:
            await core.db.set_module_enabled(name, True)
    asyncio.run(run())


def test_search_requires_login(client_factory):
    with client_factory(["tickets"]) as c:
        c.cookies.clear()
        r = c.get("/search.json", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login"


def test_search_every_url_and_anchor_is_valid(client_factory):
    with client_factory(ALL_MODULES) as c:
        _enable_all(c.core, ALL_MODULES)
        r = c.get("/search.json")
        assert r.status_code == 200
        items = r.json()
        assert len(items) > 40
        pages: dict[str, str] = {}
        for item in items:
            url = item["url"]
            path, _, frag = url.partition("#")
            if path not in pages:
                resp = c.get(path)
                assert resp.status_code == 200, f"{url} -> {resp.status_code}"
                pages[path] = resp.text
            if frag:
                html = pages[path]
                assert (f'data-tab="{frag}"' in html or f'id="{frag}"' in html), f"Ancre absente: {url}"


def test_search_respects_permissions_and_disabled_modules(client_factory, monkeypatch):
    with client_factory(["tickets", "music", "birthdays"]) as c:
        _enable_all(c.core, ["tickets", "birthdays"])  # music reste inactif

        items = c.get("/search.json").json()
        urls = {it["url"] for it in items}
        assert "/setup" in urls and "/access" in urls and "/logins" in urls
        assert "/modules/birthdays#reglages" in urls
        # module inactif : présent une fois (vers sa page) mais sans ses sous-entrées
        music_entries = [it for it in items if it["url"].startswith("/modules/music")]
        assert len(music_entries) == 1 and "inactif" in music_entries[0]["hint"]

        # Staff limité à tickets (non gestionnaire)
        async def only_tickets(core, user):
            return {"tickets"}

        monkeypatch.setattr(auth, "allowed_modules", only_tickets)
        monkeypatch.setattr(auth, "is_manager", lambda user: False)
        staff_items = c.get("/search.json").json()
        staff_urls = {it["url"] for it in staff_items}
        assert "/modules/tickets" in staff_urls and "/modules/tickets#ouverts" in staff_urls
        assert not any(u.startswith("/modules/birthdays") or u.startswith("/modules/music") for u in staff_urls)
        assert "/setup" not in staff_urls and "/access" not in staff_urls and "/logins" not in staff_urls


def test_search_english_translation(client_factory):
    with client_factory(["birthdays", "music"]) as c:
        _enable_all(c.core, ["birthdays", "music"])
        c.get("/?lang=en")
        items = c.get("/search.json").json()
        titles = {it["title"] for it in items}
        assert "Birthday calendar" in titles
        assert "DJ role, volume and 24/7 mode" in titles
        html = c.get("/").text
        assert 'id="discordiabot-search"' in html and "Quick search" in html
