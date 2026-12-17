from __future__ import annotations

from datetime import date, datetime

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.repo import replace_rows
from market_monitor.syncers.common import (
    extract_items,
    normalize_poll_time,
    raw_json,
    sync_batch_bars,
)

ETF_SNAPSHOT_COLUMNS = [
    "poll_time", "thscode", "name", "last_price", "change_pct", "volume", "turnover", "raw_json",
]
ETF_BAR_COLUMNS = ["thscode", "trade_date", "open", "high", "low", "close", "volume", "turnover"]


def sync_etf_snapshot(ctx: SyncContext, thscodes: list[str], poll_time: datetime | str) -> int:
    if not thscodes:
        return 0
    poll_ts = normalize_poll_time(poll_time)
    data = ctx.client.get("/api/fund/market/snapshot", params={
        "thscodes": ",".join(sorted(set(thscodes))),
    })
    rows = [(
        poll_ts,
        item.get("thscode"),
        item.get("name"),
        item.get("last_price"),
        item.get("price_change_ratio_pct"),
        item.get("volume"),
        item.get("turnover"),
        raw_json(item),
    ) for item in extract_items(data) if isinstance(item, dict) and item.get("thscode")]
    return replace_rows(ctx.conn, "etf_snapshots", ETF_SNAPSHOT_COLUMNS, rows)


def sync_etf_bars(ctx: SyncContext, thscodes: list[str], start_date: date, end_date: date) -> int:
    return sync_batch_bars(
        ctx,
        "/api/fund/market/historical-batch",
        "etf_bars",
        ETF_BAR_COLUMNS,
        thscodes,
        start_date,
        end_date,
    )
