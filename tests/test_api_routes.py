import json
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from market_monitor.api.app import create_app
from market_monitor.config import Settings
from market_monitor.llm.client import LlmResponse
from market_monitor.store.repo import replace_rows
from market_monitor.store.schema import init_db

DAY = date(2026, 12, 16)
PREV = date(2026, 12, 15)

RUN_OUTPUT = {
    "summary": "市场偏强，关注行业A。",
    "candidates": [
        {
            "target_type": "industry",
            "code": "881101.SH",
            "grade": "候选",
            "reason": "20日相对强度领先",
            "evidence": {"ret_20d": 8.5, "rank_20d": 1},
        }
    ],
    "changes": [{"change": "新增行业A"}],
    "risks": "非投资建议，注意回撤风险",
}


class FakeLlm:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.closed = False

    def chat(self, messages, tools=None):
        self.calls.append({"messages": messages, "tools": tools})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        self.closed = True


def seed_db(db_path):
    conn = init_db(db_path)
    try:
        replace_rows(conn, "market_state_daily", [
            "trade_date", "style_label", "sentiment_score", "sentiment_label", "up_ratio",
        ], [
            (PREV, "大盘价值", 40.0, "中性", 0.45),
            (DAY, "小盘成长", 62.0, "偏强", 0.68),
        ])
        replace_rows(conn, "sector_metrics_daily", [
            "trade_date", "sector_code", "sector_type", "name", "pct_chg",
            "ret_20d", "rank_20d", "rank_change_5d",
        ], [
            (PREV, "881101.SH", "industry", "行业A", 1.0, 5.0, 2, 0),
            (DAY, "881101.SH", "industry", "行业A", 2.5, 8.5, 1, 1),
            (DAY, "881201.SH", "concept", "概念B", -0.5, 3.0, 2, -1),
        ])
        replace_rows(conn, "sector_catalog", ["index_code", "name", "index_type", "raw_json"], [
            ("881101.SH", "行业A", "industry", None),
            ("881201.SH", "概念B", "concept", None),
        ])
        replace_rows(conn, "sector_constituents", ["index_code", "thscode", "effective_date"], [
            ("881101.SH", "600001.SH", DAY),
        ])
        replace_rows(conn, "stock_metrics_daily", [
            "trade_date", "thscode", "name", "close", "pct_chg", "ret_20d",
        ], [
            (DAY, "600001.SH", "甲股份", 10.5, 2.1, 12.0),
        ])
        replace_rows(conn, "etf_mapping", ["etf_code", "index_code", "name"], [
            ("512001.SH", "881101.SH", "行业ETF"),
        ])
        replace_rows(conn, "etf_metrics_daily", [
            "trade_date", "thscode", "name", "index_code", "close", "pct_chg",
        ], [
            (PREV, "512001.SH", "行业ETF", "881101.SH", 1.0, 0.5),
            (DAY, "512001.SH", "行业ETF", "881101.SH", 1.1, 2.2),
        ])
        replace_rows(conn, "leader_pool", [
            "trade_date", "sector_code", "thscode", "name", "rank",
        ], [
            (DAY, "881101.SH", "600001.SH", "甲股份", 1),
        ])
        replace_rows(conn, "event_items", [
            "event_id", "trade_date", "event_time", "source", "event_type",
            "thscode", "title", "content", "raw_json",
        ], [
            ("evt_1", PREV, datetime(2026, 12, 15, 9, 0), "news", "flash",
             "600001.SH", "旧事件", "内容1", None),
            ("evt_2", DAY, datetime(2026, 12, 16, 9, 30), "news", "flash",
             "600001.SH", "新事件", "内容2", None),
        ])
        conn.executemany(
            "INSERT INTO job_runs (job_name, trade_date, status, started_at, finished_at, "
            "error, request_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                ("sync_daily", "2026-12-15", "success", datetime(2026, 12, 15, 16, 0), None, None, "r1"),
                ("sync_daily", "2026-12-16", "failed", datetime(2026, 12, 16, 16, 0), None, "boom", "r2"),
            ],
        )
        replace_rows(conn, "alerts_log", [
            "alert_id", "created_at", "alert_type", "strategy_id", "trade_date",
            "content", "dedupe_key", "data_json",
        ], [
            ("alert_1", datetime(2026, 12, 16, 10, 0), "intraday", None,
             DAY, "市场转强", "k1", None),
        ])
    finally:
        conn.close()


@pytest.fixture
def env(tmp_path):
    db_path = tmp_path / "market.duckdb"
    strategies_dir = tmp_path / "strategies"
    seed_db(db_path)
    return db_path, strategies_dir


