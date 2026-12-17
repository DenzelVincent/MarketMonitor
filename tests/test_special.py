from datetime import date, datetime, timezone

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.schema import init_db
from market_monitor.syncers.special import (
    sync_dragon_tiger,
    sync_hot_lists,
    sync_limit_break_pool,
    sync_limit_down_pool,
    sync_limit_up_ladder,
    sync_limit_up_pool,
)


class FakeClient:
    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, params))
        return self.responder(path, params)


def test_sync_limit_pools_and_ladder(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        if path == "/api/a-share/special-data/limit-up-pool":
            return {"pagination": {"pages": 1}, "item": [{
                "thscode": "603986.SH", "name": "兆易创新", "last_price": 118.23,
                "price_change_ratio_pct": 10.0, "limit_up_time": "09:34",
                "limit_up_reason": "存储芯片", "continue_day_cnt": 2,
                "continue_day_text": "2连板", "seal_money": 123.0, "max_seal_money": 234.0,
                "is_st": False, "is_new": False,
            }]}
        if path == "/api/a-share/special-data/limit-down-pool":
            return {"pagination": {"pages": 1}, "item": [{
                "thscode": "000001.SZ", "name": "示例", "last_price": 9.8,
                "price_change_ratio_pct": -10.0, "first_limit_time": "09:35",
                "last_limit_time": "14:56", "turnover_ratio_pct": 4.2,
            }]}
        if path == "/api/a-share/special-data/limit-break-pool":
            return {"pagination": {"pages": 1}, "item": [{
                "thscode": "000002.SZ", "name": "示例二", "last_price": 12.5,
                "price_change_ratio_pct": 7.6, "open_times": 3,
                "turnover_ratio_pct": 8.1, "turnover": 1250000000.0,
            }]}
        if path == "/api/a-share/special-data/limit-up-ladder":
            return {"item": [{"date": "20261216", "boards": {
                "two_board": [{
                    "thscode": "603986.SH", "name": "兆易创新", "board_num": 2,
                    "seal_nextday": None, "sign_level": 1,
                }],
                "three_board": [], "four_board": [], "five_board": [],
                "six_board": [], "seven_over": [],
            }}]}
        raise AssertionError(path)

    ctx = SyncContext(conn=conn, client=FakeClient(responder), settings=None)
    day = date(2026, 12, 16)
    assert sync_limit_up_pool(ctx, day) == 1
    assert sync_limit_down_pool(ctx, day) == 1
    assert sync_limit_break_pool(ctx, day) == 1
    assert sync_limit_up_ladder(ctx) == 1
    assert conn.execute("SELECT continue_day_cnt FROM limit_up_pool").fetchone()[0] == 2
    assert conn.execute("SELECT board FROM limit_up_ladder").fetchone()[0] == "two_board"
    conn.close()


def test_sync_dragon_tiger_and_hot_lists(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        if path == "/api/a-share/special-data/dragon-tiger-list":
            return {"stock_items": [{
                "thscode": "002407.SZ", "name": "多氟多", "change": 0.0999,
                "net_value": 178.0, "net_rate": 0.119, "buy_value": 267.0,
                "sell_value": 88.0, "org_net_value": 10.0, "hot_money_net_value": 20.0,
                "range_days": 1, "limit_reason": "半导体",
            }]}
        if path in (
            "/api/a-share/special-data/hot-stock-list",
            "/api/a-share/special-data/skyrocket-list",
        ):
            return {"item": [{
                "thscode": "603822.SH", "name": "嘉澳环保", "rank": 1,
                "heat": "1941909", "rank_change": 7, "rank_trend": "up",
            }]}
        raise AssertionError(path)

    ctx = SyncContext(conn=conn, client=FakeClient(responder), settings=None)
    day = date(2026, 12, 16)
    assert sync_dragon_tiger(ctx, day) == 2
    assert sync_hot_lists(ctx, datetime(2026, 12, 16, 10, 0)) == 4
    assert conn.execute("SELECT count(*) FROM dragon_tiger").fetchone()[0] == 2
    assert conn.execute("SELECT change_pct FROM dragon_tiger LIMIT 1").fetchone()[0] == 9.99
    assert conn.execute("SELECT count(*) FROM hot_rank").fetchone()[0] == 4
    conn.close()


def test_sync_hot_lists_normalizes_timezone(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        return {"item": [{
            "thscode": "603822.SH", "name": "嘉澳环保", "rank": 1,
            "heat": "1941909", "rank_change": 7, "rank_trend": "up",
        }, "bad-item", None]}

    ctx = SyncContext(conn=conn, client=FakeClient(responder), settings=None)
    captured_at = datetime(2026, 12, 16, 2, 0, tzinfo=timezone.utc)
    assert sync_hot_lists(ctx, captured_at) == 4
    rows = conn.execute("SELECT DISTINCT captured_at FROM hot_rank").fetchall()
    assert [row[0] for row in rows] == [datetime(2026, 12, 16, 10, 0)]
    conn.close()


def test_sync_special_skips_malformed_items(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        if path == "/api/a-share/special-data/limit-up-pool":
            return {"pagination": {"pages": "oops"}, "item": [
                "not-a-dict",
                {"thscode": "603986.SH", "name": "兆易创新"},
                {"name": "无代码"},
            ]}
        if path == "/api/a-share/special-data/limit-down-pool":
            return {"pagination": {"pages": None}, "item": [None, {"thscode": "000001.SZ", "name": "示例"}]}
        if path == "/api/a-share/special-data/limit-break-pool":
            return ["not-a-dict"]
        if path == "/api/a-share/special-data/limit-up-ladder":
            return {"item": [
                "not-a-dict",
                {"date": None, "boards": {"two_board": [{"thscode": "603986.SH"}]}},
                {"date": "20261216", "boards": "not-a-dict"},
                {"date": "20261216", "boards": {"two_board": "not-a-list", "three_board": [
                    "not-a-dict",
                    {"name": "无代码"},
                    {"thscode": "000002.SZ", "name": "示例二", "board_num": 3},
                ]}},
            ]}
        if path == "/api/a-share/special-data/dragon-tiger-list":
            return {"stock_items": [
                "not-a-dict",
                {"name": "缺代码", "change": 0.05},
                {"thscode": "002407.SZ", "name": "多氟多", "change": "not-a-number", "range_days": 1},
                {"thscode": "000001.SZ", "name": "示例", "change": None, "range_days": 1},
            ]}
        raise AssertionError(path)

    ctx = SyncContext(conn=conn, client=FakeClient(responder), settings=None)
    day = date(2026, 12, 16)
    assert sync_limit_up_pool(ctx, day) == 1
    assert sync_limit_down_pool(ctx, day) == 1
    assert sync_limit_break_pool(ctx, day) == 0
    assert sync_limit_up_ladder(ctx) == 1
    assert conn.execute("SELECT thscode FROM limit_up_ladder").fetchall() == [("000002.SZ",)]
    assert sync_dragon_tiger(ctx, day) == 4
    changes = conn.execute(
        "SELECT thscode, change_pct FROM dragon_tiger ORDER BY board_type, thscode"
    ).fetchall()
    assert changes == [
        ("000001.SZ", None), ("002407.SZ", None),
        ("000001.SZ", None), ("002407.SZ", None),
    ]
    conn.close()


def test_sync_special_skips_items_missing_primary_key_fields(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        if path == "/api/a-share/special-data/dragon-tiger-list":
            return {"stock_items": [
                {"thscode": "002407.SZ", "name": "多氟多", "change": 0.05, "range_days": 1},
                {"thscode": "000001.SZ", "name": "缺周期", "change": 0.05},
                {"thscode": "000002.SZ", "name": "空周期", "change": 0.05, "range_days": None},
            ]}
        if path in (
            "/api/a-share/special-data/hot-stock-list",
            "/api/a-share/special-data/skyrocket-list",
        ):
            return {"item": [
                {"thscode": "603822.SH", "name": "嘉澳环保", "rank": 1, "heat": "1941909"},
                {"thscode": "603986.SH", "name": "缺排名", "heat": "123"},
                {"thscode": "000001.SZ", "name": "空排名", "rank": None, "heat": "456"},
            ]}
        raise AssertionError(path)

    ctx = SyncContext(conn=conn, client=FakeClient(responder), settings=None)
    day = date(2026, 12, 16)
    assert sync_dragon_tiger(ctx, day) == 2
    assert conn.execute("SELECT count(*) FROM dragon_tiger").fetchone()[0] == 2
    assert conn.execute("SELECT DISTINCT thscode FROM dragon_tiger").fetchall() == [("002407.SZ",)]
    assert sync_hot_lists(ctx, datetime(2026, 12, 16, 10, 0)) == 4
    assert conn.execute("SELECT count(*) FROM hot_rank").fetchone()[0] == 4
    assert conn.execute("SELECT DISTINCT rank FROM hot_rank").fetchall() == [(1,)]
    conn.close()
