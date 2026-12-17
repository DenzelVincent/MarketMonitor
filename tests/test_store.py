from datetime import date

from market_monitor.store.repo import replace_rows
from market_monitor.store.schema import init_db


EXPECTED_TABLES = {
    "job_runs", "trade_calendar", "instruments", "daily_bars", "snapshots",
    "sector_catalog", "sector_constituents", "index_bars", "etf_snapshots", "etf_bars",
    "limit_up_pool", "limit_down_pool", "limit_break_pool", "limit_up_ladder",
    "dragon_tiger", "hot_rank", "hot_rank_history",
    "strategies", "strategy_runs", "strategy_candidates", "strategy_reports", "llm_calls",
}


def test_init_db_creates_all_tables(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    tables = {row[0] for row in conn.execute(
        "SELECT table_name FROM information_schema.tables"
    ).fetchall()}
    assert EXPECTED_TABLES <= tables
    conn.close()


def test_replace_rows_is_idempotent(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    cols = ["thscode", "trade_date", "adjust", "open", "high", "low", "close", "volume", "turnover"]
    first = ("600519.SH", date(2026, 12, 16), "forward", 1.0, 2.0, 0.5, 1.5, 100.0, 150.0)
    assert replace_rows(conn, "daily_bars", cols, [first]) == 1
    updated = ("600519.SH", date(2026, 12, 16), "forward", 1.0, 2.0, 0.5, 1.6, 100.0, 160.0)
    assert replace_rows(conn, "daily_bars", cols, [updated]) == 1
    rows = conn.execute("SELECT close, turnover FROM daily_bars").fetchall()
    assert rows == [(1.6, 160.0)]
    conn.close()
