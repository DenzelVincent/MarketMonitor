from datetime import date, timedelta

import pytest

from market_monitor.store.repo import replace_rows
from market_monitor.store.schema import init_db
from market_monitor.tracking.backfill import backfill_returns

START = date(2026, 12, 1)
DAYS = [START + timedelta(days=i) for i in range(10)]

BAR_COLUMNS = ["thscode", "trade_date", "open", "high", "low", "close", "volume", "turnover"]
DAILY_COLUMNS = ["thscode", "trade_date", "adjust", "open", "high", "low", "close", "volume", "turnover"]
CANDIDATE_COLUMNS = [
    "candidate_id", "strategy_id", "run_id", "strategy_version", "trade_date",
    "target_type", "code", "name", "grade", "reason", "evidence_json",
]
INSTRUMENT_COLUMNS = ["thscode", "ticker", "name", "exchange", "board", "is_st", "listing_date"]


def make_conn(tmp_path, days=DAYS):
    conn = init_db(tmp_path / "market.duckdb")
    replace_rows(conn, "trade_calendar", ["trade_date"], [(d,) for d in days])
    return conn


def add_candidate(conn, candidate_id, target_type, code, grade="候选",
                  trade_date=DAYS[0], strategy_id="stg_a", version=1):
    replace_rows(conn, "strategy_candidates", CANDIDATE_COLUMNS, [
        (candidate_id, strategy_id, "run_1", version, trade_date, target_type,
         code, code, grade, "理由", "[]"),
    ])


def add_instrument(conn, code, board="main", is_st=False):
    replace_rows(conn, "instruments", INSTRUMENT_COLUMNS, [
        (code, code.split(".")[0], code, "SH", board, is_st, None),
    ])


def add_stock_bar(conn, code, day, open_, high, low, close, adjust="forward"):
    replace_rows(conn, "daily_bars", DAILY_COLUMNS, [
        (code, day, adjust, open_, high, low, close, 1.0, 1.0),
    ])


def add_bar(conn, table, code, day, open_, high, low, close):
    replace_rows(conn, table, BAR_COLUMNS, [
        (code, day, open_, high, low, close, 1.0, 1.0),
    ])


def returns_by_key(conn):
    cur = conn.execute(
        "SELECT candidate_id, horizon_days, strategy_id, strategy_version, trade_date, "
        "target_type, code, grade, filled, unfilled_reason, entry_date, entry_price, "
        "exit_date, exit_price, return_pct, benchmark_code, benchmark_return_pct, "
        "excess_return_pct FROM strategy_returns"
    )
    columns = [d[0] for d in cur.description]
    return {(row[0], row[1]): dict(zip(columns, row)) for row in cur.fetchall()}


def test_strategy_returns_table_exists(tmp_path):
    conn = make_conn(tmp_path)
    tables = {row[0] for row in conn.execute(
        "SELECT table_name FROM information_schema.tables"
    ).fetchall()}
    assert "strategy_returns" in tables
    conn.close()


