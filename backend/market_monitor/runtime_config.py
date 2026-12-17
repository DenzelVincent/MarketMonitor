from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

if TYPE_CHECKING:  # pragma: no cover - typing only
    from market_monitor.config import Settings

RUNTIME_CONFIG_FILENAME = "runtime_config.yaml"


def runtime_config_path(db_path: Path | str) -> Path:
    return Path(db_path).parent / RUNTIME_CONFIG_FILENAME


def _section(runtime: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(runtime, Mapping):
        return {}
    section = runtime.get(name)
    if not isinstance(section, Mapping):
        return {}
    return section


def _clean_text(section: Mapping[str, Any], key: str) -> str:
    value = section.get(key)
    if value is None:
        return ""
    return str(value).strip()


def load_runtime_config(db_path: Path | str) -> dict[str, Any]:
    path = runtime_config_path(db_path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        raw = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return {}
    if not isinstance(raw, Mapping):
        return {}
    return {str(key): value for key, value in raw.items()}


def save_runtime_config(db_path: Path | str, data: Mapping[str, Any]) -> Path:
    path = runtime_config_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(dict(data), allow_unicode=True, sort_keys=False)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".runtime_config.", suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name == "posix":
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
        os.replace(tmp_path, path)
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise
    if os.name == "posix":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return path


def _parse_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        if isinstance(value, float):
            if not value.is_integer():
                return None
            return int(value)
        return int(str(value).strip()) if not isinstance(value, int) else value
    except (TypeError, ValueError):
        return None


def apply_runtime_overrides(settings: Settings, runtime: Any) -> Settings:
    if not isinstance(runtime, Mapping):
        return settings
    updates: dict[str, Any] = {}

    hithink = _section(runtime, "hithink")
    api_base_url = _clean_text(hithink, "api_base_url")
    if api_base_url:
        updates["api_base_url"] = api_base_url
    api_key = _clean_text(hithink, "api_key")
    if api_key:
        updates["api_key"] = api_key

    llm = _section(runtime, "llm")
    provider = _clean_text(llm, "provider")
    if provider:
        updates["llm_provider"] = provider
    base_url = _clean_text(llm, "base_url")
    if base_url:
        updates["llm_base_url"] = base_url
    llm_api_key = _clean_text(llm, "api_key")
    if llm_api_key:
        updates["llm_api_key"] = llm_api_key
    model = _clean_text(llm, "model")
    if model:
        updates["llm_model"] = model
    timeout = _parse_float(llm.get("timeout_seconds"))
    if timeout is not None:
        updates["llm_timeout_seconds"] = timeout
    retries = _parse_int(llm.get("max_retries"))
    if retries is not None:
        updates["llm_max_retries"] = retries

    if not updates:
        return settings
    return replace(settings, **updates)
