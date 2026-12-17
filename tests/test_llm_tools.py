import json
from datetime import date, datetime

import duckdb
import pytest

from market_monitor.llm.tools import TOOL_SCHEMAS, execute_tool
from market_monitor.store.repo import replace_rows
from market_monitor.store.schema import init_db

TARGET = date(2026, 12, 16)
PREV = date(2026, 12, 15)


@pytest.fixture
def conn(tmp_path):
    connection = init_db(tmp_path / "market.duckdb")
    replace_rows(connection, "market_state_daily", [
        "trade_date", "style_label", "sentiment_score", "sentiment_label",
        "limit_up_count", "up_ratio",
    ], [
        (PREV, "均衡", 40.0, "中性", 30, 0.45),
        (TARGET, "小盘成长", 62.5, "偏强", 55, 0.63),
    ])
    replace_rows(connection, "sector_metrics_daily", [
        "trade_date", "sector_code", "sector_type", "name", "pct_chg", "ret_5d",
        "ret_20d", "rel_strength_20d", "up_ratio", "amount_share", "vol_multiple_20d",
        "dt_net_value", "dt_org_net_value", "hot_rank_count", "event_count", "rank_20d",
    ], [
        (TARGET, "881101.SH", "industry", "行业A", 1.2, 3.1, 8.5, 2.0, 0.7, 0.12, 1.4, 1e8, 5e7, 3, 2, 1),
        (TARGET, "881201.SH", "concept", "概念B", 0.5, 1.2, None, 0.4, 0.5, 0.08, 1.1, 5e7, 2e7, 1, 0, 2),
        (TARGET, "881301.SH", "industry", "行业C", -0.3, -0.5, -2.1, -1.5, 0.3, 0.05, 0.8, 0, 0, 0, 1, 3),
    ])
    replace_rows(connection, "stock_metrics_daily", [
        "trade_date", "thscode", "name", "close", "pct_chg", "ret_5d", "ret_20d",
        "ret_60d", "vol_multiple_20d", "board",
    ], [
        (TARGET, "600001.SH", "甲股份", 10.5, 2.1, 4.0, 12.0, 20.0, 1.5, "主板"),
        (TARGET, "600002.SH", "乙股份", 20.1, -1.0, -2.0, 3.0, 5.0, 0.9, "主板"),
        (PREV, "600001.SH", "甲股份", 10.0, 1.0, 3.0, 10.0, 18.0, 1.2, "主板"),
    ])
    replace_rows(connection, "sector_constituents", ["index_code", "thscode", "effective_date"], [
        ("881101.SH", "600001.SH", date(2026, 12, 1)),
        ("881101.SH", "600002.SH", date(2026, 12, 1)),
    ])
    replace_rows(connection, "etf_mapping", ["etf_code", "index_code", "name"], [
        ("512001.SH", "881101.SH", "行业ETF"),
    ])
    replace_rows(connection, "etf_metrics_daily", [
        "trade_date", "thscode", "name", "index_code", "close", "pct_chg",
        "ret_5d", "ret_20d", "rel_strength_20d", "vol_multiple_20d", "turnover",
    ], [
        (TARGET, "512001.SH", "行业ETF", None, 1.23, 1.1, 2.5, 6.8, 1.3, 1.6, 8e7),
    ])
    replace_rows(connection, "leader_pool", [
        "trade_date", "sector_code", "thscode", "name", "rank", "avg_turnover_20d", "ret_20d",
    ], [
        (TARGET, "881101.SH", "600001.SH", "甲股份", 1, 5e8, 12.0),
    ])
    replace_rows(connection, "event_items", [
        "event_id", "trade_date", "event_time", "source", "event_type", "thscode", "title",
    ], [
        ("evt_1", TARGET, datetime(2026, 12, 16, 9, 30), "news", "policy", "600001.SH", "政策利好"),
        ("evt_2", TARGET, datetime(2026, 12, 16, 10, 0), "news", "earnings", "600002.SH", "业绩预增"),
    ])
    yield connection
    connection.close()


def test_tool_schemas_cover_required_tools():
    names = {tool["function"]["name"] for tool in TOOL_SCHEMAS}
    assert {
        "get_market_state", "get_sector_rankings", "get_sector_detail",
        "get_stock_metrics", "get_etf_metrics", "get_events",
    } <= names
    for tool in TOOL_SCHEMAS:
        assert tool["type"] == "function"
        assert tool["function"]["parameters"]["type"] == "object"


def test_get_market_state_latest_and_specific_date(conn):
    latest = execute_tool(conn, "get_market_state", {})
    assert latest["trade_date"] == TARGET.isoformat()
    assert latest["style_label"] == "小盘成长"
    assert latest["sentiment_label"] == "偏强"

    prev = execute_tool(conn, "get_market_state", {"trade_date": PREV.isoformat()})
    assert prev["trade_date"] == PREV.isoformat()
    assert prev["style_label"] == "均衡"


