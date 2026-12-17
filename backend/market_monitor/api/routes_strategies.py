from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from market_monitor.api.deps import (
    ApiContext,
    fetch_rows,
    get_api_context,
    get_conn,
    parse_json_field,
    parse_trade_date,
    resolve_effective_settings,
    serialize_row,
)
from market_monitor.strategies.runner import run_strategy
from market_monitor.strategies.service import (
    StrategyNotFound,
    confirm_strategy,
    create_strategy,
    get_strategy,
    send_chat_message,
)

router = APIRouter(prefix="/api/strategies", tags=["strategies"])


class StrategyCreate(BaseModel):
    name: str


class ChatRequest(BaseModel):
    message: str


class ConfirmRequest(BaseModel):
    definition: dict[str, Any]
    schedule: dict[str, Any] | None = None


class RunRequest(BaseModel):
    trade_date: str | None = None


def _normalize_strategy(record: dict[str, Any]) -> dict[str, Any]:
    item = serialize_row(record)
    parsed = parse_json_field(record.get("schedule_json"))
    item["schedule_json"] = parsed
    item["schedule"] = parsed
    return item


def _require_strategy(conn, strategy_id: str) -> dict[str, Any]:
    strategy = get_strategy(conn, strategy_id)
    if strategy is None:
        raise HTTPException(status_code=404, detail="策略不存在")
    return strategy


def _close_quietly(client: Any) -> None:
    close = getattr(client, "close", None)
    if callable(close):
        close()


def _llm_configured(context: ApiContext) -> None:
    if context.llm_client_factory is not None:
        return
    effective = resolve_effective_settings(context)
    if not (effective.llm_base_url and effective.llm_model):
        raise HTTPException(status_code=503, detail="LLM 未配置")


def _build_llm_client(context: ApiContext) -> Any:
    if context.llm_client_factory is not None:
        return context.llm_client_factory()
    from market_monitor.llm.client import OpenAiCompatClient

    effective = resolve_effective_settings(context)
    return OpenAiCompatClient(effective)


@router.get("")
def list_strategies(conn=Depends(get_conn)) -> list[dict[str, Any]]:
    rows = fetch_rows(
        conn,
        "SELECT * FROM strategies ORDER BY created_at ASC NULLS LAST, strategy_id ASC",
    )
    return [_normalize_strategy(row) for row in rows]


@router.post("")
def create_strategy_route(
    payload: StrategyCreate,
    context: ApiContext = Depends(get_api_context),
    conn=Depends(get_conn),
) -> dict[str, Any]:
    store = context.make_store()
    try:
        record = create_strategy(conn, store, payload.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _normalize_strategy(record)


@router.get("/{strategy_id}")
def get_strategy_route(
    strategy_id: str,
    context: ApiContext = Depends(get_api_context),
    conn=Depends(get_conn),
) -> dict[str, Any]:
    record = _require_strategy(conn, strategy_id)
    store = context.make_store()
    try:
        yaml_path = store.root / strategy_id / "strategy.yaml"
        strategy_yaml = yaml_path.read_text(encoding="utf-8") if yaml_path.exists() else None
        memory = store.load_memory(strategy_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "strategy": _normalize_strategy(record),
        "strategy_yaml": strategy_yaml,
        "memory": memory,
    }


@router.post("/{strategy_id}/chat")
def chat_route(
    strategy_id: str,
    payload: ChatRequest,
    context: ApiContext = Depends(get_api_context),
    conn=Depends(get_conn),
) -> dict[str, Any]:
    _require_strategy(conn, strategy_id)
    _llm_configured(context)
    if not isinstance(payload.message, str) or not payload.message.strip():
        raise HTTPException(status_code=400, detail="消息不能为空")
    store = context.make_store()
    client = _build_llm_client(context)
    try:
        return send_chat_message(conn, store, client, strategy_id, payload.message)
    except StrategyNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        _close_quietly(client)


@router.post("/{strategy_id}/confirm")
def confirm_route(
    strategy_id: str,
    payload: ConfirmRequest,
    context: ApiContext = Depends(get_api_context),
    conn=Depends(get_conn),
) -> dict[str, Any]:
    _require_strategy(conn, strategy_id)
    store = context.make_store()
    try:
        return confirm_strategy(
            conn, store, strategy_id, payload.definition, payload.schedule
        )
    except StrategyNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{strategy_id}/run")
def run_route(
    strategy_id: str,
    payload: RunRequest | None = None,
    context: ApiContext = Depends(get_api_context),
    conn=Depends(get_conn),
) -> dict[str, Any]:
    _require_strategy(conn, strategy_id)
    _llm_configured(context)
    raw_date = payload.trade_date if payload is not None else None
    day = parse_trade_date(raw_date) or date.today()
    store = context.make_store()
    client = _build_llm_client(context)
    try:
        return run_strategy(conn, store, client, strategy_id, day, trigger="manual")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        _close_quietly(client)


@router.get("/{strategy_id}/runs")
def list_runs(
    strategy_id: str,
    limit: int = Query(default=20, ge=1, le=1000),
    conn=Depends(get_conn),
) -> list[dict[str, Any]]:
    _require_strategy(conn, strategy_id)
    return fetch_rows(
        conn,
        "SELECT * FROM strategy_runs WHERE strategy_id = ? "
        "ORDER BY started_at DESC NULLS LAST, run_id DESC LIMIT ?",
        [strategy_id, limit],
    )


@router.get("/{strategy_id}/candidates")
def list_candidates(
    strategy_id: str,
    run_id: str | None = Query(default=None),
    trade_date: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    conn=Depends(get_conn),
) -> list[dict[str, Any]]:
    _require_strategy(conn, strategy_id)
    day = parse_trade_date(trade_date)
    sql = "SELECT * FROM strategy_candidates WHERE strategy_id = ?"
    params: list[Any] = [strategy_id]
    if run_id:
        sql += " AND run_id = ?"
        params.append(run_id)
    if day is not None:
        sql += " AND trade_date = ?"
        params.append(day)
    sql += " ORDER BY trade_date DESC NULLS LAST, candidate_id ASC LIMIT ?"
    params.append(limit)
    rows = fetch_rows(conn, sql, params)
    for row in rows:
        parsed = parse_json_field(row.get("evidence_json"))
        row["evidence_json"] = parsed
        row["evidence"] = parsed
    return rows


@router.get("/{strategy_id}/reports")
def list_reports(
    strategy_id: str,
    limit: int = Query(default=20, ge=1, le=1000),
    conn=Depends(get_conn),
) -> list[dict[str, Any]]:
    _require_strategy(conn, strategy_id)
    rows = fetch_rows(
        conn,
        "SELECT * FROM strategy_reports WHERE strategy_id = ? "
        "ORDER BY report_time DESC NULLS LAST, report_id DESC LIMIT ?",
        [strategy_id, limit],
    )
    for row in rows:
        parsed = parse_json_field(row.get("changes_json"))
        row["changes_json"] = parsed
        row["changes"] = parsed
    return rows
