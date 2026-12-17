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
                "thscode": "512480.SH", "name": "半导体ETF", "last_price": 1.5,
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

    ctx = SyncContext(conn=conn, client=FakeClient(responder), settings=None)
    assert sync_etf_snapshot(ctx, ["512480.SH"], "2026-12-16 10:00:00") == 1
    assert sync_etf_bars(ctx, ["512480.SH"], date(2026, 12, 15), date(2026, 12, 16)) == 1
    assert conn.execute("SELECT name FROM etf_snapshots").fetchone()[0] == "半导体ETF"
    assert conn.execute("SELECT close FROM etf_bars").fetchone()[0] == 1.5
    conn.close()
