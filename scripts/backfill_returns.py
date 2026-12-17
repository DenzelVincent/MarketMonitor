from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from market_monitor.config import ConfigError, load_settings
from market_monitor.datasource.sync import SyncContext, run_job
from market_monitor.store.schema import init_db
from market_monitor.tracking.backfill import backfill_returns


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MarketMonitor 候选收益回填入口")
    parser.add_argument("--date", default=None, help="交易日 YYYY-MM-DD，省略则全量回填")
    parser.add_argument("--horizons", default="1,3,5", help="持有期天数，逗号分隔，默认 1,3,5")
    return parser.parse_args(argv)


def parse_horizons(raw: str) -> tuple[int, ...]:
    try:
        values = tuple(int(part.strip()) for part in raw.split(",") if part.strip())
    except ValueError as exc:
        raise ValueError(f"invalid horizons: {raw}") from exc
    if not values or any(value <= 0 for value in values):
        raise ValueError(f"invalid horizons: {raw}")
    return values


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    day = None
    if args.date is not None:
        try:
            day = date.fromisoformat(args.date)
        except ValueError as exc:
            print(f"invalid date argument: {exc}", file=sys.stderr)
            return 2
    try:
        horizons = parse_horizons(args.horizons)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2

    conn = init_db(settings.db_path)
    try:
        ctx = SyncContext(conn=conn, client=None, settings=settings)
        result = {"written": 0}

        def job(c: SyncContext) -> None:
            result["written"] = backfill_returns(c.conn, horizons=horizons, trade_date=day)

        ok = run_job(ctx, "backfill_returns", day.isoformat() if day else None, job)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if ok else 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
