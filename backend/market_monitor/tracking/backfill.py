from __future__ import annotations

from bisect import bisect_right
from datetime import date, datetime

import duckdb

from market_monitor.store.repo import replace_rows

RETURN_COLUMNS = [
    "candidate_id", "horizon_days", "strategy_id", "strategy_version", "trade_date",
    "target_type", "code", "grade", "filled", "unfilled_reason", "entry_date",
    "entry_price", "exit_date", "exit_price", "return_pct", "benchmark_code",
    "benchmark_return_pct", "excess_return_pct", "computed_at",
]

BAR_TABLES = {
    "stock": "daily_bars",
    "etf": "etf_bars",
    "industry": "index_bars",
    "concept": "index_bars",
}


def _load_calendar(conn: duckdb.DuckDBPyConnection) -> list[date]:
    return [
        row[0]
        for row in conn.execute(
            "SELECT trade_date FROM trade_calendar ORDER BY trade_date"
        ).fetchall()
    ]


def _load_bar(
    conn: duckdb.DuckDBPyConnection,
    target_type: str,
    code: str,
    day: date,
) -> tuple[float | None, float | None, float | None, float | None] | None:
    table = BAR_TABLES.get(target_type)
    if table is None:
        return None
    if target_type == "stock":
        row = conn.execute(
            "SELECT open, high, low, close FROM daily_bars "
            "WHERE thscode = ? AND trade_date = ? AND adjust = 'forward'",
            [code, day],
        ).fetchone()
    else:
        row = conn.execute(
            f"SELECT open, high, low, close FROM {table} WHERE thscode = ? AND trade_date = ?",
            [code, day],
        ).fetchone()
    if row is None:
        return None
    return row[0], row[1], row[2], row[3]


def _entry_price(bar: tuple[float | None, float | None, float | None, float | None] | None):
    if bar is None:
        return None
    open_, close = bar[0], bar[3]
    if open_ is not None:
        return open_
    return close


def _prev_close(conn: duckdb.DuckDBPyConnection, code: str, entry_date: date) -> float | None:
    row = conn.execute(
        "SELECT close FROM daily_bars WHERE thscode = ? AND adjust = 'forward' "
        "AND trade_date < ? AND close IS NOT NULL ORDER BY trade_date DESC LIMIT 1",
        [code, entry_date],
    ).fetchone()
    return row[0] if row else None


def _instrument(
    conn: duckdb.DuckDBPyConnection, code: str
) -> tuple[str | None, bool]:
    row = conn.execute(
        "SELECT board, is_st FROM instruments WHERE thscode = ?", [code]
    ).fetchone()
    if row is None:
        return None, False
    return row[0], bool(row[1])


def _limit_threshold(board: str | None, is_st: bool) -> float:
    if is_st:
        return 0.05
    if board == "chinext":
        return 0.20
    return 0.10


def _is_limit_up(
    bar: tuple[float | None, float | None, float | None, float | None] | None,
    prev_close: float | None,
    threshold: float,
) -> bool:
    if bar is None or prev_close is None or prev_close == 0:
        return False
    open_, high, low, close = bar
    if open_ is None or high is None or low is None or close is None:
        return False
    if not (open_ == high == low == close):
        return False
    return close / prev_close - 1 >= threshold - 0.005


def _benchmark_code(
    conn: duckdb.DuckDBPyConnection,
    target_type: str,
    code: str,
    board: str | None,
) -> str:
    if target_type == "stock":
        return "399006.SZ" if board == "chinext" else "000300.SH"
    if target_type == "etf":
        row = conn.execute(
            "SELECT index_code FROM etf_mapping WHERE etf_code = ?", [code]
        ).fetchone()
        if row is not None and row[0]:
            return str(row[0])
    return "000300.SH"


def _benchmark_return(
    conn: duckdb.DuckDBPyConnection,
    code: str,
    entry_date: date,
    exit_date: date,
) -> float | None:
    entry_row = conn.execute(
        "SELECT open, close FROM index_bars WHERE thscode = ? AND trade_date = ?",
        [code, entry_date],
    ).fetchone()
    exit_row = conn.execute(
        "SELECT close FROM index_bars WHERE thscode = ? AND trade_date = ?",
        [code, exit_date],
    ).fetchone()
    if entry_row is None or exit_row is None or exit_row[0] is None:
        return None
    entry = entry_row[0] if entry_row[0] is not None else entry_row[1]
    if entry is None or entry == 0:
        return None
    return exit_row[0] / entry - 1


def _build_row(
    conn: duckdb.DuckDBPyConnection,
    candidate: tuple,
    horizon: int,
    entry_date: date,
    exit_date: date,
    computed_at: datetime,
) -> list[object] | None:
    candidate_id, strategy_id, version, cand_date, target_type, code, grade = candidate
    board = None
    is_st = False
    if target_type == "stock":
        board, is_st = _instrument(conn, code)
    benchmark_code = _benchmark_code(conn, target_type, code, board)
    prefix = [
        candidate_id, horizon, strategy_id, version, cand_date,
        target_type, code, grade,
    ]

    entry_bar = _load_bar(conn, target_type, code, entry_date)
    entry_price = _entry_price(entry_bar)
    if entry_bar is None or entry_price is None:
        if target_type in ("stock", "etf"):
            return prefix + [
                False, "suspended", entry_date, None, exit_date, None,
                None, benchmark_code, None, None, computed_at,
            ]
        return None

    if target_type == "stock" and _is_limit_up(
        entry_bar,
        _prev_close(conn, code, entry_date),
        _limit_threshold(board, is_st),
    ):
        return prefix + [
            False, "limit_up_unfillable", entry_date, None, exit_date, None,
            None, benchmark_code, None, None, computed_at,
        ]

    exit_bar = _load_bar(conn, target_type, code, exit_date)
    exit_price = exit_bar[3] if exit_bar is not None else None
    if exit_price is None:
        return None

    return_pct = exit_price / entry_price - 1
    benchmark_return = _benchmark_return(conn, benchmark_code, entry_date, exit_date)
    excess = return_pct - benchmark_return if benchmark_return is not None else None
    return prefix + [
        True, None, entry_date, entry_price, exit_date, exit_price,
        return_pct, benchmark_code, benchmark_return, excess, computed_at,
    ]


def backfill_returns(
    conn: duckdb.DuckDBPyConnection,
    horizons: tuple[int, ...] = (1, 3, 5),
    trade_date: date | None = None,
) -> int:
    calendar = _load_calendar(conn)
    if not calendar:
        return 0

    sql = (
        "SELECT candidate_id, strategy_id, strategy_version, trade_date, "
        "target_type, code, grade FROM strategy_candidates"
    )
    params: list[object] = []
    if trade_date is not None:
        sql += " WHERE trade_date = ?"
        params.append(trade_date)
    sql += " ORDER BY trade_date, candidate_id"
    candidates = conn.execute(sql, params).fetchall()

    computed_at = datetime.now()
    rows: list[list[object]] = []
    for candidate in candidates:
        entry_index = bisect_right(calendar, candidate[3])
        for horizon in horizons:
            exit_index = entry_index + horizon - 1
            if entry_index >= len(calendar) or exit_index >= len(calendar):
                continue
            row = _build_row(
                conn,
                candidate,
                horizon,
                calendar[entry_index],
                calendar[exit_index],
                computed_at,
            )
            if row is not None:
                rows.append(row)
    return replace_rows(conn, "strategy_returns", RETURN_COLUMNS, rows)
