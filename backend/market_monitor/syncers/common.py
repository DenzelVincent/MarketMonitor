from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.repo import replace_rows

CN_TZ = ZoneInfo("Asia/Shanghai")


def date_to_ms(day: date) -> int:
    start = datetime(day.year, day.month, day.day, tzinfo=CN_TZ)
    return int(start.timestamp() * 1000)


def ms_to_date(ms: int | float) -> date:
    return datetime.fromtimestamp(float(ms) / 1000, tz=CN_TZ).date()


EPOCH_MS_MIN = 946684800000  # 2000-01-01
EPOCH_MS_MAX = 4102444800000  # 2100-01-01
EPOCH_S_MIN = 946684800
EPOCH_S_MAX = 4102444800


def parse_date(value: Any) -> date | None:
    if isinstance(value, bool):
        return None
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)):
        if EPOCH_MS_MIN <= value <= EPOCH_MS_MAX:
            return ms_to_date(value)
        if EPOCH_S_MIN <= value <= EPOCH_S_MAX:
            return ms_to_date(value * 1000)
        return None
    text = str(value).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(text[:10] if fmt == "%Y-%m-%d" else text, fmt).date()
        except ValueError:
            continue
    return None


def extract_items(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict):
        items = data.get("item")
        return items if isinstance(items, list) else []
    if isinstance(data, list):
        return data
    return []


def raw_json(item: Any) -> str:
    return json.dumps(item, ensure_ascii=False, separators=(",", ":"))


def normalize_poll_time(poll_time: datetime | str) -> str:
    if isinstance(poll_time, datetime):
        if poll_time.tzinfo is not None:
            poll_time = poll_time.astimezone(CN_TZ).replace(tzinfo=None)
        return poll_time.isoformat(sep=" ")
    return str(poll_time)


def sync_batch_bars(
    ctx: SyncContext,
    path: str,
    table: str,
    columns: list[str],
    thscodes: list[str],
    start_date: date,
    end_date: date,
    extra_params: dict[str, Any] | None = None,
    extra_values: tuple[Any, ...] = (),
    batch_size: int = 10,
) -> int:
    total = 0
    unique = sorted(set(thscodes))
    for start in range(0, len(unique), batch_size):
        chunk = unique[start:start + batch_size]
        params: dict[str, Any] = {
            "thscodes": ",".join(chunk),
            "interval": "1d",
            "start": date_to_ms(start_date),
            "end": date_to_ms(end_date),
        }
        if extra_params:
            params.update(extra_params)
        data = ctx.client.get(path, params=params)
        for group in extract_items(data):
            if not isinstance(group, dict):
                continue
            thscode = group.get("thscode")
            if not thscode:
                continue
            items = group.get("item")
            if not isinstance(items, list):
                continue
            rows = []
            for bar in items:
                if not isinstance(bar, dict):
                    continue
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
                ) + tuple(extra_values))
            total += replace_rows(ctx.conn, table, columns, rows)
    return total
