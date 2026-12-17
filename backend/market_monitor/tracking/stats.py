from __future__ import annotations

from collections import defaultdict

import duckdb

GROUP_COLUMNS = ["strategy_id", "strategy_version", "target_type", "grade"]


def _summarize_group(
    key: dict[str, object],
    samples: list[tuple[bool | None, float | None, float | None]],
    horizon_days: int,
) -> dict:
    filled = [sample for sample in samples if sample[0]]
    returns = [sample[1] for sample in filled if sample[1] is not None]
    excess = [sample[2] for sample in filled if sample[2] is not None]
    wins = [value for value in returns if value > 0]
    losses = [value for value in returns if value < 0]

    profit_loss_ratio = None
    if wins and losses:
        avg_win = sum(wins) / len(wins)
        avg_loss = abs(sum(losses) / len(losses))
        profit_loss_ratio = avg_win / avg_loss

    return {
        "key": key,
        "sample_count": len(samples),
        "filled_count": len(filled),
        "unfilled_count": len(samples) - len(filled),
        "positive_win_rate": (
            len(wins) / len(filled) if filled else None
        ),
        "excess_win_rate": (
            sum(1 for value in excess if value > 0) / len(excess) if excess else None
        ),
        "avg_return": sum(returns) / len(returns) if returns else None,
        "avg_excess_return": sum(excess) / len(excess) if excess else None,
        "profit_loss_ratio": profit_loss_ratio,
        "horizon_days": horizon_days,
    }


def summarize_returns(
    conn: duckdb.DuckDBPyConnection,
    strategy_id: str | None = None,
    horizon_days: int = 5,
    include_trade_date: bool = False,
) -> dict:
    group_columns = GROUP_COLUMNS + (["trade_date"] if include_trade_date else [])
    select_columns = ", ".join(group_columns + ["filled", "return_pct", "excess_return_pct"])
    sql = f"SELECT {select_columns} FROM strategy_returns WHERE horizon_days = ?"
    params: list[object] = [horizon_days]
    if strategy_id is not None:
        sql += " AND strategy_id = ?"
        params.append(strategy_id)

    grouped: dict[tuple, list[tuple[bool | None, float | None, float | None]]] = defaultdict(list)
    width = len(group_columns)
    for row in conn.execute(sql, params).fetchall():
        grouped[tuple(row[:width])].append((row[width], row[width + 1], row[width + 2]))

    groups = []
    for key_values in sorted(grouped, key=lambda values: tuple(str(v) for v in values)):
        key = dict(zip(group_columns, key_values))
        groups.append(_summarize_group(key, grouped[key_values], horizon_days))
    return {"horizon_days": horizon_days, "groups": groups}
