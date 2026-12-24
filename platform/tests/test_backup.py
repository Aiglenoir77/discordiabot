import gzip
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import backup as bk  # noqa: E402


def make_db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE t (x INTEGER)")
    con.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(100)])
    con.commit()
    con.close()


def test_backup_is_valid_and_restorable(tmp_path):
    db = tmp_path / "discordiabot.db"
    make_db(db)
    target = bk.backup(db, tmp_path / "backups", keep=5)
    assert target.exists() and target.name.startswith("discordiabot-")
    restored = tmp_path / "restored.db"
    restored.write_bytes(gzip.decompress(target.read_bytes()))
    con = sqlite3.connect(restored)
    assert con.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 100
    con.close()


def test_rotation_keeps_latest(tmp_path):
    db = tmp_path / "discordiabot.db"
    make_db(db)
    dest = tmp_path / "backups"
    for day in range(1, 6):
        bk.backup(db, dest, keep=3, now=datetime(2026, 12, day, 4, 0))
    names = sorted(p.name for p in dest.glob("discordiabot-*.db.gz"))
    assert names == ["discordiabot-20261203-040000.db.gz", "discordiabot-20261204-040000.db.gz", "discordiabot-20261205-040000.db.gz"]


def test_missing_db(tmp_path):
    import pytest

    with pytest.raises(FileNotFoundError):
        bk.backup(tmp_path / "absent.db", tmp_path / "b", keep=3)
