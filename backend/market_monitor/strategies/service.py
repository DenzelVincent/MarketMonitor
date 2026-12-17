from __future__ import annotations

import json
import uuid
from datetime import datetime

import duckdb

from market_monitor.llm.tools import TOOL_SCHEMAS, execute_tool
from market_monitor.store.repo import replace_rows
from market_monitor.strategies.memory import build_context, maybe_compress
from market_monitor.strategies.store import StrategyFileStore

STRATEGY_SYSTEM_PROMPT = (
    "你是选股策略会话助手，只能在已创建策略的会话中与用户讨论选股思路。"
    "可调用只读数据工具查询系统数据库中的客观指标；引用数据需来自工具结果，不得编造。"
    "在用户明确确认前不要假定策略已生效；用户确认后需整理策略定义（监测与选股目标、"
    "标的类型与范围、判断依据、输出要求、定时节奏）。所有内容仅供研究参考，非投资建议。"
)

DEFAULT_SCHEDULE = {"cron": "15:45", "intraday_monitor": False}


class StrategyNotFound(ValueError):
    pass


def get_strategy(conn: duckdb.DuckDBPyConnection, strategy_id: str) -> dict | None:
    cursor = conn.execute("SELECT * FROM strategies WHERE strategy_id = ?", [strategy_id])
    row = cursor.fetchone()
    if row is None:
        return None
    columns = [desc[0] for desc in cursor.description]
    return dict(zip(columns, row))


def _require_strategy(conn: duckdb.DuckDBPyConnection, strategy_id: str) -> dict:
    strategy = get_strategy(conn, strategy_id)
    if strategy is None:
        raise StrategyNotFound(f"策略不存在: {strategy_id}")
    return strategy


def _now() -> datetime:
    return datetime.now()


def _timestamp() -> str:
    return _now().isoformat(timespec="seconds")


def create_strategy(conn: duckdb.DuckDBPyConnection, store: StrategyFileStore, name: str) -> dict:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("策略名称不能为空")
    name = name.strip()
    strategy_id = "stg_" + uuid.uuid4().hex[:8]
    directory = store.strategy_dir(strategy_id)
    session_path = directory / "session.jsonl"
    if not session_path.exists():
        session_path.write_text("", encoding="utf-8")
    if not (directory / "memory.json").exists():
        store.save_memory(strategy_id, store.load_memory(strategy_id))
    created_at = _now()
    columns = [
        "strategy_id", "name", "status", "version", "schedule_json",
        "file_path", "created_at", "confirmed_at",
    ]
    row = [strategy_id, name, "draft", 0, None, str(directory), created_at, None]
    replace_rows(conn, "strategies", columns, [row])
    return {
        "strategy_id": strategy_id,
        "name": name,
        "status": "draft",
        "version": 0,
        "schedule_json": None,
        "file_path": str(directory),
        "created_at": created_at,
        "confirmed_at": None,
    }


def send_chat_message(
    conn: duckdb.DuckDBPyConnection,
    store: StrategyFileStore,
    llm_client,
    strategy_id: str,
    user_message: str,
    max_tool_rounds: int = 4,
) -> dict:
    strategy = _require_strategy(conn, strategy_id)
    if strategy.get("status") not in ("draft", "confirmed"):
        raise ValueError(f"策略状态不允许对话: {strategy.get('status')}")
    context = build_context(store, strategy_id)

    system_content = STRATEGY_SYSTEM_PROMPT
    if context["system_context"]:
        system_content += "\n\n" + context["system_context"]
    messages: list[dict] = [{"role": "system", "content": system_content}]
    messages.extend(
        {"role": entry["role"], "content": entry["content"]}
        for entry in context["session_messages"]
    )
    messages.append({"role": "user", "content": user_message})

    tool_records: list[dict] = []
    pending_entries: list[dict] = []
    reply = ""
    for _ in range(max(0, max_tool_rounds)):
        response = llm_client.chat(messages, tools=TOOL_SCHEMAS)
        if not response.tool_calls:
            reply = response.content or ""
            break
        messages.append({
            "role": "assistant",
            "content": response.content or "",
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments_json},
                }
                for call in response.tool_calls
            ],
        })
        for call in response.tool_calls:
            try:
                result = execute_tool(conn, call.name, call.arguments_json)
            except (ValueError, duckdb.Error) as exc:
                result = {"error": str(exc)}
            tool_records.append({
                "id": call.id,
                "name": call.name,
                "arguments": call.arguments_json,
            })
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "name": call.name,
                "content": json.dumps(result, ensure_ascii=False),
            })
            pending_entries.append({
                "role": "tool_summary",
                "type": "tool_summary",
                "tool_call_id": call.id,
                "name": call.name,
                "arguments": call.arguments_json,
                "timestamp": _timestamp(),
            })
    else:
        hint = "工具调用轮次超限，未能生成最终回复，请调整问题后重试。"
        pending_entries.append({
            "role": "system",
            "type": "tool_limit",
            "content": hint,
            "timestamp": _timestamp(),
        })
        reply = hint

    store.append_session(strategy_id, {
        "role": "user",
        "content": user_message,
        "timestamp": _timestamp(),
    })
    for entry in pending_entries:
        store.append_session(strategy_id, entry)
    store.append_session(strategy_id, {
        "role": "assistant",
        "content": reply,
        "timestamp": _timestamp(),
    })
    try:
        maybe_compress(store, strategy_id, llm_client)
    except Exception:
        pass
    return {
        "reply": reply,
        "tool_calls": tool_records,
        "session_entries": len(store.read_session(strategy_id)),
    }


def confirm_strategy(
    conn: duckdb.DuckDBPyConnection,
    store: StrategyFileStore,
    strategy_id: str,
    definition: dict,
    schedule: dict | None = None,
) -> dict:
    _require_strategy(conn, strategy_id)
    if not isinstance(definition, dict) or not definition:
        raise ValueError("策略定义必须是非空对象")
    if schedule is None:
        schedule = dict(DEFAULT_SCHEDULE)
    if not isinstance(schedule, dict):
        raise ValueError("调度配置必须是对象")
    from market_monitor.strategies.scheduler import parse_schedule_time

    parse_schedule_time(schedule)
    version = store.save_strategy_definition(strategy_id, definition, schedule)
    confirmed_at = _now()
    conn.execute(
        "UPDATE strategies SET status = 'confirmed', version = ?, schedule_json = ?, "
        "confirmed_at = ? WHERE strategy_id = ?",
        [version, json.dumps(schedule, ensure_ascii=False), confirmed_at, strategy_id],
    )
    store.append_session(strategy_id, {
        "type": "strategy_confirmed",
        "version": version,
        "definition": definition,
        "schedule": schedule,
        "timestamp": confirmed_at.isoformat(timespec="seconds"),
    })
    return {
        "strategy_id": strategy_id,
        "version": version,
        "status": "confirmed",
        "schedule": schedule,
    }
