import statistics
from datetime import date, datetime, timedelta

import pytest

from market_monitor.indicators.sectors import compute_sector_metrics
from market_monitor.store.repo import replace_rows
from market_monitor.store.schema import init_db

START = date(2026, 12, 1)


def day(i: int) -> date:
    return START + timedelta(days=i)


def seed_sectors(conn) -> None:
    target = day(24)
    replace_rows(conn, "sector_catalog", ["index_code", "name", "index_type", "raw_json"], [
        ("881101.SH", "行业A", "industry", None),
        ("881201.SH", "行业B", "industry", None),
        ("881301.SH", "无数据行业", "concept", None),
    ])
    replace_rows(conn, "sector_constituents", ["index_code", "thscode", "effective_date"], [
        ("881101.SH", "600001.SH", day(23)),
        ("881101.SH", "600002.SH", day(23)),
        ("881101.SH", "600003.SH", day(23)),
        ("881101.SH", "600099.SH", day(1)),  # old group ignored
        ("881201.SH", "600003.SH", day(10)),
        ("881201.SH", "600004.SH", day(10)),
    ])

    idx_cols = ["thscode", "trade_date", "open", "high", "low", "close", "volume", "turnover"]
    idx_rows = []
    for i in range(25):
        d = day(i)
        vol_a = 2000.0 if i == 24 else 1000.0
        idx_rows.append(("881101.SH", d, 100, 110, 90, 100 + 1.0 * i, 1e6, vol_a))
        idx_rows.append(("881201.SH", d, 50, 55, 45, 50 - 0.1 * i, 1e6, 500.0))
        idx_rows.append(("000300.SH", d, 200, 210, 190, 200 + 2.0 * i, 1e6, 1e8))
    replace_rows(conn, "index_bars", idx_cols, idx_rows)

    replace_rows(conn, "trade_calendar", ["trade_date"], [(day(i),) for i in range(25)])

    replace_rows(conn, "stock_metrics_daily",
                 ["trade_date", "thscode", "name", "pct_chg", "above_ma20"], [
                     (target, "600001.SH", "S1", 0.05, True),
                     (target, "600002.SH", "S2", -0.02, True),
                     (target, "600003.SH", "S3", 0.03, False),
                     (target, "600004.SH", "S4", 0.0, None),
                     (target, "600099.SH", "OLD", 0.10, True),
                 ])
    bar_cols = ["thscode", "trade_date", "adjust", "open", "high", "low", "close", "volume", "turnover"]
    replace_rows(conn, "daily_bars", bar_cols, [
        ("600001.SH", target, "forward", 1, 1, 1, 1, 1, 1000.0),
        ("600002.SH", target, "forward", 1, 1, 1, 1, 1, 2000.0),
        ("600003.SH", target, "forward", 1, 1, 1, 1, 1, 3000.0),
        ("600004.SH", target, "forward", 1, 1, 1, 1, 1, 4000.0),
        ("600001.SH", target, "none", 1, 1, 1, 1, 1, 99999.0),
        ("600005.SH", day(23), "forward", 1, 1, 1, 1, 1, 5000.0),  # other day ignored
    ])

    dt_cols = ["trade_date", "board_type", "thscode", "name", "change_pct", "net_value",
               "net_rate", "buy_value", "sell_value", "org_net_value", "hot_money_net_value",
               "range_days", "limit_reason", "raw_json"]
    replace_rows(conn, "dragon_tiger", dt_cols, [
        (target, "all", "600001.SH", "S1", 0.05, 100.0, 0, 0, 0, 50.0, 30.0, 1, None, None),
        (target, "all", "600002.SH", "S2", -0.02, -20.0, 0, 0, 0, 10.0, 5.0, 1, None, None),
        (target, "all", "600001.SH", "S1", 0.05, 999.0, 0, 0, 0, 999.0, 999.0, 3, None, None),
        (target, "org", "600003.SH", "S3", 0.03, 888.0, 0, 0, 0, 888.0, 888.0, 1, None, None),
    ])

    hot_cols = ["captured_at", "source", "period", "rank", "thscode", "name", "heat",
                "rank_change", "rank_trend", "raw_json"]
    stamp = datetime(target.year, target.month, target.day, 14, 0)
    replace_rows(conn, "hot_rank", hot_cols, [
        (stamp, "hot_stock", "day", 1, "600001.SH", "S1", 100, 5, None, None),
        (stamp, "hot_stock", "day", 2, "600002.SH", "S2", 90, -3, None, None),
        (stamp, "hot_stock", "day", 3, "600003.SH", "S3", 80, 2, None, None),
        (stamp, "hot_stock", "hour", 1, "600001.SH", "S1", 100, 99, None, None),
        (stamp, "skyrocket", "day", 1, "600001.SH", "S1", 100, 99, None, None),
    ])

    replace_rows(conn, "event_items",
                 ["event_id", "trade_date", "event_time", "source", "event_type",
                  "thscode", "title", "content", "raw_json"], [
                     ("E1", target, stamp, "news", "flash", "600001.SH", "t", "c", None),
                     ("E2", target, stamp, "news", "flash", "600003.SH", "t", "c", None),
                     ("E3", day(23), stamp, "news", "flash", "600001.SH", "t", "c", None),
                 ])

    # historical ranks for rank_change_5d: 5th trading day before target = day(19)
    replace_rows(conn, "sector_metrics_daily",
                 ["trade_date", "sector_code", "sector_type", "name", "rank_20d"], [
                     (day(19), "881101.SH", "industry", "行业A", 2),
                     (day(19), "881201.SH", "industry", "行业B", 1),
                 ])


