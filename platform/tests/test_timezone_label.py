"""Le fuseau affiché et calculé est celui de l'instance, pas « heure de Paris »."""
import importlib
from pathlib import Path

import pytest

import discordiabot
from discordiabot.modules.lol import clock

MODULES = Path(discordiabot.__file__).parent / "modules"


@pytest.fixture
def reload_clock(monkeypatch):
    def load(value):
        monkeypatch.setenv("TZ_NAME", value)
        return importlib.reload(clock)
    yield load
    monkeypatch.undo()
    importlib.reload(clock)


def test_lol_clock_follows_instance(reload_clock):
    c = reload_clock("America/Montreal")
    assert c.NAME == "America/Montreal" and c.TZ.key == "America/Montreal"


@pytest.mark.parametrize("value", ["", "Pas/UnFuseau"])
def test_lol_clock_fallback(reload_clock, value):
    assert reload_clock(value).NAME == "Europe/Paris"


def test_no_hardcoded_paris_in_pages():
    found = [str(p.relative_to(MODULES)) for p in MODULES.rglob("*.html") if "heure de paris" in p.read_text().lower()]
    assert found == []


def test_no_hardcoded_zone_in_lol():
    found = [p.name for p in (MODULES / "lol").glob("*.py") if p.name != "clock.py" and "Europe/Paris" in p.read_text()]
    assert found == []
