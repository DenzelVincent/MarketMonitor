from datetime import date

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.schema import init_db
from market_monitor.syncers.common import date_to_ms
from market_monitor.syncers.indices import sync_index_bars, sync_index_catalog, sync_index_constituents


class FakeClient:
    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, params))
        return self.responder(path, params)


def test_sync_catalog_constituents_and_bars(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        if path.endswith("/catalog/ths-index-list"):
            if params == {"tag": "industry"}:
                return {"item": [{"thscode": "881101.TI", "name": "半导体"}]}
            if params == {"tag": "cn_concept"}:
                return {"item": [{"thscode": "885001.TI", "name": "某概念"}]}
            raise AssertionError(params)
        if path.endswith("/constituents/ths-stock-list"):
            return {"item": [{"thscode": "600519.SH"}, {"thscode": "000001.SZ"}]}
        if path.endswith("/prices/historical-batch"):
            return {"item": [{
                "thscode": "881101.TI",
                "item": [{
                    "date_ms": date_to_ms(date(2026, 12, 16)),
                    "open_price": 1000.0, "high_price": 1020.0, "low_price": 990.0,
                    "close_price": 1010.0, "volume": 100.0, "turnover": 200.0,
                }],
            }]}
        raise AssertionError(path)

    client = FakeClient(responder)
    ctx = SyncContext(conn=conn, client=client, settings=None)
    assert sync_index_catalog(ctx) == 2
    catalog_calls = [params for path, params in client.calls if path.endswith("/catalog/ths-index-list")]
    assert catalog_calls == [{"tag": "industry"}, {"tag": "cn_concept"}]
    assert sync_index_constituents(ctx, "881101.TI", date(2026, 12, 16)) == 2
    assert sync_index_bars(ctx, ["881101.TI"], date(2026, 12, 15), date(2026, 12, 16)) == 1
    assert conn.execute("SELECT count(*) FROM sector_catalog").fetchone()[0] == 2
    types = dict(conn.execute("SELECT index_code, index_type FROM sector_catalog").fetchall())
    assert types == {"881101.TI": "industry", "885001.TI": "concept"}
    assert conn.execute("SELECT count(*) FROM sector_constituents").fetchone()[0] == 2
    assert conn.execute("SELECT close FROM index_bars").fetchone()[0] == 1010.0
    conn.close()


def test_sync_catalog_single_tag(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        if path.endswith("/catalog/ths-index-list"):
            if params == {"tag": "industry"}:
                return {"item": [{"thscode": "881101.TI", "name": "半导体"}]}
            raise AssertionError(params)
        raise AssertionError(path)

    ctx = SyncContext(conn=conn, client=FakeClient(responder), settings=None)
    assert sync_index_catalog(ctx, tags=("industry",)) == 1
    assert conn.execute("SELECT index_type FROM sector_catalog").fetchone()[0] == "industry"
    conn.close()
