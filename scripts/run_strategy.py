from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from market_monitor.config import ConfigError, load_settings
from market_monitor.llm.client import LlmError, OpenAiCompatClient
from market_monitor.store.schema import init_db
from market_monitor.strategies.runner import run_strategy
from market_monitor.strategies.store import StrategyFileStore


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MarketMonitor 策略手动运行入口")
    parser.add_argument("--strategy-id", required=True, help="已确认策略 ID")
    parser.add_argument("--date", default=date.today().isoformat(), help="交易日 YYYY-MM-DD")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        day = date.fromisoformat(args.date)
    except ValueError as exc:
        print(f"invalid date argument: {exc}", file=sys.stderr)
        return 2
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2

    conn = init_db(settings.db_path)
    client = None
    try:
        try:
            client = OpenAiCompatClient(settings)
        except LlmError as exc:
            print(f"llm configuration error: {exc}", file=sys.stderr)
            return 2
        store = StrategyFileStore(settings.strategies_dir)
        try:
            result = run_strategy(conn, store, client, args.strategy_id, day, trigger="manual")
        except ValueError as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 2
    finally:
        if client is not None:
            client.close()
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
