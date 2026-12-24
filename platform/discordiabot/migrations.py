"""Migrations de schéma versionnées par module.

Un module déclare ``schema`` (état initial, version 0) puis ``migrations`` : une liste ordonnée d'étapes, chacune une chaîne SQL
ou une fonction ``async def (conn) -> None`` (``conn`` est la connexion aiosqlite ; ne pas appeler ``commit``). La version du
schéma d'un module est le nombre d'étapes déjà appliquées, mémorisé dans ``module_schema``. Ne jamais modifier ni réordonner une
étape déjà publiée : en ajouter une nouvelle à la fin.

Au démarrage, pour chaque module : base déjà plus récente que le code -> refus (le module est ignoré) ; étapes en attente ->
sauvegarde de la base, puis chaque étape dans sa propre transaction (échec = retour arrière de l'étape, module ignoré).
Pas d'étape « descendante » : pour revenir en arrière, restaurer la sauvegarde ``pre-migration-*``."""
from __future__ import annotations

import logging
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .db import Database
    from .modules.base import Module

log = logging.getLogger("discordiabot.migrations")


class MigrationError(RuntimeError):
    pass


def snapshot(db_path: str | Path, module: str, now: datetime | None = None) -> Path | None:
    """Copie cohérente de la base (API de sauvegarde SQLite) dans ``<dossier de la base>/backups`` ; None pour ``:memory:``."""
    if str(db_path) == ":memory:":
        return None
    src_path = Path(db_path)
    dest = src_path.parent / "backups"
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / f"pre-migration-{module}-{(now or datetime.now()).strftime('%Y%m%d-%H%M%S')}.db"
    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    os.chmod(target, 0o600)
    return target


async def current_version(db: "Database", module: str) -> int:
    row = await db.fetchone("SELECT version FROM module_schema WHERE module = ?", (module,))
    return int(row["version"]) if row else 0


async def migrate(db: "Database", module: "Module") -> int:
    """Applique les étapes en attente de ``module`` ; renvoie le nombre d'étapes appliquées."""
    steps = tuple(module.migrations)
    version = await current_version(db, module.name)
    if version > len(steps):
        raise MigrationError(f"la base est en version {version} mais le module {module.name} n'en connaît que {len(steps)} : "
                             "mettez le module à jour (ou restaurez une sauvegarde)")
    if version == len(steps):
        await db.execute("INSERT OR IGNORE INTO module_schema(module, version) VALUES (?, ?)", (module.name, version))
        return 0
    backup = snapshot(db.path, module.name)
    log.warning("Module %s : %d migration(s) en attente, sauvegarde %s", module.name, len(steps) - version, backup or "(aucune)")
    assert db.conn
    applied = 0
    for index in range(version, len(steps)):
        step = steps[index]
        try:
            await db.conn.execute("BEGIN IMMEDIATE")
            if isinstance(step, str):
                for statement in _split(step):
                    await db.conn.execute(statement)
            else:
                await step(db.conn)
            await db.conn.execute(
                "INSERT INTO module_schema(module, version, applied_at) VALUES (?, ?, datetime('now')) "
                "ON CONFLICT(module) DO UPDATE SET version = excluded.version, applied_at = excluded.applied_at",
                (module.name, index + 1))
            await db.conn.commit()
        except Exception as exc:
            await db.conn.rollback()
            raise MigrationError(f"migration {index + 1} du module {module.name} échouée et annulée : {exc}") from exc
        applied += 1
    log.info("Module %s : schéma passé en version %d", module.name, len(steps))
    return applied


def _split(sql: str) -> list[str]:
    """Découpe un script SQL en instructions complètes (sqlite3.complete_statement gère les chaînes et les triggers)."""
    out, buf = [], ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            if buf.strip():
                out.append(buf.strip())
            buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out
