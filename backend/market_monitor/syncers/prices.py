from __future__ import annotations

from datetime import date, datetime

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.repo import replace_rows
from market_monitor.syncers.common import CN_TZ, date_to_ms, extract_items, ms_to_date

BAR_COLUMNS = ["thscode", "trade_date", "adjust", "open", "high", "low", "close", "volume", "turnover"]
SNAPSHOT_COLUMNS = [
    "poll_time", "thscode", "last_price", "price_change", "change_pct",
    "open", "high", "low", "prev_close", "volume", "turnover",
]


def _chunks(items: list[str], size: int) -> list[list[str]]:
    return [items[i:i + size] for i in range(0, len(items), size)]


def sync_daily_bars(
    ctx: SyncContext,
    thscodes: list[str],
    start_date: date,
    end_date: date,
    adjust: str = "forward",
) -> int:
    total = 0
    for chunk in _chunks(sorted(set(thscodes)), 10):
        data = ctx.client.get("/api/a-share/prices/historical-batch", params={
            "thscodes": ",".join(chunk),
            "interval": "1d",
            "start": date_to_ms(start_date),
            "end": date_to_ms(end_date),
            "adjust": adjust,
        })
        for group in extract_items(data):
            thscode = group.get("thscode")
            if not thscode:
                continue
            rows = []
            for bar in group.get("item", []):
                date_ms = bar.get("date_ms")
                if date_ms is None:
                    continue
                rows.append((
                    thscode,
                    ms_to_date(date_ms),
                    adjust,
                    bar.get("open_price"),
                    bar.get("high_price"),
                    bar.get("low_price"),
                    bar.get("close_price"),
                    bar.get("volume"),
                    bar.get("turnover"),
                ))
            total += replace_rows(ctx.conn, "daily_bars", BAR_COLUMNS, rows)
    return total


def sync_snapshot(
    ctx: SyncContext,
    poll_time: datetime | str,
    page_size: int = 100,
) -> int:
    if isinstance(poll_time, datetime):
        if poll_time.tzinfo is not None:
            poll_time = poll_time.astimezone(CN_TZ).replace(tzinfo=None)
        poll_ts = poll_time.isoformat(sep=" ")
    else:
        poll_ts = str(poll_time)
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