def test_backfill_main_stock_returns_and_benchmark(tmp_path):
    conn = make_conn(tmp_path)
    add_instrument(conn, "600001.SH", board="main", is_st=False)
    add_candidate(conn, "c1", "stock", "600001.SH", grade="关注")
    add_stock_bar(conn, "600001.SH", DAYS[0], 10.0, 10.2, 9.9, 10.0)
    add_stock_bar(conn, "600001.SH", DAYS[1], 11.0, 11.5, 10.8, 11.2)
    add_stock_bar(conn, "600001.SH", DAYS[1], 99.0, 99.0, 99.0, 99.0, adjust="backward")
    add_stock_bar(conn, "600001.SH", DAYS[3], 11.3, 12.2, 11.2, 12.1)
    add_stock_bar(conn, "600001.SH", DAYS[5], 12.2, 12.8, 12.1, 12.65)

    add_bar(conn, "index_bars", "000300.SH", DAYS[1], 4000.0, 4030.0, 3990.0, 4010.0)
    add_bar(conn, "index_bars", "000300.SH", DAYS[3], 4050.0, 4110.0, 4040.0, 4100.0)
    add_bar(conn, "index_bars", "000300.SH", DAYS[5], 4150.0, 4210.0, 4140.0, 4200.0)

    assert backfill_returns(conn, horizons=(1, 3, 5)) == 3
    result = returns_by_key(conn)
    assert set(result) == {("c1", 1), ("c1", 3), ("c1", 5)}

    h1 = result[("c1", 1)]
    assert h1["filled"] is True
    assert h1["unfilled_reason"] is None
    assert h1["strategy_id"] == "stg_a"
    assert h1["strategy_version"] == 1
    assert h1["target_type"] == "stock"
    assert h1["grade"] == "关注"
    assert h1["entry_date"] == DAYS[1]
    assert h1["exit_date"] == DAYS[1]
    assert h1["entry_price"] == pytest.approx(11.0)
    assert h1["exit_price"] == pytest.approx(11.2)
    assert h1["return_pct"] == pytest.approx(11.2 / 11.0 - 1)
    assert h1["benchmark_code"] == "000300.SH"
    assert h1["benchmark_return_pct"] == pytest.approx(4010.0 / 4000.0 - 1)
    assert h1["excess_return_pct"] == pytest.approx(
        (11.2 / 11.0 - 1) - (4010.0 / 4000.0 - 1)
    )

    h3 = result[("c1", 3)]
    assert h3["entry_date"] == DAYS[1]
    assert h3["exit_date"] == DAYS[3]
    assert h3["entry_price"] == pytest.approx(11.0)
    assert h3["exit_price"] == pytest.approx(12.1)
    assert h3["return_pct"] == pytest.approx(0.1)
    assert h3["benchmark_return_pct"] == pytest.approx(0.025)
    assert h3["excess_return_pct"] == pytest.approx(0.075)

    h5 = result[("c1", 5)]
    assert h5["exit_date"] == DAYS[5]
    assert h5["exit_price"] == pytest.approx(12.65)
    assert h5["return_pct"] == pytest.approx(0.15)
    assert h5["benchmark_return_pct"] == pytest.approx(0.05)
    assert h5["excess_return_pct"] == pytest.approx(0.10)
    conn.close()


def test_backfill_unfilled_limit_up_and_suspended(tmp_path):
    conn = make_conn(tmp_path)
    add_instrument(conn, "300001.SH", board="chinext", is_st=False)
    add_candidate(conn, "c_chinext", "stock", "300001.SH")
    add_stock_bar(conn, "300001.SH", DAYS[0], 10.0, 10.1, 9.9, 10.0)
    add_stock_bar(conn, "300001.SH", DAYS[1], 12.0, 12.0, 12.0, 12.0)
    add_stock_bar(conn, "300001.SH", DAYS[3], 12.2, 12.6, 12.1, 12.5)
    add_stock_bar(conn, "300001.SH", DAYS[5], 12.8, 13.2, 12.7, 13.0)

    add_instrument(conn, "600002.SH", board="main", is_st=True)
    add_candidate(conn, "c_st", "stock", "600002.SH")
    add_stock_bar(conn, "600002.SH", DAYS[0], 10.0, 10.1, 9.9, 10.0)
    add_stock_bar(conn, "600002.SH", DAYS[1], 10.5, 10.5, 10.5, 10.5)
    add_stock_bar(conn, "600002.SH", DAYS[3], 10.6, 10.9, 10.5, 10.8)
    add_stock_bar(conn, "600002.SH", DAYS[5], 10.9, 11.1, 10.8, 11.0)

    add_instrument(conn, "600003.SH", board="main", is_st=False)
    add_candidate(conn, "c_suspended", "stock", "600003.SH")
    add_stock_bar(conn, "600003.SH", DAYS[0], 8.0, 8.1, 7.9, 8.0)

    assert backfill_returns(conn, horizons=(1, 3, 5)) == 9
    result = returns_by_key(conn)
    expected = {
        "c_chinext": "limit_up_unfillable",
        "c_st": "limit_up_unfillable",
        "c_suspended": "suspended",
    }
    for candidate_id, reason in expected.items():
        for horizon in (1, 3, 5):
            row = result[(candidate_id, horizon)]
            assert row["filled"] is False
            assert row["unfilled_reason"] == reason
            assert row["entry_date"] == DAYS[1]
            assert row["exit_date"] == DAYS[horizon]
            assert row["return_pct"] is None
            assert row["benchmark_return_pct"] is None
            assert row["excess_return_pct"] is None
    assert result[("c_chinext", 1)]["benchmark_code"] == "399006.SZ"
    assert result[("c_st", 1)]["benchmark_code"] == "000300.SH"
    conn.close()


