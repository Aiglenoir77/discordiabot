"""Sauvegarde de la base SQLite de DiscordiaBot, avec rotation.

Usage : .venv/bin/python scripts/backup.py [--keep 14] [--dest data/backups]
Utilise l'API de sauvegarde de SQLite : cohérente même pendant que le bot écrit (WAL).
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

PREFIX = "discordiabot-"


def backup(db_path: Path, dest: Path, keep: int, now: datetime | None = None) -> Path:
    if not db_path.exists():
        raise FileNotFoundError(f"Base introuvable : {db_path}")
    dest.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    target = dest / f"{PREFIX}{stamp}.db.gz"

    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / "snapshot.db"
        src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        dst = sqlite3.connect(snapshot)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        check = sqlite3.connect(snapshot)
        try:
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Copie corrompue : sauvegarde abandonnée")
        finally:
            check.close()
        with open(snapshot, "rb") as fin, gzip.open(target, "wb", compresslevel=6) as fout:
            shutil.copyfileobj(fin, fout)

    target.chmod(0o600)
    rotate(dest, keep)
    return target


def rotate(dest: Path, keep: int) -> list[Path]:
    files = sorted(dest.glob(f"{PREFIX}*.db.gz"))
    removed = files[:-keep] if keep > 0 else []
    for f in removed:
        f.unlink()
    return removed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", type=int, default=14, help="nombre de sauvegardes conservées (défaut 14)")
    parser.add_argument("--dest", type=Path, default=None, help="dossier (défaut : data/backups)")
    args = parser.parse_args()
    settings = load_settings()
    dest = args.dest or settings.db_path.parent / "backups"
    target = backup(settings.db_path, dest, args.keep)
    print(f"Sauvegarde : {target} ({target.stat().st_size} octets)")


if __name__ == "__main__":
    main()
