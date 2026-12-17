from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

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
