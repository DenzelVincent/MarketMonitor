import json
import re
from datetime import date

import pytest

from market_monitor.llm.client import LlmError, LlmResponse, ToolCall
from market_monitor.store.repo import replace_rows
from market_monitor.store.schema import init_db
from market_monitor.strategies.service import (
    StrategyNotFound,
    confirm_strategy,
    create_strategy,
    get_strategy,
    send_chat_message,
)
from market_monitor.strategies.store import StrategyFileStore


@pytest.fixture
def conn(tmp_path):
    connection = init_db(tmp_path / "market.duckdb")
    replace_rows(connection, "market_state_daily", [
        "trade_date", "style_label", "sentiment_score", "sentiment_label",
    ], [
        (date(2026, 12, 16), "小盘成长", 62.0, "偏强"),
    ])
    yield connection
    connection.close()


@pytest.fixture
def store(tmp_path):
    return StrategyFileStore(tmp_path / "strategies")


class ScriptedLlm:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def chat(self, messages, tools=None):
        self.calls.append({"messages": [dict(m) for m in messages], "tools": tools})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_create_strategy_creates_draft_row_and_files(conn, store, tmp_path):
    record = create_strategy(conn, store, "行业趋势")
    strategy_id = record["strategy_id"]
    assert re.match(r"^stg_[0-9a-f]{8}$", strategy_id)
    assert record["name"] == "行业趋势"
    assert record["status"] == "draft"
    assert record["version"] == 0
    assert record["schedule_json"] is None
    assert record["confirmed_at"] is None
    assert record["created_at"] is not None

    row = get_strategy(conn, strategy_id)
    assert row["status"] == "draft"
    assert row["schedule_json"] is None

    strategy_dir = store.strategy_dir(strategy_id)
    assert (strategy_dir / "session.jsonl").exists()
    assert (strategy_dir / "memory.json").exists()
    assert (strategy_dir / "session.jsonl").read_text(encoding="utf-8") == ""
    assert store.read_session(strategy_id) == []
    memory = json.loads((strategy_dir / "memory.json").read_text(encoding="utf-8"))
    assert memory["confirmed_points"] == []


def test_create_strategy_rejects_blank_name(conn, store):
    with pytest.raises(ValueError):
        create_strategy(conn, store, "   ")


def test_send_chat_message_executes_tool_and_replies(conn, store):
    record = create_strategy(conn, store, "行业趋势")
    strategy_id = record["strategy_id"]
    llm = ScriptedLlm([
        LlmResponse(
            content="",
            tool_calls=[ToolCall(id="call_1", name="get_market_state", arguments_json="{}")],
            prompt_tokens=10,
            completion_tokens=5,
            model="fake-model",
        ),
        LlmResponse(content="当前市场偏强，可关注行业龙头。", model="fake-model"),
    ])

    result = send_chat_message(conn, store, llm, strategy_id, "现在市场怎么样？")
    assert result["reply"] == "当前市场偏强，可关注行业龙头。"
    assert len(result["tool_calls"]) == 1
    assert result["tool_calls"][0]["name"] == "get_market_state"
    assert result["session_entries"] == 3

    assert len(llm.calls) == 2
    first = llm.calls[0]
    assert first["tools"] is not None
    assert any(t["function"]["name"] == "get_market_state" for t in first["tools"])
    system_prompt = first["messages"][0]["content"]
    assert first["messages"][0]["role"] == "system"
    assert "非投资建议" in system_prompt
    assert "策略会话" in system_prompt

    second_messages = llm.calls[1]["messages"]
    tool_messages = [m for m in second_messages if m["role"] == "tool"]
    assert len(tool_messages) == 1
    assert tool_messages[0]["tool_call_id"] == "call_1"
    payload = json.loads(tool_messages[0]["content"])
    assert payload["style_label"] == "小盘成长"

    session = store.read_session(strategy_id)
    assert [entry["role"] for entry in session] == ["user", "tool_summary", "assistant"]
    assert session[0]["content"] == "现在市场怎么样？"
    assert session[1]["name"] == "get_market_state"
    assert session[2]["content"] == "当前市场偏强，可关注行业龙头。"


def test_send_chat_message_second_turn_includes_history(conn, store):
    record = create_strategy(conn, store, "行业趋势")
    strategy_id = record["strategy_id"]
    llm = ScriptedLlm([
        LlmResponse(content="第一轮回复"),
        LlmResponse(content="第二轮回复"),
    ])
    send_chat_message(conn, store, llm, strategy_id, "第一问")
    result = send_chat_message(conn, store, llm, strategy_id, "第二问")
    assert result["reply"] == "第二轮回复"
    messages = llm.calls[1]["messages"]
    contents = [m.get("content") for m in messages if m["role"] in ("user", "assistant")]
    assert "第一问" in contents
    assert "第一轮回复" in contents
    assert contents[-1] == "第二问"


