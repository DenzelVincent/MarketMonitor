from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from market_monitor.config import ConfigError, load_settings
from market_monitor.datasource.client import HithinkClient
from market_monitor.datasource.sync import SyncContext, run_job
from market_monitor.store.schema import init_db
from market_monitor.syncers import funds, indices, meta, news, prices, special
from market_monitor.validation import build_validation_report


def _split_codes(value: str | None) -> list[str]:
    if not value:
        return []
    return [code.strip() for code in value.split(",") if code.strip()]


def read_etf_codes(explicit: str | None) -> list[str]:
    if explicit:
        return _split_codes(explicit)
    config_dir = Path(os.environ.get("MARKET_MONITOR_CONFIG_DIR", "config"))
    try:
        data = yaml.safe_load((config_dir / "sectors.yaml").read_text(encoding="utf-8"))
    except Exception:
        return []
    mapping = data.get("etf_mapping") if isinstance(data, dict) else None
    if not isinstance(mapping, dict):
        return []
    return [str(code) for code in mapping.keys()]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MarketMonitor 阶段一同步入口")
    parser.add_argument("--date", default=date.today().isoformat(), help="交易日 YYYY-MM-DD")
    parser.add_argument("--history-start", default=None, help="日线同步起始日，默认只同步 --date 当天")
    parser.add_argument("--skip-hot", action="store_true", help="跳过实时热榜同步")
    parser.add_argument("--index-codes", default=None, help="指数代码，逗号分隔，默认读取 sector_catalog")
    parser.add_argument("--etf-codes", default=None, help="ETF 代码，逗号分隔，默认读取 sectors.yaml 的 etf_mapping")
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

        def sync_indices(c: SyncContext) -> int:
            total = indices.sync_index_catalog(c)
            if args.index_codes:
                codes = _split_codes(args.index_codes)
            else:
                rows = c.conn.execute(
                    "SELECT index_code FROM sector_catalog ORDER BY index_code"
                ).fetchall()
                codes = [row[0] for row in rows]
            for code in codes:
                total += indices.sync_index_constituents(c, code, day)
            total += indices.sync_index_bars(c, codes, start, day)
            return total

        etf_codes = read_etf_codes(args.etf_codes)
        jobs = [
            ("sync_instruments", lambda c: meta.sync_instruments(c)),
            ("sync_trade_calendar", lambda c: meta.sync_trade_calendar(c, date(day.year, 1, 1), day)),
            ("sync_daily_bars", sync_prices),
            ("sync_indices", sync_indices),
            ("sync_limit_up_pool", lambda c: special.sync_limit_up_pool(c, day)),
            ("sync_limit_down_pool", lambda c: special.sync_limit_down_pool(c, day)),
            ("sync_limit_break_pool", lambda c: special.sync_limit_break_pool(c, day)),
            ("sync_limit_up_ladder", lambda c: special.sync_limit_up_ladder(c)),
            ("sync_dragon_tiger", lambda c: special.sync_dragon_tiger(c, day)),
            ("sync_news_anomaly", lambda c: news.sync_news_anomaly(c, day, day)),
        ]
        if etf_codes:
            jobs.append(("sync_etf_bars", lambda c: funds.sync_etf_bars(c, etf_codes, start, day)))
            if day == date.today():
                jobs.append((
                    "sync_etf_snapshot",
                    lambda c: funds.sync_etf_snapshot(c, etf_codes, datetime.now()),
                ))
        for name, fn in jobs:
            ok = run_job(ctx, name, day.isoformat(), fn)
            print(f"[{name}] {'ok' if ok else 'failed'}")
            if not ok:
                failed_jobs.append(name)

        if not args.skip_hot and day == date.today():
            live_jobs = [
                ("sync_hot_lists", lambda c: special.sync_hot_lists(c, datetime.now())),
                ("sync_flash", lambda c: news.sync_flash(c)),
                ("sync_hot_topics", lambda c: news.sync_hot_topics(c)),
                ("sync_anomaly_reasons", lambda c: news.sync_anomaly_reasons(c)),
            ]
            for name, fn in live_jobs:
                ok = run_job(ctx, name, day.isoformat(), fn)
                print(f"[{name}] {'ok' if ok else 'failed'}")
                if not ok:
                    failed_jobs.append(name)

        report = build_validation_report(conn, day, etf_expected=bool(etf_codes))
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        if client is not None:
            client.close()
        conn.close()
    return 0 if not report["issues"] and not failed_jobs else 1


if __name__ == "__main__":
    raise SystemExit(main())