def make_client(db_path, strategies_dir, llm_factory=None, settings=None):
    app = create_app(
        db_path=db_path,
        strategies_dir=strategies_dir,
        llm_client_factory=llm_factory,
        frontend_dist=db_path.parent / "no-dist",
        settings=settings,
    )
    return TestClient(app)


def make_settings(db_path, strategies_dir):
    return Settings(
        api_base_url="https://example.invalid",
        api_key="",
        api_key_env="HITHINK_FINANCE_API_KEY",
        db_path=db_path,
        strategies_dir=strategies_dir,
        timezone="Asia/Shanghai",
        request_timeout_seconds=1.0,
        request_interval_seconds=0.0,
        max_retries=0,
    )


def create_and_confirm(client, name="行业共振策略", schedule=None):
    created = client.post("/api/strategies", json={"name": name})
    assert created.status_code == 200, created.text
    strategy_id = created.json()["strategy_id"]
    body = {"definition": {"goal": "行业与ETF共振", "targets": ["industry"]}}
    if schedule is not None:
        body["schedule"] = schedule
    confirmed = client.post(f"/api/strategies/{strategy_id}/confirm", json=body)
    assert confirmed.status_code == 200, confirmed.text
    return strategy_id


def test_health_and_schema_tables(env):
    db_path, strategies_dir = env
    client = make_client(db_path, strategies_dir)
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    conn = init_db(db_path)
    try:
        conn.execute("SELECT * FROM alerts_log").fetchall()
        conn.execute("SELECT * FROM intraday_state").fetchall()
    finally:
        conn.close()


def test_market_state_latest_explicit_and_missing(env):
    db_path, strategies_dir = env
    client = make_client(db_path, strategies_dir)
    latest = client.get("/api/market/state")
    assert latest.status_code == 200
    data = latest.json()
    assert data["trade_date"] == "2026-12-16"
    assert data["style_label"] == "小盘成长"
    assert data["sentiment_score"] == 62.0

    explicit = client.get("/api/market/state", params={"trade_date": "2026-12-15"})
    assert explicit.status_code == 200
    assert explicit.json()["style_label"] == "大盘价值"

    missing = client.get("/api/market/state", params={"trade_date": "2020-01-01"})
    assert missing.status_code == 404
    bad = client.get("/api/market/state", params={"trade_date": "not-a-date"})
    assert bad.status_code == 400


def test_sectors_list_filters_and_limit(env):
    db_path, strategies_dir = env
    client = make_client(db_path, strategies_dir)
    response = client.get("/api/sectors")
    assert response.status_code == 200
    rows = response.json()
    assert [row["sector_code"] for row in rows] == ["881101.SH", "881201.SH"]
    assert rows[0]["trade_date"] == "2026-12-16"

    filtered = client.get("/api/sectors", params={"sector_type": "concept"})
    assert filtered.status_code == 200
    assert [row["sector_code"] for row in filtered.json()] == ["881201.SH"]

    limited = client.get("/api/sectors", params={"limit": 1})
    assert len(limited.json()) == 1

    prev = client.get("/api/sectors", params={"trade_date": "2026-12-15"})
    assert [row["sector_code"] for row in prev.json()] == ["881101.SH"]

    bad = client.get("/api/sectors", params={"trade_date": "bad"})
    assert bad.status_code == 400


def test_sector_detail_and_404(env):
    db_path, strategies_dir = env
    client = make_client(db_path, strategies_dir)
    response = client.get("/api/sectors/881101.SH")
    assert response.status_code == 200
    data = response.json()
    assert data["sector"]["name"] == "行业A"
    assert data["sector"]["rank_20d"] == 1
    assert [row["thscode"] for row in data["constituents"]] == ["600001.SH"]
    assert [row["thscode"] for row in data["etfs"]] == ["512001.SH"]
    assert [row["thscode"] for row in data["leaders"]] == ["600001.SH"]

    missing = client.get("/api/sectors/999999.SH")
    assert missing.status_code == 404
    missing_day = client.get("/api/sectors/881101.SH", params={"trade_date": "2020-01-01"})
    assert missing_day.status_code == 404


