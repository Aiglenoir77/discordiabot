"""Restauration de la base SQLite de DiscordiaBot depuis une sauvegarde de ``backup.py``.

Usage : .venv/bin/python scripts/restore.py data/backups/discordiabot-AAAAMMJJ-HHMMSS.db.gz [--db chemin.db] [--yes]

ARRÊTER LE BOT AVANT (le fichier est remplacé). La base actuelle n'est jamais écrasée : elle est renommée
``<base>.avant-restauration-<horodatage>`` et la sauvegarde est vérifiée (PRAGMA integrity_check) avant tout remplacement.
"""
from __future__ import annotations

import argparse
import gzip
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from discordiabot.config import load_settings  # noqa: E402


def restore(backup: Path, db_path: Path, now: datetime | None = None) -> Path | None:
    """Remplace ``db_path`` par la sauvegarde ; renvoie le chemin de l'ancienne base (None s'il n'y en avait pas)."""
    if not backup.is_file():
        raise FileNotFoundError(f"Sauvegarde introuvable : {backup}")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=db_path.parent) as tmp:
        staged = Path(tmp) / "restore.db"
        with gzip.open(backup, "rb") as fin, open(staged, "wb") as fout:
            shutil.copyfileobj(fin, fout)
        check = sqlite3.connect(staged)
        try:
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Sauvegarde corrompue : restauration abandonnée, base actuelle intacte")
        finally:
            check.close()
        previous: Path | None = None
        if db_path.exists():
            stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
            previous = db_path.with_name(f"{db_path.name}.avant-restauration-{stamp}")
            db_path.rename(previous)
        for suffix in ("-wal", "-shm"):  # journaux de l'ancienne base : ne doivent pas s'appliquer à la nouvelle
            leftover = db_path.with_name(db_path.name + suffix)
            if leftover.exists():
                leftover.rename(leftover.with_name(leftover.name + f".avant-restauration-{(now or datetime.now()):%Y%m%d-%H%M%S}"))
        shutil.move(str(staged), db_path)
    db_path.chmod(0o600)
    return previous


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("backup", type=Path, help="fichier .db.gz créé par backup.py")
    parser.add_argument("--db", type=Path, default=None, help="base à remplacer (défaut : celle de la configuration)")
    parser.add_argument("--yes", action="store_true", help="ne pas demander de confirmation")
    args = parser.parse_args()
    db_path = args.db or load_settings().db_path
    if not args.yes and input(f"Remplacer {db_path} par {args.backup} ? Le bot est-il arrêté ? [o/N] ").strip().lower() not in ("o", "oui", "y"):
        print("Annulé.")
        return
    previous = restore(args.backup, db_path)
    print(f"Base restaurée : {db_path}" + (f" (ancienne base conservée : {previous})" if previous else ""))


if __name__ == "__main__":
    main()
