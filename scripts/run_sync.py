from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from market_monitor.config import ConfigError, load_settings
from market_monitor.datasource.client import HithinkClient
from market_monitor.datasource.sync import SyncContext, run_job
from market_monitor.store.schema import init_db
from market_monitor.syncers import meta, prices, special
from market_monitor.validation import build_validation_report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MarketMonitor 阶段一同步入口")
    parser.add_argument("--date", default=date.today().isoformat(), help="交易日 YYYY-MM-DD")
    parser.add_argument("--history-start", default=None, help="日线同步起始日，默认只同步 --date 当天")
    parser.add_argument("--skip-hot", action="store_true", help="跳过实时热榜同步")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        day = date.fromisoformat(args.date)
        start = date.fromisoformat(args.history_start) if args.history_start else day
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
    failed_jobs: list[str] = []
    try:
        client = HithinkClient(settings)
        ctx = SyncContext(conn=conn, client=client, settings=settings)

        def sync_prices(c: SyncContext) -> int:
            codes = meta.select_stock_universe(c.conn)
            return prices.sync_daily_bars(c, codes, start, day)

        jobs = [
            ("sync_instruments", lambda c: meta.sync_instruments(c)),
            ("sync_trade_calendar", lambda c: meta.sync_trade_calendar(c, date(day.year, 1, 1), day)),
            ("sync_daily_bars", sync_prices),
            ("sync_limit_up_pool", lambda c: special.sync_limit_up_pool(c, day)),
            ("sync_limit_down_pool", lambda c: special.sync_limit_down_pool(c, day)),
            ("sync_limit_break_pool", lambda c: special.sync_limit_break_pool(c, day)),
            ("sync_limit_up_ladder", lambda c: special.sync_limit_up_ladder(c)),
            ("sync_dragon_tiger", lambda c: special.sync_dragon_tiger(c, day)),
        ]
        for name, fn in jobs:
            ok = run_job(ctx, name, day.isoformat(), fn)
            print(f"[{name}] {'ok' if ok else 'failed'}")
            if not ok:
                failed_jobs.append(name)

        if not args.skip_hot and day == date.today():
            ok = run_job(ctx, "sync_hot_lists", day.isoformat(), lambda c: special.sync_hot_lists(c, datetime.now()))
            print(f"[sync_hot_lists] {'ok' if ok else 'failed'}")
            if not ok:
                failed_jobs.append("sync_hot_lists")

        report = build_validation_report(conn, day)
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        if client is not None:
            client.close()
        conn.close()
    return 0 if not report["issues"] and not failed_jobs else 1


if __name__ == "__main__":
    raise SystemExit(main())