def fetch(conn, sector_code):
    row = conn.execute("SELECT * FROM sector_metrics_daily WHERE trade_date = ? AND sector_code = ?",
                       [day(24), sector_code]).fetchone()
    keys = [desc[0] for desc in conn.execute(
        "SELECT * FROM sector_metrics_daily LIMIT 0").description]
    return dict(zip(keys, row))


def test_sector_metrics_values(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    seed_sectors(conn)
    assert compute_sector_metrics(conn, day(24)) == 3

    a = fetch(conn, "881101.SH")
    assert a["sector_type"] == "industry"
    assert a["name"] == "行业A"
    assert a["close"] == pytest.approx(124.0)
    assert a["pct_chg"] == pytest.approx(124.0 / 123.0 - 1)
    assert a["ret_5d"] == pytest.approx(124.0 / 119.0 - 1)
    assert a["ret_20d"] == pytest.approx(124.0 / 104.0 - 1)
    assert a["ret_60d"] is None
    assert a["rel_strength_20d"] == pytest.approx((124.0 / 104.0 - 1) - (248.0 / 208.0 - 1))
    assert a["up_ratio"] == pytest.approx(2 / 3)
    assert a["above_ma20_ratio"] == pytest.approx(2 / 3)
    assert a["divergence"] == pytest.approx(statistics.pstdev([0.05, -0.02, 0.03]))
    assert a["amount_share"] == pytest.approx(0.6)
    assert a["vol_multiple_5d"] == pytest.approx(2000.0 / 1200.0)
    assert a["vol_multiple_20d"] == pytest.approx(2000.0 / 1050.0)
    assert a["dt_net_value"] == pytest.approx(80.0)
    assert a["dt_org_net_value"] == pytest.approx(60.0)
    assert a["dt_hot_money_net_value"] == pytest.approx(35.0)
    assert a["dt_stock_count"] == 2
    assert a["hot_rank_count"] == 3
    assert a["hot_rank_change_sum"] == 4
    assert a["event_count"] == 2
    assert a["rank_20d"] == 1
    assert a["rank_change_5d"] == 1
    assert a["raw_json"] is None

    b = fetch(conn, "881201.SH")
    assert b["ret_20d"] == pytest.approx(47.6 / 49.6 - 1)
    assert b["rel_strength_20d"] == pytest.approx((47.6 / 49.6 - 1) - (248.0 / 208.0 - 1))
    assert b["up_ratio"] == pytest.approx(0.5)
    assert b["above_ma20_ratio"] == pytest.approx(0.0)
    assert b["divergence"] == pytest.approx(statistics.pstdev([0.03, 0.0]))
    assert b["amount_share"] == pytest.approx(0.7)
    assert b["dt_net_value"] is None
    assert b["dt_org_net_value"] is None
    assert b["dt_hot_money_net_value"] is None
    assert b["dt_stock_count"] == 0
    assert b["hot_rank_count"] == 1
    assert b["hot_rank_change_sum"] == 2
    assert b["event_count"] == 1
    assert b["rank_20d"] == 2
    assert b["rank_change_5d"] == -1

    c = fetch(conn, "881301.SH")
    assert c["sector_type"] == "concept"
    assert c["close"] is None
    assert c["pct_chg"] is None
    assert c["ret_5d"] is None
    assert c["ret_20d"] is None
    assert c["ret_60d"] is None
    assert c["rel_strength_20d"] is None
    assert c["up_ratio"] is None
    assert c["above_ma20_ratio"] is None
    assert c["divergence"] is None
    assert c["amount_share"] is None
    assert c["vol_multiple_5d"] is None
    assert c["vol_multiple_20d"] is None
    assert c["dt_net_value"] is None
    assert c["dt_org_net_value"] is None
    assert c["dt_hot_money_net_value"] is None
    assert c["dt_stock_count"] == 0
    assert c["hot_rank_count"] == 0
    assert c["hot_rank_change_sum"] is None
    assert c["event_count"] == 0
    assert c["rank_20d"] == 3
    assert c["rank_change_5d"] is None
    conn.close()


def test_sector_metrics_idempotent(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    seed_sectors(conn)
    assert compute_sector_metrics(conn, day(24)) == 3
    assert compute_sector_metrics(conn, day(24)) == 3
    count = conn.execute(
        "SELECT COUNT(*) FROM sector_metrics_daily WHERE trade_date = ?", [day(24)]
    ).fetchone()[0]
    assert count == 3
    conn.close()


def test_sector_metrics_without_trade_calendar_has_no_rank_change(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    seed_sectors(conn)
    conn.execute("DELETE FROM trade_calendar")
    assert compute_sector_metrics(conn, day(24)) == 3
    a = fetch(conn, "881101.SH")
    assert a["rank_change_5d"] is None
    assert a["rank_20d"] == 1
    conn.close()
