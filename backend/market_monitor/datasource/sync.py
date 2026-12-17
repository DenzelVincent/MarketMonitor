from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

import duckdb

from market_monitor.config import Settings
from market_monitor.datasource.client import ApiError, HithinkClient

logger = logging.getLogger(__name__)


@dataclass
class SyncContext:
    conn: duckdb.DuckDBPyConnection
    client: HithinkClient | None
    settings: Settings | None


def run_job(
    ctx: SyncContext,
    job_name: str,
    trade_date: str | None,
    fn: Callable[[SyncContext], Any],
) -> bool:
    started_at = datetime.now()
    status = "success"
    error: str | None = None
    request_id: str | None = None
    try:
        fn(ctx)
    except ApiError as exc:
        status = "failed"
        error = str(exc)
        request_id = exc.request_id
    except Exception as exc:  # noqa: BLE001 - record any task failure
        logger.exception("job failed job=%s trade_date=%s", job_name, trade_date)
        status = "failed"
        error = repr(exc)
    finished_at = datetime.now()
    ctx.conn.execute(
        "INSERT INTO job_runs (job_name, trade_date, status, started_at, finished_at, error, request_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [job_name, trade_date, status, started_at, finished_at, error, request_id],
    )
    return status == "success"
