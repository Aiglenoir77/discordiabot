"""Chargement des modules : internes, dossiers externes, entry points, validation, isolation des erreurs."""
from __future__ import annotations

import dataclasses
import logging
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

import discordiabot
from discordiabot import loader
from discordiabot.core import Core, discover_modules
from discordiabot.db import Database
from discordiabot.modules.base import Module
from conftest import make_settings

GOOD = '''
from discordiabot.api import Module

class Hello(Module):
    name = "{name}"
    title = "Bonjour"
    version = "1.2.3"
    enabled_by_default = True   # sera forcé à False pour un module tiers
    {extra}

MODULE = Hello
'''


def write_module(root: Path, name: str, extra: str = "", body: str | None = None) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "__init__.py").write_text(body or textwrap.dedent(GOOD).format(name=name, extra=extra), encoding="utf-8")
    return folder


def settings_for(tmp_path, **kw):
    return dataclasses.replace(make_settings(tmp_path), **kw)


@pytest.fixture(autouse=True)
def _clean_ext_modules():
    yield
    for key in [k for k in sys.modules if k.startswith("discordiabot_ext")]:
        del sys.modules[key]


def names(classes):
    return [c.name for c in classes]


def test_internal_modules_unchanged(tmp_path):
    internal = names(discover_modules())
    assert "levels" in internal and "lol" in internal
    assert names(discover_modules(settings_for(tmp_path))) == internal


def test_internal_modules_are_valid_and_templates_dir_is_unchanged(tmp_path):
    import discordiabot.modules as pkg
    base = Path(list(pkg.__path__)[0]).resolve()
    for cls in discover_modules():
        assert cls.validate() == [], cls.name
        assert object.__new__(cls).templates_dir == base / cls.name / "templates", cls.name


def test_public_router_is_declared_on_base():
    assert Module(SimpleNamespace()).public_router() is None


def test_external_module_loaded_from_folder_and_disabled_by_default(tmp_path):
    root = tmp_path / "ext"
    write_module(root, "hello")
    cls = [c for c in discover_modules(settings_for(tmp_path, extra_modules=(str(root),))) if c.name == "hello"][0]
    assert cls.external is True and cls.enabled_by_default is False and cls.version == "1.2.3"
    assert cls.__module__ == "discordiabot_ext.hello"


def test_external_module_started_and_row_is_disabled(tmp_path):
    import asyncio

    async def go():
        root = tmp_path / "ext"
        write_module(root, "hello")
        s = settings_for(tmp_path, extra_modules=(str(root),))
        core = Core(s, Database(tmp_path / "x.db"))
        await core.start(discover_modules(s), with_bot=False)
        assert "hello" in core.modules and await core.modules["hello"].is_enabled() is False
        await core.db.close()
    asyncio.run(go())


def test_templates_dir_follows_the_class_file(tmp_path):
    root = tmp_path / "ext"
    folder = write_module(root, "hello")
    cls = [c for c in discover_modules(settings_for(tmp_path, extra_modules=(str(root),))) if c.name == "hello"][0]
    assert cls(SimpleNamespace()).templates_dir == folder.resolve() / "templates"


def test_broken_external_module_does_not_block_others(tmp_path, caplog):
    root = tmp_path / "ext"
    write_module(root, "good")
    write_module(root, "broken", body="raise RuntimeError('boom')\n")
    write_module(root, "nomodule", body="X = 1\n")
    with caplog.at_level(logging.ERROR, logger="discordiabot.loader"):
        found = names(discover_modules(settings_for(tmp_path, extra_modules=(str(root),))))
    assert "good" in found and "broken" not in found and "nomodule" not in found
    assert "broken" in caplog.text


def test_external_cannot_replace_internal_unless_allowed(tmp_path):
    root = tmp_path / "ext"
    write_module(root, "levels")
    plain = discover_modules(settings_for(tmp_path, extra_modules=(str(root),)))
    levels = [c for c in plain if c.name == "levels"]
    assert len(levels) == 1 and levels[0].external is False
    over = discover_modules(settings_for(tmp_path, extra_modules=(str(root),), allow_override=True))
    assert [c for c in over if c.name == "levels"][0].external is True


