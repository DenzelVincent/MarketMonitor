from pathlib import Path

from market_monitor.indicators.config import IndicatorConfig, load_indicator_config
from market_monitor.store.schema import init_db


NEW_TABLES = {
    "etf_mapping", "event_items", "stock_metrics_daily", "sector_metrics_daily",
    "etf_metrics_daily", "leader_pool", "market_state_daily",
}


def test_load_indicator_config_defaults_on_missing_file(tmp_path):
    cfg = load_indicator_config(tmp_path)
    assert cfg == IndicatorConfig()
    assert cfg.return_days == (1, 5, 20, 60)
    assert cfg.leaders_per_sector == 3


def test_load_indicator_config_defaults_on_empty_file(tmp_path):
    (tmp_path / "indicators.yaml").write_text("", encoding="utf-8")
    assert load_indicator_config(tmp_path) == IndicatorConfig()


def test_load_indicator_config_overrides_and_partial_defaults(tmp_path):
    (tmp_path / "indicators.yaml").write_text(
        "windows:\n"
        "  return_days: [1, 5, 20]\n"
        "  ma_days: [10, 20]\n"
        "benchmark_index: '000905.SH'\n"
        "leaders_per_sector: 5\n",
        encoding="utf-8",
    )
    cfg = load_indicator_config(tmp_path)
    assert cfg.return_days == (1, 5, 20)
    assert cfg.ma_days == (10, 20)
    assert cfg.volume_days == (5, 20)
    assert cfg.benchmark_index == "000905.SH"
    assert cfg.leaders_per_sector == 5
    assert cfg.small_index == "000852.SH"


def test_load_indicator_config_env_dir(tmp_path, monkeypatch):
    (tmp_path / "indicators.yaml").write_text("leaders_per_sector: 4\n", encoding="utf-8")
    monkeypatch.setenv("MARKET_MONITOR_CONFIG_DIR", str(tmp_path))
    assert load_indicator_config().leaders_per_sector == 4


def test_init_db_creates_indicator_tables(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    tables = {row[0] for row in conn.execute(
        "SELECT table_name FROM information_schema.tables"
    ).fetchall()}
    assert NEW_TABLES <= tables
    conn.close()
    # init_db is idempotent
    conn = init_db(tmp_path / "market.duckdb")
    conn.close()
