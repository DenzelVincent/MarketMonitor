from datetime import date, datetime

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.schema import init_db
from market_monitor.syncers.common import CN_TZ
from market_monitor.syncers.news import (
    sync_anomaly_reasons,
    sync_flash,
    sync_hot_topics,
    sync_news_anomaly,
)


class FakeClient:
    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, params))
        return self.responder(path, params)


def _ms(year, month, day, hour=0, minute=0, second=0):
    return int(datetime(year, month, day, hour, minute, second, tzinfo=CN_TZ).timestamp() * 1000)


def test_sync_flash_pagination_and_fields(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    t1 = _ms(2026, 12, 16, 9, 30, 5)

    def responder(path, params):
        assert path == "/api/news/flash/list"
        if params["tag_id"] == 21103:
            if params["seq"] == "0":
                return {"items": [
                    {
                        "id": "1001", "seq": "1001", "title": "快讯一",
                        "encoded_url": "https://example.com/1", "summary": "摘要一",
                        "tags": ["存储"], "type": "news", "create_time_ms": t1,
                        "update_time_ms": t1,
                    },
                    {
                        "id": "1000", "seq": "1000", "title": "快讯二", "summary": None,
                        "create_time_ms": t1 - 60000,
                    },
                ]}
            if params["seq"] == "1000":
                return {"items": [{
                    "id": "999", "seq": "999", "title": "快讯三", "summary": "摘要三",
                    "create_time_ms": t1 - 120000,
                }]}
        if params["tag_id"] == 34843:
            return {"items": []}
        if params["tag_id"] == 21111:
            return {"items": []}
        raise AssertionError(params)

    client = FakeClient(responder)
    ctx = SyncContext(conn=conn, client=client, settings=None)
    assert sync_flash(ctx, pages_per_tag=2) == 3
    assert conn.execute("SELECT count(*) FROM event_items").fetchone()[0] == 3

    row = conn.execute(
        "SELECT event_id, trade_date, event_time, source, event_type, thscode, title, content "
        "FROM event_items WHERE event_id = ?", ("flash:21103:999",)
    ).fetchone()
    assert row == (
        "flash:21103:999", date(2026, 12, 16), datetime(2026, 12, 16, 9, 28, 5),
        "flash", "tag_21103", None, "快讯三", "摘要三",
    )

    flash_calls = [p for path, p in client.calls if path == "/api/news/flash/list"]
    assert flash_calls[:3] == [
        {"tag_id": 21103, "seq": "0"},
        {"tag_id": 21103, "seq": "1000"},
        {"tag_id": 34843, "seq": "0"},
    ]
    assert len(flash_calls) == 4  # tag 21111 empty stops after first page

    # idempotent second run
    client2 = FakeClient(responder)
    ctx2 = SyncContext(conn=conn, client=client2, settings=None)
    assert sync_flash(ctx2, pages_per_tag=2) == 3
    assert conn.execute("SELECT count(*) FROM event_items").fetchone()[0] == 3
    conn.close()


def test_sync_hot_topics_cursor_pagination(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        assert path == "/api/news/topic/hot-list"
        assert params["limit"] == 10
        if "cursor" not in params:
            return {
                "items": [{
                    "id": "t1", "title": "热点一", "propagation_chain": "链条一",
                    "type": "industry", "url": "https://example.com/t1",
                    "source_created_at": "2026-12-16 10:15:30",
                }],
                "has_more": True, "next_cursor": "cur-2",
            }
        assert params["cursor"] == "cur-2"
        return {
            "items": [{
                "id": "t2", "title": "热点二", "propagation_chain": "链条二",
                "type": "policy", "source_created_at": "bad-time",
            }],
            "has_more": False, "next_cursor": None,
        }

    client = FakeClient(responder)
    ctx = SyncContext(conn=conn, client=client, settings=None)
    assert sync_hot_topics(ctx, pages=2) == 2
    assert len(client.calls) == 2
    assert client.calls[1][1] == {"limit": 10, "cursor": "cur-2"}
    row = conn.execute(
        "SELECT event_id, trade_date, event_time, source, event_type, thscode, title, content "
        "FROM event_items WHERE event_id = ?", ("topic:t1",)
    ).fetchone()
    assert row == (
        "topic:t1", date(2026, 12, 16), datetime(2026, 12, 16, 10, 15, 30),
        "hot_topic", "industry", None, "热点一", "链条一",
    )
    bad = conn.execute(
        "SELECT trade_date, event_time FROM event_items WHERE event_id = ?", ("topic:t2",)
    ).fetchone()
    assert bad == (None, None)

    assert sync_hot_topics(ctx, pages=2) == 2
    assert conn.execute("SELECT count(*) FROM event_items").fetchone()[0] == 2
    conn.close()


def test_sync_news_anomaly_chunks_dates(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    ts = _ms(2026, 12, 15, 8, 0, 0)

    def responder(path, params):
        assert path == "/api/news/anomaly/analysis"
        if params["begin_date"] == "2026-12-14":
            assert params["end_date"] == "2026-12-16"
            return {"items": [{
                "analysis_id": "a1", "domain": "market", "analysis_content": "内容一",
                "key_word_list": ["芯片", "存储"], "anomaly_type": "volume",
                "tag_code": "T01", "tag_name": "异动标签", "link_url": "https://example.com/a1",
                "create_time": ts, "last_anomaly_time": ts + 1000,
                "first_publish_time": ts - 1000,
            }]}
        assert params == {"begin_date": "2026-12-17", "end_date": "2026-12-17"}
        return {"items": [{
            "analysis_id": "a2", "domain": "sector", "analysis_content": "内容二",
            "key_word_list": ["券商"], "tag_code": None, "tag_name": None,
            "first_publish_time": None, "last_anomaly_time": None, "create_time": None,
        }]}

    client = FakeClient(responder)
    ctx = SyncContext(conn=conn, client=client, settings=None)
    assert sync_news_anomaly(ctx, date(2026, 12, 14), date(2026, 12, 17)) == 2
    assert len(client.calls) == 2

    row = conn.execute(
        "SELECT event_id, trade_date, event_time, source, event_type, thscode, title, content "
        "FROM event_items WHERE event_id = ?", ("news_anomaly:a1",)
    ).fetchone()
    assert row == (
        "news_anomaly:a1", date(2026, 12, 15), datetime(2026, 12, 15, 8, 0, 0),
        "news_anomaly", "T01", None, "异动标签", "内容一",
    )
    row2 = conn.execute(
        "SELECT event_id, trade_date, event_time, event_type, title "
        "FROM event_items WHERE event_id = ?", ("news_anomaly:a2",)
    ).fetchone()
    assert row2 == ("news_anomaly:a2", date(2026, 12, 17), None, "sector", "券商")

    assert sync_news_anomaly(ctx, date(2026, 12, 14), date(2026, 12, 17)) == 2
    assert conn.execute("SELECT count(*) FROM event_items").fetchone()[0] == 2
    conn.close()


def test_sync_anomaly_reasons_snapshot(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    ts = _ms(2026, 12, 16, 14, 45, 0)

    def responder(path, params):
        assert path == "/api/a-share/special-data/anomaly-analysis-list"
        assert params is None
        return {
            "timestamp": ts,
            "item": [{
                "stock_name": "兆易创新", "analysis_content": "放量拉升",
                "keyword_list": ["存储"], "thscode": "603986.SH", "tag_name": "量能异动",
            }],
        }

    client = FakeClient(responder)
    ctx = SyncContext(conn=conn, client=client, settings=None)
    assert sync_anomaly_reasons(ctx) == 1
    row = conn.execute(
        "SELECT event_id, trade_date, event_time, source, event_type, thscode, title, content "
        "FROM event_items"
    ).fetchone()
    assert row == (
        "anomaly_reason:2026-12-16:603986.SH:量能异动", date(2026, 12, 16),
        datetime(2026, 12, 16, 14, 45, 0), "anomaly_reason", "量能异动",
        "603986.SH", "兆易创新 量能异动", "放量拉升",
    )

    assert sync_anomaly_reasons(ctx) == 1
    assert conn.execute("SELECT count(*) FROM event_items").fetchone()[0] == 1
    conn.close()


def test_sync_anomaly_reasons_without_timestamp_uses_today(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        return {
            "item": [{
                "stock_name": "平安银行", "analysis_content": "内容",
                "thscode": "000001.SZ", "tag_name": "异动",
            }],
        }

    ctx = SyncContext(conn=conn, client=FakeClient(responder), settings=None)
    assert sync_anomaly_reasons(ctx) == 1
    row = conn.execute("SELECT trade_date, event_time FROM event_items").fetchone()
    assert row == (date.today(), None)
    conn.close()