def test_backfill_etf_mapping_and_index_benchmark(tmp_path):
    conn = make_conn(tmp_path)
    replace_rows(conn, "etf_mapping", ["etf_code", "index_code", "name"], [
        ("512001.SH", "881101.SH", "行业ETF"),
    ])
    add_candidate(conn, "c_etf", "etf", "512001.SH")
    add_bar(conn, "etf_bars", "512001.SH", DAYS[1], 2.0, 2.1, 1.98, 2.1)
    add_bar(conn, "etf_bars", "512001.SH", DAYS[3], 2.15, 2.25, 2.1, 2.2)
    add_bar(conn, "etf_bars", "512001.SH", DAYS[5], 2.3, 2.45, 2.25, 2.4)
    add_bar(conn, "index_bars", "881101.SH", DAYS[1], 1000.0, 1015.0, 995.0, 1010.0)
    add_bar(conn, "index_bars", "881101.SH", DAYS[3], 1030.0, 1055.0, 1025.0, 1050.0)
    add_bar(conn, "index_bars", "881101.SH", DAYS[5], 1060.0, 1105.0, 1055.0, 1100.0)

    add_candidate(conn, "c_etf_unmapped", "etf", "512002.SH")
    add_bar(conn, "etf_bars", "512002.SH", DAYS[1], None, None, None, 1.0)
    add_bar(conn, "etf_bars", "512002.SH", DAYS[3], None, None, None, 1.05)
    add_bar(conn, "etf_bars", "512002.SH", DAYS[5], None, None, None, 1.1)

    add_bar(conn, "index_bars", "000300.SH", DAYS[1], 4000.0, 4030.0, 3990.0, 4010.0)
    add_bar(conn, "index_bars", "000300.SH", DAYS[3], 4050.0, 4110.0, 4040.0, 4100.0)
    add_bar(conn, "index_bars", "000300.SH", DAYS[5], 4150.0, 4210.0, 4140.0, 4200.0)

    add_candidate(conn, "c_industry", "industry", "881102.SH")
    add_bar(conn, "index_bars", "881102.SH", DAYS[1], 2000.0, 2020.0, 1990.0, 2010.0)
    add_bar(conn, "index_bars", "881102.SH", DAYS[3], 2050.0, 2110.0, 2040.0, 2100.0)
    add_bar(conn, "index_bars", "881102.SH", DAYS[5], 2120.0, 2210.0, 2110.0, 2200.0)

    assert backfill_returns(conn, horizons=(5,)) == 3
    result = returns_by_key(conn)

    etf = result[("c_etf", 5)]
    assert etf["filled"] is True
    assert etf["entry_date"] == DAYS[1]
    assert etf["exit_date"] == DAYS[5]
    assert etf["entry_price"] == pytest.approx(2.0)
    assert etf["exit_price"] == pytest.approx(2.4)
    assert etf["return_pct"] == pytest.approx(0.2)
    assert etf["benchmark_code"] == "881101.SH"
    assert etf["benchmark_return_pct"] == pytest.approx(0.1)
    assert etf["excess_return_pct"] == pytest.approx(0.1)

    unmapped = result[("c_etf_unmapped", 5)]
    assert unmapped["filled"] is True
    assert unmapped["entry_price"] == pytest.approx(1.0)
    assert unmapped["exit_price"] == pytest.approx(1.1)
    assert unmapped["return_pct"] == pytest.approx(0.1)
    assert unmapped["benchmark_code"] == "000300.SH"
    assert unmapped["benchmark_return_pct"] == pytest.approx(0.05)
    assert unmapped["excess_return_pct"] == pytest.approx(0.05)

    industry = result[("c_industry", 5)]
    assert industry["filled"] is True
    assert industry["entry_price"] == pytest.approx(2000.0)
    assert industry["exit_price"] == pytest.approx(2200.0)
    assert industry["return_pct"] == pytest.approx(0.1)
    assert industry["benchmark_code"] == "000300.SH"
    assert industry["benchmark_return_pct"] == pytest.approx(0.05)
    assert industry["excess_return_pct"] == pytest.approx(0.05)
    conn.close()


