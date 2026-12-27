"""Tests du changelog versionné : source unique, fichiers générés, tableau de bord et site public LoL."""
from __future__ import annotations

import asyncio
import html
import discordiabot
from discordiabot import changelog
from scripts import changelog as changelog_script
from test_security import make_client


def test_releases_data_and_generated_files_in_sync():
    raw = changelog.load_raw()
    assert changelog.validate_data(raw, discordiabot.__version__) == []
    assert changelog_script.main(["check"]) == 0
    assert changelog.expected_kind("2.0.0") == "major"
    assert changelog.expected_kind("1.2.0") == "minor"
    assert changelog.expected_kind("1.1.2") == "patch"


def test_dashboard_changelog_filters_i18n_and_search(client_factory, tmp_path):
    with make_client(tmp_path, login=False) as anon:
        assert anon.get("/changelog", follow_redirects=False).status_code == 303

    with client_factory(["levels"]) as c:
        page = c.get("/changelog")
        assert page.status_code == 200
        body = html.unescape(page.text)
        assert f"v{discordiabot.__version__}" in body
        assert "1.0.0" in body and "Majeure" in body and "Mineure" in body and "Sous-mineure" in body
        assert 'href="/changelog"' in page.text

        only_major = c.get("/changelog?type=major")
        assert only_major.status_code == 200
        m_body = html.unescape(only_major.text)
        assert "1.0.0" in m_body and "1.1.0" not in m_body

        only_lol = c.get("/changelog?domaine=lol")
        assert only_lol.status_code == 200
        assert "League of Legends" in html.unescape(only_lol.text)

        empty_112 = c.get("/changelog?type=patch&domaine=lol")
        assert empty_112.status_code == 200 and "1.1.2" in html.unescape(empty_112.text)

        en_page = c.get("/changelog?lang=en")
        assert en_page.status_code == 200
        en_body = html.unescape(en_page.text)
        assert "Major" in en_body and "Minor" in en_body and "Patch" in en_body

        sr = c.get("/search.json")
        assert sr.status_code == 200
        assert any(item["url"] == "/changelog" for item in sr.json())


def test_community_public_changelog(client_factory):
    with client_factory(["levels"]) as c:
        assert c.get("/public/nouveautes").status_code == 404
        assert c.get("/public/changelog", follow_redirects=False).status_code == 302

        c.post("/community", data={"enabled": "on", "tagline": "Serveur test"})
        pub = c.get("/public")
        assert pub.status_code == 200 and "/public/nouveautes" in pub.text

        nw = c.get("/public/nouveautes")
        assert nw.status_code == 200
        assert f"v{discordiabot.__version__}" in html.unescape(nw.text)


def test_lol_public_nouveautes_and_sitemap(client_factory):
    with client_factory(["lol"]) as c:
        r = c.get("/public/lol/nouveautes")
        assert r.status_code == 200
        txt = html.unescape(r.text)
        assert "lx-rc" in r.text and "lx-c" in r.text
        assert f"v{discordiabot.__version__}" in txt
        assert "/public/lol/nouveautes" in r.text

        all_view = c.get("/public/lol/nouveautes?vue=all&type=major")
        assert all_view.status_code == 200
        assert 'id="v1-0-0"' in all_view.text and 'id="v1-2-0"' not in all_view.text

        en_view = c.get("/public/lol/nouveautes?lang=en")
        assert en_view.status_code == 200
        assert "Published version" in html.unescape(en_view.text)

        redir = c.get("/public/lol/changelog", follow_redirects=False)
        assert redir.status_code == 302 and redir.headers["location"] == "/public/lol/nouveautes"


def test_lol_sitemap_includes_nouveautes(client_factory):
    with client_factory(["lol"]) as c:
        asyncio.run(c.core.modules["lol"].update_config(public_url="https://lol.example.org"))
        sm = c.get("/public/lol/sitemap.xml")
        assert sm.status_code == 200
        assert "https://lol.example.org/public/lol/nouveautes" in sm.text
