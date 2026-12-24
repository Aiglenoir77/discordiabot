import json

from discordiabot import instance


def _fresh(monkeypatch, tmp_path, content=None):
    path = tmp_path / "instance.json"
    if content is not None:
        path.write_text(json.dumps(content), encoding="utf-8")
    monkeypatch.setenv("INSTANCE_FILE", str(path))
    instance._data.cache_clear()


def test_absent_file_gives_empty_values(monkeypatch, tmp_path):
    _fresh(monkeypatch, tmp_path)
    assert instance.instance_id("X") == ""
    assert instance.instance_ids("X") == []


def test_reads_file_and_validates_ids(monkeypatch, tmp_path):
    _fresh(monkeypatch, tmp_path, {"A": "123", "B": "abc", "L": ["1", "x", 2]})
    assert instance.instance_id("A") == "123"
    assert instance.instance_id("B") == ""
    assert instance.instance_ids("L") == ["1", "2"]


def test_env_overrides_file(monkeypatch, tmp_path):
    _fresh(monkeypatch, tmp_path, {"A": "1", "L": ["1"]})
    monkeypatch.setenv("INSTANCE_A", "42")
    monkeypatch.setenv("INSTANCE_L", "5, 6")
    assert instance.instance_id("A") == "42"
    assert instance.instance_ids("L") == ["5", "6"]
