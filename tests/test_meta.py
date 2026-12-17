from datetime import date

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.schema import init_db
from market_monitor.syncers.common import date_to_ms, extract_items, ms_to_date, parse_date, raw_json
from market_monitor.syncers.meta import classify_board, select_stock_universe, sync_instruments, sync_trade_calendar


class FakeClient:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, params))
        response = self.responses[path]
        if callable(response):
            return response(params)
        return response


def test_common_helpers():
    day = date(2026, 12, 16)
    assert ms_to_date(date_to_ms(day)) == day
    assert parse_date("2026-12-16") == day
    assert parse_date("20261216") == day
    assert parse_date(date_to_ms(day)) == day
    assert parse_date(True) is None
    assert parse_date(20261216) is None
    assert parse_date("") is None
    assert extract_items({"item": [1]}) == [1]
    assert extract_items(None) == []
    assert raw_json({"a": "中文"}) == '{"a":"中文"}'


def test_classify_board():
    assert classify_board("600519.SH") == "main"
    assert classify_board("000001.SZ") == "main"
    assert classify_board("300750.SZ") == "chinext"
    assert classify_board("688981.SH") == "other"


def test_sync_instruments_and_calendar(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    client = FakeClient({
        "/api/meta/tickers/list": {"item": [
            {"thscode": "600519.SH", "name": "贵州茅台", "is_st": False},
            {"thscode": "300750.SZ", "name": "宁德时代"},
            {"thscode": "688981.SH", "name": "中芯国际"},
        ]},
        "/api/a-share/calendar/trading-days": {"item": [
            {"trade_date": "2026-12-15"},
            {"trade_date": "2026-12-16"},
        ]},
    })
    ctx = SyncContext(conn=conn, client=client, settings=None)

    assert sync_instruments(ctx) == 3
    assert sync_trade_calendar(ctx, date(2026, 12, 15), date(2026, 12, 16)) == 2
    ticker_calls = [params for path, params in client.calls if path == "/api/meta/tickers/list"]
    assert ticker_calls == [{"asset_type": "a-share", "limit": 1000, "offset": 0}]
    calendar_calls = [params for path, params in client.calls if path == "/api/a-share/calendar/trading-days"]
    assert calendar_calls == [{"start_date": "20261215", "end_date": "20261216"}]
    assert select_stock_universe(conn) == ["300750.SZ", "600519.SH"]
    assert conn.execute("SELECT count(*) FROM trade_calendar").fetchone()[0] == 2
    conn.close()


def test_sync_instruments_paginates_until_short_page(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    first_page = [
        {"thscode": f"600{i:03d}.SH", "ticker": f"600{i:03d}", "name": f"股票{i}", "exchange": "SH"}
        for i in range(1000)
    ]
    second_page = [
        {"thscode": "300750.SZ", "ticker": "300750", "name": "宁德时代", "exchange": "SZ"},
    ]

    def responder(params):
        if params["offset"] == 0:
            return {"item": first_page}
        if params["offset"] == 1000:
            return {"item": second_page}
        raise AssertionError(params)

    client = FakeClient({"/api/meta/tickers/list": responder})
    ctx = SyncContext(conn=conn, client=client, settings=None)

    assert sync_instruments(ctx) == 1001
    assert client.calls == [
        ("/api/meta/tickers/list", {"asset_type": "a-share", "limit": 1000, "offset": 0}),
        ("/api/meta/tickers/list", {"asset_type": "a-share", "limit": 1000, "offset": 1000}),
    ]
    assert conn.execute("SELECT count(*) FROM instruments").fetchone()[0] == 1001
    conn.close()


def test_select_stock_universe_handles_is_st_values(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    client = FakeClient({
        "/api/meta/tickers/list": {"item": [
            {"thscode": "600519.SH", "name": "贵州茅台", "is_st": "0"},
            {"thscode": "000001.SZ", "name": "平安银行", "is_st": True},
            {"thscode": "300750.SZ", "name": "宁德时代", "is_st": "1"},
        ]},
    })
    ctx = SyncContext(conn=conn, client=client, settings=None)

    assert sync_instruments(ctx) == 3
    assert select_stock_universe(conn) == ["600519.SH"]
    conn.close()
