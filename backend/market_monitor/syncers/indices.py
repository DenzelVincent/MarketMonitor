from __future__ import annotations

from datetime import date

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.repo import replace_rows
from market_monitor.syncers.common import extract_items, raw_json, sync_batch_bars

INDEX_BAR_COLUMNS = ["thscode", "trade_date", "open", "high", "low", "close", "volume", "turnover"]


INDEX_TAG_TYPE_MAP = {"industry": "industry", "cn_concept": "concept"}


def sync_index_catalog(ctx: SyncContext, tags: tuple[str, ...] = ("industry", "cn_concept")) -> int:
    total = 0
    for tag in tags:
        data = ctx.client.get("/api/a-share-index/catalog/ths-index-list", params={"tag": tag})
        index_type = INDEX_TAG_TYPE_MAP.get(tag, tag)
        rows = []
        for item in extract_items(data):
            if not isinstance(item, dict):
                continue
            code = item.get("thscode") or item.get("index_code") or item.get("code")
            if not code:
                continue
            rows.append((
                str(code),
                item.get("name"),
                index_type,
                raw_json(item),
            ))
        total += replace_rows(ctx.conn, "sector_catalog", ["index_code", "name", "index_type", "raw_json"], rows)
    return total


def sync_index_constituents(ctx: SyncContext, index_code: str, effective_date: date) -> int:
    data = ctx.client.get("/api/a-share-index/constituents/ths-stock-list", params={"thscode": index_code})
    rows = []
    for item in extract_items(data):
        code = item.get("thscode") if isinstance(item, dict) else item
        if code:
            rows.append((index_code, str(code), effective_date))
    return replace_rows(
        ctx.conn,
        "sector_constituents",
        ["index_code", "thscode", "effective_date"],
        rows,
    )


def sync_index_bars(ctx: SyncContext, index_codes: list[str], start_date: date, end_date: date) -> int:
    return sync_batch_bars(
        ctx,
        "/api/a-share-index/prices/historical-batch",
        "index_bars",
        INDEX_BAR_COLUMNS,
        index_codes,
        start_date,
        end_date,
    )
