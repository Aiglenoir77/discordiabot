"""Règles du design system vérifiées sur les gabarits : icônes au trait, en-têtes communs, couleurs de texte lisibles."""
import re
from pathlib import Path

import pytest

import discordiabot

ROOT = Path(discordiabot.__file__).parent
ADMIN = [p for p in [*ROOT.glob("web/templates/*.html"), *ROOT.glob("modules/*/templates/*/*.html")]
         if not p.name.startswith("public") and p.name != "transcript.html"]


@pytest.mark.parametrize("path", ADMIN, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_admin_template_follows_design(path):
    text = path.read_text(encoding="utf-8")
    for content in re.findall(r'class="empty-icon"[^>]*>(.*?)</div>', text, re.S):
        assert "icon(" in content, f"icône d'état vide sans SVG : {content!r}"
    assert not re.search(r"(?<![-\w])color:\s*var\(--(success|destructive)\)", text), "texte : --good-text ou --danger-text"
    assert "back-link" not in text


def test_status_dot_does_not_collide_with_module_state():
    css = (ROOT / "web/static/style.css").read_text(encoding="utf-8")
    assert not re.search(r"^\.state\b", css, re.M) and re.search(r"^\.dot \{", css, re.M)


def test_pages_share_the_same_header(client_factory):
    with client_factory(["tickets", "polls", "alerts"]) as client:
        for url in ("/modules/tickets", "/modules/tickets/panels/new", "/modules/alerts/new", "/access", "/extensions"):
            html = client.get(url).text
            assert html.count("<h1") == 1, url
            assert re.search(r'class="module-icon big"[^>]*>\s*<svg', html), url
        assert 'class="back" href="/modules/tickets"' in client.get("/modules/tickets/panels/new").text


def test_no_multiple_select():
    """Plusieurs rôles ou salons : ``ui.id_chips``, jamais une liste à sélection multiple."""
    found = [p for p in ROOT.rglob("*.html") if re.search(r"<select[^>]*\smultiple", p.read_text(encoding="utf-8"))]
    assert not found, found
