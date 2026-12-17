from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class IndicatorConfig:
    return_days: tuple[int, ...] = (1, 5, 20, 60)
    ma_days: tuple[int, ...] = (20, 60)
    volume_days: tuple[int, ...] = (5, 20)
    benchmark_index: str = "000300.SH"
    broad_indices: tuple[str, ...] = ("000001.SH", "000300.SH", "000905.SH", "000852.SH", "399006.SZ")
    small_index: str = "000852.SH"
    large_index: str = "000300.SH"
    growth_index: str = "399006.SZ"
    value_index: str = "000300.SH"
    leaders_per_sector: int = 3


def _as_int_tuple(value: object, default: tuple[int, ...]) -> tuple[int, ...]:
    if not isinstance(value, (list, tuple)) or not value:
        return default
    parsed: list[int] = []
    for item in value:
        if item is None or isinstance(item, bool):
            continue
        try:
            parsed.append(int(item))
        except (TypeError, ValueError):
            continue
    return tuple(parsed) if parsed else default


def _as_int(value: object, default: int) -> int:
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_str(value: object, default: str) -> str:
    if value is None:
        return default
    return str(value)


def _as_str_tuple(value: object, default: tuple[str, ...]) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)) or not value:
        return default
    items = tuple(str(item) for item in value if item is not None)
    return items if items else default


def load_indicator_config(config_dir: Path | None = None) -> IndicatorConfig:
    """Read config_dir/indicators.yaml; missing file or fields fall back to defaults."""
    defaults = IndicatorConfig()
    if config_dir is None:
        config_dir = Path(os.environ.get("MARKET_MONITOR_CONFIG_DIR", "config"))
    path = Path(config_dir) / "indicators.yaml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return defaults
    if not isinstance(raw, Mapping):
        return defaults
    windows = raw.get("windows") or {}
    if not isinstance(windows, Mapping):
        windows = {}
    return IndicatorConfig(
        return_days=_as_int_tuple(windows.get("return_days"), defaults.return_days),
        ma_days=_as_int_tuple(windows.get("ma_days"), defaults.ma_days),
        volume_days=_as_int_tuple(windows.get("volume_days"), defaults.volume_days),
        benchmark_index=_as_str(raw.get("benchmark_index"), defaults.benchmark_index),
        broad_indices=_as_str_tuple(raw.get("broad_indices"), defaults.broad_indices),
        small_index=_as_str(raw.get("small_index"), defaults.small_index),
        large_index=_as_str(raw.get("large_index"), defaults.large_index),
        growth_index=_as_str(raw.get("growth_index"), defaults.growth_index),
        value_index=_as_str(raw.get("value_index"), defaults.value_index),
        leaders_per_sector=_as_int(raw.get("leaders_per_sector"), defaults.leaders_per_sector),
    )
