"""Textes calculés du module LoL : anglais complet à l'affichage, valeurs stockées inchangées en français."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from discordiabot import i18n
from discordiabot.modules.lol import analysis, evenings, logic, matchview, news, og, season, statcharts

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import i18n as tool  # noqa: E402


@pytest.fixture(autouse=True)
def _catalogue():
    i18n.register_domain("lol", Path(logic.__file__).parent / "locales")
    i18n.set_locale("fr")
    yield
    i18n.set_locale("fr")


@pytest.fixture
def english():
    with i18n.using("en"):
        yield


def test_poste_stocke_en_francais_affiche_dans_la_langue():
    assert set(logic.POSITIONS.values()) == {"Haut", "Jungle", "Milieu", "Tireur", "Support"}
    assert logic.position_name("TOP") == logic.position_name("Haut") == "Haut"
    with i18n.using("en"):
        assert logic.POSITIONS["TOP"] == "Haut"  # valeur enregistrée en base : jamais traduite
        assert logic.position_name("TOP") == logic.position_name("Haut") == "Top"
        assert logic.position_name("MIDDLE") == "Mid"
        assert logic.position_name("") == ""


def test_jours_mois_et_durees_en_anglais(english):
    assert str(evenings.MONTHS[0]) == "January" and str(evenings.MONTHS_SHORT[1]) == "Feb"
    assert [str(d) for d in statcharts.DAYS] == ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def test_pluriels_et_locale_open_graph(english):
    assert analysis.sample(1)["text"] == "1 game" and analysis.sample(4)["text"] == "4 games"
    assert og.og_locale() == "en_US"
    assert str(matchview.LANES["BOT_LANE"]) == "bot"


def test_lint_voit_les_valeurs_par_defaut_et_le_francais_sans_accent(tmp_path, capsys):
    mod = tmp_path / "x.py"
    mod.write_text('def f(a="Fiche du membre"):\n    """Doc."""\n    return "Fiche du salon"\n', encoding="utf-8")
    found = "\n".join(tool.lint_python(mod))
    assert "Fiche du membre" in found and "Fiche du salon" in found


def test_actualites_dates_et_kda_parfait():
    ts = 1765270800.0  # mardi 9 décembre 2025, 10 h à Paris
    assert news.when(ts) == "mardi 9 déc. à 10:00"
    assert news.rotation_label("2025-W50") == "mardi 9 déc."
    assert season.kda_txt(5, 0, 4) == analysis.kda_label(None) == "parfait"
    with i18n.using("en"):
        assert news.when(ts).startswith("Tuesday") and "déc" not in news.when(ts)
        assert "mardi" not in news.rotation_label("2025-W50") and "déc" not in news.rotation_label("2025-W50")
        assert season.kda_txt(5, 0, 4) == analysis.kda_label(None) == "perfect"


def test_nombres_et_rangs_selon_la_langue():
    assert i18n.localize_number("1,234.5", " ") == "1 234,5" and i18n.localize_number("0.5") == "0,5"
    assert [i18n.ordinal(n) for n in (1, 2, 11)] == ["1er", "2e", "11e"]
    with i18n.using("en"):
        assert i18n.localize_number("1,234.5", " ") == i18n.localize_number("1,234.5") == "1,234.5"
        assert [i18n.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 102, 111)] == [
            "1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "102nd", "111th"]


def test_bilan_selon_la_langue():
    assert logic.format_record(2, 1) == "2 V / 1 D (66,7 %)"
    with i18n.using("en"):
        assert logic.format_record(2, 1) == "2 W / 1 L (66.7%)"
