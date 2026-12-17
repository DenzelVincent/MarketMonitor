from __future__ import annotations

from datetime import date

import duckdb

from market_monitor.indicators import etf, leaders, market, sectors, stocks
from market_monitor.indicators.config import IndicatorConfig


def compute_daily_indicators(
    conn: duckdb.DuckDBPyConnection,
    trade_date: date,
    cfg: IndicatorConfig | None = None,
) -> dict[str, int]:
    cfg = cfg or IndicatorConfig()
    return {
        "stock_metrics": stocks.compute_stock_metrics(conn, trade_date, cfg),
        "etf_metrics": etf.compute_etf_metrics(conn, trade_date, cfg),
        "leader_pool": leaders.compute_leader_pool(conn, trade_date, cfg),
        "sector_metrics": sectors.compute_sector_metrics(conn, trade_date, cfg),
        "market_state": market.compute_market_state(conn, trade_date, cfg),
    }
