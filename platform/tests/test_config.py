"""Tests de généralisation de la configuration (L1)."""
from __future__ import annotations

import pytest

from rbot.config import DEFAULT_BRAND_NAME, DEFAULT_SOURCE_URL, load_settings


def test_load_settings_requires_guild_id(monkeypatch, tmp_path):
    monkeypatch.setattr("rbot.config.load_dotenv", lambda *a, **kw: None)
    monkeypatch.delenv("GUILD_ID", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    with pytest.raises(ValueError, match="GUILD_ID"):
        load_settings()

    monkeypatch.setenv("GUILD_ID", "pas-un-nombre")
    with pytest.raises(ValueError, match="GUILD_ID"):
        load_settings()


def test_load_settings_defaults_and_persistent_secret_key(monkeypatch, tmp_path):
    monkeypatch.setattr("rbot.config.load_dotenv", lambda *a, **kw: None)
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
