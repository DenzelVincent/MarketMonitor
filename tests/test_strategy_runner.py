import json
from datetime import date

import pytest

from market_monitor.llm.client import LlmError, LlmResponse, ToolCall
from market_monitor.store.repo import replace_rows
from market_monitor.store.schema import init_db
from market_monitor.strategies.output import (
    OutputValidationError,
    extract_json,
    validate_strategy_output,
)
from market_monitor.strategies.runner import run_strategy
from market_monitor.strategies.service import confirm_strategy, create_strategy
from market_monitor.strategies.store import StrategyFileStore

TARGET = date(2026, 12, 16)


@pytest.fixture
def conn(tmp_path):
    connection = init_db(tmp_path / "market.duckdb")
    replace_rows(connection, "sector_catalog", ["index_code", "name", "index_type", "raw_json"], [
        ("881101.SH", "行业A", "industry", None),
        ("881201.SH", "概念B", "concept", None),
        ("881301.SH", "宽松板块", "", None),
    ])
    replace_rows(connection, "etf_mapping", ["etf_code", "index_code", "name"], [
        ("512001.SH", "881101.SH", "行业ETF"),
    ])
    replace_rows(connection, "etf_bars", [
        "thscode", "trade_date", "open", "high", "low", "close", "volume", "turnover",
    ], [
        ("512002.SH", TARGET, 1, 1, 1, 1, 1, 1),
    ])
    replace_rows(connection, "instruments", [
        "thscode", "ticker", "name", "exchange", "board", "is_st", "listing_date",
    ], [
        ("600001.SH", "600001", "甲股份", "SH", "主板", False, None),
    ])
    replace_rows(connection, "market_state_daily", [
        "trade_date", "style_label", "sentiment_score", "sentiment_label",
    ], [
        (TARGET, "小盘成长", 62.0, "偏强"),
    ])
    replace_rows(connection, "stock_metrics_daily", [
        "trade_date", "thscode", "name", "close", "pct_chg", "ret_20d",
    ], [
        (TARGET, "600001.SH", "甲股份", 10.5, 2.1, 12.0),
    ])
    yield connection
    connection.close()


@pytest.fixture
def store(tmp_path):
    return StrategyFileStore(tmp_path / "strategies")


class FakeLlm:
    def __init__(self, responses, model="fake-model"):
        self.responses = list(responses)
        self.model = model
        self.calls = []

    def chat(self, messages, tools=None):
        self.calls.append({"messages": [dict(m) for m in messages], "tools": tools})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        if item.model == "":
            item.model = self.model
        return item


