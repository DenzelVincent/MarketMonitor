from __future__ import annotations

import json
import time
import uuid
from datetime import date, datetime

import duckdb

from market_monitor.llm.tools import TOOL_SCHEMAS, execute_tool
from market_monitor.store.repo import replace_rows
from market_monitor.strategies.memory import build_context, maybe_compress
from market_monitor.strategies.output import (
    OutputValidationError,
    extract_json,
    validate_strategy_output,
)
from market_monitor.strategies.service import get_strategy
from market_monitor.strategies.store import StrategyFileStore

RUNNER_SYSTEM_PROMPT = (
    "你是选股策略执行器。根据下方策略定义与策略记忆，调用只读数据工具查询系统数据库中的客观指标，"
    "筛选行业、概念、ETF 或股票候选。只能引用工具返回的数据，不得编造。"
    "最终必须仅输出一个严格 JSON 对象，结构为："
    '{"summary": "市场与板块监测摘要（非空）", '
    '"candidates": [{"target_type": "industry|concept|etf|stock", "code": "代码", '
    '"grade": "观察|关注|候选", "reason": "理由", "evidence": []}], '
    '"changes": [], "risks": "风险与口径提示"}。'
    "code 必须来自工具查询结果且存在于系统目录；结果仅供研究参考，非投资建议。"
)

LLM_CALL_COLUMNS = [
    "call_id", "strategy_id", "run_id", "model", "prompt_tokens", "completion_tokens",
    "latency_ms", "status", "request_id", "created_at",
]
RUN_COLUMNS = [
    "run_id", "strategy_id", "strategy_version", "trade_date", "trigger", "status",
    "started_at", "finished_at", "model", "call_count", "prompt_tokens",
    "completion_tokens", "summary", "error",
]
CANDIDATE_COLUMNS = [
    "candidate_id", "strategy_id", "run_id", "strategy_version", "trade_date",
    "target_type", "code", "name", "grade", "reason", "evidence_json",
]
REPORT_COLUMNS = [
    "report_id", "strategy_id", "run_id", "trade_date", "report_time",
    "summary", "changes_json", "risks", "raw_json",
]


class _RunState:
    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        llm_client,
        strategy_id: str,
        run_id: str,
        model: str,
    ) -> None:
        self.conn = conn
        self.llm_client = llm_client
        self.strategy_id = strategy_id
        self.run_id = run_id
        self.model = model
        self.call_count = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0

    def chat(self, messages: list[dict], tools: list[dict] | None = None):
        call_id = "call_" + uuid.uuid4().hex[:12]
        created_at = datetime.now()
        started = time.monotonic()
        try:
            response = self.llm_client.chat(messages, tools=tools)
        except Exception:
            latency = int((time.monotonic() - started) * 1000)
            self._record(call_id, self.model, 0, 0, latency, "error", created_at)
            raise
        latency = int((time.monotonic() - started) * 1000)
        if getattr(response, "model", ""):
            self.model = response.model
        self.call_count += 1
        self.prompt_tokens += int(response.prompt_tokens or 0)
        self.completion_tokens += int(response.completion_tokens or 0)
        self._record(
            call_id, self.model, int(response.prompt_tokens or 0),
            int(response.completion_tokens or 0), latency, "success", created_at,
        )
        return response

    def _record(
        self,
        call_id: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: int,
        status: str,
        created_at: datetime,
    ) -> None:
        replace_rows(self.conn, "llm_calls", LLM_CALL_COLUMNS, [[
            call_id, self.strategy_id, self.run_id, model, prompt_tokens,
            completion_tokens, latency_ms, status, None, created_at,
        ]])


def _run_tool_loop(
    state: _RunState,
    conn: duckdb.DuckDBPyConnection,
    messages: list[dict],
    max_tool_rounds: int,
) -> str:
    for _ in range(max(0, max_tool_rounds)):
        response = state.chat(messages, tools=TOOL_SCHEMAS)
        if not response.tool_calls:
            return response.content or ""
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
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "name": call.name,
                "content": json.dumps(result, ensure_ascii=False),
            })
    raise RuntimeError("strategy tool loop exceeded max_tool_rounds")


def _mark_failed(
    conn: duckdb.DuckDBPyConnection,
    state: _RunState,
    run_id: str,
    error: str,
) -> dict:
    finished_at = datetime.now()
    conn.execute(
        "UPDATE strategy_runs SET status = 'failed', finished_at = ?, model = ?, "
        "call_count = ?, prompt_tokens = ?, completion_tokens = ?, error = ? "
        "WHERE run_id = ?",
        [
            finished_at, state.model, state.call_count, state.prompt_tokens,
            state.completion_tokens, error, run_id,
        ],
    )
    return {
        "run_id": run_id,
        "ok": False,
        "status": "failed",
        "strategy_id": state.strategy_id,
        "error": error,
        "candidate_count": 0,
        "call_count": state.call_count,
        "prompt_tokens": state.prompt_tokens,
        "completion_tokens": state.completion_tokens,
    }


