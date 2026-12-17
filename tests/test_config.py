from pathlib import Path

import pytest

from market_monitor.config import ConfigError, load_settings


def write_settings(tmp_path: Path) -> Path:
    (tmp_path / "settings.yaml").write_text(
        "api:\n"
        "  base_url: 'https://example.test'\n"
        "  key_env: 'TEST_API_KEY'\n"
        "  timeout_seconds: 10\n"
        "  interval_seconds: 0.5\n"
        "  max_retries: 2\n"
        "storage:\n"
        "  db_path: '/tmp/market.duckdb'\n"
        "  strategies_dir: '/tmp/strategies'\n"
        "timezone: 'Asia/Shanghai'\n",
        encoding="utf-8",
    )
    return tmp_path


def test_load_settings_from_yaml_and_env(tmp_path):
    cfg = write_settings(tmp_path)
    settings = load_settings(cfg, env={"TEST_API_KEY": "secret"})
    assert settings.api_base_url == "https://example.test"
    assert settings.api_key == "secret"
    assert settings.request_timeout_seconds == 10.0
    assert settings.request_interval_seconds == 0.5
    assert settings.max_retries == 2
    assert str(settings.db_path).endswith("market.duckdb")


def test_load_settings_missing_key_raises(tmp_path):
    cfg = write_settings(tmp_path)
    with pytest.raises(ConfigError):
        load_settings(cfg, env={})


def test_load_settings_strips_trailing_slash_from_base_url(tmp_path):
    (tmp_path / "settings.yaml").write_text(
        "api:\n"
        "  base_url: 'https://example.test/'\n"
        "  key_env: 'TEST_API_KEY'\n"
        "storage:\n"
        "  db_path: '/tmp/market.duckdb'\n"
        "  strategies_dir: '/tmp/strategies'\n",
        encoding="utf-8",
    )
    settings = load_settings(tmp_path, env={"TEST_API_KEY": "secret"})
    assert settings.api_base_url == "https://example.test"


def test_load_settings_missing_settings_file_raises(tmp_path):
    with pytest.raises(ConfigError):
        load_settings(tmp_path, env={"TEST_API_KEY": "secret"})


def test_load_settings_llm_defaults_when_missing(tmp_path):
    cfg = write_settings(tmp_path)
    settings = load_settings(cfg, env={"TEST_API_KEY": "secret"})
    assert settings.llm_base_url == ""
    assert settings.llm_api_key == ""
    assert settings.llm_model == ""
    assert settings.llm_timeout_seconds == 60.0
    assert settings.llm_max_retries == 2


def test_load_settings_reads_llm_env(tmp_path):
    cfg = write_settings(tmp_path)
    settings = load_settings(cfg, env={
        "TEST_API_KEY": "secret",
        "LLM_API_BASE": "http://127.0.0.1:3000/v1",
        "LLM_API_KEY": "llm-secret",
        "LLM_MODEL": "fake-model",
        "LLM_TIMEOUT_SECONDS": "12.5",
        "LLM_MAX_RETRIES": "4",
    })
    assert settings.llm_base_url == "http://127.0.0.1:3000/v1"
    assert settings.llm_api_key == "llm-secret"
    assert settings.llm_model == "fake-model"
    assert settings.llm_timeout_seconds == 12.5
    assert settings.llm_max_retries == 4


def test_load_settings_guards_invalid_llm_env(tmp_path):
    cfg = write_settings(tmp_path)
    settings = load_settings(cfg, env={
        "TEST_API_KEY": "secret",
        "LLM_TIMEOUT_SECONDS": "not-a-float",
        "LLM_MAX_RETRIES": "not-an-int",
    })
    assert settings.llm_timeout_seconds == 60.0
    assert settings.llm_max_retries == 2


def test_load_settings_null_api_section_raises_missing_key(tmp_path):
    (tmp_path / "settings.yaml").write_text(
        "api:\n"
        "storage:\n"
        "  db_path: '/tmp/market.duckdb'\n"
        "  strategies_dir: '/tmp/strategies'\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_settings(tmp_path, env={})