def test_get_sector_rankings_sorted_and_filtered(conn):
    result = execute_tool(conn, "get_sector_rankings", {"trade_date": TARGET.isoformat()})
    items = result["items"]
    assert [item["sector_code"] for item in items] == ["881101.SH", "881201.SH", "881301.SH"]
    first = items[0]
    for key in (
        "sector_code", "name", "sector_type", "pct_chg", "ret_5d", "ret_20d",
        "rel_strength_20d", "up_ratio", "amount_share", "vol_multiple_20d",
        "dt_net_value", "dt_org_net_value", "hot_rank_count", "event_count", "rank_20d",
    ):
        assert key in first

    concepts = execute_tool(
        conn, "get_sector_rankings",
        {"trade_date": TARGET.isoformat(), "sector_type": "concept"},
    )
    assert [item["sector_code"] for item in concepts["items"]] == ["881201.SH"]

    limited = execute_tool(
        conn, "get_sector_rankings",
        {"trade_date": TARGET.isoformat(), "limit": 1},
    )
    assert len(limited["items"]) == 1


def test_get_sector_detail_includes_metrics_stocks_etfs_leaders(conn):
    detail = execute_tool(
        conn, "get_sector_detail",
        {"sector_code": "881101.SH", "trade_date": TARGET.isoformat()},
    )
    assert detail["sector"]["sector_code"] == "881101.SH"
    assert detail["sector"]["name"] == "行业A"
    assert {row["thscode"] for row in detail["stocks"]} == {"600001.SH", "600002.SH"}
    assert detail["etfs"][0]["thscode"] == "512001.SH"
    assert detail["etfs"][0]["index_code"] == "881101.SH"
    assert detail["leaders"][0]["thscode"] == "600001.SH"
    assert detail["leaders"][0]["rank"] == 1


def test_get_stock_metrics_filter_and_limit(conn):
    all_rows = execute_tool(conn, "get_stock_metrics", {"trade_date": TARGET.isoformat()})
    assert {row["thscode"] for row in all_rows["items"]} == {"600001.SH", "600002.SH"}

    filtered = execute_tool(
        conn, "get_stock_metrics",
        {"trade_date": TARGET.isoformat(), "thscode": "600001.SH"},
    )
    assert [row["thscode"] for row in filtered["items"]] == ["600001.SH"]
    assert filtered["items"][0]["ret_20d"] == 12.0

    limited = execute_tool(
        conn, "get_stock_metrics",
        {"trade_date": TARGET.isoformat(), "limit": 1},
    )
    assert len(limited["items"]) == 1


def test_get_etf_metrics_includes_mapped_index(conn):
    result = execute_tool(conn, "get_etf_metrics", {"trade_date": TARGET.isoformat()})
    item = result["items"][0]
    assert item["thscode"] == "512001.SH"
    assert item["index_code"] == "881101.SH"
    assert item["ret_20d"] == 6.8


def test_get_events_summary(conn):
    result = execute_tool(conn, "get_events", {"trade_date": TARGET.isoformat(), "limit": 1})
    assert len(result["items"]) == 1
    for key in ("event_id", "title", "thscode", "event_type"):
        assert key in result["items"][0]


def test_arguments_accepts_json_string(conn):
    result = execute_tool(
        conn, "get_stock_metrics",
        json.dumps({"trade_date": TARGET.isoformat(), "thscode": "600001.SH"}),
    )
    assert result["items"][0]["thscode"] == "600001.SH"


def test_unknown_tool_raises(conn):
    with pytest.raises(ValueError):
        execute_tool(conn, "no_such_tool", {})


def test_invalid_arguments_json_raises(conn):
    with pytest.raises(ValueError):
        execute_tool(conn, "get_market_state", "{bad json")


def test_unexpected_argument_raises_value_error(conn):
    with pytest.raises(ValueError):
        execute_tool(conn, "get_market_state", '{"bogus":1}')


def test_negative_or_zero_limit_is_clamped(conn):
    result = execute_tool(conn, "get_stock_metrics", {"trade_date": TARGET.isoformat(), "limit": 0})
    assert len(result["items"]) == 1


def test_missing_tables_return_empty(tmp_path):
    empty = duckdb.connect(str(tmp_path / "empty.duckdb"))
    try:
        assert execute_tool(empty, "get_market_state", {}) == {}
        assert execute_tool(empty, "get_sector_rankings", {}) == {"trade_date": None, "items": []}
        assert execute_tool(empty, "get_stock_metrics", {})["items"] == []
        assert execute_tool(empty, "get_etf_metrics", {})["items"] == []
        assert execute_tool(empty, "get_events", {"trade_date": TARGET.isoformat()})["items"] == []
        detail = execute_tool(empty, "get_sector_detail", {"sector_code": "x"})
        assert detail["sector"] == {}
        assert detail["stocks"] == []
    finally:
        empty.close()


def test_results_are_json_serializable(conn):
    for name, args in [
        ("get_market_state", {}),
        ("get_sector_rankings", {"trade_date": TARGET.isoformat()}),
        ("get_sector_detail", {"sector_code": "881101.SH"}),
        ("get_stock_metrics", {"trade_date": TARGET.isoformat()}),
        ("get_etf_metrics", {"trade_date": TARGET.isoformat()}),
        ("get_events", {"trade_date": TARGET.isoformat()}),
    ]:
        json.dumps(execute_tool(conn, name, args), ensure_ascii=False)
