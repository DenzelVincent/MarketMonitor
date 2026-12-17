from __future__ import annotations

import json

import duckdb

VALID_TARGET_TYPES = {"industry", "concept", "etf", "stock"}
VALID_GRADES = {"观察", "关注", "候选"}


class OutputValidationError(ValueError):
    pass


def extract_json(text: str) -> dict:
    cleaned = (text or "").strip()
    if "```" in cleaned:
        lines = cleaned.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise OutputValidationError("输出中未找到 JSON 对象")
    try:
        data = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError as exc:
        raise OutputValidationError(f"输出 JSON 解析失败: {exc}") from exc
    if not isinstance(data, dict):
        raise OutputValidationError("输出 JSON 必须是对象")
    return data


def _serialize_evidence(evidence: object) -> str:
    if evidence is None:
        return "[]"
    if isinstance(evidence, str):
        stripped = evidence.strip()
        if not stripped:
            return "[]"
        try:
            json.loads(stripped)
        except ValueError:
            return json.dumps(evidence, ensure_ascii=False)
        return stripped
    if isinstance(evidence, (list, dict)):
        return json.dumps(evidence, ensure_ascii=False)
    raise OutputValidationError("evidence 必须是数组、对象或字符串")


def _lookup_target(conn: duckdb.DuckDBPyConnection, target_type: str, code: str) -> str:
    if target_type in ("industry", "concept"):
        row = conn.execute(
            "SELECT name, index_type FROM sector_catalog WHERE index_code = ?", [code]
        ).fetchone()
        if row is None:
            raise OutputValidationError(f"板块代码不存在: {code}")
        name, index_type = row[0], row[1]
        if index_type and str(index_type) != target_type:
            raise OutputValidationError(f"板块类型不匹配: {code} 为 {index_type}")
        return str(name or "")
    if target_type == "etf":
        row = conn.execute(
            "SELECT name FROM etf_mapping WHERE etf_code = ?", [code]
        ).fetchone()
        if row is not None:
            return str(row[0] or "")
        bar = conn.execute(
            "SELECT COUNT(*) FROM etf_bars WHERE thscode = ?", [code]
        ).fetchone()
        if bar and bar[0]:
            return ""
        raise OutputValidationError(f"ETF 代码不存在: {code}")
    row = conn.execute("SELECT name FROM instruments WHERE thscode = ?", [code]).fetchone()
    if row is None:
        raise OutputValidationError(f"股票代码不存在: {code}")
    return str(row[0] or "")


def validate_strategy_output(conn: duckdb.DuckDBPyConnection, data: dict) -> dict:
    if not isinstance(data, dict):
        raise OutputValidationError("输出必须是对象")
    summary = data.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise OutputValidationError("summary 必须是非空字符串")
    raw_candidates = data.get("candidates")
    if not isinstance(raw_candidates, list):
        raise OutputValidationError("candidates 必须是数组")

    changes = data.get("changes", [])
    if changes is None:
        changes = []
    if not isinstance(changes, (list, dict, str)):
        raise OutputValidationError("changes 类型不合法")
    risks = data.get("risks", "")
    if risks is None:
        risks = ""
    if not isinstance(risks, str):
        if isinstance(risks, (list, dict)):
            risks = json.dumps(risks, ensure_ascii=False)
        else:
            raise OutputValidationError("risks 类型不合法")

    normalized_candidates: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for index, raw in enumerate(raw_candidates):
        if not isinstance(raw, dict):
            raise OutputValidationError(f"第 {index + 1} 个候选必须是对象")
        target_type = raw.get("target_type")
        if target_type not in VALID_TARGET_TYPES:
            raise OutputValidationError(f"非法标的类型: {target_type}")
        code = raw.get("code")
        if not isinstance(code, str) or not code.strip():
            raise OutputValidationError(f"第 {index + 1} 个候选缺少代码")
        code = code.strip()
        grade = raw.get("grade")
        if grade not in VALID_GRADES:
            raise OutputValidationError(f"非法分级: {grade}")
        reason = raw.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise OutputValidationError(f"候选 {code} 缺少理由")
        key = (target_type, code)
        if key in seen:
            raise OutputValidationError(f"候选重复: {code}")
        seen.add(key)
        db_name = _lookup_target(conn, target_type, code)
        raw_name = raw.get("name")
        name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else db_name
        normalized_candidates.append({
            "target_type": target_type,
            "code": code,
            "name": name,
            "grade": grade,
            "reason": reason.strip(),
            "evidence": _serialize_evidence(raw.get("evidence")),
        })
    return {
        "summary": summary.strip(),
        "candidates": normalized_candidates,
        "changes": changes,
        "risks": risks,
    }
