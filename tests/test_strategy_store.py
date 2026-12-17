import json

import pytest
import yaml

from market_monitor.llm.client import LlmError, LlmResponse
from market_monitor.strategies.memory import build_context, estimate_chars, maybe_compress
from market_monitor.strategies.store import StrategyFileStore

STRATEGY_ID = "stg_1234abcd"


def make_store(tmp_path):
    return StrategyFileStore(tmp_path / "strategies")


def test_strategy_dir_created_and_invalid_ids_rejected(tmp_path):
    store = make_store(tmp_path)
    path = store.strategy_dir(STRATEGY_ID)
    assert path.is_dir()
    assert path == tmp_path / "strategies" / STRATEGY_ID
    for bad in ("../escape", "a/b", "a.b", "", "a b", "中文"):
        with pytest.raises(ValueError):
            store.strategy_dir(bad)


def test_append_and_read_session(tmp_path):
    store = make_store(tmp_path)
    store.append_session(STRATEGY_ID, {"role": "user", "content": "看行业"})
    store.append_session(STRATEGY_ID, {"role": "assistant", "content": "好的"})
    entries = store.read_session(STRATEGY_ID)
    assert [e["content"] for e in entries] == ["看行业", "好的"]

    last = store.read_session(STRATEGY_ID, limit=1)
    assert [e["content"] for e in last] == ["好的"]

    raw = (store.strategy_dir(STRATEGY_ID) / "session.jsonl").read_text(encoding="utf-8")
    assert "看行业" in raw
    assert len(raw.strip().splitlines()) == 2


def test_read_missing_session_returns_empty(tmp_path):
    store = make_store(tmp_path)
    assert store.read_session(STRATEGY_ID) == []


def test_read_session_skips_corrupt_lines(tmp_path):
    store = make_store(tmp_path)
    store.append_session(STRATEGY_ID, {"role": "user", "content": "第一条"})
    path = store.strategy_dir(STRATEGY_ID) / "session.jsonl"
    with path.open("a", encoding="utf-8") as handle:
        handle.write("{corrupt json\n")
    store.append_session(STRATEGY_ID, {"role": "assistant", "content": "第二条"})
    entries = store.read_session(STRATEGY_ID)
    assert [e["content"] for e in entries] == ["第一条", "第二条"]


def test_strategy_definition_versioning_and_history(tmp_path):
    store = make_store(tmp_path)
    assert store.load_strategy_definition(STRATEGY_ID) is None

    v1 = store.save_strategy_definition(
        STRATEGY_ID,
        {"goal": "选行业", "targets": ["industry"]},
        {"cron": "15:45", "intraday_monitor": False},
    )
    assert v1 == 1
    loaded = store.load_strategy_definition(STRATEGY_ID)
    assert loaded["version"] == 1
    assert loaded["definition"]["goal"] == "选行业"
    assert loaded["schedule"]["cron"] == "15:45"
    assert loaded["confirmed_at"]

    v2 = store.save_strategy_definition(
        STRATEGY_ID,
        {"goal": "选ETF", "targets": ["etf"]},
        {"cron": "14:50", "intraday_monitor": True},
    )
    assert v2 == 2
    loaded = store.load_strategy_definition(STRATEGY_ID)
    assert loaded["version"] == 2
    assert loaded["definition"]["goal"] == "选ETF"

    strategy_dir = store.strategy_dir(STRATEGY_ID)
    hist_v1 = yaml.safe_load((strategy_dir / "strategy.v1.yaml").read_text(encoding="utf-8"))
    hist_v2 = yaml.safe_load((strategy_dir / "strategy.v2.yaml").read_text(encoding="utf-8"))
    assert hist_v1["version"] == 1
    assert hist_v1["definition"]["goal"] == "选行业"
    assert hist_v2["version"] == 2
    assert hist_v2["schedule"]["cron"] == "14:50"


def test_memory_read_write_and_defaults(tmp_path):
    store = make_store(tmp_path)
    default = store.load_memory(STRATEGY_ID)
    assert default["memory_summary"] == ""
    assert default["confirmed_points"] == []

    store.save_memory(STRATEGY_ID, {"strategy_summary": "跟踪行业", "confirmed_points": ["只做行业"]})
    loaded = store.load_memory(STRATEGY_ID)
    assert loaded["strategy_summary"] == "跟踪行业"
    assert loaded["confirmed_points"] == ["只做行业"]
    assert loaded["recent_runs"] == []

    strategy_dir = store.strategy_dir(STRATEGY_ID)
    assert (strategy_dir / "memory.json").exists()
    assert not list(strategy_dir.glob("*.tmp"))