def test_backfill_missing_benchmark_sets_benchmark_fields_none(tmp_path):
    conn = make_conn(tmp_path)
    add_instrument(conn, "600001.SH", board="main")
    add_candidate(conn, "c1", "stock", "600001.SH")
    add_stock_bar(conn, "600001.SH", DAYS[0], 10.0, 10.1, 9.9, 10.0)
    add_stock_bar(conn, "600001.SH", DAYS[1], 11.0, 11.5, 10.8, 11.2)

    assert backfill_returns(conn, horizons=(1,)) == 1
    row = returns_by_key(conn)[("c1", 1)]
    assert row["filled"] is True
    assert row["return_pct"] == pytest.approx(11.2 / 11.0 - 1)
    assert row["benchmark_code"] == "000300.SH"
    assert row["benchmark_return_pct"] is None
    assert row["excess_return_pct"] is None
    conn.close()


def test_backfill_skips_horizon_without_calendar_day(tmp_path):
    days = DAYS[:4]
    conn = make_conn(tmp_path, days=days)
    add_instrument(conn, "600001.SH", board="main")
    add_candidate(conn, "c1", "stock", "600001.SH", trade_date=days[0])
    add_stock_bar(conn, "600001.SH", days[0], 10.0, 10.1, 9.9, 10.0)
    add_stock_bar(conn, "600001.SH", days[1], 11.0, 11.5, 10.8, 11.2)
    add_stock_bar(conn, "600001.SH", days[3], 11.3, 12.2, 11.2, 12.1)
    add_bar(conn, "index_bars", "000300.SH", days[1], 4000.0, 4030.0, 3990.0, 4010.0)
    add_bar(conn, "index_bars", "000300.SH", days[3], 4050.0, 4110.0, 4040.0, 4100.0)

    assert backfill_returns(conn, horizons=(1, 3, 5)) == 2
    assert set(returns_by_key(conn)) == {("c1", 1), ("c1", 3)}
    conn.close()


def test_backfill_filters_by_trade_date(tmp_path):
    conn = make_conn(tmp_path)
    add_instrument(conn, "600001.SH", board="main")
    add_candidate(conn, "c1", "stock", "600001.SH", trade_date=DAYS[0])
    add_candidate(conn, "c2", "stock", "600001.SH", trade_date=DAYS[7])
    add_stock_bar(conn, "600001.SH", DAYS[0], 10.0, 10.1, 9.9, 10.0)
    add_stock_bar(conn, "600001.SH", DAYS[1], 11.0, 11.5, 10.8, 11.2)
    add_stock_bar(conn, "600001.SH", DAYS[3], 11.3, 12.2, 11.2, 12.1)
    add_stock_bar(conn, "600001.SH", DAYS[5], 12.2, 12.8, 12.1, 12.65)
    add_stock_bar(conn, "600001.SH", DAYS[8], 12.5, 12.9, 12.4, 12.8)
    add_bar(conn, "index_bars", "000300.SH", DAYS[1], 4000.0, 4030.0, 3990.0, 4010.0)
    add_bar(conn, "index_bars", "000300.SH", DAYS[3], 4050.0, 4110.0, 4040.0, 4100.0)
    add_bar(conn, "index_bars", "000300.SH", DAYS[5], 4150.0, 4210.0, 4140.0, 4200.0)

    assert backfill_returns(conn, horizons=(1, 3, 5), trade_date=DAYS[0]) == 3
    result = returns_by_key(conn)
    assert set(result) == {("c1", 1), ("c1", 3), ("c1", 5)}
    conn.close()


def test_backfill_is_idempotent(tmp_path):
    conn = make_conn(tmp_path)
    add_instrument(conn, "600001.SH", board="main")
    add_candidate(conn, "c1", "stock", "600001.SH")
    add_stock_bar(conn, "600001.SH", DAYS[0], 10.0, 10.1, 9.9, 10.0)
    add_stock_bar(conn, "600001.SH", DAYS[1], 11.0, 11.5, 10.8, 11.2)
    add_bar(conn, "index_bars", "000300.SH", DAYS[1], 4000.0, 4030.0, 3990.0, 4010.0)

    first = backfill_returns(conn, horizons=(1,))
    second = backfill_returns(conn, horizons=(1,))
    assert first == 1
    assert second == 1
    assert conn.execute("SELECT count(*) FROM strategy_returns").fetchone()[0] == 1
    conn.close()
