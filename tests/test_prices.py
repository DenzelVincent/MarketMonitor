from datetime import date, datetime, timezone

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.schema import init_db
from market_monitor.syncers.common import date_to_ms
from market_monitor.syncers.prices import sync_daily_bars, sync_snapshot


class FakeClient:
    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, params))
        return self.responder(path, params)


def test_sync_daily_bars_chunks_codes(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    codes = [f"60000{i}.SH" for i in range(11)]

    def responder(path, params):
        assert path == "/api/a-share/prices/historical-batch"
        assert params["interval"] == "1d"
        assert params["adjust"] == "forward"
        groups = []
        for code in params["thscodes"].split(","):
            groups.append({
                "thscode": code,
                "item": [{
                    "date_ms": date_to_ms(date(2026, 12, 16)),
                    "open_price": 1.0, "high_price": 2.0, "low_price": 0.5,
                    "close_price": 1.5, "volume": 100.0, "turnover": 150.0,
                }],
            })
        return {"item": groups}

    client = FakeClient(responder)
    ctx = SyncContext(conn=conn, client=client, settings=None)
    total = sync_daily_bars(ctx, codes, date(2026, 12, 15), date(2026, 12, 16))
    assert total == 11
    assert len(client.calls) == 2
    assert conn.execute("SELECT count(*) FROM daily_bars").fetchone()[0] == 11
    conn.close()


def test_sync_snapshot_paginates(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        assert path == "/api/a-share/prices/snapshot"
        start = params["offset"]
        count = 2 if start == 0 else 1
        items = [{
            "thscode": f"60000{start + i}.SH",
            "last_price": 10.0, "price_change": 0.5, "price_change_ratio_pct": 5.0,
            "open_price": 9.5, "high_price": 10.2, "low_price": 9.4, "prev_price": 9.5,
            "volume": 1000.0, "turnover": 10000.0,
        } for i in range(count)]
        return {"total": 3, "item": items}

    client = FakeClient(responder)
    ctx = SyncContext(conn=conn, client=client, settings=None)
    assert sync_snapshot(ctx, "2026-12-16 10:00:00") == 3
    assert len(client.calls) == 2
    assert conn.execute("SELECT count(*) FROM snapshots").fetchone()[0] == 3
    conn.close()


def test_sync_daily_bars_skips_group_missing_thscode(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        return {"item": [
            {"item": [{"date_ms": date_to_ms(date(2026, 12, 16)), "close_price": 1.0}]},
            {"thscode": None, "item": [{"date_ms": date_to_ms(date(2026, 12, 16)), "close_price": 1.0}]},
            {
                "thscode": "600000.SH",
                "item": [{
                    "date_ms": date_to_ms(date(2026, 12, 16)),
                    "open_price": 1.0, "high_price": 2.0, "low_price": 0.5,
                    "close_price": 1.5, "volume": 100.0, "turnover": 150.0,
                }],
            },
        ]}

    client = FakeClient(responder)
    ctx = SyncContext(conn=conn, client=client, settings=None)
    total = sync_daily_bars(ctx, ["600000.SH"], date(2026, 12, 15), date(2026, 12, 16))
    assert total == 1
    rows = conn.execute("SELECT thscode FROM daily_bars").fetchall()
    assert rows == [("600000.SH",)]
    conn.close()


def test_sync_snapshot_normalizes_poll_time_to_shanghai(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        return {"total": 1, "item": [{
            "thscode": "600000.SH",
            "last_price": 10.0, "price_change": 0.5, "price_change_ratio_pct": 5.0,
            "open_price": 9.5, "high_price": 10.2, "low_price": 9.4, "prev_price": 9.5,
            "volume": 1000.0, "turnover": 10000.0,
        }]}

    client = FakeClient(responder)
    ctx = SyncContext(conn=conn, client=client, settings=None)
    assert sync_snapshot(ctx, datetime(2026, 12, 16, 2, 0, tzinfo=timezone.utc)) == 1
    poll_time = conn.execute("SELECT poll_time FROM snapshots").fetchone()[0]
    assert str(poll_time) == "2026-12-16 10:00:00"
    conn.close()
