from __future__ import annotations

from collections import defaultdict
from datetime import date

import duckdb

from market_monitor.indicators.config import IndicatorConfig
from market_monitor.store.repo import replace_rows

COLUMNS = [
    "trade_date", "sector_code", "thscode", "name", "rank", "avg_turnover_20d", "ret_20d",
]


def latest_constituents(
    conn: duckdb.DuckDBPyConnection, trade_date: date
) -> dict[str, list[str]]:
    """Latest effective constituent group per sector as of trade_date."""
    latest_date: dict[str, date] = {}
    rows = conn.execute(
        "SELECT index_code, thscode, effective_date FROM sector_constituents "
        "WHERE effective_date <= ?",
        [trade_date],
    ).fetchall()
    for index_code, _thscode, effective_date in rows:
        if index_code not in latest_date or effective_date > latest_date[index_code]:
            latest_date[index_code] = effective_date
    members: dict[str, list[str]] = defaultdict(list)
    for index_code, thscode, effective_date in rows:
        if effective_date == latest_date[index_code]:
            members[index_code].append(thscode)
    return {code: sorted(set(codes)) for code, codes in members.items()}


def compute_leader_pool(
    conn: duckdb.DuckDBPyConnection,
    trade_date: date,
    cfg: IndicatorConfig | None = None,
) -> int:
    cfg = cfg or IndicatorConfig()
    constituents = latest_constituents(conn, trade_date)
    metrics = {
        row[0]: (row[1], row[2], row[3])
        for row in conn.execute(
            "SELECT thscode, name, avg_turnover_20d, ret_20d FROM stock_metrics_daily "
            "WHERE trade_date = ?",
            [trade_date],
        ).fetchall()
    }
    conn.execute("DELETE FROM leader_pool WHERE trade_date = ?", [trade_date])
    if not metrics:
        return 0
    rows = []
    for sector_code, codes in sorted(constituents.items()):
        members = [(code, metrics[code]) for code in codes if code in metrics]
        members.sort(key=lambda item: (
            item[1][1] is None, -(item[1][1] or 0.0), item[0],
        ))
        for rank, (thscode, (name, avg_turnover, ret_20d)) in enumerate(
            members[: cfg.leaders_per_sector], start=1
        ):
            rows.append((trade_date, sector_code, thscode, name, rank, avg_turnover, ret_20d))
    return replace_rows(conn, "leader_pool", COLUMNS, rows)
