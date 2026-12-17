from __future__ import annotations

import json
import re
from datetime import date

import duckdb
from apscheduler.triggers.cron import CronTrigger

from market_monitor.strategies.runner import run_strategy
from market_monitor.strategies.store import StrategyFileStore

DEFAULT_CRON = "15:45"
_CRON_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


def parse_schedule_time(schedule: dict) -> tuple[int, int]:
    if not isinstance(schedule, dict):
        raise ValueError("调度配置必须是对象")
    cron = schedule.get("cron")
    if cron is None:
        cron = DEFAULT_CRON
    if not isinstance(cron, str):
        raise ValueError(f"非法 cron 时间: {cron!r}")
    match = _CRON_RE.match(cron.strip())
    if not match:
        raise ValueError(f"非法 cron 时间: {cron!r}")
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"非法 cron 时间: {cron!r}")
    return hour, minute


def list_confirmed_strategies(conn: duckdb.DuckDBPyConnection) -> list[dict]:
    cursor = conn.execute(
        "SELECT strategy_id, name, status, version, schedule_json, file_path, "
        "created_at, confirmed_at FROM strategies WHERE status = 'confirmed' "
        "ORDER BY created_at ASC, strategy_id ASC"
    )
    columns = [desc[0] for desc in cursor.description]
    strategies: list[dict] = []
    for row in cursor.fetchall():
        item = dict(zip(columns, row))
        schedule_json = item.get("schedule_json")
        item["schedule"] = json.loads(schedule_json) if schedule_json else {}
        strategies.append(item)
    return strategies


def register_strategy_jobs(
    scheduler,
    conn: duckdb.DuckDBPyConnection,
    store: StrategyFileStore,
    llm_client_factory,
    job_func=None,
) -> list[str]:
    registered: list[str] = []
    for strategy in list_confirmed_strategies(conn):
        strategy_id = strategy["strategy_id"]
        hour, minute = parse_schedule_time(strategy.get("schedule") or {})
        job_id = f"strategy:{strategy_id}"
        get_job = getattr(scheduler, "get_job", None)
        if not callable(get_job) or get_job(job_id) is not None:
            try:
                scheduler.remove_job(job_id)
            except Exception:
                pass
        if job_func is None:
            def job(sid: str = strategy_id) -> None:
                client = llm_client_factory()
                try:
                    run_strategy(
                        conn, store, client, sid, date.today(),
                        trigger="scheduled",
                    )
                finally:
                    close = getattr(client, "close", None)
                    if callable(close):
                        close()
        else:
            def job(sid: str = strategy_id) -> None:
                job_func(sid)
        scheduler.add_job(job, trigger=CronTrigger(hour=hour, minute=minute), id=job_id)
        registered.append(job_id)
    return registered
