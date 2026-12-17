from __future__ import annotations

from datetime import date

import duckdb


def build_validation_report(
    conn: duckdb.DuckDBPyConnection,
    trade_date: date,
    etf_expected: bool = False,
) -> dict:
    def count(sql: str, params: list | None = None) -> int:
        return int(conn.execute(sql, params or []).fetchone()[0])

    tables = {
        "instruments": count("SELECT count(*) FROM instruments"),
        "trade_calendar": count("SELECT count(*) FROM trade_calendar"),
        "daily_bars": count("SELECT count(*) FROM daily_bars WHERE trade_date = ?", [trade_date]),
        "snapshots": count("SELECT count(*) FROM snapshots"),
        "sector_catalog": count("SELECT count(*) FROM sector_catalog"),
        "sector_constituents": count("SELECT count(*) FROM sector_constituents"),
        "index_bars": count("SELECT count(*) FROM index_bars WHERE trade_date = ?", [trade_date]),
        "etf_bars": count("SELECT count(*) FROM etf_bars WHERE trade_date = ?", [trade_date]),
        "limit_up_pool": count("SELECT count(*) FROM limit_up_pool WHERE trade_date = ?", [trade_date]),
        "limit_down_pool": count("SELECT count(*) FROM limit_down_pool WHERE trade_date = ?", [trade_date]),
        "limit_break_pool": count("SELECT count(*) FROM limit_break_pool WHERE trade_date = ?", [trade_date]),
        "dragon_tiger": count("SELECT count(*) FROM dragon_tiger WHERE trade_date = ?", [trade_date]),
        "hot_rank": count("SELECT count(*) FROM hot_rank"),
    }
    issues: list[str] = []
    if tables["instruments"] == 0:
        issues.append("instruments is empty")
    if tables["trade_calendar"] == 0:
        issues.append("trade_calendar is empty")
    if tables["daily_bars"] == 0:
        issues.append(f"daily_bars empty for {trade_date.isoformat()}")
    if tables["sector_catalog"] == 0:
        issues.append("sector_catalog is empty")
    if tables["sector_constituents"] == 0:
        issues.append("sector_constituents is empty")
    if tables["index_bars"] == 0:
        issues.append(f"index_bars empty for {trade_date.isoformat()}")
    if etf_expected and tables["etf_bars"] == 0:
        issues.append(f"etf_bars empty for {trade_date.isoformat()}")
    return {"trade_date": trade_date.isoformat(), "tables": tables, "issues": issues}
