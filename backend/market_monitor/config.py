from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml

from market_monitor.runtime_config import apply_runtime_overrides, load_runtime_config


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    api_base_url: str
    api_key: str
    api_key_env: str
    db_path: Path
    strategies_dir: Path
    timezone: str
    request_timeout_seconds: float
    request_interval_seconds: float
    max_retries: int
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2
    llm_provider: str = ""


def _env_float(env_map: Mapping[str, str], key: str, default: float) -> float:
    raw = env_map.get(key)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def _env_int(env_map: Mapping[str, str], key: str, default: int) -> int:
    raw = env_map.get(key)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def load_settings(
    config_dir: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Settings:
    if config_dir is None:
        config_dir = Path(os.environ.get("MARKET_MONITOR_CONFIG_DIR", "config"))
    env_map = os.environ if env is None else env
    settings_file = Path(config_dir) / "settings.yaml"
    try:
        text = settings_file.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read settings file: {settings_file}") from exc
    try:
        raw = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in settings file: {settings_file}") from exc
    if not isinstance(raw, Mapping):
        raise ConfigError(f"settings file root must be a mapping: {settings_file}")
    api = raw.get("api") or {}
    storage = raw.get("storage") or {}
    if not isinstance(api, Mapping):
        raise ConfigError(f"settings 'api' section must be a mapping: {settings_file}")
    if not isinstance(storage, Mapping):
        raise ConfigError(f"settings 'storage' section must be a mapping: {settings_file}")
    key_env = str(api.get("key_env", "HITHINK_FINANCE_API_KEY"))
    api_key = str(env_map.get(key_env, "")).strip()
    settings = Settings(
        api_base_url=str(api.get("base_url", "https://fuyao.aicubes.cn")).rstrip("/"),
        api_key=api_key,
        api_key_env=key_env,
        db_path=Path(storage.get("db_path", "/data/market.duckdb")),
        strategies_dir=Path(storage.get("strategies_dir", "/data/strategies")),
        timezone=str(raw.get("timezone", "Asia/Shanghai")),
        request_timeout_seconds=float(api.get("timeout_seconds", 20)),
        request_interval_seconds=float(api.get("interval_seconds", 0.2)),
        max_retries=int(api.get("max_retries", 3)),
        llm_base_url=str(env_map.get("LLM_API_BASE", "")).strip(),
        llm_api_key=str(env_map.get("LLM_API_KEY", "")).strip(),
        llm_model=str(env_map.get("LLM_MODEL", "")).strip(),
        llm_timeout_seconds=_env_float(env_map, "LLM_TIMEOUT_SECONDS", 60.0),
        llm_max_retries=_env_int(env_map, "LLM_MAX_RETRIES", 2),
        llm_provider=str(env_map.get("LLM_PROVIDER", "")).strip(),
    )
    runtime = load_runtime_config(settings.db_path)
    settings = apply_runtime_overrides(settings, runtime)
    if not settings.api_key:
        raise ConfigError(f"missing API key environment variable: {key_env}")
    return settings
