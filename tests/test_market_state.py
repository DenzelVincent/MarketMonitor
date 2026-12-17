import json
import math
import statistics
from datetime import date, timedelta

import pytest

from market_monitor.indicators.config import IndicatorConfig
from market_monitor.indicators.market import compute_market_state
from market_monitor.store.repo import replace_rows
from market_monitor.store.schema import init_db

START = date(2026, 10, 1)


def day(i: int) -> date:
    return START + timedelta(days=i)


def seed_market(conn) -> None:
    target = day(64)
    idx_cols = ["thscode", "trade_date", "open", "high", "low", "close", "volume", "turnover"]
    idx_rows = []
    for i in range(65):
        d = day(i)
        idx_rows.append(("000300.SH", d, 0, 0, 0, 200 + 2.0 * i, 1e6, 1e8))
        idx_rows.append(("000852.SH", d, 0, 0, 0, 100 + 0.5 * i, 1e6, 1e8))
        idx_rows.append(("399006.SZ", d, 0, 0, 0, 50 + 1.0 * i, 1e6, 1e8))
    replace_rows(conn, "index_bars", idx_cols, idx_rows)

    replace_rows(conn, "stock_metrics_daily", ["trade_date", "thscode", "pct_chg"], [
        (target, "600001.SH", 0.10),
        (target, "600002.SH", 0.05),
        (target, "600003.SH", 0.00),
        (target, "600004.SH", -0.03),
        (target, "600005.SH", -0.10),
        (target, "600006.SH", None),
    ])

    replace_rows(conn, "limit_up_pool", ["trade_date", "thscode", "continue_day_cnt"], [
        (target, "600001.SH", 2),
        (target, "600002.SH", 1),
        (target, "600003.SH", 3),
        (day(63), "600004.SH", 5),
    ])
    replace_rows(conn, "limit_down_pool", ["trade_date", "thscode"], [
        (target, "600004.SH"),
        (day(63), "600005.SH"),
    ])
    replace_rows(conn, "limit_break_pool", ["trade_date", "thscode"], [
        (target, "600005.SH"),
    ])
    replace_rows(conn, "limit_up_ladder",
                 ["trade_date", "thscode", "board", "seal_nextday"], [
                     (target, "600001.SH", 2, True),
                     (target, "600002.SH", 1, False),
                     (target, "600003.SH", 3, None),
                     (day(63), "600004.SH", 1, True),
                 ])

    bar_cols = ["thscode", "trade_date", "adjust", "open", "high", "low", "close", "volume", "turnover"]
    bar_rows = []
    for d, total in [(day(61), 6000.0), (day(62), 4000.0), (day(63), 3000.0), (target, 5000.0)]:
        bar_rows.append(("600001.SH", d, "forward", 1, 1, 1, 1, 1, total))
    # non-forward rows must not affect turnover
    bar_rows.append(("600001.SH", target, "none", 1, 1, 1, 1, 1, 99999.0))
    replace_rows(conn, "daily_bars", bar_cols, bar_rows)


def fetch(conn, trade_date):
    row = conn.execute("SELECT * FROM market_state_daily WHERE trade_date = ?", [trade_date]).fetchone()
    keys = [desc[0] for desc in conn.execute(
        "SELECT * FROM market_state_daily LIMIT 0").description]
    return dict(zip(keys, row))


