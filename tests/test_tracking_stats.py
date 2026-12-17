import os
import subprocess
import sys
from datetime import date

import pytest

from market_monitor.store.repo import replace_rows
from market_monitor.store.schema import init_db
from market_monitor.tracking.stats import summarize_returns

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRADE_DATE = date(2026, 12, 16)

RETURN_COLUMNS = [
    "candidate_id", "horizon_days", "strategy_id", "strategy_version", "trade_date",
    "target_type", "code", "grade", "filled", "unfilled_reason",
    "return_pct", "excess_return_pct",
]


def seed(conn, rows):
    values = []
    for row in rows:
        values.append((
            row["candidate_id"], row.get("horizon_days", 5), row["strategy_id"],
            row.get("strategy_version", 1), row.get("trade_date", TRADE_DATE),
            row.get("target_type", "stock"), row.get("code", "600001.SH"),
            row.get("grade", "候选"), row.get("filled", True),
            row.get("unfilled_reason"), row.get("return_pct"),
            row.get("excess_return_pct"),
        ))
    replace_rows(conn, "strategy_returns", RETURN_COLUMNS, values)


@pytest.fixture
def conn(tmp_path):
    connection = init_db(tmp_path / "market.duckdb")
    yield connection
    connection.close()


def find_group(result, **key):
    matches = [g for g in result["groups"] if all(g["key"].get(k) == v for k, v in key.items())]
    assert len(matches) == 1, matches
    return matches[0]


def test_summarize_groups_metrics(conn):
    seed(conn, [
        {"candidate_id": "a1", "strategy_id": "stg_a", "grade": "候选",
         "filled": True, "return_pct": 0.10, "excess_return_pct": 0.05},
        {"candidate_id": "a2", "strategy_id": "stg_a", "grade": "候选",
         "filled": True, "return_pct": 0.20, "excess_return_pct": 0.10},
        {"candidate_id": "a3", "strategy_id": "stg_a", "grade": "候选",
         "filled": True, "return_pct": -0.05, "excess_return_pct": -0.08},
        {"candidate_id": "a4", "strategy_id": "stg_a", "grade": "候选",
         "filled": True, "return_pct": 0.0, "excess_return_pct": 0.0},
        {"candidate_id": "a5", "strategy_id": "stg_a", "grade": "候选",
         "filled": False, "unfilled_reason": "suspended"},
        {"candidate_id": "a6", "strategy_id": "stg_a", "grade": "候选",
         "filled": True, "return_pct": 0.15, "excess_return_pct": None},
        {"candidate_id": "a_h1", "strategy_id": "stg_a", "grade": "候选",
         "horizon_days": 1, "filled": True, "return_pct": 0.9, "excess_return_pct": 0.9},
        {"candidate_id": "b1", "strategy_id": "stg_a", "strategy_version": 2,
         "target_type": "etf", "code": "512001.SH", "grade": "观察",
         "filled": True, "return_pct": -0.02, "excess_return_pct": -0.01},
        {"candidate_id": "b2", "strategy_id": "stg_a", "strategy_version": 2,
         "target_type": "etf", "code": "512001.SH", "grade": "观察",
         "filled": True, "return_pct": -0.06, "excess_return_pct": 0.01},
        {"candidate_id": "c1", "strategy_id": "stg_b", "target_type": "industry",
         "code": "881101.SH", "grade": "关注", "filled": False,
         "unfilled_reason": "suspended"},
        {"candidate_id": "c2", "strategy_id": "stg_b", "target_type": "industry",
         "code": "881101.SH", "grade": "关注", "filled": False,
         "unfilled_reason": "limit_up_unfillable"},
        {"candidate_id": "d1", "strategy_id": "stg_c", "grade": "关注",
         "filled": True, "return_pct": 0.05, "excess_return_pct": 0.02},
    ])

    result = summarize_returns(conn)
    assert result["horizon_days"] == 5
    assert len(result["groups"]) == 4

    group_a = find_group(result, strategy_id="stg_a", strategy_version=1)
    assert group_a["key"] == {
        "strategy_id": "stg_a", "strategy_version": 1,
        "target_type": "stock", "grade": "候选",
    }
    assert group_a["horizon_days"] == 5
    assert group_a["sample_count"] == 6
    assert group_a["filled_count"] == 5
    assert group_a["unfilled_count"] == 1
    assert group_a["positive_win_rate"] == pytest.approx(3 / 5)
    assert group_a["excess_win_rate"] == pytest.approx(2 / 4)
    assert group_a["avg_return"] == pytest.approx(0.08)
    assert group_a["avg_excess_return"] == pytest.approx(0.07 / 4)
    assert group_a["profit_loss_ratio"] == pytest.approx(0.15 / 0.05)

    group_a2 = find_group(result, strategy_id="stg_a", strategy_version=2)
    assert group_a2["sample_count"] == 2
    assert group_a2["positive_win_rate"] == pytest.approx(0.0)
    assert group_a2["excess_win_rate"] == pytest.approx(0.5)
    assert group_a2["avg_return"] == pytest.approx(-0.04)
    assert group_a2["avg_excess_return"] == pytest.approx(0.0)
    assert group_a2["profit_loss_ratio"] is None

    group_b = find_group(result, strategy_id="stg_b")
    assert group_b["sample_count"] == 2
    assert group_b["filled_count"] == 0
    assert group_b["unfilled_count"] == 2
    assert group_b["positive_win_rate"] is None
    assert group_b["excess_win_rate"] is None
    assert group_b["avg_return"] is None
    assert group_b["avg_excess_return"] is None
    assert group_b["profit_loss_ratio"] is None

    group_c = find_group(result, strategy_id="stg_c")
    assert group_c["positive_win_rate"] == pytest.approx(1.0)
    assert group_c["excess_win_rate"] == pytest.approx(1.0)
    assert group_c["profit_loss_ratio"] is None


