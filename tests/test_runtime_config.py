from pathlib import Path

import pytest
import yaml

from market_monitor.config import ConfigError, Settings, load_settings
from market_monitor.runtime_config import (
    apply_runtime_overrides,
    load_runtime_config,
    runtime_config_path,
    save_runtime_config,
)


def write_settings(config_dir: Path, db_path: Path) -> Path:
    config_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "api": {
            "base_url": "https://example.test",
            "key_env": "TEST_API_KEY",
            "timeout_seconds": 10,
            "interval_seconds": 0.5,
            "max_retries": 2,
        },
        "storage": {
            "db_path": str(db_path),
            "strategies_dir": str(db_path.parent / "strategies"),
        },
        "timezone": "Asia/Shanghai",
    }
    (config_dir / "settings.yaml").write_text(
        yaml.safe_dump(payload, allow_unicode=True), encoding="utf-8"
    )
    return config_dir


def test_load_settings_overlays_runtime_values(tmp_path):
    cfg = write_settings(tmp_path / "cfg", tmp_path / "data" / "market.duckdb")
    db_path = tmp_path / "data" / "market.duckdb"
    save_runtime_config(
        db_path,
        {
            "hithink": {
                "api_base_url": "https://runtime.example.test",
                "api_key": "runtime-hithink-key",
            },
            "llm": {
                "provider": "deepseek",
                "base_url": "https://api.deepseek.com/v1",
                "api_key": "runtime-llm-key",
                "model": "deepseek-chat",
                "timeout_seconds": 45,
                "max_retries": 4,
            },
        },
    )
    settings = load_settings(cfg, env={})
    assert settings.api_base_url == "https://runtime.example.test"
    assert settings.api_key == "runtime-hithink-key"
    assert settings.llm_provider == "deepseek"
    assert settings.llm_base_url == "https://api.deepseek.com/v1"
    assert settings.llm_api_key == "runtime-llm-key"
    assert settings.llm_model == "deepseek-chat"
    assert settings.llm_timeout_seconds == 45.0
    assert settings.llm_max_retries == 4


def test_runtime_key_allows_missing_env_key(tmp_path):
    db_path = tmp_path / "data" / "market.duckdb"
    cfg = write_settings(tmp_path / "cfg", db_path)
    save_runtime_config(db_path, {"hithink": {"api_key": "page-key"}})
    settings = load_settings(cfg, env={})
    assert settings.api_key == "page-key"


def test_runtime_llm_overlay_preserves_env_derived_values(tmp_path):
    db_path = tmp_path / "data" / "market.duckdb"
    cfg = write_settings(tmp_path / "cfg", db_path)
    save_runtime_config(
        db_path,
        {"llm": {"provider": "openai", "model": "gpt-4o-mini"}},
    )
    settings = load_settings(
        cfg,
        env={
            "TEST_API_KEY": "env-key",
            "LLM_API_BASE": "https://env.example.test/v1",
            "LLM_API_KEY": "env-llm-key",
            "LLM_TIMEOUT_SECONDS": "12",
        },
    )
    assert settings.api_key == "env-key"
    assert settings.api_base_url == "https://example.test"
    assert settings.llm_provider == "openai"
    assert settings.llm_base_url == "https://env.example.test/v1"
    assert settings.llm_api_key == "env-llm-key"
    assert settings.llm_model == "gpt-4o-mini"
    assert settings.llm_timeout_seconds == 12.0


def test_missing_everything_raises_config_error(tmp_path):
    db_path = tmp_path / "fresh" / "market.duckdb"
    cfg = write_settings(tmp_path / "cfg", db_path)
    with pytest.raises(ConfigError):
        load_settings(cfg, env={})


def test_save_and_load_runtime_config_roundtrip(tmp_path):
    db_path = tmp_path / "data" / "market.duckdb"
    data = {
        "hithink": {
            "api_base_url": "https://fuyao.aicubes.cn",
            "api_key": "secret",
        },
        "llm": {
            "provider": "deepseek",
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "llm-secret",
            "model": "deepseek-chat",
            "timeout_seconds": 60,
            "max_retries": 2,
        },
    }
    path = save_runtime_config(db_path, data)
    assert path == db_path.parent / "runtime_config.yaml"
    assert path.exists()
    assert load_runtime_config(db_path) == data
    assert list(db_path.parent.glob(".runtime_config.*.tmp")) == []


def test_load_runtime_config_missing_and_invalid_returns_empty(tmp_path):
    db_path = tmp_path / "data" / "market.duckdb"
    assert load_runtime_config(db_path) == {}
    path = runtime_config_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("- not-a-mapping\n", encoding="utf-8")
    assert load_runtime_config(db_path) == {}
    path.write_text("hithink: [broken\n", encoding="utf-8")
    assert load_runtime_config(db_path) == {}


def test_apply_runtime_overrides_preserves_base_when_blank(tmp_path):
    base = Settings(
        api_base_url="https://base.example.test",
        api_key="base-key",
        api_key_env="TEST_API_KEY",
        db_path=tmp_path / "market.duckdb",
        strategies_dir=tmp_path / "strategies",
        timezone="Asia/Shanghai",
        request_timeout_seconds=10.0,
        request_interval_seconds=0.5,
        max_retries=2,
        llm_base_url="https://base-llm.example.test/v1",
        llm_api_key="base-llm-key",
        llm_model="base-model",
        llm_timeout_seconds=60.0,
        llm_max_retries=2,
        llm_provider="base-provider",
    )
    runtime = {
        "hithink": {"api_base_url": "  ", "api_key": ""},
        "llm": {
            "provider": "",
            "base_url": "",
            "api_key": None,
            "model": " ",
            "timeout_seconds": "",
            "max_retries": "not-a-number",
        },
    }
    result = apply_runtime_overrides(base, runtime)
    assert result == base
