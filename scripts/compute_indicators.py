from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from market_monitor.config import ConfigError, load_settings
from market_monitor.datasource.sync import SyncContext, run_job
from market_monitor.indicators.config import load_indicator_config
from market_monitor.indicators.pipeline import compute_daily_indicators
from market_monitor.store.schema import init_db


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MarketMonitor 阶段二指标计算入口")
    parser.add_argument("--date", default=date.today().isoformat(), help="交易日 YYYY-MM-DD")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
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
    cfg = load_indicator_config()
    conn = None
    try:
        conn = init_db(settings.db_path)
        ctx = SyncContext(conn=conn, client=None, settings=settings)
        result: dict[str, int] = {}

        def job(c: SyncContext) -> None:
            result.update(compute_daily_indicators(c.conn, day, cfg))

        ok = run_job(ctx, "compute_indicators", day.isoformat(), job)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if ok else 2
    except Exception as exc:  # noqa: BLE001 - report startup failure
        print(f"indicator computation failed: {exc}", file=sys.stderr)
        return 2
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
