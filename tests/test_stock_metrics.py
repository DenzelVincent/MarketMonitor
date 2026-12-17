from datetime import date, timedelta

import pytest

from market_monitor.indicators.stocks import compute_stock_metrics
from market_monitor.store.repo import replace_rows
from market_monitor.store.schema import init_db

START = date(2026, 1, 1)


def day(i: int) -> date:
    return START + timedelta(days=i)


def seed_stocks(conn) -> None:
    cols = ["thscode", "trade_date", "adjust", "open", "high", "low", "close", "volume", "turnover"]
    rows = []
    for i in range(70):
        d = day(i)
        rows.append(("600001.SH", d, "forward", 10, 10, 10, 10 + 0.5 * i, 1000.0, 5000.0))
        vol = 2000.0 if i == 69 else 1000.0
        rows.append(("600002.SH", d, "forward", 20, 20, 20, 20 + 0.2 * i, vol, 8000.0))
    for i in range(60, 70):
        rows.append(("300001.SZ", day(i), "forward", 5, 5, 5, 5 + 0.1 * (i - 60), 500.0, 2000.0))
    # non-forward rows must be ignored
    rows.append(("600001.SH", day(69), "none", 0, 0, 0, 999.0, 1.0, 1.0))
    replace_rows(conn, "daily_bars", cols, rows)
    inst_cols = ["thscode", "ticker", "name", "exchange", "board", "is_st", "listing_date"]
    replace_rows(conn, "instruments", inst_cols, [
        ("600001.SH", "600001", "甲股份", "SH", "主板", False, None),
        ("600002.SH", "600002", "乙科技", "SH", "主板", True, None),
    ])


def fetch(conn, thscode):
    row = conn.execute(
        "SELECT trade_date, thscode, name, close, pct_chg, ret_5d, ret_20d, ret_60d, "
        "ma20, ma60, above_ma20, above_ma60, avg_turnover_20d, vol_multiple_5d, "
        "vol_multiple_20d, is_st, board FROM stock_metrics_daily WHERE thscode = ?",
        [thscode],
    ).fetchone()
    keys = ["trade_date", "thscode", "name", "close", "pct_chg", "ret_5d", "ret_20d",
            "ret_60d", "ma20", "ma60", "above_ma20", "above_ma60", "avg_turnover_20d",
            "vol_multiple_5d", "vol_multiple_20d", "is_st", "board"]
    return dict(zip(keys, row))


def test_stock_metrics_values(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    seed_stocks(conn)
    target = day(69)
    assert compute_stock_metrics(conn, target) == 3

    a = fetch(conn, "600001.SH")
    assert a["trade_date"] == target
    assert a["name"] == "甲股份"
    assert a["board"] == "主板"
    assert a["is_st"] is False
    assert a["close"] == pytest.approx(44.5)
    assert a["pct_chg"] == pytest.approx(44.5 / 44.0 - 1)
    assert a["ret_5d"] == pytest.approx(44.5 / 42.0 - 1)
    assert a["ret_20d"] == pytest.approx(44.5 / 34.5 - 1)
    assert a["ret_60d"] == pytest.approx(44.5 / 14.5 - 1)
    assert a["ma20"] == pytest.approx(39.75)
    assert a["ma60"] == pytest.approx(29.75)
    assert a["above_ma20"] is True
    assert a["above_ma60"] is True
    assert a["avg_turnover_20d"] == pytest.approx(5000.0)
    assert a["vol_multiple_5d"] == pytest.approx(1.0)
    assert a["vol_multiple_20d"] == pytest.approx(1.0)

    b = fetch(conn, "600002.SH")
    assert b["is_st"] is True
    assert b["vol_multiple_5d"] == pytest.approx(2000.0 / 1200.0)
    assert b["vol_multiple_20d"] == pytest.approx(2000.0 / 1050.0)

    c = fetch(conn, "300001.SZ")
    assert c["name"] is None
    assert c["board"] is None
    assert c["is_st"] is False
    assert c["ret_5d"] == pytest.approx(5.9 / 5.4 - 1)
    assert c["ret_20d"] is None
    assert c["ret_60d"] is None
    assert c["ma20"] is None
    assert c["ma60"] is None
    assert c["above_ma20"] is None
    assert c["above_ma60"] is None
    assert c["avg_turnover_20d"] is None
    assert c["vol_multiple_5d"] == pytest.approx(1.0)
    conn.close()


def test_stock_metrics_idempotent(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    seed_stocks(conn)
    target = day(69)
    assert compute_stock_metrics(conn, target) == 3
    assert compute_stock_metrics(conn, target) == 3
    count = conn.execute("SELECT COUNT(*) FROM stock_metrics_daily").fetchone()[0]
    assert count == 3
    conn.close()


def test_stock_metrics_short_history_only_metrics_for_bars_present(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    seed_stocks(conn)
    # day 62: stock C has 3 bars so ret_5d unavailable
    assert compute_stock_metrics(conn, day(62)) == 3
    c = fetch(conn, "300001.SZ")
    assert c["ret_5d"] is None
    assert c["pct_chg"] == pytest.approx(5.2 / 5.1 - 1)
    conn.close()
