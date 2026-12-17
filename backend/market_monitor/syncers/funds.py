from __future__ import annotations

from datetime import date, datetime

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.repo import replace_rows
from market_monitor.syncers.common import CN_TZ, date_to_ms, extract_items, ms_to_date, raw_json

ETF_SNAPSHOT_COLUMNS = [
    "poll_time", "thscode", "name", "last_price", "change_pct", "volume", "turnover", "raw_json",
]
ETF_BAR_COLUMNS = ["thscode", "trade_date", "open", "high", "low", "close", "volume", "turnover"]


def sync_etf_snapshot(ctx: SyncContext, thscodes: list[str], poll_time: datetime | str) -> int:
    if not thscodes:
        return 0
    if isinstance(poll_time, datetime):
        if poll_time.tzinfo is not None:
            poll_time = poll_time.astimezone(CN_TZ).replace(tzinfo=None)
        poll_ts = poll_time.isoformat(sep=" ")
    else:
        poll_ts = str(poll_time)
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
    total = 0
    unique = sorted(set(thscodes))
    for start in range(0, len(unique), 10):
        chunk = unique[start:start + 10]
        data = ctx.client.get("/api/fund/market/historical-batch", params={
            "thscodes": ",".join(chunk),
            "interval": "1d",
            "start": date_to_ms(start_date),
            "end": date_to_ms(end_date),
        })
        for group in extract_items(data):
            if not isinstance(group, dict):
                continue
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
                    bar.get("open_price"),
                    bar.get("high_price"),
                    bar.get("low_price"),
                    bar.get("close_price"),
                    bar.get("volume"),
                    bar.get("turnover"),
                ))
            total += replace_rows(ctx.conn, "etf_bars", ETF_BAR_COLUMNS, rows)
    return total