def seed_context(store, definition=None, memory=None, session=None):
    if definition is not None:
        store.save_strategy_definition(STRATEGY_ID, definition, {"cron": "15:45"})
    if memory is not None:
        store.save_memory(STRATEGY_ID, memory)
    for entry in session or []:
        store.append_session(STRATEGY_ID, entry)


def test_build_context_includes_definition_memory_and_recent_session(tmp_path):
    store = make_store(tmp_path)
    definition = {"goal": "行业共振", "targets": ["industry"]}
    seed_context(
        store,
        definition=definition,
        memory={"memory_summary": "用户偏好左侧布局", "confirmed_points": ["排除ST"]},
        session=[
            {"role": "user", "content": "第一轮"},
            {"role": "assistant", "content": "回复一"},
            {"role": "tool_summary", "type": "tool_summary", "content": "调用工具"},
            {"role": "user", "content": "第二轮"},
            {"role": "assistant", "content": "回复二"},
        ],
    )
    context = build_context(store, STRATEGY_ID, chat_turns=2)
    assert "行业共振" in context["system_context"]
    assert "用户偏好左侧布局" in context["system_context"]
    assert "排除ST" in context["system_context"]
    assert [m["content"] for m in context["session_messages"]] == ["第二轮", "回复二"]


def test_build_context_trims_session_before_memory(tmp_path):
    store = make_store(tmp_path)
    session = [
        {"role": "user", "content": f"消息{i}:" + "x" * 80}
        for i in range(10)
    ]
    memory_summary = "记忆" + "y" * 100
    seed_context(
        store,
        definition={"goal": "g"},
        memory={"memory_summary": memory_summary},
        session=session,
    )
    context = build_context(store, STRATEGY_ID, chat_turns=10, max_chars=500)
    total_len = len(context["system_context"]) + estimate_chars(context["session_messages"])
    assert total_len <= 500
    # definition always intact
    assert "策略定义" in context["system_context"]
    assert '"goal": "g"' in context["system_context"]
    # memory intact because trimming session was enough
    assert memory_summary in context["system_context"]
    # oldest messages dropped, newest kept
    assert context["session_messages"][-1]["content"] == session[-1]["content"]
    assert len(context["session_messages"]) < len(session)


def test_build_context_truncates_memory_when_session_empty(tmp_path):
    store = make_store(tmp_path)
    long_memory = "z" * 2000
    seed_context(
        store,
        definition={"goal": "g"},
        memory={"memory_summary": long_memory},
        session=[],
    )
    context = build_context(store, STRATEGY_ID, max_chars=200)
    assert context["session_messages"] == []
    assert '"goal": "g"' in context["system_context"]
    assert len(context["system_context"]) <= 200
    assert long_memory not in context["system_context"]


def test_build_context_never_truncates_definition(tmp_path):
    store = make_store(tmp_path)
    definition = {"goal": "g" * 1000}
    seed_context(store, definition=definition, memory={"memory_summary": "m" * 500})
    context = build_context(store, STRATEGY_ID, max_chars=100)
    assert '"goal": "' + "g" * 1000 in context["system_context"]
    assert "m" * 500 not in context["system_context"]


def test_estimate_chars_counts_content():
    assert estimate_chars([{"role": "user", "content": "abc"}]) == 3
    assert estimate_chars([{"role": "assistant", "content": None}]) == 0


class FakeLlm:
    def __init__(self, content=None, error=None):
        self.content = content
        self.error = error
        self.calls = []

    def chat(self, messages, tools=None):
        self.calls.append(messages)
        if self.error:
            raise self.error
        return LlmResponse(content=self.content)


def test_maybe_compress_below_threshold_no_call(tmp_path):
    store = make_store(tmp_path)
    store.append_session(STRATEGY_ID, {"role": "user", "content": "短消息"})
    fake = FakeLlm(content='{"memory_summary": "x"}')
    assert maybe_compress(store, STRATEGY_ID, fake, threshold_chars=12000) is False
    assert fake.calls == []
    assert store.load_memory(STRATEGY_ID)["memory_summary"] == ""


