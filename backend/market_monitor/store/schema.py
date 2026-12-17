from __future__ import annotations

from pathlib import Path

import duckdb

DDL_STATEMENTS = [
    """CREATE TABLE IF NOT EXISTS job_runs (
        job_name VARCHAR, trade_date VARCHAR, status VARCHAR,
        started_at TIMESTAMP, finished_at TIMESTAMP, error VARCHAR, request_id VARCHAR
    )""",
    """CREATE TABLE IF NOT EXISTS trade_calendar (
        trade_date DATE PRIMARY KEY
    )""",
    """CREATE TABLE IF NOT EXISTS instruments (
        thscode VARCHAR PRIMARY KEY, ticker VARCHAR, name VARCHAR,
        exchange VARCHAR, board VARCHAR, is_st BOOLEAN, listing_date DATE
    )""",
    """CREATE TABLE IF NOT EXISTS daily_bars (
        thscode VARCHAR, trade_date DATE, adjust VARCHAR,
        open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
        volume DOUBLE, turnover DOUBLE,
        PRIMARY KEY (thscode, trade_date, adjust)
    )""",
    """CREATE TABLE IF NOT EXISTS snapshots (
        poll_time TIMESTAMP, thscode VARCHAR, last_price DOUBLE, price_change DOUBLE,
        change_pct DOUBLE, open DOUBLE, high DOUBLE, low DOUBLE, prev_close DOUBLE,
        volume DOUBLE, turnover DOUBLE,
        PRIMARY KEY (poll_time, thscode)
    )""",
    """CREATE TABLE IF NOT EXISTS sector_catalog (
        index_code VARCHAR PRIMARY KEY, name VARCHAR, index_type VARCHAR, raw_json VARCHAR
    )""",
    """CREATE TABLE IF NOT EXISTS sector_constituents (
        index_code VARCHAR, thscode VARCHAR, effective_date DATE,
        PRIMARY KEY (index_code, thscode, effective_date)
    )""",
    """CREATE TABLE IF NOT EXISTS index_bars (
        thscode VARCHAR, trade_date DATE,
        open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
        volume DOUBLE, turnover DOUBLE,
        PRIMARY KEY (thscode, trade_date)
    )""",
    """CREATE TABLE IF NOT EXISTS etf_snapshots (
        poll_time TIMESTAMP, thscode VARCHAR, name VARCHAR, last_price DOUBLE,
        change_pct DOUBLE, volume DOUBLE, turnover DOUBLE, raw_json VARCHAR,
        PRIMARY KEY (poll_time, thscode)
    )""",
    """CREATE TABLE IF NOT EXISTS etf_bars (
        thscode VARCHAR, trade_date DATE,
        open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
        volume DOUBLE, turnover DOUBLE,
        PRIMARY KEY (thscode, trade_date)
    )""",
    """CREATE TABLE IF NOT EXISTS limit_up_pool (
        trade_date DATE, thscode VARCHAR, name VARCHAR, last_price DOUBLE,
        change_pct DOUBLE, limit_up_time VARCHAR, limit_up_reason VARCHAR,
        continue_day_cnt INTEGER, continue_day_text VARCHAR, seal_money DOUBLE,
        max_seal_money DOUBLE, is_st BOOLEAN, is_new BOOLEAN, raw_json VARCHAR,
        PRIMARY KEY (trade_date, thscode)
    )""",
    """CREATE TABLE IF NOT EXISTS limit_down_pool (
        trade_date DATE, thscode VARCHAR, name VARCHAR, last_price DOUBLE,
        change_pct DOUBLE, first_limit_time VARCHAR, last_limit_time VARCHAR,
        turnover_ratio_pct DOUBLE, raw_json VARCHAR,
        PRIMARY KEY (trade_date, thscode)
    )""",
    """CREATE TABLE IF NOT EXISTS limit_break_pool (
        trade_date DATE, thscode VARCHAR, name VARCHAR, last_price DOUBLE,
        change_pct DOUBLE, open_times INTEGER, turnover DOUBLE,
        turnover_ratio_pct DOUBLE, raw_json VARCHAR,
        PRIMARY KEY (trade_date, thscode)
    )""",
    """CREATE TABLE IF NOT EXISTS limit_up_ladder (
        trade_date DATE, thscode VARCHAR, name VARCHAR, board VARCHAR,
        board_num INTEGER, seal_nextday BOOLEAN, sign_level INTEGER, raw_json VARCHAR,
        PRIMARY KEY (trade_date, thscode, board)
    )""",
    """CREATE TABLE IF NOT EXISTS dragon_tiger (
        trade_date DATE, board_type VARCHAR, thscode VARCHAR, name VARCHAR,
        change_pct DOUBLE, net_value DOUBLE, net_rate DOUBLE, buy_value DOUBLE,
        sell_value DOUBLE, org_net_value DOUBLE, hot_money_net_value DOUBLE,
        range_days INTEGER, limit_reason VARCHAR, raw_json VARCHAR,
        PRIMARY KEY (trade_date, board_type, thscode, range_days)
    )""",
    """CREATE TABLE IF NOT EXISTS hot_rank (
        captured_at TIMESTAMP, source VARCHAR, period VARCHAR, rank INTEGER,
        thscode VARCHAR, name VARCHAR, heat VARCHAR, rank_change INTEGER,
        rank_trend VARCHAR, raw_json VARCHAR,
        PRIMARY KEY (captured_at, source, period, rank)
    )""",
    """CREATE TABLE IF NOT EXISTS hot_rank_history (
        trade_date DATE, thscode VARCHAR, name VARCHAR, rank INTEGER,
        PRIMARY KEY (trade_date, thscode)
    )""",
]


def init_db(db_path: Path | str) -> duckdb.DuckDBPyConnection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(path))
    for statement in DDL_STATEMENTS:
        conn.execute(statement)
    return conn
