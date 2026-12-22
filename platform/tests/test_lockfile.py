"""Le fichier de verrouillage doit épingler chaque dépendance déclarée (versions exactes testées)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _name(line: str) -> str:
    return re.split(r"[<>=!\[;\s#]", line.strip(), maxsplit=1)[0].lower().replace("_", "-")


def test_lock_epingle_les_dependances():
    declared = {_name(ln) for ln in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.lstrip().startswith(("#", "-"))}
    locked = {}
    for ln in (ROOT / "requirements.lock").read_text(encoding="utf-8").splitlines():
        if ln.strip() and not ln.startswith("#"):
            assert "==" in ln, f"ligne non épinglée : {ln}"
            locked[_name(ln)] = ln
    assert declared <= set(locked), f"absentes du verrouillage : {sorted(declared - set(locked))}"


def test_pyproject_coherent():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'requires-python = ">=3.14"' in text
    assert 'file = ["requirements.txt"]' in text
