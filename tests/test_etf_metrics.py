from datetime import date, datetime, timedelta

import pytest

from market_monitor.indicators.etf import compute_etf_metrics
from market_monitor.store.repo import replace_rows
from market_monitor.store.schema import init_db

START = date(2026, 1, 1)


def day(i: int) -> date:
    return START + timedelta(days=i)


def seed_etf(conn) -> None:
    bar_cols = ["thscode", "trade_date", "open", "high", "low", "close", "volume", "turnover"]
    rows = []
    for i in range(25):
        d = day(i)
        vol1 = 2000.0 if i == 24 else 1000.0
        rows.append(("512001.SH", d, 1, 1, 1, 1 + 0.01 * i, vol1, 12345.0 + i))
        rows.append(("512002.SH", d, 2, 2, 2, 2 + 0.02 * i, 500.0, 999.0))
        rows.append(("512003.SH", d, 3, 3, 3, 3.0, 100.0, 111.0))
    replace_rows(conn, "etf_bars", bar_cols, rows)

    idx_rows = []
    for i in range(25):
        idx_rows.append(("881001.SH", day(i), 100, 110, 90, 100 + 1.0 * i, 1e6, 1e8))
    for i in range(10):
        idx_rows.append(("881003.SH", day(i), 50, 60, 40, 50 + 0.5 * i, 1e5, 1e7))
    replace_rows(conn, "index_bars", bar_cols, idx_rows)

    replace_rows(conn, "etf_mapping", ["etf_code", "index_code", "name"], [
        ("512001.SH", "881001.SH", "映射ETF名"),
        ("512003.SH", "881003.SH", "映射名"),
    ])
    snap_cols = ["poll_time", "thscode", "name", "last_price", "change_pct", "volume", "turnover", "raw_json"]
    replace_rows(conn, "etf_snapshots", snap_cols, [
        (datetime(2026, 1, 25, 14, 0), "512001.SH", "旧快照名", 1.2, 0.1, 1, 1, None),
        (datetime(2026, 1, 26, 14, 0), "512001.SH", "快照名", 1.24, 0.1, 1, 1, None),
    ])


def test_etf_metrics_values(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    seed_etf(conn)
    target = day(24)
    assert compute_etf_metrics(conn, target) == 3

    row = conn.execute(
        "SELECT name, index_code, close, pct_chg, ret_5d, ret_20d, rel_strength_20d, "
        "vol_multiple_5d, vol_multiple_20d, turnover FROM etf_metrics_daily WHERE thscode = '512001.SH'"
    ).fetchone()
    name, index_code, close, pct_chg, ret_5d, ret_20d, rel, vm5, vm20, turnover = row
    assert name == "快照名"
    assert index_code == "881001.SH"
    assert close == pytest.approx(1.24)
    assert pct_chg == pytest.approx(1.24 / 1.23 - 1)
    assert ret_5d == pytest.approx(1.24 / 1.19 - 1)
    assert ret_20d == pytest.approx(1.24 / 1.04 - 1)
    index_ret = 124.0 / 104.0 - 1
    assert rel == pytest.approx((1.24 / 1.04 - 1) - index_ret)
    assert vm5 == pytest.approx(2000.0 / 1200.0)
    assert vm20 == pytest.approx(2000.0 / 1050.0)
    assert turnover == pytest.approx(12345.0 + 24)

    row2 = conn.execute(
        "SELECT name, index_code, ret_20d, rel_strength_20d FROM etf_metrics_daily WHERE thscode = '512002.SH'"
    ).fetchone()
    assert row2[0] is None
    assert row2[1] is None
    assert row2[2] == pytest.approx(2.48 / 2.08 - 1)
    assert row2[3] is None

    row3 = conn.execute(
        "SELECT name, index_code, rel_strength_20d FROM etf_metrics_daily WHERE thscode = '512003.SH'"
    ).fetchone()
    assert row3[0] == "映射名"
    assert row3[1] == "881003.SH"
    assert row3[2] is None  # index has insufficient history
    conn.close()


def test_etf_metrics_idempotent(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    seed_etf(conn)
    assert compute_etf_metrics(conn, day(24)) == 3
    assert compute_etf_metrics(conn, day(24)) == 3
    assert conn.execute("SELECT COUNT(*) FROM etf_metrics_daily").fetchone()[0] == 3
    conn.close()
