import json
from datetime import date, datetime, timedelta

import pytest

from market_monitor.indicators.pipeline import compute_daily_indicators
from market_monitor.store.repo import replace_rows
from market_monitor.store.schema import init_db

START = date(2026, 9, 1)
TARGET = START + timedelta(days=69)


def day(i: int) -> date:
    return START + timedelta(days=i)


def seed_full_dataset(conn) -> None:
    idx_cols = ["thscode", "trade_date", "open", "high", "low", "close", "volume", "turnover"]
    idx_rows = []
    for i in range(70):
        d = day(i)
        idx_rows.extend([
            ("881101.SH", d, 0, 0, 0, 100 + 1.0 * i, 1e6, 1000.0),
            ("881201.SH", d, 0, 0, 0, 80 + 0.5 * i, 1e6, 800.0),
            ("000300.SH", d, 0, 0, 0, 200 + 2.0 * i, 1e6, 1e8),
            ("000852.SH", d, 0, 0, 0, 100 + 0.5 * i, 1e6, 1e8),
            ("399006.SZ", d, 0, 0, 0, 50 + 1.0 * i, 1e6, 1e8),
        ])
    replace_rows(conn, "index_bars", idx_cols, idx_rows)

    replace_rows(conn, "instruments",
                 ["thscode", "ticker", "name", "exchange", "board", "is_st", "listing_date"], [
                     ("600001.SH", "600001", "甲股份", "SH", "主板", False, None),
                     ("600002.SH", "600002", "乙股份", "SH", "主板", False, None),
                     ("600003.SH", "600003", "丙股份", "SH", "主板", True, None),
                     ("300001.SZ", "300001", "丁科技", "SZ", "创业板", False, None),
                 ])

    replace_rows(conn, "sector_catalog", ["index_code", "name", "index_type", "raw_json"], [
        ("881101.SH", "行业A", "industry", None),
        ("881201.SH", "概念B", "concept", None),
    ])
    replace_rows(conn, "sector_constituents", ["index_code", "thscode", "effective_date"], [
        ("881101.SH", "600001.SH", day(68)),
        ("881101.SH", "600002.SH", day(68)),
        ("881101.SH", "600003.SH", day(68)),
        ("881201.SH", "600002.SH", day(68)),
        ("881201.SH", "600003.SH", day(68)),
        ("881201.SH", "300001.SZ", day(68)),
    ])

    bar_cols = ["thscode", "trade_date", "adjust", "open", "high", "low", "close", "volume", "turnover"]
    bar_rows = []
    for i in range(70):
        d = day(i)
        vol1 = 2000.0 if i == 69 else 1000.0
        bar_rows.extend([
            ("600001.SH", d, "forward", 0, 0, 0, 10 + 0.2 * i, vol1, 100.0 + i),
            ("600002.SH", d, "forward", 0, 0, 0, 20 + 0.1 * i, 1000.0, 200.0 + i),
            ("600003.SH", d, "forward", 0, 0, 0, 30 - 0.1 * i, 500.0, 300.0 + i),
            ("300001.SZ", d, "forward", 0, 0, 0, 40 + 0.3 * i, 800.0, 50.0 + i),
        ])
    replace_rows(conn, "daily_bars", bar_cols, bar_rows)

    etf_cols = ["thscode", "trade_date", "open", "high", "low", "close", "volume", "turnover"]
    replace_rows(conn, "etf_bars", etf_cols, [
        ("512001.SH", day(i), 0, 0, 0, 1 + 0.01 * (i - 40), 1000.0, 5000.0 + i)
        for i in range(40, 70)
    ])
    replace_rows(conn, "etf_mapping", ["etf_code", "index_code", "name"], [
        ("512001.SH", "881101.SH", "行业ETF"),
    ])

    replace_rows(conn, "limit_up_pool", ["trade_date", "thscode", "continue_day_cnt"], [
        (TARGET, "600001.SH", 2),
        (TARGET, "600002.SH", 1),
    ])
    replace_rows(conn, "limit_down_pool", ["trade_date", "thscode"], [
        (TARGET, "600003.SH"),
    ])
    replace_rows(conn, "limit_break_pool", ["trade_date", "thscode"], [
        (TARGET, "300001.SZ"),
    ])
    replace_rows(conn, "limit_up_ladder",
                 ["trade_date", "thscode", "board", "seal_nextday"], [
                     (TARGET, "600001.SH", 2, True),
                     (TARGET, "600002.SH", 1, False),
                 ])
    replace_rows(conn, "dragon_tiger",
                 ["trade_date", "board_type", "thscode", "net_value", "org_net_value",
                  "hot_money_net_value", "range_days"], [
                     (TARGET, "all", "600001.SH", 100.0, 60.0, 40.0, 1),
                 ])
    stamp = datetime(TARGET.year, TARGET.month, TARGET.day, 14, 0)
    replace_rows(conn, "hot_rank",
                 ["captured_at", "source", "period", "rank", "thscode", "rank_change"], [
                     (stamp, "hot_stock", "day", 1, "600001.SH", 3),
                 ])
    replace_rows(conn, "event_items",
                 ["event_id", "trade_date", "event_time", "source", "event_type",
                  "thscode", "title", "content"], [
                     ("EV1", TARGET, stamp, "news", "flash", "600001.SH", "标题", "内容"),
                 ])
    replace_rows(conn, "trade_calendar", ["trade_date"], [(day(i),) for i in range(70)])


