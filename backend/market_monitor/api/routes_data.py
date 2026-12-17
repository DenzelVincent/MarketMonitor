from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel

from market_monitor.api.deps import (
    ApiContext,
    fetch_one,
    fetch_rows,
    get_api_context,
    get_conn,
    parse_trade_date,
)
from market_monitor.tracking.backfill import backfill_returns
from market_monitor.tracking.stats import summarize_returns

router = APIRouter(prefix="/api", tags=["data"])


class BackfillRequest(BaseModel):
    date: str | None = None


def _latest_date(conn, table: str, where: str = "", params: list[Any] | None = None) -> date | None:
    sql = f"SELECT MAX(trade_date) FROM {table}"
    if where:
        sql += f" WHERE {where}"
    row = conn.execute(sql, params or []).fetchone()
    if row is None or row[0] is None:
        return None
    return row[0]


@router.get("/market/state")
def get_market_state(
    trade_date: str | None = Query(default=None),
    conn=Depends(get_conn),
) -> dict[str, Any]:
    day = parse_trade_date(trade_date)
    if day is None:
        day = _latest_date(conn, "market_state_daily")
    if day is None:
        raise HTTPException(status_code=404, detail="无市场状态数据")
    row = fetch_one(conn, "SELECT * FROM market_state_daily WHERE trade_date = ?", [day])
    if row is None:
        raise HTTPException(status_code=404, detail="无市场状态数据")
    return row


@router.get("/sectors")
def list_sectors(
    trade_date: str | None = Query(default=None),
    sector_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=1000),
    conn=Depends(get_conn),
) -> list[dict[str, Any]]:
    day = parse_trade_date(trade_date)
    if day is None:
        day = _latest_date(conn, "sector_metrics_daily")
    if day is None:
        return []
    sql = "SELECT * FROM sector_metrics_daily WHERE trade_date = ?"
    params: list[Any] = [day]
    if sector_type:
        sql += " AND sector_type = ?"
        params.append(sector_type)
    sql += " ORDER BY rank_20d ASC NULLS LAST, sector_code ASC LIMIT ?"
    params.append(limit)
    return fetch_rows(conn, sql, params)


@router.get("/sectors/{sector_code}")
def get_sector_detail(
    sector_code: str,
    trade_date: str | None = Query(default=None),
    conn=Depends(get_conn),
) -> dict[str, Any]:
    day = parse_trade_date(trade_date)
    if day is None:
        day = _latest_date(conn, "sector_metrics_daily", "sector_code = ?", [sector_code])
    if day is None:
        raise HTTPException(status_code=404, detail="板块不存在")
    sector = fetch_one(
        conn,
        "SELECT * FROM sector_metrics_daily WHERE sector_code = ? AND trade_date = ?",
        [sector_code, day],
    )
    if sector is None:
        raise HTTPException(status_code=404, detail="板块不存在")

    constituents = fetch_rows(
        conn,
        "SELECT sm.* FROM stock_metrics_daily sm "
        "JOIN sector_constituents sc ON sc.thscode = sm.thscode "
        "WHERE sc.index_code = ? AND sm.trade_date = ? AND sc.effective_date = ("
        "SELECT MAX(effective_date) FROM sector_constituents "
        "WHERE index_code = ? AND effective_date <= ?) "
        "ORDER BY sm.pct_chg DESC NULLS LAST, sm.thscode ASC",
        [sector_code, day, sector_code, day],
    )
    etfs = fetch_rows(
        conn,
        "SELECT em.* FROM etf_metrics_daily em "
        "JOIN etf_mapping m ON m.etf_code = em.thscode "
        "WHERE m.index_code = ? AND em.trade_date = ? "
        "ORDER BY em.thscode ASC",
        [sector_code, day],
    )
    leaders = fetch_rows(
        conn,
        "SELECT * FROM leader_pool WHERE sector_code = ? AND trade_date = ? "
        "ORDER BY rank ASC NULLS LAST, thscode ASC",
        [sector_code, day],
    )
    return {
        "trade_date": day.isoformat(),
        "sector": sector,
        "constituents": constituents,
        "etfs": etfs,
        "leaders": leaders,
    }


@router.get("/etfs")
def list_etfs(
    trade_date: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=1000),
    conn=Depends(get_conn),
) -> list[dict[str, Any]]:
    day = parse_trade_date(trade_date)
    if day is None:
        day = _latest_date(conn, "etf_metrics_daily")
    if day is None:
        return []
    return fetch_rows(
        conn,
        "SELECT * FROM etf_metrics_daily WHERE trade_date = ? "
        "ORDER BY thscode ASC LIMIT ?",
        [day, limit],
    )


@router.get("/events")
def list_events(
    trade_date: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=1000),
    conn=Depends(get_conn),
) -> list[dict[str, Any]]:
    day = parse_trade_date(trade_date)
    if day is None:
        day = _latest_date(conn, "event_items")
    if day is None:
        return []
    return fetch_rows(
        conn,
        "SELECT * FROM event_items WHERE trade_date = ? "
        "ORDER BY event_time DESC NULLS LAST, event_id ASC LIMIT ?",
        [day, limit],
    )


@router.get("/jobs")
def list_jobs(
    limit: int = Query(default=20, ge=1, le=1000),
    conn=Depends(get_conn),
) -> list[dict[str, Any]]:
    return fetch_rows(
        conn,
        "SELECT * FROM job_runs ORDER BY started_at DESC NULLS LAST LIMIT ?",
        [limit],
    )


@router.post("/jobs/backfill-returns")
def trigger_backfill_returns(
    payload: BackfillRequest | None = Body(default=None),
    context: ApiContext = Depends(get_api_context),
    conn=Depends(get_conn),
) -> dict[str, Any]:
    if context.settings is None:
        raise HTTPException(status_code=503, detail="配置未注入")
    day = parse_trade_date(payload.date if payload is not None else None)
    written = backfill_returns(conn, trade_date=day)
    return {
        "written": written,
        "trade_date": day.isoformat() if day is not None else None,
    }


@router.get("/alerts")
def list_alerts(
    limit: int = Query(default=50, ge=1, le=1000),
    conn=Depends(get_conn),
) -> list[dict[str, Any]]:
    return fetch_rows(
        conn,
        "SELECT * FROM alerts_log ORDER BY created_at DESC NULLS LAST, alert_id DESC LIMIT ?",
        [limit],
    )


@router.get("/tracking/summary")
def tracking_summary(
    strategy_id: str | None = Query(default=None),
    horizon_days: int = Query(default=5, ge=1, le=250),
    conn=Depends(get_conn),
) -> dict[str, Any]:
    return summarize_returns(conn, strategy_id=strategy_id or None, horizon_days=horizon_days)