def test_maybe_compress_updates_memory_and_preserves_session(tmp_path):
    store = make_store(tmp_path)
    store.save_memory(STRATEGY_ID, {
        "strategy_summary": "行业轮动",
        "memory_summary": "旧摘要",
        "confirmed_points": ["只做主板"],
        "rejected_ideas": ["追高"],
    })
    for i in range(5):
        store.append_session(STRATEGY_ID, {"role": "user", "content": f"讨论{i}:" + "话" * 50})
    original_entries = store.read_session(STRATEGY_ID)
    original_file = (store.strategy_dir(STRATEGY_ID) / "session.jsonl").read_text(encoding="utf-8")

    fake = FakeLlm(content=json.dumps({
        "memory_summary": "压缩后的摘要",
        "confirmed_points": ["只做主板", "优先行业ETF"],
        "rejected_ideas": ["追高", "不做概念"],
    }, ensure_ascii=False))
    assert maybe_compress(store, STRATEGY_ID, fake, threshold_chars=100) is True
    assert len(fake.calls) == 1
    prompt_text = json.dumps(fake.calls[0], ensure_ascii=False)
    assert "策略版本变更" in prompt_text
    assert "被否决" in prompt_text

    memory = store.load_memory(STRATEGY_ID)
    assert memory["memory_summary"] == "压缩后的摘要"
    assert memory["strategy_summary"] == "行业轮动"
    assert memory["confirmed_points"] == ["只做主板", "优先行业ETF"]
    assert memory["rejected_ideas"] == ["追高", "不做概念"]

    entries = store.read_session(STRATEGY_ID)
    assert entries[:len(original_entries)] == original_entries
    assert entries[-1]["type"] == "compression"
    assert entries[-1]["covers_until"] == len(original_entries)
    assert entries[-1]["summary"] == "压缩后的摘要"
    # original raw messages still preserved verbatim in file
    new_file = (store.strategy_dir(STRATEGY_ID) / "session.jsonl").read_text(encoding="utf-8")
    assert new_file.startswith(original_file)


def test_maybe_compress_bad_json_returns_false_and_keeps_memory(tmp_path):
    store = make_store(tmp_path)
    store.save_memory(STRATEGY_ID, {"memory_summary": "原摘要"})
    for i in range(5):
        store.append_session(STRATEGY_ID, {"role": "user", "content": "长" * 100})
    fake = FakeLlm(content="不是 JSON")
    assert maybe_compress(store, STRATEGY_ID, fake, threshold_chars=100) is False
    assert store.load_memory(STRATEGY_ID)["memory_summary"] == "原摘要"
    assert len(store.read_session(STRATEGY_ID)) == 5


def test_maybe_compress_llm_error_returns_false(tmp_path):
    store = make_store(tmp_path)
    for i in range(5):
        store.append_session(STRATEGY_ID, {"role": "user", "content": "长" * 100})
    fake = FakeLlm(error=LlmError("boom"))
    assert maybe_compress(store, STRATEGY_ID, fake, threshold_chars=100) is False


def test_maybe_compress_accepts_fenced_json(tmp_path):
    store = make_store(tmp_path)
    store.append_session(STRATEGY_ID, {"role": "user", "content": "长" * 200})
    fenced = "```json\n" + json.dumps({"memory_summary": "围栏摘要"}, ensure_ascii=False) + "\n```"
    fake = FakeLlm(content=fenced)
    assert maybe_compress(store, STRATEGY_ID, fake, threshold_chars=100) is True
    assert store.load_memory(STRATEGY_ID)["memory_summary"] == "围栏摘要"


def test_build_context_after_compression_only_uses_recent_entries(tmp_path):
    store = make_store(tmp_path)
    store.append_session(STRATEGY_ID, {"role": "user", "content": "旧问题"})
    store.append_session(STRATEGY_ID, {"role": "assistant", "content": "旧回复"})
    covers_until = len(store.read_session(STRATEGY_ID))
    store.append_session(STRATEGY_ID, {
        "type": "compression",
        "covers_until": covers_until,
        "summary": "旧对话摘要",
    })
    store.append_session(STRATEGY_ID, {"role": "user", "content": "新问题"})
    store.append_session(STRATEGY_ID, {"role": "assistant", "content": "新回复"})
    context = build_context(store, STRATEGY_ID, chat_turns=10)
    assert [m["content"] for m in context["session_messages"]] == ["新问题", "新回复"]


def test_maybe_compress_threshold_resets_after_compression(tmp_path):
    store = make_store(tmp_path)
    for i in range(5):
        store.append_session(STRATEGY_ID, {"role": "user", "content": "长" * 100})
    fake = FakeLlm(content=json.dumps({"memory_summary": "摘要"}))
    assert maybe_compress(store, STRATEGY_ID, fake, threshold_chars=100) is True
    calls = len(fake.calls)
    store.append_session(STRATEGY_ID, {"role": "user", "content": "短消息"})
    assert maybe_compress(store, STRATEGY_ID, fake, threshold_chars=100) is False
    assert len(fake.calls) == calls