def test_summarize_filters_strategy_and_horizon(conn):
    seed(conn, [
        {"candidate_id": "a1", "strategy_id": "stg_a", "horizon_days": 5,
         "return_pct": 0.10, "excess_return_pct": 0.05},
        {"candidate_id": "a2", "strategy_id": "stg_b", "horizon_days": 5,
         "return_pct": 0.20, "excess_return_pct": 0.05},
        {"candidate_id": "a3", "strategy_id": "stg_a", "horizon_days": 1,
         "return_pct": 0.30, "excess_return_pct": 0.05},
    ])
    result = summarize_returns(conn, strategy_id="stg_a", horizon_days=5)
    assert result["horizon_days"] == 5
    assert len(result["groups"]) == 1
    group = result["groups"][0]
    assert group["key"]["strategy_id"] == "stg_a"
    assert group["sample_count"] == 1
    assert group["avg_return"] == pytest.approx(0.10)

    horizon_one = summarize_returns(conn, horizon_days=1)
    assert len(horizon_one["groups"]) == 1
    assert horizon_one["groups"][0]["avg_return"] == pytest.approx(0.30)


def test_summarize_empty_returns_empty_groups(conn):
    assert summarize_returns(conn) == {"horizon_days": 5, "groups": []}


def test_summarize_optionally_groups_by_trade_date(conn):
    seed(conn, [
        {"candidate_id": "a1", "strategy_id": "stg_a", "code": "600001.SH",
         "trade_date": date(2026, 12, 15), "return_pct": 0.10,
         "excess_return_pct": 0.05},
        {"candidate_id": "a2", "strategy_id": "stg_a", "code": "600002.SH",
         "trade_date": date(2026, 12, 16), "return_pct": 0.20,
         "excess_return_pct": 0.05},
    ])
    result = summarize_returns(conn, include_trade_date=True)
    assert len(result["groups"]) == 2
    dates = sorted(g["key"]["trade_date"] for g in result["groups"])
    assert dates == [date(2026, 12, 15), date(2026, 12, 16)]


def script_env():
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def test_backfill_script_help_runs():
    result = subprocess.run(
        [sys.executable, str(os.path.join(REPO_ROOT, "scripts", "backfill_returns.py")), "--help"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=script_env(),
    )
    assert result.returncode == 0
    assert "--date" in result.stdout
    assert "--horizons" in result.stdout


def test_backfill_script_invalid_date_returns_2():
    result = subprocess.run(
        [
            sys.executable,
            str(os.path.join(REPO_ROOT, "scripts", "backfill_returns.py")),
            "--date", "not-a-date",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=script_env(),
    )
    assert result.returncode == 2
