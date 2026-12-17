from __future__ import annotations

from datetime import date, datetime

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.repo import replace_rows
from market_monitor.syncers.common import (
    extract_items,
    normalize_poll_time,
    sync_batch_bars,
)

BAR_COLUMNS = ["thscode", "trade_date", "open", "high", "low", "close", "volume", "turnover", "adjust"]
SNAPSHOT_COLUMNS = [
    "poll_time", "thscode", "last_price", "price_change", "change_pct",
    "open", "high", "low", "prev_close", "volume", "turnover",
]


def sync_daily_bars(
    ctx: SyncContext,
    thscodes: list[str],
    start_date: date,
    end_date: date,
    adjust: str = "forward",
) -> int:
    return sync_batch_bars(
        ctx,
        "/api/a-share/prices/historical-batch",
        "daily_bars",
        BAR_COLUMNS,
        thscodes,
        start_date,
        end_date,
        extra_params={"adjust": adjust},
        extra_values=(adjust,),
    )


def sync_snapshot(
    ctx: SyncContext,
    poll_time: datetime | str,
    page_size: int = 100,
) -> int:
    poll_ts = normalize_poll_time(poll_time)
    total_written = 0
    offset = 0
    MAX_PAGES = 1000
    pages = 0
    while True:
        data = ctx.client.get("/api/a-share/prices/snapshot", params={
            "limit": page_size,
            "offset": offset,
        })
        items = extract_items(data)
        rows = [(
            poll_ts,
            item.get("thscode"),
            item.get("last_price"),
            item.get("price_change"),
            item.get("price_change_ratio_pct"),
            item.get("open_price"),
            item.get("high_price"),
            item.get("low_price"),
            item.get("prev_price"),
            item.get("volume"),
            item.get("turnover"),
        ) for item in items if item.get("thscode")]
        total_written += replace_rows(ctx.conn, "snapshots", SNAPSHOT_COLUMNS, rows)
        pages += 1
        if not items:
            break
        offset += len(items)
        if isinstance(data, dict):
            try:
                total = int(data.get("total") or 0)
            except (TypeError, ValueError):
                total = 0
        else:
            total = 0
        if total and offset >= total:
            break
        if pages >= MAX_PAGES:
            break
    return total_written