def run_strategy(
    conn: duckdb.DuckDBPyConnection,
    store: StrategyFileStore,
    llm_client,
    strategy_id: str,
    trade_date: date,
    trigger: str = "scheduled",
    max_tool_rounds: int = 6,
    max_output_retries: int = 1,
) -> dict:
    if not isinstance(trade_date, date):
        raise ValueError("trade_date 必须是 date")
    strategy = get_strategy(conn, strategy_id)
    if strategy is None:
        raise ValueError(f"策略不存在: {strategy_id}")
    if strategy.get("status") != "confirmed":
        raise ValueError(f"策略未确认，不能运行: {strategy_id}")
    definition_doc = store.load_strategy_definition(strategy_id)
    if definition_doc is None:
        raise ValueError(f"策略定义不存在: {strategy_id}")
    strategy_version = int(definition_doc.get("version") or strategy.get("version") or 0)
    conn.execute(
        "UPDATE strategy_runs SET status = 'failed', error = 'stale running run cleaned' "
        "WHERE strategy_id = ? AND status = 'running'",
        [strategy_id],
    )

    run_id = "run_" + uuid.uuid4().hex[:12]
    started_at = datetime.now()
    model = getattr(getattr(llm_client, "settings", None), "llm_model", "") or ""
    replace_rows(conn, "strategy_runs", RUN_COLUMNS, [[
        run_id, strategy_id, strategy_version, trade_date, trigger, "running",
        started_at, None, model, 0, 0, 0, None, None,
    ]])

    state = _RunState(conn, llm_client, strategy_id, run_id, model)
    try:
        context = build_context(store, strategy_id, chat_turns=4)
        system_content = RUNNER_SYSTEM_PROMPT
        if context["system_context"]:
            system_content += "\n\n" + context["system_context"]
        messages: list[dict] = [{"role": "system", "content": system_content}]
        messages.extend(
            {"role": entry["role"], "content": entry["content"]}
            for entry in context["session_messages"]
        )
        messages.append({
            "role": "user",
            "content": (
                f"交易日: {trade_date.isoformat()}\n"
                "请执行本策略的选股任务：先按需调用只读数据工具查询当日数据，"
                "再仅输出严格 JSON 结果（summary、candidates、changes、risks），"
                "不要输出 JSON 之外的任何文字。"
            ),
        })

        attempts = max(0, int(max_output_retries)) + 1
        normalized: dict | None = None
        last_error = ""
        for attempt in range(attempts):
            content = _run_tool_loop(state, conn, messages, max_tool_rounds)
            try:
                data = extract_json(content)
                normalized = validate_strategy_output(conn, data)
                break
            except OutputValidationError as exc:
                last_error = str(exc)
                if attempt < attempts - 1:
                    messages.append({"role": "assistant", "content": content or ""})
                    messages.append({
                        "role": "user",
                        "content": (
                            f"上次输出未通过校验: {last_error}。"
                            "请按错误修正后仅输出符合要求的 JSON。"
                        ),
                    })
        if normalized is None:
            raise OutputValidationError(last_error or "输出校验失败")

        now = datetime.now()
        report_id = "report_" + uuid.uuid4().hex[:12]
        replace_rows(conn, "strategy_reports", REPORT_COLUMNS, [[
            report_id, strategy_id, run_id, trade_date, now,
            normalized["summary"],
            json.dumps(normalized["changes"], ensure_ascii=False),
            normalized["risks"],
            json.dumps(normalized, ensure_ascii=False),
        ]])
        candidate_rows = []
        for candidate in normalized["candidates"]:
            candidate_rows.append([
                "cand_" + uuid.uuid4().hex[:12], strategy_id, run_id, strategy_version,
                trade_date, candidate["target_type"], candidate["code"], candidate["name"],
                candidate["grade"], candidate["reason"], candidate["evidence"],
            ])
        if candidate_rows:
            replace_rows(conn, "strategy_candidates", CANDIDATE_COLUMNS, candidate_rows)
        conn.execute(
            "UPDATE strategy_runs SET status = 'success', finished_at = ?, model = ?, "
            "call_count = ?, prompt_tokens = ?, completion_tokens = ?, summary = ?, "
            "error = NULL WHERE run_id = ?",
            [
                now, state.model, state.call_count, state.prompt_tokens,
                state.completion_tokens, normalized["summary"], run_id,
            ],
        )
        store.append_session(strategy_id, {
            "type": "run_summary",
            "run_id": run_id,
            "strategy_version": strategy_version,
            "trade_date": trade_date.isoformat(),
            "summary": normalized["summary"],
            "candidate_count": len(candidate_rows),
            "timestamp": now.isoformat(timespec="seconds"),
        })
        memory = store.load_memory(strategy_id)
        recent_runs = list(memory.get("recent_runs") or [])
        recent_runs.append({
            "run_id": run_id,
            "trade_date": trade_date.isoformat(),
            "summary": normalized["summary"],
            "candidate_count": len(candidate_rows),
        })
        memory["recent_runs"] = recent_runs[-10:]
        store.save_memory(strategy_id, memory)
        try:
            maybe_compress(store, strategy_id, llm_client)
        except Exception:
            pass
        return {
            "run_id": run_id,
            "ok": True,
            "status": "success",
            "strategy_id": strategy_id,
            "strategy_version": strategy_version,
            "summary": normalized["summary"],
            "candidate_count": len(candidate_rows),
            "candidates": normalized["candidates"],
            "report_id": report_id,
            "call_count": state.call_count,
            "prompt_tokens": state.prompt_tokens,
            "completion_tokens": state.completion_tokens,
            "error": None,
        }
    except Exception as exc:
        return _mark_failed(conn, state, run_id, str(exc))
