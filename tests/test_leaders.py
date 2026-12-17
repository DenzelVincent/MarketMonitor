from datetime import date

from market_monitor.indicators.leaders import compute_leader_pool
from market_monitor.store.repo import replace_rows
from market_monitor.store.schema import init_db

TARGET = date(2026, 12, 16)


def seed_leaders(conn) -> None:
    replace_rows(conn, "sector_constituents", ["index_code", "thscode", "effective_date"], [
        # sector A latest group
        ("881101.SH", "600001.SH", date(2026, 12, 15)),
        ("881101.SH", "600002.SH", date(2026, 12, 15)),
        ("881101.SH", "600003.SH", date(2026, 12, 15)),
        ("881101.SH", "600004.SH", date(2026, 12, 15)),
        # sector A older group must be ignored
        ("881101.SH", "600099.SH", date(2026, 12, 1)),
        # sector A future group must be ignored
        ("881101.SH", "600098.SH", date(2026, 12, 20)),
        # sector B latest group, one with NULL turnover
        ("881201.SH", "300001.SZ", date(2026, 12, 10)),
        ("881201.SH", "300002.SZ", date(2026, 12, 10)),
        ("881201.SH", "300003.SZ", date(2026, 12, 10)),
        ("881201.SH", "300004.SZ", date(2026, 12, 10)),
    ])
    cols = ["trade_date", "thscode", "name", "avg_turnover_20d", "ret_20d"]
    replace_rows(conn, "stock_metrics_daily", cols, [
        (TARGET, "600001.SH", "A1", 400.0, 0.1),
        (TARGET, "600002.SH", "A2", 300.0, 0.2),
        (TARGET, "600003.SH", "A3", 200.0, 0.3),
        (TARGET, "600004.SH", "A4", 100.0, 0.4),
        (TARGET, "600099.SH", "OLD", 9999.0, 0.9),
        (TARGET, "600098.SH", "FUTURE", 9999.0, 0.9),
        (TARGET, "300001.SZ", "B1", 500.0, 0.5),
        (TARGET, "300002.SZ", "B2", None, 0.6),
        (TARGET, "300003.SZ", "B3", 250.0, 0.7),
        (TARGET, "300004.SZ", "B4", 150.0, 0.8),
    ])


def test_leader_pool_top3_per_sector(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    seed_leaders(conn)
    assert compute_leader_pool(conn, TARGET) == 6
    rows = conn.execute(
        "SELECT sector_code, thscode, name, rank, avg_turnover_20d, ret_20d "
        "FROM leader_pool ORDER BY sector_code, rank"
    ).fetchall()
    assert rows == [
        ("881101.SH", "600001.SH", "A1", 1, 400.0, 0.1),
        ("881101.SH", "600002.SH", "A2", 2, 300.0, 0.2),
        ("881101.SH", "600003.SH", "A3", 3, 200.0, 0.3),
        ("881201.SH", "300001.SZ", "B1", 1, 500.0, 0.5),
        ("881201.SH", "300003.SZ", "B3", 2, 250.0, 0.7),
        ("881201.SH", "300004.SZ", "B4", 3, 150.0, 0.8),
    ]
    conn.close()


def test_leader_pool_idempotent_and_limit_override(tmp_path):
    from market_monitor.indicators.config import IndicatorConfig

    conn = init_db(tmp_path / "market.duckdb")
    seed_leaders(conn)
    cfg = IndicatorConfig(leaders_per_sector=2)
    assert compute_leader_pool(conn, TARGET, cfg) == 4
    assert compute_leader_pool(conn, TARGET, cfg) == 4
    assert conn.execute("SELECT COUNT(*) FROM leader_pool").fetchone()[0] == 4
    conn.close()


def test_leader_pool_recompute_removes_stale_rows(tmp_path):
    from market_monitor.indicators.config import IndicatorConfig

    conn = init_db(tmp_path / "market.duckdb")
    seed_leaders(conn)
    assert compute_leader_pool(conn, TARGET) == 6
    assert compute_leader_pool(conn, TARGET, IndicatorConfig(leaders_per_sector=1)) == 2
    rows = conn.execute(
        "SELECT sector_code, COUNT(*) FROM leader_pool WHERE trade_date = ? "
        "GROUP BY sector_code ORDER BY sector_code",
        [TARGET],
    ).fetchall()
    assert rows == [("881101.SH", 1), ("881201.SH", 1)]
    conn.close()
