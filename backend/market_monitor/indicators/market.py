from __future__ import annotations

import json
import math
import statistics
from collections import defaultdict
from datetime import date

import duckdb

from market_monitor.indicators.config import IndicatorConfig
from market_monitor.indicators.series import above_ma, mean_last, ratio_change, return_over
from market_monitor.store.repo import replace_rows

COLUMNS = [
    "trade_date", "style_label", "hs300_above_ma20", "hs300_above_ma60",
    "hs300_vol_20d", "small_large_ratio_20d", "growth_value_ratio_20d",
    "total_turnover", "turnover_percentile_60d", "limit_up_count",
    "limit_down_count", "limit_break_count", "seal_rate", "max_board_height",
    "promotion_rate", "up_ratio", "median_pct_chg", "sentiment_score",
    "sentiment_label", "raw_json",
]


def _index_stats(conn: duckdb.DuckDBPyConnection, codes: list[str], trade_date: date) -> dict:
    series: dict[str, list[tuple[date, float | None]]] = defaultdict(list)
    placeholders = ", ".join(["?"] * len(codes))
    for thscode, day, close in conn.execute(
        f"SELECT thscode, trade_date, close FROM index_bars "
        f"WHERE thscode IN ({placeholders}) AND trade_date <= ? ORDER BY thscode, trade_date",
        [*codes, trade_date],
    ).fetchall():
        series[thscode].append((day, close))

    stats = {}
    for thscode, bars in series.items():
        idx = next((i for i, bar in enumerate(bars) if bar[0] == trade_date), None)
        if idx is None:
            continue
        closes = [bar[1] for bar in bars[: idx + 1]]
        close = closes[idx]
        ma20 = mean_last(closes, idx, 20)
        ma60 = mean_last(closes, idx, 60)
        returns = [ratio_change(closes[i], closes[i - 1]) for i in range(1, idx + 1)]
        valid_returns = [r for r in returns[-20:] if r is not None]
        vol_20d = (
            statistics.pstdev(valid_returns) * math.sqrt(252) if len(valid_returns) >= 2 else None
        )
        stats[thscode] = {
            "close": close,
            "above_ma20": above_ma(close, ma20),
            "above_ma60": above_ma(close, ma60),
            "ret_20d": return_over(closes, idx, 20),
            "vol_20d": vol_20d,
        }
    return stats


def _style_label(above_ma20: bool | None, above_ma60: bool | None) -> str | None:
    if above_ma20 is None or above_ma60 is None:
        return None
    if above_ma20 and above_ma60:
        return "多头"
    if not above_ma20 and not above_ma60:
        return "空头"
    return "震荡"


def _sentiment_label(score: float | None) -> str | None:
    if score is None:
        return None
    if score < 20:
        return "冰点"
    if score < 40:
        return "偏冷"
    if score <= 60:
        return "中性"
    if score <= 80:
        return "偏热"
    return "过热"


def _spread(stats: dict, left: str, right: str) -> float | None:
    left_ret = stats.get(left, {}).get("ret_20d")
    right_ret = stats.get(right, {}).get("ret_20d")
    if left_ret is None or right_ret is None:
        return None
    return left_ret - right_ret