def test_market_state_values(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    seed_market(conn)
    target = day(64)
    assert compute_market_state(conn, target) == 1

    state = fetch(conn, target)
    assert state["style_label"] == "多头"
    assert state["hs300_above_ma20"] is True
    assert state["hs300_above_ma60"] is True
    closes = [200 + 2.0 * i for i in range(65)]
    returns = [closes[i] / closes[i - 1] - 1 for i in range(1, 65)]
    assert state["hs300_vol_20d"] == pytest.approx(
        statistics.pstdev(returns[-20:]) * math.sqrt(252)
    )
    assert state["small_large_ratio_20d"] == pytest.approx((132.0 / 122.0 - 1) - (328.0 / 288.0 - 1))
    assert state["growth_value_ratio_20d"] == pytest.approx((114.0 / 94.0 - 1) - (328.0 / 288.0 - 1))
    assert state["total_turnover"] == pytest.approx(5000.0)
    assert state["turnover_percentile_60d"] == pytest.approx(0.75)
    assert state["limit_up_count"] == 3
    assert state["limit_down_count"] == 1
    assert state["limit_break_count"] == 1
    assert state["seal_rate"] == pytest.approx(0.75)
    assert state["max_board_height"] == 3
    assert state["promotion_rate"] == pytest.approx(0.5)
    assert state["up_ratio"] == pytest.approx(0.4)
    assert state["median_pct_chg"] == pytest.approx(0.0)
    assert state["sentiment_score"] == pytest.approx(60.0)
    assert state["sentiment_label"] == "中性"
    raw = json.loads(state["raw_json"])
    assert raw["up_ratio"] == pytest.approx(0.4)
    assert raw["seal_rate"] == pytest.approx(0.75)
    assert raw["limit_up_count"] == 3
    assert raw["limit_down_count"] == 1
    conn.close()


def test_market_state_idempotent(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    seed_market(conn)
    assert compute_market_state(conn, day(64)) == 1
    assert compute_market_state(conn, day(64)) == 1
    assert conn.execute("SELECT COUNT(*) FROM market_state_daily").fetchone()[0] == 1
    conn.close()


def test_market_state_short_history_and_missing_data(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    idx_cols = ["thscode", "trade_date", "open", "high", "low", "close", "volume", "turnover"]
    replace_rows(conn, "index_bars", idx_cols, [
        ("000300.SH", day(i), 0, 0, 0, 200 + 2.0 * i, 1e6, 1e8) for i in range(25)
    ])
    target = day(24)
    assert compute_market_state(conn, target) == 1
    state = fetch(conn, target)
    assert state["style_label"] is None
    assert state["hs300_above_ma20"] is True
    assert state["hs300_above_ma60"] is None
    assert state["hs300_vol_20d"] is not None
    assert state["small_large_ratio_20d"] is None
    assert state["growth_value_ratio_20d"] is None
    assert state["total_turnover"] is None
    assert state["turnover_percentile_60d"] is None
    assert state["limit_up_count"] == 0
    assert state["limit_down_count"] == 0
    assert state["limit_break_count"] == 0
    assert state["seal_rate"] is None
    assert state["max_board_height"] is None
    assert state["promotion_rate"] is None
    assert state["up_ratio"] is None
    assert state["median_pct_chg"] is None
    assert state["sentiment_score"] == pytest.approx(50.0)
    assert state["sentiment_label"] == "中性"
    conn.close()


def test_market_state_style_labels_empty_and_range(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    idx_cols = ["thscode", "trade_date", "open", "high", "low", "close", "volume", "turnover"]
    rows = []
    for i in range(65):
        d = day(i)
        rows.append(("000001.SH", d, 0, 0, 0, 400 - 2.0 * i, 1e6, 1e8))  # bearish
        close = 400 - 2.0 * i if i <= 59 else 282 + 6.0 * (i - 59)
        rows.append(("000002.SH", d, 0, 0, 0, close, 1e6, 1e8))  # above ma20, below ma60
    replace_rows(conn, "index_bars", idx_cols, rows)
    target = day(64)
    assert compute_market_state(conn, target, IndicatorConfig(benchmark_index="000001.SH")) == 1
    assert fetch(conn, target)["style_label"] == "空头"
    assert compute_market_state(conn, target, IndicatorConfig(benchmark_index="000002.SH")) == 1
    state = fetch(conn, target)
    assert state["style_label"] == "震荡"
    assert state["hs300_above_ma20"] is True
    assert state["hs300_above_ma60"] is False
    conn.close()


def test_market_state_empty_database_returns_zero_without_row(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    assert compute_market_state(conn, day(64)) == 0
    assert conn.execute("SELECT COUNT(*) FROM market_state_daily").fetchone()[0] == 0
    conn.close()
