from __future__ import annotations

from datetime import date

import duckdb

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.repo import replace_rows
from market_monitor.syncers.common import extract_items, parse_date

MAIN_PREFIXES = ("600", "601", "603", "605", "000", "001", "002", "003")
CHINEXT_PREFIXES = ("300", "301")


def classify_board(thscode: str) -> str:
    ticker = thscode.split(".")[0]
    if ticker.startswith(MAIN_PREFIXES):
        return "main"
    if ticker.startswith(CHINEXT_PREFIXES):
        return "chinext"
    return "other"


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "y")
    return False


INSTRUMENT_PAGE_LIMIT = 1000


def sync_instruments(ctx: SyncContext) -> int:
    items = []
    offset = 0
    while True:
        data = ctx.client.get("/api/meta/tickers/list", params={
            "asset_type": "a-share",
            "limit": INSTRUMENT_PAGE_LIMIT,
            "offset": offset,
        })
        batch = extract_items(data)
        items.extend(batch)
        if len(batch) < INSTRUMENT_PAGE_LIMIT:
            break
        offset += len(batch)
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        thscode = item.get("thscode") or item.get("code")
        if not thscode:
            continue
        thscode = str(thscode)
        ticker = str(item.get("ticker") or thscode.split(".")[0])
        exchange = str(item.get("exchange") or (thscode.split(".")[-1] if "." in thscode else ""))
        rows.append((
            thscode,
            ticker,
            item.get("name"),
            exchange,
            classify_board(thscode),
            _as_bool(item.get("is_st", False)),
            parse_date(item.get("listing_date") or item.get("list_date")),
        ))
    return replace_rows(ctx.conn, "instruments", [
        "thscode", "ticker", "name", "exchange", "board", "is_st", "listing_date",
    ], rows)


def sync_trade_calendar(ctx: SyncContext, start_date: date, end_date: date) -> int:
    data = ctx.client.get("/api/a-share/calendar/trading-days", params={
        "start_date": start_date.strftime("%Y%m%d"),
        "end_date": end_date.strftime("%Y%m%d"),
    })
    rows = []
    for item in extract_items(data):
        if isinstance(item, dict):
            day = parse_date(item.get("trade_date") or item.get("date") or item.get("date_ms"))
        else:
            day = parse_date(item)
        if day is not None:
            rows.append((day,))
    return replace_rows(ctx.conn, "trade_calendar", ["trade_date"], rows)


def select_stock_universe(conn: duckdb.DuckDBPyConnection) -> list[str]:
    rows = conn.execute(
        "SELECT thscode FROM instruments WHERE board IN ('main', 'chinext') "
        "AND (is_st IS NULL OR is_st = FALSE) ORDER BY thscode"
    ).fetchall()
    return [row[0] for row in rows]
