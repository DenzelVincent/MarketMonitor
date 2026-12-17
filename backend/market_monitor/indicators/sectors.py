from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import date

import duckdb

from market_monitor.indicators.config import IndicatorConfig
from market_monitor.indicators.leaders import latest_constituents
from market_monitor.indicators.series import ratio_change, return_over, volume_multiple
from market_monitor.store.repo import replace_rows

COLUMNS = [
    "trade_date", "sector_code", "sector_type", "name", "close", "pct_chg",
    "ret_5d", "ret_20d", "ret_60d", "rel_strength_20d", "up_ratio",
    "above_ma20_ratio", "divergence", "amount_share", "vol_multiple_5d",
    "vol_multiple_20d", "dt_net_value", "dt_org_net_value",
    "dt_hot_money_net_value", "dt_stock_count", "hot_rank_count",
    "hot_rank_change_sum", "event_count", "rank_20d", "rank_change_5d", "raw_json",
]


def _index_metrics(conn: duckdb.DuckDBPyConnection, codes: list[str], trade_date: date) -> dict:
    series: dict[str, list[tuple]] = defaultdict(list)
    placeholders = ", ".join(["?"] * len(codes))
    for thscode, day, close, turnover in conn.execute(
        f"SELECT thscode, trade_date, close, turnover FROM index_bars "
        f"WHERE thscode IN ({placeholders}) AND trade_date <= ? ORDER BY thscode, trade_date",
        [*codes, trade_date],
    ).fetchall():
        series[thscode].append((day, close, turnover))

    result = {}
    for thscode, bars in series.items():
        idx = next((i for i, bar in enumerate(bars) if bar[0] == trade_date), None)
        if idx is None:
            continue
        closes = [bar[1] for bar in bars[: idx + 1]]
        turnovers = [bar[2] for bar in bars[: idx + 1]]
        result[thscode] = {
            "close": closes[idx],
            "pct_chg": ratio_change(closes[idx], closes[idx - 1] if idx >= 1 else None),
            "ret_5d": return_over(closes, idx, 5),
            "ret_20d": return_over(closes, idx, 20),
            "ret_60d": return_over(closes, idx, 60),
            "vol_multiple_5d": volume_multiple(turnovers, idx, 5),
            "vol_multiple_20d": volume_multiple(turnovers, idx, 20),
        }
    return result


