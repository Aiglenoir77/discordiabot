"""Tests de généralisation de la configuration (L1)."""
from __future__ import annotations

import pytest

from discordiabot.config import DEFAULT_BRAND_NAME, DEFAULT_SOURCE_URL, load_settings


def test_load_settings_requires_guild_id(monkeypatch, tmp_path):
    monkeypatch.setattr("discordiabot.config.load_dotenv", lambda *a, **kw: None)
    monkeypatch.delenv("GUILD_ID", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    with pytest.raises(ValueError, match="GUILD_ID"):
        load_settings()

    monkeypatch.setenv("GUILD_ID", "pas-un-nombre")
    with pytest.raises(ValueError, match="GUILD_ID"):
        load_settings()


def test_load_settings_defaults_and_persistent_secret_key(monkeypatch, tmp_path):
    monkeypatch.setattr("discordiabot.config.load_dotenv", lambda *a, **kw: None)
    for var in ("DISCORD_TOKEN", "WEB_HOST", "WEB_PORT", "DASHBOARD_PASSWORD", "SECRET_KEY",
                "PUBLIC_URL", "BRAND_NAME", "SOURCE_URL", "DB_PATH"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GUILD_ID", "123456789012345678")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))

    s1 = load_settings()
    assert s1.guild_id == 123456789012345678
    assert s1.brand_name == DEFAULT_BRAND_NAME == "DiscordiaBot"
    assert s1.source_url == DEFAULT_SOURCE_URL
    assert s1.web_host == "127.0.0.1"
    assert s1.public_url == "http://localhost:8790"
    assert s1.dashboard_password == ""
    assert s1.password_weak is True
    assert s1.password_enabled is False
    assert (tmp_path / ".secret_key").is_file()

    # Rechargement : la même SECRET_KEY persistée est relue
    s2 = load_settings()
    assert s2.secret_key == s1.secret_key


def test_legacy_rbot_db_and_env_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr("discordiabot.config.load_dotenv", lambda *a, **kw: None)
    for var in ("DB_PATH", "DISCORDIABOT_EXTRA_MODULES", "DISCORDIABOT_ALLOWED_MODULES", "DISCORDIABOT_ALLOW_OVERRIDE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GUILD_ID", "123456789012345678")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RBOT_EXTRA_MODULES", "/tmp/a:/tmp/b")
    monkeypatch.setenv("RBOT_ALLOWED_MODULES", "hello")
    monkeypatch.setenv("RBOT_ALLOW_OVERRIDE", "1")
    legacy_db = tmp_path / "rbot.db"
    legacy_db.write_bytes(b"")

    s = load_settings()
    assert s.db_path == legacy_db
    assert s.extra_modules == ("/tmp/a", "/tmp/b")
    assert s.allowed_modules == frozenset({"hello"})
    assert s.allow_override is True

    new_db = tmp_path / "discordiabot.db"
    new_db.write_bytes(b"")
    assert load_settings().db_path == new_db


def test_matomo_settings_validation(monkeypatch, tmp_path):
    monkeypatch.setattr("discordiabot.config.load_dotenv", lambda *a, **kw: None)
    monkeypatch.setenv("GUILD_ID", "123456789012345678")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    for var in ("MATOMO_URL", "MATOMO_SITE_ID", "MATOMO_COOKIES", "MATOMO_TRACK_DASHBOARD"):
        monkeypatch.delenv(var, raising=False)

    base = load_settings()
    assert base.matomo_enabled is False
    assert base.matomo_origin == ""
    assert base.matomo_cookies is False
    assert base.matomo_track_dashboard is False

    monkeypatch.setenv("MATOMO_URL", "https://matomo.example.org/analytics/")
    monkeypatch.setenv("MATOMO_SITE_ID", "3")
    s = load_settings()
    assert s.matomo_enabled is True
    assert s.matomo_url == "https://matomo.example.org/analytics"
    assert s.matomo_origin == "https://matomo.example.org"
    assert s.matomo_site_id == 3

    for bad_url in ("javascript:alert(1)", "https://user:pass@matomo.example.org", "https://bad host;"):
        monkeypatch.setenv("MATOMO_URL", bad_url)
        assert load_settings().matomo_enabled is False

    monkeypatch.setenv("MATOMO_URL", "https://matomo.example.org")
    for bad_id in ("0", "-1", "abc", ""):
        monkeypatch.setenv("MATOMO_SITE_ID", bad_id)
        assert load_settings().matomo_enabled is False
