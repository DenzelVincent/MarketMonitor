from datetime import date

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.schema import init_db
from market_monitor.syncers.common import date_to_ms
from market_monitor.syncers.funds import sync_etf_bars, sync_etf_snapshot


class FakeClient:
    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, params))
        return self.responder(path, params)


def test_sync_etf_snapshot_and_bars(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        if path == "/api/fund/market/snapshot":
            return {"item": [{
                "thscode": "512480.SH", "last_price": 1.5,
                "price_change_ratio_pct": 2.1, "volume": 100.0, "turnover": 150.0,
            }]}
        if path == "/api/fund/market/historical-batch":
            return {"item": [{
                "thscode": "512480.SH",
                "item": [{
                    "date_ms": date_to_ms(date(2026, 12, 16)),
                    "open_price": 1.4, "high_price": 1.6, "low_price": 1.3,
                    "close_price": 1.5, "volume": 100.0, "turnover": 150.0,
                }],
            }]}
        raise AssertionError(path)

    client = FakeClient(responder)
    ctx = SyncContext(conn=conn, client=client, settings=None)
    assert sync_etf_snapshot(ctx, ["512480.SH"], "2026-12-16 10:00:00") == 1
    snapshot_calls = [params for path, params in client.calls if path == "/api/fund/market/snapshot"]
    assert snapshot_calls == [{"thscode": "512480.SH"}]
    assert sync_etf_bars(ctx, ["512480.SH"], date(2026, 12, 15), date(2026, 12, 16)) == 1
    assert conn.execute("SELECT name FROM etf_snapshots").fetchone()[0] is None
    assert conn.execute("SELECT close FROM etf_bars").fetchone()[0] == 1.5
    conn.close()


def test_sync_etf_snapshot_chunks_codes(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        if path == "/api/fund/market/snapshot":
            assert set(params.keys()) == {"thscode"}
            return {"item": [
                {"thscode": code, "last_price": 1.0, "price_change_ratio_pct": 0.5}
                for code in params["thscode"].split(",")
            ]}
        raise AssertionError(path)

    codes = [f"512{i:03d}.SH" for i in range(150)]
    client = FakeClient(responder)
    ctx = SyncContext(conn=conn, client=client, settings=None)
    assert sync_etf_snapshot(ctx, codes, "2026-12-16 10:00:00") == 150
    assert len(client.calls) == 2
    first_chunk = client.calls[0][1]["thscode"].split(",")
    second_chunk = client.calls[1][1]["thscode"].split(",")
    assert len(first_chunk) == 100
    assert len(second_chunk) == 50
    assert conn.execute("SELECT count(*) FROM etf_snapshots").fetchone()[0] == 150
    conn.close()
