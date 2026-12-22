import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("leak_guard", Path(__file__).resolve().parents[1] / "scripts" / "check_instance_leaks.py")
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)


def test_repo_has_no_instance_data():
    assert guard.scan() == []


def test_guard_detects_real_looking_id_and_brand():
    assert guard.scan_text("channel = 987654321098765432")
    assert guard.scan_text("host = http://10.91.0.0:8790")
    assert guard.scan_text("Red" + "dington")


def test_public_rules():
    rules = ["docs/a.md", "src/", "conf*.toml", "!src/interne.py"]
    assert all(guard.is_public(p, rules) for p in ("docs/a.md", "src/x/y.py", "conf.en.toml"))
    assert not any(guard.is_public(p, rules) for p in ("docs/b.md", "src/interne.py", "conf/x.toml", "NOTES.md"))


def test_guard_accepts_public_host_only():
    assert guard.scan_text("https://" + guard.PUBLIC_HOST + "/") == []
    assert guard.scan_text("https://lol." + guard.PUBLIC_HOST.split(".", 1)[1])


def test_guard_accepts_fake_ids():
    assert guard.scan_text("GUILD = 800000000000001000 / 123456789012345678 / 111111111111111111") == []
