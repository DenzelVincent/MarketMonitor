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
    """CREATE TABLE IF NOT EXISTS etf_mapping (
        etf_code VARCHAR PRIMARY KEY, index_code VARCHAR, name VARCHAR
    )""",
    """CREATE TABLE IF NOT EXISTS event_items (
        event_id VARCHAR PRIMARY KEY, trade_date DATE, event_time TIMESTAMP,
        source VARCHAR, event_type VARCHAR, thscode VARCHAR, title VARCHAR,
        content VARCHAR, raw_json VARCHAR
    )""",
    """CREATE TABLE IF NOT EXISTS stock_metrics_daily (
        trade_date DATE, thscode VARCHAR, name VARCHAR, close DOUBLE,
        pct_chg DOUBLE, ret_5d DOUBLE, ret_20d DOUBLE, ret_60d DOUBLE,
        ma20 DOUBLE, ma60 DOUBLE, above_ma20 BOOLEAN, above_ma60 BOOLEAN,
        avg_turnover_20d DOUBLE, vol_multiple_5d DOUBLE, vol_multiple_20d DOUBLE,
        is_st BOOLEAN, board VARCHAR,
        PRIMARY KEY (trade_date, thscode)
    )""",
    """CREATE TABLE IF NOT EXISTS sector_metrics_daily (
        trade_date DATE, sector_code VARCHAR, sector_type VARCHAR, name VARCHAR,
        close DOUBLE, pct_chg DOUBLE, ret_5d DOUBLE, ret_20d DOUBLE, ret_60d DOUBLE,
        rel_strength_20d DOUBLE, up_ratio DOUBLE, above_ma20_ratio DOUBLE,
        divergence DOUBLE, amount_share DOUBLE, vol_multiple_5d DOUBLE,
        vol_multiple_20d DOUBLE, dt_net_value DOUBLE, dt_org_net_value DOUBLE,
        dt_hot_money_net_value DOUBLE, dt_stock_count INTEGER,
        hot_rank_count INTEGER, hot_rank_change_sum INTEGER, event_count INTEGER,
        rank_20d INTEGER, rank_change_5d INTEGER, raw_json VARCHAR,
        PRIMARY KEY (trade_date, sector_code)
    )""",
    """CREATE TABLE IF NOT EXISTS etf_metrics_daily (
        trade_date DATE, thscode VARCHAR, name VARCHAR, index_code VARCHAR,
        close DOUBLE, pct_chg DOUBLE, ret_5d DOUBLE, ret_20d DOUBLE,
        rel_strength_20d DOUBLE, vol_multiple_5d DOUBLE, vol_multiple_20d DOUBLE,
        turnover DOUBLE,
        PRIMARY KEY (trade_date, thscode)
    )""",
    """CREATE TABLE IF NOT EXISTS leader_pool (
        trade_date DATE, sector_code VARCHAR, thscode VARCHAR, name VARCHAR,
        rank INTEGER, avg_turnover_20d DOUBLE, ret_20d DOUBLE,
        PRIMARY KEY (trade_date, sector_code, thscode)
    )""",
    """CREATE TABLE IF NOT EXISTS market_state_daily (
        trade_date DATE PRIMARY KEY, style_label VARCHAR,
        hs300_above_ma20 BOOLEAN, hs300_above_ma60 BOOLEAN,
        hs300_vol_20d DOUBLE, small_large_ratio_20d DOUBLE,
        growth_value_ratio_20d DOUBLE, total_turnover DOUBLE,
        turnover_percentile_60d DOUBLE, limit_up_count INTEGER,
        limit_down_count INTEGER, limit_break_count INTEGER, seal_rate DOUBLE,
        max_board_height INTEGER, promotion_rate DOUBLE, up_ratio DOUBLE,
        median_pct_chg DOUBLE, sentiment_score DOUBLE, sentiment_label VARCHAR,
        raw_json VARCHAR
    )""",
    """CREATE TABLE IF NOT EXISTS strategies (
        strategy_id VARCHAR PRIMARY KEY, name VARCHAR, status VARCHAR, version INTEGER,
        schedule_json VARCHAR, file_path VARCHAR, created_at TIMESTAMP, confirmed_at TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS strategy_runs (
        run_id VARCHAR PRIMARY KEY, strategy_id VARCHAR, strategy_version INTEGER,
        trade_date DATE, trigger VARCHAR, status VARCHAR, started_at TIMESTAMP,
        finished_at TIMESTAMP, model VARCHAR, call_count INTEGER,
        prompt_tokens INTEGER, completion_tokens INTEGER, summary VARCHAR, error VARCHAR
    )""",
    """CREATE TABLE IF NOT EXISTS strategy_candidates (
        candidate_id VARCHAR PRIMARY KEY, strategy_id VARCHAR, run_id VARCHAR,
        strategy_version INTEGER, trade_date DATE, target_type VARCHAR, code VARCHAR,
        name VARCHAR, grade VARCHAR, reason VARCHAR, evidence_json VARCHAR
    )""",
    """CREATE TABLE IF NOT EXISTS strategy_reports (
        report_id VARCHAR PRIMARY KEY, strategy_id VARCHAR, run_id VARCHAR,
        trade_date DATE, report_time TIMESTAMP, summary VARCHAR,
        changes_json VARCHAR, risks VARCHAR, raw_json VARCHAR
    )""",
    """CREATE TABLE IF NOT EXISTS llm_calls (
        call_id VARCHAR PRIMARY KEY, strategy_id VARCHAR, run_id VARCHAR, model VARCHAR,
        prompt_tokens INTEGER, completion_tokens INTEGER, latency_ms INTEGER,
        status VARCHAR, request_id VARCHAR, created_at TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS strategy_returns (
        candidate_id VARCHAR, horizon_days INTEGER, strategy_id VARCHAR,
        strategy_version INTEGER, trade_date DATE, target_type VARCHAR, code VARCHAR,
        grade VARCHAR, filled BOOLEAN, unfilled_reason VARCHAR,
        entry_date DATE, entry_price DOUBLE, exit_date DATE, exit_price DOUBLE,
        return_pct DOUBLE, benchmark_code VARCHAR, benchmark_return_pct DOUBLE,
        excess_return_pct DOUBLE, computed_at TIMESTAMP,
        PRIMARY KEY (candidate_id, horizon_days)
    )""",
    """CREATE TABLE IF NOT EXISTS alerts_log (
        alert_id VARCHAR PRIMARY KEY, created_at TIMESTAMP, alert_type VARCHAR,
        strategy_id VARCHAR, trade_date DATE, content VARCHAR, dedupe_key VARCHAR,
        data_json VARCHAR
    )""",
    """CREATE TABLE IF NOT EXISTS intraday_state (
        trade_date DATE, poll_time TIMESTAMP, state_json VARCHAR,
        PRIMARY KEY (trade_date, poll_time)
    )""",
]


def init_db(db_path: Path | str) -> duckdb.DuckDBPyConnection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(path))
    for statement in DDL_STATEMENTS:
        conn.execute(statement)
    return conn
