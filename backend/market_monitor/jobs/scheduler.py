from __future__ import annotations

import json
import os
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

import yaml
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from market_monitor.config import Settings
from market_monitor.datasource.sync import SyncContext
from market_monitor.indicators.pipeline import compute_daily_indicators
from market_monitor.store.repo import replace_rows
from market_monitor.strategies.runner import run_strategy
from market_monitor.strategies.scheduler import register_strategy_jobs
from market_monitor.strategies.store import StrategyFileStore
from market_monitor.syncers.prices import sync_snapshot
from market_monitor.tracking.backfill import backfill_returns

DEFAULT_POLL_TIMES = [
    "10:00", "10:30", "11:00", "11:30",
    "13:30", "14:00", "14:30", "14:50",
]
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


def _parse_hhmm(value: Any) -> tuple[int, int] | None:
    if not isinstance(value, str):
        return None
    match = _TIME_RE.match(value.strip())
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour, minute


def load_poll_times(config_dir: Path | str | None = None) -> list[str]:
    if config_dir is None:
        config_dir = os.environ.get("MARKET_MONITOR_CONFIG_DIR", "config")
    path = Path(config_dir) / "alerts.yaml"
    if not path.exists():
        return list(DEFAULT_POLL_TIMES)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return list(DEFAULT_POLL_TIMES)
    times = raw.get("poll_times") if isinstance(raw, dict) else None
    if not isinstance(times, list):
        return list(DEFAULT_POLL_TIMES)
    valid: list[str] = []
    for item in times:
        if _parse_hhmm(item) is not None:
            text = str(item).strip()
            if text not in valid:
                valid.append(text)
    return valid or list(DEFAULT_POLL_TIMES)


def _resolve_timezone(settings: Settings):
    timezone_name = getattr(settings, "timezone", None)
    if not timezone_name:
        return None
    try:
        return ZoneInfo(str(timezone_name))
    except Exception:
        return None


def _close_quietly(obj: Any) -> None:
    close = getattr(obj, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass


def daily_indicators_job(
    conn_factory: Callable[[], Any],
    settings: Settings,
    trade_date: date | None = None,
) -> dict[str, int]:
    day = trade_date or date.today()
    conn = conn_factory()
    try:
        return compute_daily_indicators(conn, day)
    finally:
        _close_quietly(conn)


def daily_backfill_job(
    conn_factory: Callable[[], Any],
    settings: Settings,
    trade_date: date | None = None,
) -> int:
    conn = conn_factory()
    try:
        return backfill_returns(conn, trade_date=trade_date)
    finally:
        _close_quietly(conn)


def _intraday_stats(conn: Any, poll_ts: datetime) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT change_pct FROM snapshots WHERE poll_time = ?",
        [poll_ts],
    ).fetchall()
    changes = [row[0] for row in rows if row[0] is not None]
    total = len(rows)
    up_count = sum(1 for value in changes if value > 0)
    down_count = sum(1 for value in changes if value < 0)
    flat_count = sum(1 for value in changes if value == 0)
    return {
        "trade_date": poll_ts.date().isoformat(),
        "poll_time": poll_ts.isoformat(timespec="seconds"),
        "total": total,
        "up_count": up_count,
        "down_count": down_count,
        "flat_count": flat_count,
        "up_ratio": (up_count / len(changes)) if changes else None,
        "avg_change_pct": (sum(changes) / len(changes)) if changes else None,
        "snapshot_count": total,
    }


def _normalize_poll_ts(now: datetime | None, settings: Settings) -> datetime:
    poll_ts = now or datetime.now()
    if poll_ts.tzinfo is not None:
        tz = _resolve_timezone(settings)
        if tz is not None:
            poll_ts = poll_ts.astimezone(tz)
        poll_ts = poll_ts.replace(tzinfo=None)
    return poll_ts


def intraday_poll(
    conn_factory: Callable[[], Any],
    settings: Settings,
    client_factory: Callable[[Settings], Any] | None = None,
    now: datetime | None = None,
    llm_client_factory: Callable[[], Any] | None = None,
    store: StrategyFileStore | None = None,
) -> dict[str, Any]:
    poll_ts = _normalize_poll_ts(now, settings)
    conn = conn_factory()
    stock_client = None
    try:
        if client_factory is not None:
            stock_client = client_factory(settings)
        else:
            from market_monitor.datasource.client import HithinkClient

            stock_client = HithinkClient(settings)
        ctx = SyncContext(conn=conn, client=stock_client, settings=settings)
        sync_snapshot(ctx, poll_ts)
        stats = _intraday_stats(conn, poll_ts)
        replace_rows(
            conn,
            "intraday_state",
            ["trade_date", "poll_time", "state_json"],
            [[poll_ts.date(), poll_ts, json.dumps(stats, ensure_ascii=False)]],
        )
        return stats
    finally:
        if stock_client is not None:
            _close_quietly(stock_client)
        _close_quietly(conn)


def _make_strategy_job(
    conn_factory: Callable[[], Any],
    store: StrategyFileStore,
    llm_client_factory: Callable[[], Any] | None,
) -> Callable[[str], None]:
    def job(strategy_id: str) -> None:
        conn = conn_factory()
        client = None
        try:
            if llm_client_factory is None:
                raise RuntimeError("LLM 未配置")
            client = llm_client_factory()
            run_strategy(conn, store, client, strategy_id, date.today(), trigger="scheduled")
        finally:
            if client is not None:
                _close_quietly(client)
            _close_quietly(conn)

    return job


def build_background_scheduler(
    conn_factory: Callable[[], Any],
    settings: Settings,
    store: StrategyFileStore,
    llm_client_factory: Callable[[], Any] | None,
    config_dir: Path | str | None = None,
    scheduler: Any | None = None,
    stock_client_factory: Callable[[Settings], Any] | None = None,
) -> Any:
    tz = _resolve_timezone(settings)
    if scheduler is None:
        if tz is not None:
            scheduler = BackgroundScheduler(timezone=tz)
        else:
            scheduler = BackgroundScheduler()

    scheduler.add_job(
        lambda: daily_indicators_job(conn_factory, settings),
        trigger=CronTrigger(hour=15, minute=45, timezone=tz),
        id="daily_indicators",
        replace_existing=True,
    )
    scheduler.add_job(
        lambda: daily_backfill_job(conn_factory, settings),
        trigger=CronTrigger(hour=16, minute=0, timezone=tz),
        id="daily_backfill_returns",
        replace_existing=True,
    )

    if llm_client_factory is not None:
        strategy_job = _make_strategy_job(conn_factory, store, llm_client_factory)
        registration_conn = conn_factory()
        try:
            register_strategy_jobs(
                scheduler,
                registration_conn,
                store,
                llm_client_factory,
                job_func=strategy_job,
            )
        finally:
            _close_quietly(registration_conn)

    for poll_time in load_poll_times(config_dir):
        parsed = _parse_hhmm(poll_time)
        if parsed is None:
            continue
        hour, minute = parsed
        scheduler.add_job(
            lambda: intraday_poll(
                conn_factory,
                settings,
                client_factory=stock_client_factory,
                llm_client_factory=llm_client_factory,
                store=store,
            ),
            trigger=CronTrigger(
                day_of_week="mon-fri", hour=hour, minute=minute, timezone=tz
            ),
            id=f"intraday_poll:{poll_time}",
            replace_existing=True,
        )
    return scheduler