def compute_market_state(
    conn: duckdb.DuckDBPyConnection,
    trade_date: date,
    cfg: IndicatorConfig | None = None,
) -> int:
    cfg = cfg or IndicatorConfig()
    source_tables = (
        "daily_bars", "index_bars", "limit_up_pool", "limit_down_pool",
        "limit_break_pool", "limit_up_ladder", "stock_metrics_daily",
    )
    if not any(
        conn.execute(f"SELECT COUNT(*) FROM {table} WHERE trade_date = ?", [trade_date]).fetchone()[0]
        for table in source_tables
    ):
        return 0
    codes = sorted({
        cfg.benchmark_index, cfg.small_index, cfg.large_index,
        cfg.growth_index, cfg.value_index,
    })
    stats = _index_stats(conn, codes, trade_date)
    benchmark = stats.get(cfg.benchmark_index, {})
    hs300_above_ma20 = benchmark.get("above_ma20")
    hs300_above_ma60 = benchmark.get("above_ma60")
    style_label = _style_label(hs300_above_ma20, hs300_above_ma60)
    hs300_vol_20d = benchmark.get("vol_20d")
    small_large_ratio_20d = _spread(stats, cfg.small_index, cfg.large_index)
    growth_value_ratio_20d = _spread(stats, cfg.growth_index, cfg.value_index)

    limit_up_count = conn.execute(
        "SELECT COUNT(*) FROM limit_up_pool WHERE trade_date = ?", [trade_date]
    ).fetchone()[0]
    limit_down_count = conn.execute(
        "SELECT COUNT(*) FROM limit_down_pool WHERE trade_date = ?", [trade_date]
    ).fetchone()[0]
    limit_break_count = conn.execute(
        "SELECT COUNT(*) FROM limit_break_pool WHERE trade_date = ?", [trade_date]
    ).fetchone()[0]
    max_board_height = conn.execute(
        "SELECT MAX(continue_day_cnt) FROM limit_up_pool WHERE trade_date = ?", [trade_date]
    ).fetchone()[0]
    seal_rate = (
        limit_up_count / (limit_up_count + limit_break_count)
        if (limit_up_count + limit_break_count) > 0 else None
    )
    ladder_rows = conn.execute(
        "SELECT seal_nextday FROM limit_up_ladder WHERE trade_date = ? AND seal_nextday IS NOT NULL",
        [trade_date],
    ).fetchall()
    promotion_rate = (
        sum(1 for (sealed,) in ladder_rows if sealed) / len(ladder_rows)
        if ladder_rows else None
    )

    pct_chgs = [
        row[0] for row in conn.execute(
            "SELECT pct_chg FROM stock_metrics_daily WHERE trade_date = ? AND pct_chg IS NOT NULL",
            [trade_date],
        ).fetchall()
    ]
    up_ratio = sum(1 for value in pct_chgs if value > 0) / len(pct_chgs) if pct_chgs else None
    median_pct_chg = statistics.median(pct_chgs) if pct_chgs else None

    score = 50.0
    if up_ratio is not None:
        score += (up_ratio - 0.5) * 100
    if seal_rate is not None:
        score += (seal_rate - 0.5) * 40
    limit_term = (
        (limit_up_count - limit_down_count) / max(limit_up_count + limit_down_count, 1) * 20
    )
    score += max(-20.0, min(20.0, limit_term))
    sentiment_score = round(max(0.0, min(100.0, score)), 2)
    sentiment_label = _sentiment_label(sentiment_score)

    turnover_series = [
        (day, total) for day, total in conn.execute(
            "SELECT trade_date, SUM(turnover) FROM daily_bars "
            "WHERE adjust = 'forward' AND trade_date <= ? GROUP BY trade_date ORDER BY trade_date",
            [trade_date],
        ).fetchall() if total is not None
    ]
    total_turnover = next((total for day, total in turnover_series if day == trade_date), None)
    turnover_percentile_60d = None
    if total_turnover is not None:
        window = [total for _day, total in turnover_series[-60:]]
        turnover_percentile_60d = sum(1 for total in window if total <= total_turnover) / len(window)

    raw = {
        "style_label": style_label,
        "hs300_above_ma20": hs300_above_ma20,
        "hs300_above_ma60": hs300_above_ma60,
        "hs300_vol_20d": hs300_vol_20d,
        "small_large_ratio_20d": small_large_ratio_20d,
        "growth_value_ratio_20d": growth_value_ratio_20d,
        "total_turnover": total_turnover,
        "turnover_percentile_60d": turnover_percentile_60d,
        "limit_up_count": limit_up_count,
        "limit_down_count": limit_down_count,
        "limit_break_count": limit_break_count,
        "seal_rate": seal_rate,
        "max_board_height": max_board_height,
        "promotion_rate": promotion_rate,
        "up_ratio": up_ratio,
        "median_pct_chg": median_pct_chg,
        "sentiment_score": sentiment_score,
        "sentiment_label": sentiment_label,
    }
    values = {
        "trade_date": trade_date,
        **raw,
        "raw_json": json.dumps(raw, ensure_ascii=False, separators=(",", ":")),
    }
    rows = [tuple(values[column] for column in COLUMNS)]
    conn.execute("DELETE FROM market_state_daily WHERE trade_date = ?", [trade_date])
    return replace_rows(conn, "market_state_daily", COLUMNS, rows)
