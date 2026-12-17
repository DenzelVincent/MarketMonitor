from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Iterable, Iterator

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.repo import replace_rows
from market_monitor.syncers.common import CN_TZ, ms_to_date, parse_date, raw_json

EVENT_COLUMNS = [
    "event_id", "trade_date", "event_time", "source", "event_type",
    "thscode", "title", "content", "raw_json",
]


def _dict_items(items: Iterable[Any]) -> Iterator[dict[str, Any]]:
    for item in items:
        if isinstance(item, dict):
            yield item


def _ms_to_naive_dt(ms: Any) -> datetime | None:
    if ms is None or ms == "":
        return None
    try:
        value = float(ms)
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(value / 1000, CN_TZ).replace(tzinfo=None)


def _response_items(data: Any) -> list[Any]:
    if not isinstance(data, dict):
        return []
    items = data.get("items")
    return items if isinstance(items, list) else []


def sync_flash(
    ctx: SyncContext,
    tag_ids: tuple[int, ...] = (21103, 34843, 21111),
    pages_per_tag: int = 2,
) -> int:
    rows: list[tuple[Any, ...]] = []
    for tag in tag_ids:
        seq = "0"
        for _ in range(pages_per_tag):
            data = ctx.client.get("/api/news/flash/list", params={"tag_id": tag, "seq": seq})
            items = list(_dict_items(_response_items(data)))
            if not items:
                break
            for item in items:
                item_id = item.get("id")
                if not item_id:
                    continue
                create_ms = item.get("create_time_ms")
                rows.append((
                    f"flash:{tag}:{item_id}",
                    ms_to_date(create_ms) if create_ms else None,
                    _ms_to_naive_dt(create_ms),
                    "flash",
                    f"tag_{tag}",
                    None,
                    item.get("title"),
                    item.get("summary"),
                    raw_json(item),
                ))
            last_seq = items[-1].get("seq")
            if last_seq is None:
                break
            next_seq = str(last_seq)
            if next_seq == seq:
                break
            seq = next_seq
    return replace_rows(ctx.conn, "event_items", EVENT_COLUMNS, rows)


def sync_hot_topics(ctx: SyncContext, pages: int = 2) -> int:
    rows: list[tuple[Any, ...]] = []
    params: dict[str, Any] = {"limit": 10}
    for _ in range(pages):
        data = ctx.client.get("/api/news/topic/hot-list", params=params)
        for item in _dict_items(_response_items(data)):
            topic_id = item.get("id")
            if not topic_id:
                continue
            created_at = item.get("source_created_at")
            trade_date = parse_date(created_at[:10]) if isinstance(created_at, str) else None
            if trade_date is None:
                trade_date = parse_date(created_at)
            event_time = None
            if isinstance(created_at, str):
                try:
                    event_time = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    event_time = None
            rows.append((
                f"topic:{topic_id}",
                trade_date,
                event_time,
                "hot_topic",
                item.get("type"),
                None,
                item.get("title"),
                item.get("propagation_chain"),
                raw_json(item),
            ))
        next_cursor = data.get("next_cursor") if isinstance(data, dict) else None
        if not isinstance(data, dict) or not data.get("has_more") or not next_cursor:
            break
        params = {"limit": 10, "cursor": next_cursor}
    return replace_rows(ctx.conn, "event_items", EVENT_COLUMNS, rows)


def _date_chunks(start_date: date, end_date: date, max_days: int = 3):
    current = start_date
    while current <= end_date:
        chunk_end = min(current + timedelta(days=max_days - 1), end_date)
        yield current, chunk_end
        current = chunk_end + timedelta(days=1)


def sync_news_anomaly(ctx: SyncContext, start_date: date, end_date: date) -> int:
    rows: list[tuple[Any, ...]] = []
    for chunk_start, chunk_end in _date_chunks(start_date, end_date):
        data = ctx.client.get(
            "/api/news/anomaly/analysis",
            params={
                "begin_date": chunk_start.isoformat(),
                "end_date": chunk_end.isoformat(),
            },
        )
        for item in _dict_items(_response_items(data)):
            analysis_id = item.get("analysis_id")
            if not analysis_id:
                continue
            ts_ms = (
                item.get("create_time")
                or item.get("last_anomaly_time")
                or item.get("first_publish_time")
            )
            event_day = ms_to_date(ts_ms) if ts_ms else chunk_start
            event_time = _ms_to_naive_dt(ts_ms) if ts_ms else None
            tag_code = item.get("tag_code")
            tag_name = item.get("tag_name")
            domain = item.get("domain")
            analysis_content = item.get("analysis_content")
            key_words = item.get("key_word_list")
            keywords_title = ""
            if isinstance(key_words, list):
                keywords_title = ",".join(str(word) for word in key_words if word is not None)
            title = (
                tag_name
                or keywords_title
                or (analysis_content or "")[:50]
            )
            rows.append((
                f"news_anomaly:{analysis_id}",
                event_day,
                event_time,
                "news_anomaly",
                tag_code or tag_name or domain,
                None,
                title,
                analysis_content,
                raw_json(item),
            ))
    return replace_rows(ctx.conn, "event_items", EVENT_COLUMNS, rows)


def sync_anomaly_reasons(ctx: SyncContext) -> int:
    data = ctx.client.get("/api/a-share/special-data/anomaly-analysis-list")
    timestamp = data.get("timestamp") if isinstance(data, dict) else None
    day = ms_to_date(timestamp) if timestamp else date.today()
    event_time = _ms_to_naive_dt(timestamp) if timestamp else None
    items = data.get("item") if isinstance(data, dict) else None
    rows: list[tuple[Any, ...]] = []
    for item in _dict_items(items if isinstance(items, list) else []):
        thscode = item.get("thscode")
        tag_name = item.get("tag_name")
        if not thscode or not tag_name:
            continue
        stock_name = item.get("stock_name") or ""
        rows.append((
            f"anomaly_reason:{day.isoformat()}:{thscode}:{tag_name}",
            day,
            event_time,
            "anomaly_reason",
            tag_name,
            thscode,
            f"{stock_name} {tag_name}".strip(),
            item.get("analysis_content"),
            raw_json(item),
        ))
    return replace_rows(ctx.conn, "event_items", EVENT_COLUMNS, rows)


def sync_all_events(ctx: SyncContext, trade_date: date | None = None) -> dict[str, int]:
    day = trade_date or date.today()
    counts: dict[str, int] = {
        "flash": sync_flash(ctx),
        "hot_topics": sync_hot_topics(ctx),
        "news_anomaly": sync_news_anomaly(ctx, day, day),
    }
    if day == date.today():
        counts["anomaly_reasons"] = sync_anomaly_reasons(ctx)
    return counts
