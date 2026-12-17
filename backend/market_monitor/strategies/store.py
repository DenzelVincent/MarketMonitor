from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path

import yaml

_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")

DEFAULT_MEMORY: dict = {
    "strategy_summary": "",
    "memory_summary": "",
    "confirmed_points": [],
    "rejected_ideas": [],
    "recent_runs": [],
}


def _validate_strategy_id(strategy_id: str) -> None:
    if not isinstance(strategy_id, str) or not _ID_RE.match(strategy_id):
        raise ValueError(f"非法策略 ID: {strategy_id!r}")


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class StrategyFileStore:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    def strategy_dir(self, strategy_id: str) -> Path:
        _validate_strategy_id(strategy_id)
        path = self.root / strategy_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _file(self, strategy_id: str, name: str) -> Path:
        _validate_strategy_id(strategy_id)
        return self.root / strategy_id / name

    def append_session(self, strategy_id: str, entry: dict) -> None:
        path = self._file(strategy_id, "session.jsonl")
        self.strategy_dir(strategy_id)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def read_session(self, strategy_id: str, limit: int | None = None) -> list[dict]:
        path = self._file(strategy_id, "session.jsonl")
        if not path.exists():
            return []
        entries: list[dict] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                entries.append(entry)
        if limit is not None:
            if limit <= 0:
                return []
            return entries[-limit:]
        return entries

    def save_strategy_definition(self, strategy_id: str, definition: dict, schedule: dict) -> int:
        existing = self.load_strategy_definition(strategy_id)
        version = int(existing["version"]) + 1 if existing else 1
        doc = {
            "version": version,
            "definition": definition,
            "schedule": schedule,
            "confirmed_at": datetime.now().isoformat(timespec="seconds"),
        }
        text = yaml.safe_dump(doc, allow_unicode=True, sort_keys=False)
        directory = self.strategy_dir(strategy_id)
        _atomic_write(directory / f"strategy.v{version}.yaml", text)
        _atomic_write(directory / "strategy.yaml", text)
        return version

    def load_strategy_definition(self, strategy_id: str) -> dict | None:
        path = self._file(strategy_id, "strategy.yaml")
        if not path.exists():
            return None
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None

    def load_memory(self, strategy_id: str) -> dict:
        memory = {key: (value.copy() if isinstance(value, list) else value)
                  for key, value in DEFAULT_MEMORY.items()}
        path = self._file(strategy_id, "memory.json")
        if path.exists():
            text = path.read_text(encoding="utf-8").strip()
            if text:
                data = json.loads(text)
                if isinstance(data, dict):
                    memory.update(data)
        return memory

    def save_memory(self, strategy_id: str, memory: dict) -> None:
        path = self._file(strategy_id, "memory.json")
        self.strategy_dir(strategy_id)
        _atomic_write(path, json.dumps(memory, ensure_ascii=False, indent=2))