def test_pipeline_runs_idempotently_and_is_consistent(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    seed_full_dataset(conn)

    first = compute_daily_indicators(conn, TARGET)
    assert first == {
        "stock_metrics": 4,
        "etf_metrics": 1,
        "leader_pool": 6,
        "sector_metrics": 2,
        "market_state": 1,
    }
    assert all(value > 0 for value in first.values())

    counts_tables = ["stock_metrics_daily", "etf_metrics_daily", "leader_pool",
                     "sector_metrics_daily", "market_state_daily"]
    counts_after_first = {
        table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in counts_tables
    }

    second = compute_daily_indicators(conn, TARGET)
    assert second == first
    counts_after_second = {
        table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in counts_tables
    }
    assert counts_after_second == counts_after_first
    assert counts_after_second == {
        "stock_metrics_daily": 4,
        "etf_metrics_daily": 1,
        "leader_pool": 6,
        "sector_metrics_daily": 2,
        "market_state_daily": 1,
    }

    # cross-table consistency: market_state.up_ratio matches stock metrics
    pct_chgs = [row[0] for row in conn.execute(
        "SELECT pct_chg FROM stock_metrics_daily WHERE trade_date = ?", [TARGET]
    ).fetchall()]
    up_ratio = sum(1 for value in pct_chgs if value > 0) / len(pct_chgs)
    state = conn.execute(
        "SELECT up_ratio, sentiment_label, raw_json, total_turnover FROM market_state_daily "
        "WHERE trade_date = ?", [TARGET]
    ).fetchone()
    assert state[0] == pytest.approx(up_ratio)
    assert state[1] in {"冰点", "偏冷", "中性", "偏热", "过热"}
    raw = json.loads(state[2])
    assert raw["up_ratio"] == pytest.approx(up_ratio)
    assert state[3] == pytest.approx(100.0 + 69 + 200.0 + 69 + 300.0 + 69 + 50.0 + 69)

    # sector metrics: relative strength and capital proxies
    sector_a = conn.execute(
        "SELECT ret_20d, rel_strength_20d, up_ratio, dt_stock_count, hot_rank_count, "
        "event_count, rank_20d FROM sector_metrics_daily "
        "WHERE trade_date = ? AND sector_code = '881101.SH'", [TARGET]
    ).fetchone()
    assert sector_a[0] == pytest.approx(169.0 / 149.0 - 1)
    assert sector_a[1] == pytest.approx((169.0 / 149.0 - 1) - (338.0 / 298.0 - 1))
    assert sector_a[2] == pytest.approx(2 / 3)
    assert sector_a[3] == 1
    assert sector_a[4] == 1
    assert sector_a[5] == 1
    assert sector_a[6] == 1
    sector_b = conn.execute(
        "SELECT dt_stock_count, hot_rank_count, event_count FROM sector_metrics_daily "
        "WHERE trade_date = ? AND sector_code = '881201.SH'", [TARGET]
    ).fetchone()
    assert sector_b == (0, 0, 0)

    # ETF relative strength to mapped sector index
    etf = conn.execute(
        "SELECT index_code, rel_strength_20d FROM etf_metrics_daily WHERE trade_date = ?",
        [TARGET],
    ).fetchone()
    assert etf[0] == "881101.SH"
    assert etf[1] == pytest.approx((1.29 / 1.09 - 1) - (169.0 / 149.0 - 1))

    # leader pool: highest average turnover in sector A ranks first
    leader = conn.execute(
        "SELECT thscode FROM leader_pool WHERE trade_date = ? AND sector_code = '881101.SH' "
        "AND rank = 1", [TARGET]
    ).fetchone()
    assert leader[0] == "600003.SH"
    conn.close()