def test_etfs_events_jobs_alerts(env):
    db_path, strategies_dir = env
    client = make_client(db_path, strategies_dir)

    etfs = client.get("/api/etfs")
    assert etfs.status_code == 200
    assert [row["thscode"] for row in etfs.json()] == ["512001.SH"]
    assert etfs.json()[0]["trade_date"] == "2026-12-16"

    events = client.get("/api/events")
    assert events.status_code == 200
    assert [row["event_id"] for row in events.json()] == ["evt_2"]
    events_prev = client.get("/api/events", params={"trade_date": "2026-12-15", "limit": 5})
    assert [row["event_id"] for row in events_prev.json()] == ["evt_1"]

    jobs = client.get("/api/jobs")
    assert jobs.status_code == 200
    rows = jobs.json()
    assert rows[0]["trade_date"] == "2026-12-16"
    assert rows[0]["status"] == "failed"
    assert rows[1]["trade_date"] == "2026-12-15"
    assert len(client.get("/api/jobs", params={"limit": 1}).json()) == 1

    alerts = client.get("/api/alerts")
    assert alerts.status_code == 200
    assert [row["alert_id"] for row in alerts.json()] == ["alert_1"]


def test_create_list_and_detail_strategy(env):
    db_path, strategies_dir = env
    client = make_client(db_path, strategies_dir)

    bad = client.post("/api/strategies", json={"name": "   "})
    assert bad.status_code in (400, 422)
    missing_field = client.post("/api/strategies", json={})
    assert missing_field.status_code == 422

    created = client.post("/api/strategies", json={"name": "行业共振策略"})
    assert created.status_code == 200
    record = created.json()
    strategy_id = record["strategy_id"]
    assert record["name"] == "行业共振策略"
    assert record["status"] == "draft"

    listed = client.get("/api/strategies")
    assert listed.status_code == 200
    items = listed.json()
    assert len(items) == 1
    assert items[0]["strategy_id"] == strategy_id

    detail = client.get(f"/api/strategies/{strategy_id}")
    assert detail.status_code == 200
    data = detail.json()
    assert data["strategy"]["strategy_id"] == strategy_id
    assert data["strategy_yaml"] is None
    assert "memory_summary" in data["memory"]

    confirmed = client.post(
        f"/api/strategies/{strategy_id}/confirm",
        json={"definition": {"goal": "选行业"}, "schedule": {"cron": "15:45"}},
    )
    assert confirmed.status_code == 200
    detail2 = client.get(f"/api/strategies/{strategy_id}").json()
    assert detail2["strategy"]["status"] == "confirmed"
    assert detail2["strategy"]["schedule_json"] == {"cron": "15:45"}
    assert detail2["strategy_yaml"] is not None
    assert "选行业" in detail2["strategy_yaml"]
    listed2 = client.get("/api/strategies").json()
    assert listed2[0]["schedule_json"] == {"cron": "15:45"}

    assert client.get("/api/strategies/stg_missing").status_code == 404


def test_chat_requires_llm_and_returns_entries(env):
    db_path, strategies_dir = env
    no_llm = make_client(db_path, strategies_dir)
    strategy_id = create_and_confirm(no_llm)
    blocked = no_llm.post(f"/api/strategies/{strategy_id}/chat", json={"message": "你好"})
    assert blocked.status_code == 503
    assert blocked.json()["detail"] == "LLM 未配置"

    llm = FakeLlm([LlmResponse(content="建议关注行业A")])
    client = make_client(db_path, strategies_dir, llm_factory=lambda: llm)
    response = client.post(f"/api/strategies/{strategy_id}/chat", json={"message": "如何选行业？"})
    assert response.status_code == 200
    data = response.json()
    assert data["reply"] == "建议关注行业A"
    assert data["tool_calls"] == []
    assert data["session_entries"] >= 2
    assert llm.closed is True

    missing = client.post("/api/strategies/stg_missing/chat", json={"message": "hi"})
    assert missing.status_code == 404


def test_confirm_rejects_invalid_schedule(env):
    db_path, strategies_dir = env
    client = make_client(db_path, strategies_dir)
    created = client.post("/api/strategies", json={"name": "策略"}).json()
    strategy_id = created["strategy_id"]
    bad = client.post(
        f"/api/strategies/{strategy_id}/confirm",
        json={"definition": {"goal": "x"}, "schedule": {"cron": "25:99"}},
    )
    assert bad.status_code == 400
    missing = client.post(
        "/api/strategies/stg_missing/confirm",
        json={"definition": {"goal": "x"}, "schedule": None},
    )
    assert missing.status_code == 404