def test_first_external_wins_on_collision(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    write_module(a, "dup", extra='description = "premier"')
    write_module(b, "dup", extra='description = "second"')
    found = discover_modules(settings_for(tmp_path, extra_modules=(str(a), str(b))))
    assert [c.description for c in found if c.name == "dup"] == ["premier"]


def test_allowlist(tmp_path):
    root = tmp_path / "ext"
    write_module(root, "one")
    write_module(root, "two")
    s = settings_for(tmp_path, extra_modules=(str(root),), allowed_modules=frozenset({"two"}))
    found = names(discover_modules(s))
    assert "two" in found and "one" not in found


@pytest.mark.parametrize("extra, fragment", [
    ('requires_core = ">=2,<3"', "incompatible"),
    ('requires_core = "pas-une-version"', "requires_core invalide"),
    ('version = "pas-semver"', "version invalide"),
    ('schema = "CREATE TABLE IF NOT EXISTS users (id TEXT)"', "préfixée"),
])
def test_validate_rejects_bad_modules(tmp_path, extra, fragment):
    root = tmp_path / "ext"
    folder = write_module(root, "bad", extra=extra)
    cls = loader._load_dir_module(folder)
    assert any(fragment in e for e in cls.validate(external=True))
    assert "bad" not in names(discover_modules(settings_for(tmp_path, extra_modules=(str(root),))))


def test_validate_rejects_bad_name():
    class Bad(Module):
        name = "Mauvais Nom"
        title = "x"
    assert any("name" in e for e in Bad.validate())


def test_prefixed_tables_are_accepted(tmp_path):
    root = tmp_path / "ext"
    write_module(root, "okmod", extra='schema = "CREATE TABLE IF NOT EXISTS okmod_items (id TEXT)"')
    assert "okmod" in names(discover_modules(settings_for(tmp_path, extra_modules=(str(root),))))


def test_missing_required_module_disables_module_and_dependents(tmp_path):
    root = tmp_path / "ext"
    write_module(root, "needs_a", extra='requires_modules = ("ghost",)')
    write_module(root, "needs_b", extra='requires_modules = ("needs_a",)')
    write_module(root, "fine", extra='requires_modules = ("levels",)')
    found = names(discover_modules(settings_for(tmp_path, extra_modules=(str(root),))))
    assert "fine" in found and "needs_a" not in found and "needs_b" not in found


def test_dependencies_are_started_first(tmp_path):
    root = tmp_path / "ext"
    write_module(root, "aaa_child", extra='requires_modules = ("zzz_base",)')
    write_module(root, "zzz_base")
    found = names(discover_modules(settings_for(tmp_path, extra_modules=(str(root),))))
    assert found.index("zzz_base") < found.index("aaa_child")


def test_entry_point_modules(tmp_path, monkeypatch):
    class FromPip(Module):
        name = "from_pip"
        title = "Pip"

    ep = SimpleNamespace(name="from_pip", load=lambda: FromPip)
    monkeypatch.setattr(loader, "entry_points", lambda group: [ep] if group == loader.ENTRY_POINT_GROUP else [])
    found = discover_modules(settings_for(tmp_path))
    cls = [c for c in found if c.name == "from_pip"][0]
    assert cls.external is True and cls.enabled_by_default is False


def test_failing_entry_point_is_skipped(tmp_path, monkeypatch):
    def boom():
        raise ImportError("x")
    monkeypatch.setattr(loader, "entry_points", lambda group: [SimpleNamespace(name="boom", load=boom)])
    assert "levels" in names(discover_modules(settings_for(tmp_path)))


def test_core_start_isolates_a_failing_module(tmp_path):
    import asyncio

    class Boom(Module):
        name = "boom"
        title = "Boom"

        async def setup(self):
            raise RuntimeError("setup cassé")

    class Fine(Module):
        name = "fine"
        title = "Fine"

    async def go():
        core = Core(make_settings(tmp_path), Database(tmp_path / "y.db"))
        await core.start([Boom, Fine], with_bot=False)
        assert list(core.modules) == ["fine"]
        await core.db.close()
    asyncio.run(go())


def test_api_facade():
    from discordiabot import api
    assert api.Module is Module and api.__version__ == discordiabot.__version__


def test_settings_parse_module_env(monkeypatch, tmp_path):
    from discordiabot.config import load_settings
    monkeypatch.setenv("GUILD_ID", "123456789012345678")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DISCORDIABOT_EXTRA_MODULES", f"{tmp_path}/a::{tmp_path}/b")
    monkeypatch.setenv("DISCORDIABOT_ALLOWED_MODULES", "one, two")
    monkeypatch.setenv("DISCORDIABOT_ALLOW_OVERRIDE", "1")
    s = load_settings()
    assert s.extra_modules == (f"{tmp_path}/a", f"{tmp_path}/b")
    assert s.allowed_modules == frozenset({"one", "two"}) and s.allow_override is True


def test_dashboard_warns_about_external_module(tmp_path):
    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader(str(Path(discordiabot.__file__).parent / "web" / "templates")))
    from discordiabot import i18n
    from discordiabot.web import icons
    i18n.install_jinja(env)
    env.globals.update(icon=icons.icon, module_icon=icons.module_icon)
    module = SimpleNamespace(icon="x", title="T", description="d", name="n", external=True)
    html = env.get_template("_macros.html").module.module_header(module, True)
    assert "non audité" in html
    module.external = False
    assert "non audité" not in env.get_template("_macros.html").module.module_header(module, True)
