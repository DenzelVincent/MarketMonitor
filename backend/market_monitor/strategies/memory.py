from __future__ import annotations

import json

from market_monitor.llm.client import LlmError
from market_monitor.strategies.store import StrategyFileStore

COMPRESSION_PROMPT = (
    "你负责压缩选股策略会话记录。请将较早的对话压缩为结构化 JSON 摘要，必须保留："
    "策略版本变更、用户明确修正、被否决的思路、风险约束。"
    "仅输出 JSON 对象，字段为 memory_summary（字符串）、confirmed_points（字符串数组）、"
    "rejected_ideas（字符串数组），不要输出其他内容。"
)


def estimate_chars(messages: list[dict]) -> int:
    total = 0
    for message in messages:
        content = message.get("content") if isinstance(message, dict) else getattr(message, "content", "")
        if isinstance(content, str):
            total += len(content)
        elif content is not None:
            total += len(json.dumps(content, ensure_ascii=False))
    return total


def _definition_block(definition: dict | None) -> str:
    if not definition:
        return ""
    return "## 策略定义\n" + json.dumps(definition, ensure_ascii=False)


def _memory_block(memory: dict) -> str:
    lines: list[str] = []
    if memory.get("strategy_summary"):
        lines.append(f"策略摘要: {memory['strategy_summary']}")
    if memory.get("memory_summary"):
        lines.append(f"记忆摘要: {memory['memory_summary']}")
    confirmed = memory.get("confirmed_points") or []
    if confirmed:
        lines.append("已确认要点: " + "；".join(str(item) for item in confirmed))
    rejected = memory.get("rejected_ideas") or []
    if rejected:
        lines.append("被否决思路: " + "；".join(str(item) for item in rejected))
    recent_runs = memory.get("recent_runs") or []
    if recent_runs:
        lines.append("近期运行: " + json.dumps(recent_runs[-3:], ensure_ascii=False))
    if not lines:
        return ""
    return "## 策略记忆\n" + "\n".join(lines)


def _recent_entries(entries: list[dict]) -> list[dict]:
    start = 0
    for entry in entries:
        if (
            isinstance(entry, dict)
            and entry.get("type") == "compression"
            and isinstance(entry.get("covers_until"), int)
            and not isinstance(entry.get("covers_until"), bool)
        ):
            start = entry["covers_until"]
    recent = [entry for entry in entries[start:] if entry.get("type") != "compression"]
    return recent


def build_context(
    store: StrategyFileStore,
    strategy_id: str,
    chat_turns: int = 10,
    max_chars: int = 8000,
) -> dict:
    definition = store.load_strategy_definition(strategy_id)
    memory = store.load_memory(strategy_id)
    entries = _recent_entries(store.read_session(strategy_id))
    chat_entries = [
        entry for entry in entries
        if entry.get("role") in ("user", "assistant") and isinstance(entry.get("content"), str)
    ]
    session_messages = chat_entries[-chat_turns:] if chat_turns > 0 else []

    definition_block = _definition_block(definition)
    memory_block = _memory_block(memory)

    def compose(def_block: str, mem_block: str, messages: list[dict]) -> tuple[str, int]:
        system_context = "\n\n".join(part for part in (def_block, mem_block) if part)
        return system_context, len(system_context) + estimate_chars(messages)

    session_messages = list(session_messages)
    system_context, total = compose(definition_block, memory_block, session_messages)
    while session_messages and total > max_chars:
        session_messages.pop(0)
        system_context, total = compose(definition_block, memory_block, session_messages)
    if total > max_chars and memory_block:
        separator = 2 if definition_block else 0
        allowed = max_chars - len(definition_block) - separator - estimate_chars(session_messages)
        memory_block = memory_block[:allowed] if allowed > 0 else ""
        system_context, total = compose(definition_block, memory_block, session_messages)
    return {"system_context": system_context, "session_messages": session_messages}


def _parse_json_object(text: str) -> dict | None:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end < start:
        return None
    try:
        data = json.loads(cleaned[start:end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _merge_unique(existing: object, new: object) -> list:
    merged: list = []
    for source in (existing, new):
        if not isinstance(source, list):
            continue
        for item in source:
            if item not in merged:
                merged.append(item)
    return merged


def maybe_compress(
    store: StrategyFileStore,
    strategy_id: str,
    llm_client,
    threshold_chars: int = 12000,
) -> bool:
    all_entries = store.read_session(strategy_id)
    recent = _recent_entries(all_entries)
    total_chars = sum(len(json.dumps(entry, ensure_ascii=False)) for entry in recent)
    if total_chars <= threshold_chars:
        return False
    transcript = "\n".join(json.dumps(entry, ensure_ascii=False) for entry in recent)
    messages = [
        {"role": "system", "content": COMPRESSION_PROMPT},
        {"role": "user", "content": transcript},
    ]
    try:
        response = llm_client.chat(messages)
    except (LlmError, ValueError):
        return False
    except Exception:
        return False
    payload = _parse_json_object(getattr(response, "content", "") or "")
    if not payload:
        return False
    summary = payload.get("memory_summary")
    if not isinstance(summary, str) or not summary.strip():
        return False

    memory = store.load_memory(strategy_id)
    memory["memory_summary"] = summary
    memory["confirmed_points"] = _merge_unique(
        memory.get("confirmed_points"), payload.get("confirmed_points")
    )
    memory["rejected_ideas"] = _merge_unique(
        memory.get("rejected_ideas"), payload.get("rejected_ideas")
    )
    store.save_memory(strategy_id, memory)
    store.append_session(strategy_id, {
        "type": "compression",
        "covers_until": len(all_entries),
        "summary": summary,
    })
    return True
