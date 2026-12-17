from __future__ import annotations

from collections import defaultdict
from datetime import date

import duckdb

from market_monitor.indicators.config import IndicatorConfig
from market_monitor.indicators.series import (
    above_ma,
    mean_last,
    ratio_change,
    return_over,
    volume_multiple,
)
from market_monitor.store.repo import replace_rows

COLUMNS = [
    "trade_date", "thscode", "name", "close", "pct_chg", "ret_5d", "ret_20d",
    "ret_60d", "ma20", "ma60", "above_ma20", "above_ma60", "avg_turnover_20d",
    "vol_multiple_5d", "vol_multiple_20d", "is_st", "board",
]


def compute_stock_metrics(
    conn: duckdb.DuckDBPyConnection,
    trade_date: date,
    cfg: IndicatorConfig | None = None,
) -> int:
    _ = cfg or IndicatorConfig()
    series: dict[str, list[tuple[date, float | None, float | None, float | None]]] = defaultdict(list)
    for thscode, day, close, volume, turnover in conn.execute(
        "SELECT thscode, trade_date, close, volume, turnover FROM daily_bars "
        "WHERE adjust = 'forward' AND trade_date <= ? ORDER BY thscode, trade_date",
        [trade_date],
    ).fetchall():
        series[thscode].append((day, close, volume, turnover))

    instruments = {
        row[0]: row[1:]
        for row in conn.execute("SELECT thscode, name, is_st, board FROM instruments").fetchall()
    }

    rows = []
    for thscode, bars in series.items():
        idx = next((i for i, bar in enumerate(bars) if bar[0] == trade_date), None)
        if idx is None:
            continue
        closes = [bar[1] for bar in bars[: idx + 1]]
        volumes = [bar[2] for bar in bars[: idx + 1]]
        turnovers = [bar[3] for bar in bars[: idx + 1]]
        close = closes[idx]
        prev_close = closes[idx - 1] if idx >= 1 else None
        ma20 = mean_last(closes, idx, 20)
        ma60 = mean_last(closes, idx, 60)
        name, is_st, board = instruments.get(thscode, (None, None, None))
        rows.append((
            trade_date,
            thscode,
            name,
            close,
            ratio_change(close, prev_close),
            return_over(closes, idx, 5),
            return_over(closes, idx, 20),
            return_over(closes, idx, 60),
            ma20,
            ma60,
            above_ma(close, ma20),
            above_ma(close, ma60),
            mean_last(turnovers, idx, 20),
            volume_multiple(volumes, idx, 5),
            volume_multiple(volumes, idx, 20),
            bool(is_st) if is_st is not None else False,
            board,
        ))
    conn.execute("DELETE FROM stock_metrics_daily WHERE trade_date = ?", [trade_date])
    return replace_rows(conn, "stock_metrics_daily", COLUMNS, rows)