def _sum_values(values: list[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return sum(present) if present else None


def compute_sector_metrics(
    conn: duckdb.DuckDBPyConnection,
    trade_date: date,
    cfg: IndicatorConfig | None = None,
) -> int:
    cfg = cfg or IndicatorConfig()
    catalog = conn.execute(
        "SELECT index_code, name, index_type FROM sector_catalog ORDER BY index_code"
    ).fetchall()
    codes = sorted({row[0] for row in catalog} | {cfg.benchmark_index})
    index_data = _index_metrics(conn, codes, trade_date)
    benchmark_ret_20d = index_data.get(cfg.benchmark_index, {}).get("ret_20d")

    constituents = latest_constituents(conn, trade_date)

    stock_metrics = {
        row[0]: (row[1], row[2])
        for row in conn.execute(
            "SELECT thscode, pct_chg, above_ma20 FROM stock_metrics_daily WHERE trade_date = ?",
            [trade_date],
        ).fetchall()
    }
    daily_turnover = {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT thscode, turnover FROM daily_bars WHERE trade_date = ? AND adjust = 'forward'",
            [trade_date],
        ).fetchall()
        if row[1] is not None
    }
    total_turnover = sum(daily_turnover.values())

    dragon_tiger: dict[str, tuple] = {
        row[0]: (row[1], row[2], row[3])
        for row in conn.execute(
            "SELECT thscode, net_value, org_net_value, hot_money_net_value FROM dragon_tiger "
            "WHERE trade_date = ? AND board_type = 'all' AND range_days = 1",
            [trade_date],
        ).fetchall()
    }
    hot_rows = conn.execute(
        "SELECT thscode, rank_change FROM hot_rank "
        "WHERE CAST(captured_at AS DATE) = ? AND source = 'hot_stock' AND period = 'day'",
        [trade_date],
    ).fetchall()
    hot_by_stock: dict[str, list[float | None]] = defaultdict(list)
    for thscode, rank_change in hot_rows:
        hot_by_stock[thscode].append(rank_change)
    event_counts: dict[str, int] = defaultdict(int)
    for (thscode,) in conn.execute(
        "SELECT thscode FROM event_items WHERE trade_date = ?", [trade_date]
    ).fetchall():
        event_counts[thscode] += 1

    records = []
    for sector_code, name, sector_type in catalog:
        idx = index_data.get(sector_code, {})
        ret_20d = idx.get("ret_20d")
        rel_strength_20d = None
        if ret_20d is not None and benchmark_ret_20d is not None:
            rel_strength_20d = ret_20d - benchmark_ret_20d

        members = constituents.get(sector_code, [])
        pct_chgs = [stock_metrics[code][0] for code in members
                    if code in stock_metrics and stock_metrics[code][0] is not None]
        above_flags = [stock_metrics[code][1] for code in members
                       if code in stock_metrics and stock_metrics[code][1] is not None]
        up_ratio = (sum(1 for value in pct_chgs if value > 0) / len(pct_chgs)) if pct_chgs else None
        above_ma20_ratio = (
            sum(1 for flag in above_flags if flag) / len(above_flags) if above_flags else None
        )
        divergence = statistics.pstdev(pct_chgs) if len(pct_chgs) >= 2 else None

        member_turnovers = [daily_turnover[code] for code in members if code in daily_turnover]
        amount_share = None
        if member_turnovers and total_turnover > 0:
            amount_share = sum(member_turnovers) / total_turnover

        dt_members = [dragon_tiger[code] for code in members if code in dragon_tiger]
        dt_stock_count = len(dt_members)
        dt_net_value = _sum_values([row[0] for row in dt_members]) if dt_members else None
        dt_org_net_value = _sum_values([row[1] for row in dt_members]) if dt_members else None
        dt_hot_money_net_value = _sum_values([row[2] for row in dt_members]) if dt_members else None

        hot_members = [code for code in members if code in hot_by_stock]
        hot_rank_count = len(set(hot_members))
        hot_rank_change_sum = _sum_values(
            [change for code in hot_members for change in hot_by_stock[code]]
        )

        event_count = sum(event_counts[code] for code in members)

        records.append({
            "sector_code": sector_code,
            "sector_type": sector_type,
            "name": name,
            "close": idx.get("close"),
            "pct_chg": idx.get("pct_chg"),
            "ret_5d": idx.get("ret_5d"),
            "ret_20d": ret_20d,
            "ret_60d": idx.get("ret_60d"),
            "rel_strength_20d": rel_strength_20d,
            "up_ratio": up_ratio,
            "above_ma20_ratio": above_ma20_ratio,
            "divergence": divergence,
            "amount_share": amount_share,
            "vol_multiple_5d": idx.get("vol_multiple_5d"),
            "vol_multiple_20d": idx.get("vol_multiple_20d"),
            "dt_net_value": dt_net_value,
            "dt_org_net_value": dt_org_net_value,
            "dt_hot_money_net_value": dt_hot_money_net_value,
            "dt_stock_count": dt_stock_count,
            "hot_rank_count": hot_rank_count,
            "hot_rank_change_sum": hot_rank_change_sum,
            "event_count": event_count,
            "rank_20d": None,
            "rank_change_5d": None,
            "raw_json": None,
        })

    ordered = sorted(records, key=lambda r: (
        r["ret_20d"] is None, -(r["ret_20d"] or 0.0), r["sector_code"],
    ))
    for rank, record in enumerate(ordered, start=1):
        record["rank_20d"] = rank

    prev_rows = conn.execute(
        "SELECT trade_date FROM trade_calendar WHERE trade_date < ? "
        "ORDER BY trade_date DESC LIMIT 5",
        [trade_date],
    ).fetchall()
    prev_date = prev_rows[4][0] if len(prev_rows) == 5 else None
    prev_ranks: dict[str, int | None] = {}
    if prev_date is not None:
        prev_ranks = {
            row[0]: row[1]
            for row in conn.execute(
                "SELECT sector_code, rank_20d FROM sector_metrics_daily WHERE trade_date = ?",
                [prev_date],
            ).fetchall()
        }
    for record in records:
        prev_rank = prev_ranks.get(record["sector_code"]) if prev_date is not None else None
        if prev_rank is not None and record["rank_20d"] is not None:
            record["rank_change_5d"] = prev_rank - record["rank_20d"]

    rows = []
    for record in records:
        rows.append(tuple(
            trade_date if column == "trade_date" else record[column] for column in COLUMNS
        ))
    conn.execute("DELETE FROM sector_metrics_daily WHERE trade_date = ?", [trade_date])
    return replace_rows(conn, "sector_metrics_daily", COLUMNS, rows)
