from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

import duckdb
from fastapi import Depends, HTTPException, Request

from market_monitor.config import Settings
from market_monitor.store.schema import init_db
from market_monitor.strategies.store import StrategyFileStore

DEFAULT_DB_PATH = "/data/market.duckdb"
_INITIALIZED_DB_PATHS: set[str] = set()


@dataclass
class ApiContext:
    db_path: Path
    strategies_dir: Path
    settings: Settings | None = None
    llm_client_factory: Callable[[], Any] | None = None
    frontend_dist: Path | None = None

    def make_store(self) -> StrategyFileStore:
        return StrategyFileStore(self.strategies_dir)


def get_api_context(request: Request) -> ApiContext:
    context = getattr(request.app.state, "api_context", None)
    if context is None:
        raise HTTPException(status_code=503, detail="API 上下文未初始化")
    return context


def get_conn(context: ApiContext = Depends(get_api_context)):
    key = str(Path(context.db_path).resolve())
    if key in _INITIALIZED_DB_PATHS:
        conn = duckdb.connect(str(context.db_path))
    else:
        conn = init_db(context.db_path)
        _INITIALIZED_DB_PATHS.add(key)
    try:
        yield conn
    finally:
        conn.close()


def resolve_db_path(settings: Settings | None = None) -> Path:
    if settings is not None and settings.db_path:
        return Path(settings.db_path)
    return Path(os.environ.get("MARKET_MONITOR_DB_PATH", DEFAULT_DB_PATH))


def resolve_strategies_dir(db_path: Path, settings: Settings | None = None) -> Path:
    if settings is not None and settings.strategies_dir:
        return Path(settings.strategies_dir)
    env_value = os.environ.get("MARKET_MONITOR_STRATEGIES_DIR")
    if env_value:
        return Path(env_value)
    return db_path.parent / "strategies"


def serialize_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def serialize_row(row: dict[str, Any]) -> dict[str, Any]:
    return {key: serialize_value(value) for key, value in row.items()}


def fetch_rows(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    params: list[Any] | None = None,
) -> list[dict[str, Any]]:
    cursor = conn.execute(sql, params or [])
    columns = [desc[0] for desc in cursor.description]
    return [serialize_row(dict(zip(columns, row))) for row in cursor.fetchall()]


def fetch_one(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    params: list[Any] | None = None,
) -> dict[str, Any] | None:
    rows = fetch_rows(conn, sql, params)
    return rows[0] if rows else None


def parse_trade_date(value: str | None) -> date | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="trade_date 格式应为 YYYY-MM-DD") from exc


def parse_json_field(value: Any) -> Any:
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return json.loads(text)
        except ValueError:
            return value
    return value