def test_send_chat_message_unknown_strategy_raises(conn, store):
    llm = ScriptedLlm([])
    with pytest.raises(StrategyNotFound):
        send_chat_message(conn, store, llm, "stg_missing", "你好")


def test_send_chat_message_llm_error_leaves_no_user_entry(conn, store):
    record = create_strategy(conn, store, "行业趋势")
    strategy_id = record["strategy_id"]
    llm = ScriptedLlm([LlmError("模型超时")])
    with pytest.raises(LlmError):
        send_chat_message(conn, store, llm, strategy_id, "现在市场怎么样？")
    assert store.read_session(strategy_id) == []


def test_send_chat_message_rejects_unknown_status(conn, store):
    record = create_strategy(conn, store, "行业趋势")
    conn.execute("UPDATE strategies SET status = 'archived' WHERE strategy_id = ?", [record["strategy_id"]])
    llm = ScriptedLlm([])
    with pytest.raises(ValueError):
        send_chat_message(conn, store, llm, record["strategy_id"], "你好")


def test_send_chat_message_tool_round_limit(conn, store):
    record = create_strategy(conn, store, "行业趋势")
    strategy_id = record["strategy_id"]
    tool_response = LlmResponse(
        content="",
        tool_calls=[ToolCall(id="call_x", name="get_market_state", arguments_json="{}")],
    )
    llm = ScriptedLlm([tool_response, tool_response])
    result = send_chat_message(conn, store, llm, strategy_id, "一直查", max_tool_rounds=2)
    assert len(result["tool_calls"]) == 2
    assert isinstance(result["reply"], str)
    session = store.read_session(strategy_id)
    assert any(entry.get("type") == "tool_limit" for entry in session)


def test_confirm_strategy_versions_and_updates_row(conn, store):
    record = create_strategy(conn, store, "行业趋势")
    strategy_id = record["strategy_id"]
    definition = {"goal": "行业共振", "targets": ["industry", "etf"]}

    assert get_strategy(conn, strategy_id)["status"] == "draft"
    assert get_strategy(conn, strategy_id)["schedule_json"] is None

    first = confirm_strategy(conn, store, strategy_id, definition)
    assert first == {
        "strategy_id": strategy_id,
        "version": 1,
        "status": "confirmed",
        "schedule": {"cron": "15:45", "intraday_monitor": False},
    }
    row = get_strategy(conn, strategy_id)
    assert row["status"] == "confirmed"
    assert row["version"] == 1
    assert json.loads(row["schedule_json"]) == {"cron": "15:45", "intraday_monitor": False}
    assert row["confirmed_at"] is not None

    second = confirm_strategy(
        conn, store, strategy_id,
        {"goal": "行业+ETF 共振", "targets": ["etf"]},
        schedule={"cron": "14:50", "intraday_monitor": True},
    )
    assert second["version"] == 2
    assert second["schedule"] == {"cron": "14:50", "intraday_monitor": True}
    row = get_strategy(conn, strategy_id)
    assert row["version"] == 2
    assert json.loads(row["schedule_json"])["cron"] == "14:50"
    loaded = store.load_strategy_definition(strategy_id)
    assert loaded["version"] == 2
    assert loaded["definition"]["goal"] == "行业+ETF 共振"

    session = store.read_session(strategy_id)
    confirmed_entries = [e for e in session if e.get("type") == "strategy_confirmed"]
    assert [e["version"] for e in confirmed_entries] == [1, 2]
    assert confirmed_entries[0]["definition"] == definition
    assert confirmed_entries[0]["schedule"]["cron"] == "15:45"


def test_confirm_strategy_rejects_invalid_definition(conn, store):
    record = create_strategy(conn, store, "行业趋势")
    strategy_id = record["strategy_id"]
    for bad in (None, {}, "不是字典", []):
        with pytest.raises(ValueError):
            confirm_strategy(conn, store, strategy_id, bad)
    assert get_strategy(conn, strategy_id)["status"] == "draft"


def test_confirm_strategy_unknown_strategy_raises(conn, store):
    with pytest.raises(StrategyNotFound):
        confirm_strategy(conn, store, "stg_missing", {"goal": "x"})


def test_confirm_strategy_rejects_invalid_schedule(conn, store):
    record = create_strategy(conn, store, "行业趋势")
    strategy_id = record["strategy_id"]
    for bad in ({"cron": "25:00"}, {"cron": "bad"}, {"cron": 123}):
        with pytest.raises(ValueError):
            confirm_strategy(conn, store, strategy_id, {"goal": "x"}, schedule=bad)
    row = get_strategy(conn, strategy_id)
    assert row["status"] == "draft"
    assert row["version"] == 0
    assert store.read_session(strategy_id) == []
