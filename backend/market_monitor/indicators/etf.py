from __future__ import annotations

from collections import defaultdict
from datetime import date

import duckdb

from market_monitor.indicators.config import IndicatorConfig
from market_monitor.indicators.series import ratio_change, return_over, volume_multiple
from market_monitor.store.repo import replace_rows

COLUMNS = [
    "trade_date", "thscode", "name", "index_code", "close", "pct_chg", "ret_5d",
    "ret_20d", "rel_strength_20d", "vol_multiple_5d", "vol_multiple_20d", "turnover",
]


def compute_etf_metrics(
    conn: duckdb.DuckDBPyConnection,
    trade_date: date,
    cfg: IndicatorConfig | None = None,
) -> int:
    _ = cfg or IndicatorConfig()
    series: dict[str, list[tuple[date, float | None, float | None, float | None]]] = defaultdict(list)
    for thscode, day, close, volume, turnover in conn.execute(
        "SELECT thscode, trade_date, close, volume, turnover FROM etf_bars "
        "WHERE trade_date <= ? ORDER BY thscode, trade_date",
        [trade_date],
    ).fetchall():
        series[thscode].append((day, close, volume, turnover))

    mapping = {
        row[0]: (row[1], row[2])
        for row in conn.execute("SELECT etf_code, index_code, name FROM etf_mapping").fetchall()
    }
    snapshot_names = {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT thscode, arg_max(name, poll_time) FROM etf_snapshots GROUP BY thscode"
        ).fetchall()
    }

    index_codes = sorted({code for code, _ in mapping.values() if code})
    index_series: dict[str, dict[date, list[float | None]]] = {}
    if index_codes:
        index_rows: dict[str, list[tuple[date, float | None]]] = defaultdict(list)
        placeholders = ", ".join(["?"] * len(index_codes))
        for code, day, close in conn.execute(
            f"SELECT thscode, trade_date, close FROM index_bars "
            f"WHERE thscode IN ({placeholders}) AND trade_date <= ? ORDER BY thscode, trade_date",
            [*index_codes, trade_date],
        ).fetchall():
            index_rows[code].append((day, close))
        for code, bars in index_rows.items():
            closes = [bar[1] for bar in bars]
            for idx, (day, _close) in enumerate(bars):
                index_series.setdefault(code, {})[day] = return_over(closes, idx, 20)

    rows = []
    for thscode, bars in series.items():
        idx = next((i for i, bar in enumerate(bars) if bar[0] == trade_date), None)
        if idx is None:
            continue
        closes = [bar[1] for bar in bars[: idx + 1]]
        volumes = [bar[2] for bar in bars[: idx + 1]]
        close = closes[idx]
        prev_close = closes[idx - 1] if idx >= 1 else None
        ret_20d = return_over(closes, idx, 20)
        index_code, mapping_name = mapping.get(thscode, (None, None))
        name = snapshot_names.get(thscode) or mapping_name or None
        rel_strength = None
        if index_code and ret_20d is not None:
            index_ret = index_series.get(index_code, {}).get(trade_date)
            if index_ret is not None:
                rel_strength = ret_20d - index_ret
        rows.append((
            trade_date,
            thscode,
            name,
            index_code,
            close,
            ratio_change(close, prev_close),
            return_over(closes, idx, 5),
            ret_20d,
            rel_strength,
            volume_multiple(volumes, idx, 5),
            volume_multiple(volumes, idx, 20),
            bars[idx][3],
        ))
    conn.execute("DELETE FROM etf_metrics_daily WHERE trade_date = ?", [trade_date])
    return replace_rows(conn, "etf_metrics_daily", COLUMNS, rows)