def fetch(conn, sql, params=None):
    cursor = conn.execute(sql, params or [])
    columns = [desc[0] for desc in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def make_strategy(conn, store, confirmed=True):
    record = create_strategy(conn, store, "行业共振策略")
    strategy_id = record["strategy_id"]
    if confirmed:
        confirm_strategy(conn, store, strategy_id, {
            "goal": "行业与ETF共振向上",
            "targets": ["industry", "etf", "stock"],
        })
    return strategy_id


VALID_OUTPUT = {
    "summary": "市场偏强，关注行业A及对应ETF与个股。",
    "candidates": [
        {
            "target_type": "industry",
            "code": "881101.SH",
            "grade": "候选",
            "reason": "20日相对强度领先",
            "evidence": {"ret_20d": 8.5, "rank_20d": 1},
        },
        {
            "target_type": "etf",
            "code": "512001.SH",
            "grade": "关注",
            "reason": "对应ETF量能放大",
            "evidence": [{"metric": "vol_multiple_20d", "value": 1.6}],
        },
        {
            "target_type": "stock",
            "code": "600001.SH",
            "grade": "观察",
            "reason": "个股趋势向上",
            "evidence": "ret_20d=12.0",
        },
    ],
    "changes": [{"change": "新增行业A"}],
    "risks": "数据口径为日频，注意回撤风险",
}


def test_extract_json_plain_fenced_and_invalid():
    assert extract_json('{"a": 1}') == {"a": 1}
    fenced = "```json\n{\"a\": 2}\n```"
    assert extract_json(fenced) == {"a": 2}
    prose = "结果如下：\n{\"a\": 3}\n以上。"
    assert extract_json(prose) == {"a": 3}
    with pytest.raises(OutputValidationError):
        extract_json("没有 JSON")
    with pytest.raises(OutputValidationError):
        extract_json("{bad json}")
    with pytest.raises(OutputValidationError):
        extract_json("[1, 2, 3]")


def test_validate_strategy_output_normalizes(conn):
    result = validate_strategy_output(conn, VALID_OUTPUT)
    assert result["summary"] == VALID_OUTPUT["summary"]
    assert result["risks"] == VALID_OUTPUT["risks"]
    assert result["changes"] == VALID_OUTPUT["changes"]
    assert len(result["candidates"]) == 3
    industry, etf, stock = result["candidates"]
    assert industry["name"] == "行业A"
    assert etf["name"] == "行业ETF"
    assert stock["name"] == "甲股份"
    json.loads(industry["evidence"])
    assert json.loads(industry["evidence"]) == {"ret_20d": 8.5, "rank_20d": 1}
    assert json.loads(etf["evidence"]) == [{"metric": "vol_multiple_20d", "value": 1.6}]
    json.loads(stock["evidence"])


def test_validate_requires_summary_and_candidates(conn):
    with pytest.raises(OutputValidationError):
        validate_strategy_output(conn, {"candidates": []})
    with pytest.raises(OutputValidationError):
        validate_strategy_output(conn, {"summary": "  ", "candidates": []})
    with pytest.raises(OutputValidationError):
        validate_strategy_output(conn, {"summary": "ok"})


def test_validate_rejects_invalid_enums_and_missing_fields(conn):
    base = {"summary": "ok", "candidates": []}
    with pytest.raises(OutputValidationError):
        validate_strategy_output(conn, {**base, "candidates": [
            {"target_type": "bond", "code": "881101.SH", "grade": "候选", "reason": "r"}
        ]})
    with pytest.raises(OutputValidationError):
        validate_strategy_output(conn, {**base, "candidates": [
            {"target_type": "industry", "code": "881101.SH", "grade": "强烈推荐", "reason": "r"}
        ]})
    with pytest.raises(OutputValidationError):
        validate_strategy_output(conn, {**base, "candidates": [
            {"target_type": "industry", "code": "", "grade": "候选", "reason": "r"}
        ]})
    with pytest.raises(OutputValidationError):
        validate_strategy_output(conn, {**base, "candidates": [
            {"target_type": "industry", "code": "881101.SH", "grade": "候选", "reason": ""}
        ]})


def test_validate_rejects_duplicates(conn):
    candidate = {"target_type": "industry", "code": "881101.SH", "grade": "候选", "reason": "r"}
    with pytest.raises(OutputValidationError):
        validate_strategy_output(conn, {"summary": "ok", "candidates": [candidate, dict(candidate)]})


def test_validate_rejects_nonexistent_or_mismatched_codes(conn):
    with pytest.raises(OutputValidationError):
        validate_strategy_output(conn, {"summary": "ok", "candidates": [
            {"target_type": "industry", "code": "888888.SH", "grade": "候选", "reason": "r"}
        ]})
    with pytest.raises(OutputValidationError):
        validate_strategy_output(conn, {"summary": "ok", "candidates": [
            {"target_type": "industry", "code": "881201.SH", "grade": "候选", "reason": "r"}
        ]})
    with pytest.raises(OutputValidationError):
        validate_strategy_output(conn, {"summary": "ok", "candidates": [
            {"target_type": "etf", "code": "999999.SH", "grade": "候选", "reason": "r"}
        ]})
    with pytest.raises(OutputValidationError):
        validate_strategy_output(conn, {"summary": "ok", "candidates": [
            {"target_type": "stock", "code": "888888.SH", "grade": "候选", "reason": "r"}
        ]})


def test_validate_accepts_loose_sector_type_and_etf_bars_code(conn):
    result = validate_strategy_output(conn, {"summary": "ok", "candidates": [
        {"target_type": "concept", "code": "881301.SH", "grade": "观察", "reason": "r"},
        {"target_type": "etf", "code": "512002.SH", "grade": "观察", "reason": "r"},
    ]})
    assert len(result["candidates"]) == 2
    assert result["candidates"][0]["name"] == "宽松板块"


def test_run_strategy_success_writes_all_records(conn, store):
    strategy_id = make_strategy(conn, store)
    llm = FakeLlm([
        LlmResponse(content=json.dumps(VALID_OUTPUT, ensure_ascii=False),
                    prompt_tokens=100, completion_tokens=50, model="fake-model"),
    ])
    result = run_strategy(conn, store, llm, strategy_id, TARGET)
    assert result["ok"] is True
    assert result["run_id"].startswith("run_")
    assert result["candidate_count"] == 3

    runs = fetch(conn, "SELECT * FROM strategy_runs WHERE run_id = ?", [result["run_id"]])
    assert len(runs) == 1
    run = runs[0]
    assert run["status"] == "success"
    assert run["strategy_id"] == strategy_id
    assert run["strategy_version"] == 1
    assert run["trade_date"] == TARGET
    assert run["trigger"] == "scheduled"
    assert run["call_count"] == 1
    assert run["prompt_tokens"] == 100
    assert run["completion_tokens"] == 50
    assert run["model"] == "fake-model"
    assert run["summary"] == VALID_OUTPUT["summary"]
    assert run["finished_at"] is not None
    assert run["error"] is None

    reports = fetch(conn, "SELECT * FROM strategy_reports WHERE run_id = ?", [result["run_id"]])
    assert len(reports) == 1
    report = reports[0]
    assert report["summary"] == VALID_OUTPUT["summary"]
    assert json.loads(report["changes_json"]) == VALID_OUTPUT["changes"]
    assert report["risks"] == VALID_OUTPUT["risks"]
    assert json.loads(report["raw_json"])["candidates"]

    candidates = fetch(
        conn, "SELECT * FROM strategy_candidates WHERE run_id = ? ORDER BY target_type",
        [result["run_id"]],
    )
    assert len(candidates) == 3
    by_type = {row["target_type"]: row for row in candidates}
    assert by_type["industry"]["code"] == "881101.SH"
    assert by_type["industry"]["name"] == "行业A"
    assert by_type["industry"]["grade"] == "候选"
    assert by_type["industry"]["reason"] == "20日相对强度领先"
    assert json.loads(by_type["industry"]["evidence_json"]) == {"ret_20d": 8.5, "rank_20d": 1}
    assert by_type["stock"]["name"] == "甲股份"
    assert all(row["candidate_id"].startswith("cand_") for row in candidates)
    assert all(row["strategy_version"] == 1 for row in candidates)

    calls = fetch(conn, "SELECT * FROM llm_calls WHERE run_id = ?", [result["run_id"]])
    assert len(calls) == 1
    assert calls[0]["status"] == "success"
    assert calls[0]["model"] == "fake-model"
    assert calls[0]["prompt_tokens"] == 100
    assert calls[0]["completion_tokens"] == 50
    assert calls[0]["latency_ms"] >= 0
    assert calls[0]["strategy_id"] == strategy_id

    session = store.read_session(strategy_id)
    assert session[-1]["type"] == "run_summary"
    assert session[-1]["run_id"] == result["run_id"]
    assert session[-1]["candidate_count"] == 3

    memory = store.load_memory(strategy_id)
    assert memory["recent_runs"][-1]["run_id"] == result["run_id"]
    assert memory["recent_runs"][-1]["trade_date"] == TARGET.isoformat()

    prompt_text = llm.calls[0]["messages"][0]["content"]
    assert "行业与ETF共振向上" in prompt_text
    assert "非投资建议" in prompt_text


def test_run_strategy_retries_invalid_output_and_succeeds(conn, store):
    strategy_id = make_strategy(conn, store)
    valid = {
        "summary": "重试后成功",
        "candidates": [
            {"target_type": "industry", "code": "881101.SH", "grade": "候选", "reason": "强"}
        ],
    }
    llm = FakeLlm([
        LlmResponse(content="这不是 JSON", prompt_tokens=10, completion_tokens=2),
        LlmResponse(content=json.dumps(valid, ensure_ascii=False),
                    prompt_tokens=20, completion_tokens=5),
    ])
    result = run_strategy(conn, store, llm, strategy_id, TARGET, max_output_retries=1)
    assert result["ok"] is True
    assert result["candidate_count"] == 1
    assert len(llm.calls) == 2
    feedback = json.dumps(llm.calls[1]["messages"], ensure_ascii=False)
    assert "校验" in feedback or "JSON" in feedback

    run = fetch(conn, "SELECT * FROM strategy_runs WHERE run_id = ?", [result["run_id"]])[0]
    assert run["status"] == "success"
    assert run["call_count"] == 2
    assert run["prompt_tokens"] == 30
    assert run["completion_tokens"] == 7
    candidates = fetch(conn, "SELECT * FROM strategy_candidates WHERE run_id = ?", [result["run_id"]])
    assert len(candidates) == 1


def test_run_strategy_marks_failed_when_output_always_invalid(conn, store):
    strategy_id = make_strategy(conn, store)
    bad = json.dumps({
        "summary": "ok",
        "candidates": [{"target_type": "stock", "code": "888888.SH", "grade": "候选", "reason": "r"}],
    }, ensure_ascii=False)
    llm = FakeLlm([
        LlmResponse(content=bad),
        LlmResponse(content=bad),
    ])
    result = run_strategy(conn, store, llm, strategy_id, TARGET, max_output_retries=1)
    assert result["ok"] is False
    assert result["error"]
    run = fetch(conn, "SELECT * FROM strategy_runs WHERE run_id = ?", [result["run_id"]])[0]
    assert run["status"] == "failed"
    assert run["error"]
    assert run["finished_at"] is not None
    assert fetch(conn, "SELECT * FROM strategy_candidates") == []
    assert fetch(conn, "SELECT * FROM strategy_reports") == []


def test_run_strategy_records_llm_error_without_raising(conn, store):
    strategy_id = make_strategy(conn, store)
    llm = FakeLlm([LlmError("模型超时")])
    result = run_strategy(conn, store, llm, strategy_id, TARGET)
    assert result["ok"] is False
    assert "模型超时" in result["error"]
    run = fetch(conn, "SELECT * FROM strategy_runs WHERE run_id = ?", [result["run_id"]])[0]
    assert run["status"] == "failed"
    assert "模型超时" in run["error"]
    calls = fetch(conn, "SELECT * FROM llm_calls WHERE run_id = ?", [result["run_id"]])
    assert len(calls) == 1
    assert calls[0]["status"] == "error"


def test_run_strategy_requires_confirmed_strategy(conn, store):
    draft_id = make_strategy(conn, store, confirmed=False)
    llm = FakeLlm([])
    with pytest.raises(ValueError):
        run_strategy(conn, store, llm, draft_id, TARGET)
    with pytest.raises(ValueError):
        run_strategy(conn, store, llm, "stg_missing", TARGET)
    assert fetch(conn, "SELECT * FROM strategy_runs") == []


def test_run_strategy_marks_stale_running_and_tool_limit_failed(conn, store):
    strategy_id = make_strategy(conn, store)
    replace_rows(conn, "strategy_runs", [
        "run_id", "strategy_id", "strategy_version", "trade_date", "trigger", "status",
    ], [
        ("run_stale", strategy_id, 1, TARGET, "manual", "running"),
    ])
    tool_response = LlmResponse(
        content="",
        tool_calls=[ToolCall(id="call_1", name="get_market_state", arguments_json="{}")],
    )
    llm = FakeLlm([tool_response])
    result = run_strategy(conn, store, llm, strategy_id, TARGET, max_tool_rounds=1)
    assert result["ok"] is False
    assert "max_tool_rounds" in result["error"]
    stale = fetch(conn, "SELECT * FROM strategy_runs WHERE run_id = 'run_stale'")[0]
    assert stale["status"] == "failed"
    assert stale["error"] == "stale running run cleaned"
    run = fetch(conn, "SELECT * FROM strategy_runs WHERE run_id = ?", [result["run_id"]])[0]
    assert run["status"] == "failed"


def test_run_strategy_tool_loop_and_unique_run_ids(conn, store):
    strategy_id = make_strategy(conn, store)
    tool_response = LlmResponse(
        content="",
        tool_calls=[ToolCall(id="call_1", name="get_market_state", arguments_json="{}")],
        prompt_tokens=15, completion_tokens=5,
    )
    final = LlmResponse(content=json.dumps(VALID_OUTPUT, ensure_ascii=False),
                        prompt_tokens=40, completion_tokens=20)
    llm = FakeLlm([
        tool_response, final,
        LlmResponse(content="", tool_calls=[ToolCall(id="call_2", name="get_market_state", arguments_json="{}")],
                    prompt_tokens=10, completion_tokens=2),
        LlmResponse(content=json.dumps(VALID_OUTPUT, ensure_ascii=False),
                    prompt_tokens=20, completion_tokens=10),
    ])
    first = run_strategy(conn, store, llm, strategy_id, TARGET, trigger="manual")
    second = run_strategy(conn, store, llm, strategy_id, TARGET, trigger="manual")
    assert first["ok"] and second["ok"]
    assert first["run_id"] != second["run_id"]
    assert first["call_count"] == 2
    assert first["prompt_tokens"] == 55

    first_run = fetch(conn, "SELECT * FROM strategy_runs WHERE run_id = ?", [first["run_id"]])[0]
    assert first_run["trigger"] == "manual"
    assert first_run["call_count"] == 2
    assert first_run["prompt_tokens"] == 55
    assert first_run["completion_tokens"] == 25

    tool_messages = [m for m in llm.calls[1]["messages"] if m["role"] == "tool"]
    assert tool_messages and json.loads(tool_messages[0]["content"])["style_label"] == "小盘成长"

    all_candidates = fetch(conn, "SELECT run_id, COUNT(*) AS n FROM strategy_candidates GROUP BY run_id")
    assert {row["run_id"] for row in all_candidates} == {first["run_id"], second["run_id"]}
    assert all(row["n"] == 3 for row in all_candidates)
    assert len(fetch(conn, "SELECT * FROM strategy_reports")) == 2
    memory = store.load_memory(strategy_id)
    assert [r["run_id"] for r in memory["recent_runs"]] == [first["run_id"], second["run_id"]]


def test_memory_recent_runs_capped_at_ten(conn, store):
    strategy_id = make_strategy(conn, store)
    output = json.dumps({"summary": "ok", "candidates": []}, ensure_ascii=False)
    llm = FakeLlm([LlmResponse(content=output) for _ in range(12)])
    for _ in range(12):
        result = run_strategy(conn, store, llm, strategy_id, TARGET)
        assert result["ok"] is True
    memory = store.load_memory(strategy_id)
    assert len(memory["recent_runs"]) == 10
