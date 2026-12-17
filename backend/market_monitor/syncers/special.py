from __future__ import annotations

from datetime import date, datetime
from typing import Any, Iterable, Iterator

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.repo import replace_rows
from market_monitor.syncers.common import (
    date_to_ms,
    extract_items,
    normalize_poll_time,
    parse_date,
    raw_json,
)

BOARD_KEYS = ("two_board", "three_board", "four_board", "five_board", "six_board", "seven_board", "seven_over")
HOT_SOURCES = (
    ("hot_stock", "/api/a-share/special-data/hot-stock-list"),
    ("skyrocket", "/api/a-share/special-data/skyrocket-list"),
)
MAX_PAGES = 1000


def _dict_items(items: Iterable[Any]) -> Iterator[dict[str, Any]]:
    for item in items:
        if isinstance(item, dict):
            yield item


def _fetch_pages(client, path: str, base_params: dict, page_size: int = 200) -> list[dict]:
    items: list[dict] = []
    page = 1
    while True:
        data = client.get(path, params={**base_params, "page": page, "size": page_size})
        batch = list(_dict_items(extract_items(data)))
        items.extend(batch)
        pages = 1
        if isinstance(data, dict) and isinstance(data.get("pagination"), dict):
            try:
                pages = int(data["pagination"].get("pages") or 1)
            except (TypeError, ValueError):
                pages = 1
        if not batch or page >= pages or page >= MAX_PAGES:
            break
        page += 1
    return items


def sync_limit_up_pool(ctx: SyncContext, trade_date: date) -> int:
    items = _fetch_pages(
        ctx.client,
        "/api/a-share/special-data/limit-up-pool",
        {"date_ms": date_to_ms(trade_date)},
    )
    rows = [(
        trade_date, item.get("thscode"), item.get("name"), item.get("last_price"),
        item.get("price_change_ratio_pct"), item.get("limit_up_time"),
        item.get("limit_up_reason"), item.get("continue_day_cnt"),
        item.get("continue_day_text"), item.get("seal_money"),
        item.get("max_seal_money"), item.get("is_st"), item.get("is_new"), raw_json(item),
    ) for item in _dict_items(items) if item.get("thscode")]
    columns = [
        "trade_date", "thscode", "name", "last_price", "change_pct", "limit_up_time",
        "limit_up_reason", "continue_day_cnt", "continue_day_text", "seal_money",
        "max_seal_money", "is_st", "is_new", "raw_json",
    ]
    return replace_rows(ctx.conn, "limit_up_pool", columns, rows)


def sync_limit_down_pool(ctx: SyncContext, trade_date: date) -> int:
    items = _fetch_pages(
        ctx.client,
        "/api/a-share/special-data/limit-down-pool",
        {"date_ms": date_to_ms(trade_date)},
    )
    rows = [(
        trade_date, item.get("thscode"), item.get("name"), item.get("last_price"),
        item.get("price_change_ratio_pct"), item.get("first_limit_time"),
        item.get("last_limit_time"), item.get("turnover_ratio_pct"), raw_json(item),
    ) for item in _dict_items(items) if item.get("thscode")]
    columns = [
        "trade_date", "thscode", "name", "last_price", "change_pct",
        "first_limit_time", "last_limit_time", "turnover_ratio_pct", "raw_json",
    ]
    return replace_rows(ctx.conn, "limit_down_pool", columns, rows)


def sync_limit_break_pool(ctx: SyncContext, trade_date: date) -> int:
    items = _fetch_pages(
        ctx.client,
        "/api/a-share/special-data/limit-break-pool",
        {"date_ms": date_to_ms(trade_date)},
    )
    rows = [(
        trade_date, item.get("thscode"), item.get("name"), item.get("last_price"),
        item.get("price_change_ratio_pct"), item.get("open_times"),
        item.get("turnover"), item.get("turnover_ratio_pct"), raw_json(item),
    ) for item in _dict_items(items) if item.get("thscode")]
    columns = [
        "trade_date", "thscode", "name", "last_price", "change_pct",
        "open_times", "turnover", "turnover_ratio_pct", "raw_json",
    ]
    return replace_rows(ctx.conn, "limit_break_pool", columns, rows)


def sync_limit_up_ladder(ctx: SyncContext) -> int:
    data = ctx.client.get("/api/a-share/special-data/limit-up-ladder")
    rows = []
    for day_item in _dict_items(extract_items(data)):
        trade_date = parse_date(day_item.get("date"))
        if trade_date is None:
            continue
        boards = day_item.get("boards")
        if not isinstance(boards, dict):
            continue
        for board in BOARD_KEYS:
            stocks = boards.get(board)
            if not isinstance(stocks, list):
                continue
            for stock in _dict_items(stocks):
                if not stock.get("thscode"):
                    continue
                rows.append((
                    trade_date, stock.get("thscode"), stock.get("name"), board,
                    stock.get("board_num"), stock.get("seal_nextday"),
                    stock.get("sign_level"), raw_json(stock),
                ))
    columns = [
        "trade_date", "thscode", "name", "board", "board_num",
        "seal_nextday", "sign_level", "raw_json",
    ]
    return replace_rows(ctx.conn, "limit_up_ladder", columns, rows)


def sync_dragon_tiger(ctx: SyncContext, trade_date: date) -> int:
    total = 0
    for board_type in ("all", "org"):
        data = ctx.client.get(
            "/api/a-share/special-data/dragon-tiger-list",
            params={"board_type": board_type, "date": trade_date.isoformat()},
        )
        stock_items = data.get("stock_items", []) if isinstance(data, dict) else []
        rows = []
        for item in _dict_items(stock_items if isinstance(stock_items, list) else []):
            thscode = item.get("thscode")
            if not thscode or item.get("range_days") is None:
                continue
            change = item.get("change")
            try:
                change = None if change is None else float(change)
            except (TypeError, ValueError):
                change = None
            rows.append((
                trade_date, board_type, thscode, item.get("name"),
                None if change is None else round(change * 100, 4),
                item.get("net_value"), item.get("net_rate"), item.get("buy_value"),
                item.get("sell_value"), item.get("org_net_value"),
                item.get("hot_money_net_value"), item.get("range_days"),
                item.get("limit_reason"), raw_json(item),
            ))
        columns = [
            "trade_date", "board_type", "thscode", "name", "change_pct",
            "net_value", "net_rate", "buy_value", "sell_value", "org_net_value",
            "hot_money_net_value", "range_days", "limit_reason", "raw_json",
        ]
        total += replace_rows(ctx.conn, "dragon_tiger", columns, rows)
    return total


def sync_hot_lists(ctx: SyncContext, captured_at: datetime | str) -> int:
    captured_ts = normalize_poll_time(captured_at)
    total = 0
    for source, path in HOT_SOURCES:
        for period in ("day", "hour"):
            data = ctx.client.get(path, params={"period": period})
            rows = [(
                captured_ts, source, period, item.get("rank"), item.get("thscode"),
                item.get("name"), item.get("heat"), item.get("rank_change"),
                item.get("rank_trend"), raw_json(item),
            ) for item in _dict_items(extract_items(data))
                if item.get("thscode") and item.get("rank") is not None]
            columns = [
                "captured_at", "source", "period", "rank", "thscode", "name",
                "heat", "rank_change", "rank_trend", "raw_json",
            ]
            total += replace_rows(ctx.conn, "hot_rank", columns, rows)
    return total