def test_run_requires_llm_and_writes_runs_candidates_reports(env):
    db_path, strategies_dir = env
    no_llm = make_client(db_path, strategies_dir)
    strategy_id = create_and_confirm(no_llm)
    blocked = no_llm.post(f"/api/strategies/{strategy_id}/run", json={})
    assert blocked.status_code == 503
    assert blocked.json()["detail"] == "LLM 未配置"

    llm = FakeLlm([LlmResponse(
        content=json.dumps(RUN_OUTPUT, ensure_ascii=False),
        prompt_tokens=10, completion_tokens=5, model="fake-model",
    )])
    client = make_client(db_path, strategies_dir, llm_factory=lambda: llm)
    run_resp = client.post(
        f"/api/strategies/{strategy_id}/run",
        json={"trade_date": "2026-12-16"},
    )
    assert run_resp.status_code == 200
    result = run_resp.json()
    assert result["ok"] is True
    assert result["candidate_count"] == 1
    run_id = result["run_id"]

    runs = client.get(f"/api/strategies/{strategy_id}/runs")
    assert runs.status_code == 200
    assert runs.json()[0]["run_id"] == run_id
    assert runs.json()[0]["trigger"] == "manual"

    candidates = client.get(f"/api/strategies/{strategy_id}/candidates")
    assert candidates.status_code == 200
    rows = candidates.json()
    assert len(rows) == 1
    assert rows[0]["code"] == "881101.SH"
    assert rows[0]["evidence_json"] == {"ret_20d": 8.5, "rank_20d": 1}
    assert rows[0]["evidence"] == {"ret_20d": 8.5, "rank_20d": 1}
    filtered = client.get(
        f"/api/strategies/{strategy_id}/candidates",
        params={"run_id": run_id, "trade_date": "2026-12-16", "limit": 10},
    )
    assert len(filtered.json()) == 1
    empty = client.get(
        f"/api/strategies/{strategy_id}/candidates",
        params={"run_id": "run_missing"},
    )
    assert empty.json() == []

    reports = client.get(f"/api/strategies/{strategy_id}/reports")
    assert reports.status_code == 200
    report = reports.json()[0]
    assert report["summary"] == RUN_OUTPUT["summary"]
    assert report["changes_json"] == RUN_OUTPUT["changes"]

    bad_date = client.post(
        f"/api/strategies/{strategy_id}/run",
        json={"trade_date": "bad-date"},
    )
    assert bad_date.status_code == 400
    missing = client.get("/api/strategies/stg_missing/runs")
    assert missing.status_code == 404
    assert client.get("/api/strategies/stg_missing/candidates").status_code == 404
    assert client.get("/api/strategies/stg_missing/reports").status_code == 404


def test_tracking_summary(env):
    db_path, strategies_dir = env
    client = make_client(db_path, strategies_dir)
    strategy_id = create_and_confirm(client)
    conn = init_db(db_path)
    try:
        replace_rows(conn, "strategy_returns", [
            "candidate_id", "horizon_days", "strategy_id", "strategy_version",
            "trade_date", "target_type", "code", "grade", "filled",
            "unfilled_reason", "entry_date", "entry_price", "exit_date",
            "exit_price", "return_pct", "benchmark_code", "benchmark_return_pct",
            "excess_return_pct", "computed_at",
        ], [
            ("cand_1", 5, strategy_id, 1, DAY, "industry", "881101.SH", "候选",
             True, None, date(2026, 12, 17), 100.0, date(2026, 12, 22), 110.0,
             0.10, "000300.SH", 0.02, 0.08, datetime(2026, 12, 22, 16, 0)),
            ("cand_2", 5, strategy_id, 1, DAY, "industry", "881201.SH", "观察",
             False, "suspended", date(2026, 12, 17), None, date(2026, 12, 22),
             None, None, "000300.SH", None, None, datetime(2026, 12, 22, 16, 0)),
        ])
    finally:
        conn.close()
    response = client.get("/api/tracking/summary", params={"strategy_id": strategy_id, "horizon_days": 5})
    assert response.status_code == 200
    data = response.json()
    assert data["horizon_days"] == 5
    assert len(data["groups"]) == 2
    totals = {g["key"]["grade"]: g for g in data["groups"]}
    assert totals["候选"]["filled_count"] == 1
    assert totals["候选"]["positive_win_rate"] == 1.0
    assert totals["候选"]["avg_return"] == pytest.approx(0.10)
    assert totals["观察"]["unfilled_count"] == 1

    empty = client.get("/api/tracking/summary", params={"strategy_id": "stg_missing"})
    assert empty.status_code == 200
    assert empty.json()["groups"] == []


def test_backfill_returns_job_requires_settings(env):
    db_path, strategies_dir = env
    client = make_client(db_path, strategies_dir)
    blocked = client.post("/api/jobs/backfill-returns", json={})
    assert blocked.status_code == 503

    settings = make_settings(db_path, strategies_dir)
    client2 = make_client(db_path, strategies_dir, settings=settings)
    response = client2.post("/api/jobs/backfill-returns", json={})
    assert response.status_code == 200
    assert response.json()["written"] == 0
    bad = client2.post("/api/jobs/backfill-returns", json={"date": "bad"})
    assert bad.status_code == 400
