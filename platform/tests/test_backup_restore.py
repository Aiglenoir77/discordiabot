"""Sauvegarde puis restauration de la base (scripts/backup.py et scripts/restore.py)."""
import gzip
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import backup  # noqa: E402
import restore  # noqa: E402


def _make(path, value):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE IF NOT EXISTS t(v TEXT)")
    con.execute("DELETE FROM t")
    con.execute("INSERT INTO t VALUES (?)", (value,))
    con.commit()
    con.close()


def _read(path):
    con = sqlite3.connect(path)
    try:
        return con.execute("SELECT v FROM t").fetchone()[0]
    finally:
        con.close()


def test_aller_retour_et_ancienne_base_conservee(tmp_path):
    db = tmp_path / "discordiabot.db"
    _make(db, "avant")
    saved = backup.backup(db, tmp_path / "bk", keep=5)
    _make(db, "apres")
    previous = restore.restore(saved, db)
    assert _read(db) == "avant"
    assert previous is not None and _read(previous) == "apres"


def test_sauvegarde_corrompue_laisse_la_base_intacte(tmp_path):
    db = tmp_path / "discordiabot.db"
    _make(db, "intacte")
    bad = tmp_path / "bad.db.gz"
    with gzip.open(bad, "wb") as f:
        f.write(b"ceci n'est pas une base sqlite" * 50)
    with pytest.raises(Exception):
        restore.restore(bad, db)
    assert _read(db) == "intacte"
    assert [p.name for p in tmp_path.iterdir() if "avant-restauration" in p.name] == []


def test_restauration_sans_base_existante(tmp_path):
    src = tmp_path / "src.db"
    _make(src, "neuve")
    saved = backup.backup(src, tmp_path / "bk", keep=5)
    target = tmp_path / "new" / "discordiabot.db"
    assert restore.restore(saved, target) is None
    assert _read(target) == "neuve"


def test_sauvegarde_introuvable(tmp_path):
    with pytest.raises(FileNotFoundError):
        restore.restore(tmp_path / "absent.db.gz", tmp_path / "discordiabot.db")
