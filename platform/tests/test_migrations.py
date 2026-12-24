"""L3c : migrations de schéma versionnées par module (version, sauvegarde, atomicité, refus de rétrogradation)."""
from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest

from discordiabot import migrations
from discordiabot.core import Core
from discordiabot.db import Database
from discordiabot.modules.base import Module
from conftest import make_settings


def mod(steps, schema="CREATE TABLE IF NOT EXISTS demo_t (id INTEGER PRIMARY KEY);", name="demo"):
    return type("M", (Module,), {"name": name, "title": "Demo", "schema": schema, "migrations": tuple(steps)})


def run(tmp_path, *classes, db_name="m.db"):
    async def go():
        core = Core(make_settings(tmp_path), Database(tmp_path / db_name))
        await core.start(list(classes), with_bot=False)
        await core.db.close()
        return core
    return asyncio.run(go())


def sql(tmp_path, query, db_name="m.db"):
    c = sqlite3.connect(tmp_path / db_name)
    try:
        return c.execute(query).fetchall()
    finally:
        c.close()


ADD_COL = "ALTER TABLE demo_t ADD COLUMN note TEXT NOT NULL DEFAULT '';"
ADD_IDX = "CREATE INDEX demo_t_note ON demo_t(note);"


def test_module_sans_migration_enregistre_la_version_0(tmp_path):
    run(tmp_path, mod([]))
    assert sql(tmp_path, "SELECT module, version FROM module_schema") == [("demo", 0)]
    assert not (tmp_path / "backups").exists()  # rien à migrer : pas de sauvegarde


def test_migrations_appliquees_dans_l_ordre_et_versionnees(tmp_path):
    run(tmp_path, mod([ADD_COL, ADD_IDX]))
    assert sql(tmp_path, "SELECT version FROM module_schema WHERE module='demo'") == [(2,)]
    assert [r[1] for r in sql(tmp_path, "PRAGMA table_info(demo_t)")] == ["id", "note"]


def test_pas_de_rejeu_au_second_demarrage(tmp_path):
    cls = mod([ADD_COL])
    run(tmp_path, cls)
    run(tmp_path, cls)  # rejouer ALTER ADD COLUMN échouerait (colonne déjà là)
    assert sql(tmp_path, "SELECT version FROM module_schema") == [(1,)]
    assert len(list((tmp_path / "backups").glob("pre-migration-demo-*.db"))) == 1


def test_nouvelle_migration_appliquee_a_la_mise_a_jour(tmp_path):
    run(tmp_path, mod([ADD_COL]))
    run(tmp_path, mod([ADD_COL, ADD_IDX]))
    assert sql(tmp_path, "SELECT version FROM module_schema") == [(2,)]
    assert sql(tmp_path, "SELECT name FROM sqlite_master WHERE name='demo_t_note'") == [("demo_t_note",)]


def test_sauvegarde_avant_migration_contient_l_ancien_etat(tmp_path):
    run(tmp_path, mod([]))
    c = sqlite3.connect(tmp_path / "m.db"); c.execute("INSERT INTO demo_t(id) VALUES (7)"); c.commit(); c.close()
    run(tmp_path, mod([ADD_COL]))
    backup = next((tmp_path / "backups").glob("pre-migration-demo-*.db"))
    assert oct(backup.stat().st_mode & 0o777) == "0o600"
    b = sqlite3.connect(backup)
    assert [r[1] for r in b.execute("PRAGMA table_info(demo_t)")] == ["id"]
    assert b.execute("SELECT id FROM demo_t").fetchall() == [(7,)]
    b.close()


def test_migration_en_echec_annulee_et_module_ignore(tmp_path):
    bad = "ALTER TABLE demo_t ADD COLUMN a TEXT; ALTER TABLE absente ADD COLUMN b TEXT;"
    core = run(tmp_path, mod([bad]), mod([], name="autre", schema="CREATE TABLE IF NOT EXISTS autre_t (id INTEGER);"))
    assert list(core.modules) == ["autre"]  # le module fautif est ignoré, pas les autres
    assert [r[1] for r in sql(tmp_path, "PRAGMA table_info(demo_t)")] == ["id"]  # première instruction annulée aussi
    assert sql(tmp_path, "SELECT module FROM module_schema") == [("autre",)]


def test_migration_python(tmp_path):
    async def backfill(conn):
        await conn.execute("INSERT INTO demo_t(id) VALUES (1)")
        await conn.execute("INSERT INTO demo_t(id) VALUES (2)")
    run(tmp_path, mod([backfill]))
    assert sql(tmp_path, "SELECT COUNT(*) FROM demo_t") == [(2,)]


def test_migration_python_en_echec_annulee(tmp_path):
    async def boom(conn):
        await conn.execute("INSERT INTO demo_t(id) VALUES (1)")
        raise RuntimeError("x")
    core = run(tmp_path, mod([boom]))
    assert core.modules == {}
    assert sql(tmp_path, "SELECT COUNT(*) FROM demo_t") == [(0,)]


def test_base_plus_recente_que_le_code_refusee(tmp_path):
    run(tmp_path, mod([ADD_COL, ADD_IDX]))
    core = run(tmp_path, mod([ADD_COL]))
    assert core.modules == {}
    assert sql(tmp_path, "SELECT version FROM module_schema") == [(2,)]  # rien n'a été modifié


def test_base_existante_avant_module_schema(tmp_path):
    """Base d'avant L3c : tables du module présentes, pas de table module_schema -> version 0 puis migrations."""
    c = sqlite3.connect(tmp_path / "m.db")
    c.executescript("CREATE TABLE demo_t (id INTEGER PRIMARY KEY); INSERT INTO demo_t VALUES (5);")
    c.commit(); c.close()
    run(tmp_path, mod([ADD_COL]))
    assert sql(tmp_path, "SELECT id, note FROM demo_t") == [(5, "")]


def test_memoire_sans_sauvegarde():
    async def go():
        db = Database(":memory:")
        await db.connect()
        core = Core(make_settings(Path("/nonexistent")), db)
        await core.start([mod([ADD_COL])], with_bot=False)
        assert list(core.modules) == ["demo"]
        await db.close()
    asyncio.run(go())


def test_split_respecte_chaines_et_triggers():
    parts = migrations._split("INSERT INTO t VALUES ('a;b');\nCREATE TRIGGER x AFTER INSERT ON t BEGIN UPDATE t SET v=1; END;\nSELECT 1")
    assert parts == ["INSERT INTO t VALUES ('a;b');",
                     "CREATE TRIGGER x AFTER INSERT ON t BEGIN UPDATE t SET v=1; END;", "SELECT 1"]


@pytest.mark.parametrize("steps,ok", [
    (["CREATE TABLE demo_x (id INTEGER);"], True),
    (["CREATE TABLE autre_x (id INTEGER);"], False),
    (["ALTER TABLE users ADD COLUMN a TEXT;"], False),
    (["DROP TABLE IF EXISTS module_config;"], False),
    ([42], False),
])
def test_validation_des_migrations_d_un_module_tiers(steps, ok):
    assert (mod(steps, schema="").validate(external=True) == []) is ok


def test_modules_internes_sans_migration_et_a_jour():
    from discordiabot.core import discover_modules
    assert all(c.migrations == () for c in discover_modules())
