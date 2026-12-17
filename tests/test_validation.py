from datetime import date

from market_monitor.store.schema import init_db
from market_monitor.validation import build_validation_report


def test_validation_report_flags_missing_data(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    report = build_validation_report(conn, date(2026, 12, 16))
    assert "instruments is empty" in report["issues"]
    assert report["tables"]["daily_bars"] == 0
    conn.close()


def test_validation_report_ok_with_core_data(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    conn.execute(
        "INSERT INTO instruments (thscode, ticker, name, exchange, board, is_st) "
        "VALUES ('600519.SH', '600519', '贵州茅台', 'SH', 'main', FALSE)"
    )
    conn.execute("INSERT INTO trade_calendar (trade_date) VALUES (?)", [date(2026, 12, 16)])
    conn.execute(
        "INSERT INTO daily_bars (thscode, trade_date, adjust, open, high, low, close, volume, turnover) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ["600519.SH", date(2026, 12, 16), "forward", 1.0, 2.0, 0.5, 1.5, 100.0, 150.0],
    )
    conn.execute(
        "INSERT INTO sector_catalog (index_code, name, index_type) VALUES ('000300.SH', '沪深300', 'industry')"
    )
    conn.execute(
        "INSERT INTO sector_constituents (index_code, thscode, effective_date) VALUES (?, ?, ?)",
        ["000300.SH", "600519.SH", date(2026, 12, 16)],
    )
    conn.execute(
        "INSERT INTO index_bars (thscode, trade_date, open, high, low, close, volume, turnover) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ["000300.SH", date(2026, 12, 16), 1.0, 2.0, 0.5, 1.5, 100.0, 150.0],
    )
    report = build_validation_report(conn, date(2026, 12, 16))
    assert report["issues"] == []
    assert report["tables"]["daily_bars"] == 1
    etf_report = build_validation_report(conn, date(2026, 12, 16), etf_expected=True)
    assert "etf_bars empty for 2026-12-16" in etf_report["issues"]
    conn.close()
