from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Callable

import duckdb

MAX_LIMIT = 100

TOOL_SCHEMAS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "get_market_state",
            "description": "查询指定交易日的市场状态（风格、情绪、宽度、涨跌停等）；日期可选，默认最新交易日。",
            "parameters": {
                "type": "object",
                "properties": {
                    "trade_date": {"type": "string", "description": "交易日 YYYY-MM-DD，可选"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_sector_rankings",
            "description": "查询指定交易日的行业/概念板块指标排行，按 rank_20d 升序（缺失排后）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "trade_date": {"type": "string", "description": "交易日 YYYY-MM-DD，可选"},
                    "sector_type": {"type": "string", "description": "industry 或 concept，可选"},
                    "limit": {"type": "integer", "description": "返回条数，最大 100", "default": 10},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_sector_detail",
            "description": "查询单个板块指标、成分股指标摘要、对应 ETF 指标与龙头股池。",
            "parameters": {
                "type": "object",
                "properties": {
                    "sector_code": {"type": "string", "description": "板块指数代码"},
                    "trade_date": {"type": "string", "description": "交易日 YYYY-MM-DD，可选"},
                },
                "required": ["sector_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_stock_metrics",
            "description": "查询指定交易日的个股指标，可按 thscode 过滤。",
            "parameters": {
                "type": "object",
                "properties": {
                    "trade_date": {"type": "string", "description": "交易日 YYYY-MM-DD，可选"},
                    "thscode": {"type": "string", "description": "股票代码，可选"},
                    "limit": {"type": "integer", "description": "返回条数，最大 100", "default": 50},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_etf_metrics",
            "description": "查询指定交易日的 ETF 指标及对应指数映射。",
            "parameters": {
                "type": "object",
                "properties": {
                    "trade_date": {"type": "string", "description": "交易日 YYYY-MM-DD，可选"},
                    "limit": {"type": "integer", "description": "返回条数，最大 100", "default": 50},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_events",
            "description": "查询指定交易日的市场事件摘要（事件标题、关联代码、事件类型）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "trade_date": {"type": "string", "description": "交易日 YYYY-MM-DD，可选"},
                    "limit": {"type": "integer", "description": "返回条数，最大 100", "default": 20},
                },
            },
        },
    },
]


def _json_value(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _table_exists(conn: duckdb.DuckDBPyConnection, table: str) -> bool:
    row = conn.execute(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = ?", [table]
    ).fetchone()
    return bool(row and row[0])


def _fetch_dicts(conn: duckdb.DuckDBPyConnection, sql: str, params: list | None = None) -> list[dict]:
    cursor = conn.execute(sql, params or [])
    columns = [desc[0] for desc in cursor.description]
    return [
        {column: _json_value(value) for column, value in zip(columns, row)}
        for row in cursor.fetchall()
    ]


def _parse_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise ValueError(f"非法日期: {value}") from exc


def _parse_limit(value: Any, default: int) -> int:
    if value is None:
        return default
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"非法 limit: {value}") from exc
    return max(1, min(number, MAX_LIMIT))


def _latest_date(conn: duckdb.DuckDBPyConnection, table: str) -> date | None:
    if not _table_exists(conn, table):
        return None
    row = conn.execute(f"SELECT MAX(trade_date) FROM {table}").fetchone()
    return _parse_date(row[0]) if row and row[0] is not None else None


def _resolve_date(conn: duckdb.DuckDBPyConnection, table: str, trade_date: Any) -> date | None:
    return _parse_date(trade_date) or _latest_date(conn, table)


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


def _get_market_state(conn: duckdb.DuckDBPyConnection, trade_date: str | None = None) -> dict:
    if not _table_exists(conn, "market_state_daily"):
        return {}
    day = _resolve_date(conn, "market_state_daily", trade_date)
    if day is None:
        return {}
    rows = _fetch_dicts(
        conn, "SELECT * FROM market_state_daily WHERE trade_date = ?", [day]
    )
    return rows[0] if rows else {}


def _get_sector_rankings(
    conn: duckdb.DuckDBPyConnection,
    trade_date: str | None = None,
    sector_type: str | None = None,
    limit: int = 10,
) -> dict:
    day = _resolve_date(conn, "sector_metrics_daily", trade_date)
    if not _table_exists(conn, "sector_metrics_daily"):
        return {"trade_date": None, "items": []}
    if day is None:
        return {"trade_date": None, "items": []}
    top = _parse_limit(limit, 10)
    sql = (
        "SELECT sector_code, name, sector_type, pct_chg, ret_5d, ret_20d, "
        "rel_strength_20d, up_ratio, amount_share, vol_multiple_20d, dt_net_value, "
        "dt_org_net_value, hot_rank_count, event_count, rank_20d "
        "FROM sector_metrics_daily WHERE trade_date = ?"
    )
    params: list[Any] = [day]
    if sector_type:
        sql += " AND sector_type = ?"
        params.append(sector_type)
    sql += " ORDER BY rank_20d ASC NULLS LAST, sector_code ASC LIMIT ?"
    params.append(top)
    return {"trade_date": _iso(day), "items": _fetch_dicts(conn, sql, params)}


def _get_sector_detail(
    conn: duckdb.DuckDBPyConnection,
    sector_code: str,
    trade_date: str | None = None,
) -> dict:
    day = _resolve_date(conn, "sector_metrics_daily", trade_date)
    detail: dict[str, Any] = {"sector": {}, "stocks": [], "etfs": [], "leaders": []}
    if day is None:
        return detail

    if _table_exists(conn, "sector_metrics_daily"):
        rows = _fetch_dicts(
            conn,
            "SELECT * FROM sector_metrics_daily WHERE trade_date = ? AND sector_code = ?",
            [day, sector_code],
        )
        if rows:
            detail["sector"] = rows[0]

    if _table_exists(conn, "sector_constituents") and _table_exists(conn, "stock_metrics_daily"):
        effective = _fetch_dicts(
            conn,
            "SELECT MAX(effective_date) AS effective_date FROM sector_constituents "
            "WHERE index_code = ? AND effective_date <= ?",
            [sector_code, day],
        )
        effective_date = effective[0]["effective_date"] if effective else None
        if effective_date:
            detail["stocks"] = _fetch_dicts(
                conn,
                "SELECT s.trade_date, s.thscode, s.name, s.close, s.pct_chg, s.ret_5d, "
                "s.ret_20d, s.ret_60d, s.above_ma20, s.above_ma60, s.avg_turnover_20d, "
                "s.vol_multiple_20d FROM stock_metrics_daily s "
                "JOIN sector_constituents c ON c.thscode = s.thscode "
                "WHERE c.index_code = ? AND c.effective_date = ? AND s.trade_date = ? "
                "ORDER BY s.thscode LIMIT ?",
                [sector_code, effective_date, day, MAX_LIMIT],
            )

    if _table_exists(conn, "etf_metrics_daily") and _table_exists(conn, "etf_mapping"):
        detail["etfs"] = _fetch_dicts(
            conn,
            "SELECT e.trade_date, e.thscode, e.name, "
            "COALESCE(m.index_code, e.index_code) AS index_code, e.close, e.pct_chg, "
            "e.ret_5d, e.ret_20d, e.rel_strength_20d, e.vol_multiple_5d, "
            "e.vol_multiple_20d, e.turnover "
            "FROM etf_metrics_daily e JOIN etf_mapping m ON m.etf_code = e.thscode "
            "WHERE m.index_code = ? AND e.trade_date = ? ORDER BY e.thscode LIMIT ?",
            [sector_code, day, MAX_LIMIT],
        )

    if _table_exists(conn, "leader_pool"):
        detail["leaders"] = _fetch_dicts(
            conn,
            "SELECT trade_date, sector_code, thscode, name, rank, avg_turnover_20d, ret_20d "
            "FROM leader_pool WHERE trade_date = ? AND sector_code = ? "
            "ORDER BY rank ASC NULLS LAST, thscode ASC LIMIT ?",
            [day, sector_code, MAX_LIMIT],
        )
    return detail


def _get_stock_metrics(
    conn: duckdb.DuckDBPyConnection,
    trade_date: str | None = None,
    thscode: str | None = None,
    limit: int = 50,
) -> dict:
    day = _resolve_date(conn, "stock_metrics_daily", trade_date)
    if not _table_exists(conn, "stock_metrics_daily") or day is None:
        return {"trade_date": _iso(day), "items": []}
    sql = "SELECT * FROM stock_metrics_daily WHERE trade_date = ?"
    params: list[Any] = [day]
    if thscode:
        sql += " AND thscode = ?"
        params.append(thscode)
    sql += " ORDER BY thscode ASC LIMIT ?"
    params.append(_parse_limit(limit, 50))
    return {"trade_date": _iso(day), "items": _fetch_dicts(conn, sql, params)}


def _get_etf_metrics(
    conn: duckdb.DuckDBPyConnection,
    trade_date: str | None = None,
    limit: int = 50,
) -> dict:
    day = _resolve_date(conn, "etf_metrics_daily", trade_date)
    if not _table_exists(conn, "etf_metrics_daily") or day is None:
        return {"trade_date": _iso(day), "items": []}
    if _table_exists(conn, "etf_mapping"):
        sql = (
            "SELECT e.trade_date, e.thscode, e.name, "
            "COALESCE(m.index_code, e.index_code) AS index_code, e.close, e.pct_chg, "
            "e.ret_5d, e.ret_20d, e.rel_strength_20d, e.vol_multiple_5d, "
            "e.vol_multiple_20d, e.turnover "
            "FROM etf_metrics_daily e LEFT JOIN etf_mapping m ON m.etf_code = e.thscode "
            "WHERE e.trade_date = ? ORDER BY e.thscode ASC LIMIT ?"
        )
    else:
        sql = "SELECT * FROM etf_metrics_daily WHERE trade_date = ? ORDER BY thscode ASC LIMIT ?"
    params = [day, _parse_limit(limit, 50)]
    return {"trade_date": _iso(day), "items": _fetch_dicts(conn, sql, params)}


def _get_events(
    conn: duckdb.DuckDBPyConnection,
    trade_date: str | None = None,
    limit: int = 20,
) -> dict:
    day = _resolve_date(conn, "event_items", trade_date)
    if not _table_exists(conn, "event_items") or day is None:
        return {"trade_date": _iso(day), "items": []}
    items = _fetch_dicts(
        conn,
        "SELECT event_id, title, thscode, event_type FROM event_items "
        "WHERE trade_date = ? ORDER BY event_time ASC NULLS LAST, event_id ASC LIMIT ?",
        [day, _parse_limit(limit, 20)],
    )
    return {"trade_date": _iso(day), "items": items}


_HANDLERS: dict[str, Callable[..., dict]] = {
    "get_market_state": _get_market_state,
    "get_sector_rankings": _get_sector_rankings,
    "get_sector_detail": _get_sector_detail,
    "get_stock_metrics": _get_stock_metrics,
    "get_etf_metrics": _get_etf_metrics,
    "get_events": _get_events,
}


def execute_tool(conn: duckdb.DuckDBPyConnection, name: str, arguments: dict | str | None = None) -> dict:
    if name not in _HANDLERS:
        raise ValueError(f"未知工具: {name}")
    if arguments is None:
        args: Any = {}
    elif isinstance(arguments, str):
        if not arguments.strip():
            args = {}
        else:
            try:
                args = json.loads(arguments)
            except json.JSONDecodeError as exc:
                raise ValueError(f"工具参数不是合法 JSON: {exc}") from exc
    elif isinstance(arguments, dict):
        args = arguments
    else:
        raise ValueError("工具参数必须是 dict 或 JSON 字符串")
    if not isinstance(args, dict):
        raise ValueError("工具参数必须是 JSON 对象")
    try:
        result = _HANDLERS[name](conn, **args)
    except TypeError as exc:
        raise ValueError(f"invalid arguments for {name}: {exc}") from exc
    json.dumps(result, ensure_ascii=False)
    return result
