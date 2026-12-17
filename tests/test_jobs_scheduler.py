import json
from datetime import date, datetime

import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi.testclient import TestClient

from market_monitor.api.app import create_app
from market_monitor.config import Settings
from market_monitor.jobs import scheduler as jobs_scheduler
from market_monitor.jobs.scheduler import (
    DEFAULT_POLL_TIMES,
    build_background_scheduler,
    intraday_poll,
    load_poll_times,
)
from market_monitor.store.schema import init_db
from market_monitor.strategies.service import confirm_strategy, create_strategy
from market_monitor.strategies.store import StrategyFileStore

POLL_TIME = datetime(2026, 12, 16, 10, 0)


class TrackingConnection:
    def __init__(self, conn):
        self._conn = conn
        self.closed = False

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def close(self):
        self.closed = True
        self._conn.close()


class ConnectionFactory:
    def __init__(self, db_path):
        self.db_path = db_path
        self.created = []

    def __call__(self):
        wrapped = TrackingConnection(init_db(self.db_path))
        self.created.append(wrapped)
        return wrapped


class FakeStockClient:
    def __init__(self):
        self.calls = []
        self.closed = False

    def get(self, path, params=None):
        self.calls.append((path, params))
        return {
            "total": 2,
            "item": [
                {
                    "thscode": "600001.SH",
                    "last_price": 10.2,
                    "price_change": 0.2,
                    "price_change_ratio_pct": 2.0,
                    "open_price": 10.0,
                    "high_price": 10.3,
                    "low_price": 9.9,
                    "prev_price": 10.0,
                    "volume": 1000,
                    "turnover": 10200,
                },
                {
                    "thscode": "600002.SH",
                    "last_price": 9.9,
                    "price_change": -0.1,
                    "price_change_ratio_pct": -1.0,
                    "open_price": 10.0,
                    "high_price": 10.1,
                    "low_price": 9.8,
                    "prev_price": 10.0,
                    "volume": 800,
                    "turnover": 7920,
                },
            ],
        }

    def close(self):
        self.closed = True


def make_settings(tmp_path):
    db_path = tmp_path / "market.duckdb"
    return Settings(
        api_base_url="https://example.invalid",
        api_key="test-key",
        api_key_env="HITHINK_FINANCE_API_KEY",
        db_path=db_path,
        strategies_dir=tmp_path / "strategies",
        timezone="Asia/Shanghai",
        request_timeout_seconds=1.0,
        request_interval_seconds=0.0,
        max_retries=0,
    )


def write_alerts_config(tmp_path, poll_times):
    config_dir = tmp_path / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    lines = ["poll_times: [" + ", ".join(f'"{t}"' for t in poll_times) + "]"]
    (config_dir / "alerts.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return config_dir


def seed_strategies(settings):
    conn = init_db(settings.db_path)
    try:
        store = StrategyFileStore(settings.strategies_dir)
        confirmed = create_strategy(conn, store, "已确认策略")
        confirm_strategy(
            conn, store, confirmed["strategy_id"], {"goal": "行业"},
            schedule={"cron": "15:45"},
        )
        create_strategy(conn, store, "草稿策略")
        return confirmed["strategy_id"]
    finally:
        conn.close()


def test_load_poll_times_from_config_and_default(tmp_path):
    config_dir = write_alerts_config(tmp_path, ["10:00", "14:50"])
    assert load_poll_times(config_dir) == ["10:00", "14:50"]
    missing_dir = tmp_path / "missing-config"
    assert load_poll_times(missing_dir) == DEFAULT_POLL_TIMES
    assert "10:00" in DEFAULT_POLL_TIMES and "14:50" in DEFAULT_POLL_TIMES


def test_build_scheduler_registers_jobs_without_starting(tmp_path):
    settings = make_settings(tmp_path)
    strategy_id = seed_strategies(settings)
    config_dir = write_alerts_config(tmp_path, ["10:00", "14:50"])
    factory = ConnectionFactory(settings.db_path)
    store = StrategyFileStore(settings.strategies_dir)

    scheduler = build_background_scheduler(
        factory, settings, store, lambda: FakeStockClient(), config_dir=config_dir
    )
    assert isinstance(scheduler, BackgroundScheduler)
    assert scheduler.running is False

    jobs = {job.id: job for job in scheduler.get_jobs()}
    assert "daily_indicators" in jobs
    assert "daily_backfill_returns" in jobs
    assert f"strategy:{strategy_id}" in jobs
    assert "intraday_poll:10:00" in jobs
    assert "intraday_poll:14:50" in jobs
    assert all(isinstance(job.trigger, CronTrigger) for job in jobs.values())

    indicator_text = str(jobs["daily_indicators"].trigger)
    assert "hour='15'" in indicator_text and "minute='45'" in indicator_text
    backfill_text = str(jobs["daily_backfill_returns"].trigger)
    assert "hour='16'" in backfill_text and "minute='0'" in backfill_text
    poll_text = str(jobs["intraday_poll:10:00"].trigger)
    assert "hour='10'" in poll_text and "minute='0'" in poll_text

    assert factory.created and all(conn.closed for conn in factory.created)


def test_strategy_job_uses_new_connection_and_closes(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    strategy_id = seed_strategies(settings)
    config_dir = write_alerts_config(tmp_path, ["10:00"])
    factory = ConnectionFactory(settings.db_path)
    store = StrategyFileStore(settings.strategies_dir)
    created_clients = []

    def client_factory():
        client = FakeStockClient()
        created_clients.append(client)
        return client

    scheduler = build_background_scheduler(
        factory, settings, store, client_factory, config_dir=config_dir
    )
    assert len(factory.created) == 1
    registration_conn = factory.created[0]

    calls = []

    def fake_run_strategy(conn, store_arg, client, sid, trade_date, trigger="scheduled"):
        calls.append((conn, store_arg, client, sid, trade_date, trigger))
        return {"ok": True}

    monkeypatch.setattr(jobs_scheduler, "run_strategy", fake_run_strategy)
    job = {job.id: job for job in scheduler.get_jobs()}[f"strategy:{strategy_id}"]
    job.func()

    assert len(calls) == 1
    conn, store_arg, client, sid, trade_date, trigger = calls[0]
    assert conn is not registration_conn
    assert conn.closed is True
    assert store_arg is store
    assert client is created_clients[0]
    assert client.closed is True
    assert sid == strategy_id
    assert trade_date == date.today()
    assert trigger == "scheduled"


def test_intraday_poll_writes_snapshot_and_state(tmp_path):
    settings = make_settings(tmp_path)
    init_db(settings.db_path).close()
    factory = ConnectionFactory(settings.db_path)
    stock_client = FakeStockClient()

    result = intraday_poll(
        factory,
        settings,
        client_factory=lambda settings_arg: stock_client,
        now=POLL_TIME,
    )
    assert result["total"] == 2
    assert result["up_count"] == 1
    assert result["up_ratio"] == pytest.approx(0.5)
    assert stock_client.closed is True
    assert factory.created and all(conn.closed for conn in factory.created)

    conn = init_db(settings.db_path)
    try:
        snapshots = conn.execute(
            "SELECT thscode, change_pct FROM snapshots WHERE poll_time = ? ORDER BY thscode",
            [POLL_TIME],
        ).fetchall()
        assert snapshots == [("600001.SH", 2.0), ("600002.SH", -1.0)]
        rows = conn.execute(
            "SELECT trade_date, poll_time, state_json FROM intraday_state"
        ).fetchall()
        assert len(rows) == 1
        trade_date, poll_time, state_json = rows[0]
        assert trade_date == date(2026, 12, 16)
        assert poll_time == POLL_TIME
        state = json.loads(state_json)
        assert state["poll_time"] == "2026-12-16T10:00:00"
        assert state["total"] == 2
        assert state["up_count"] == 1
        assert state["down_count"] == 1
        assert state["up_ratio"] == pytest.approx(0.5)
        assert state["snapshot_count"] == 2
    finally:
        conn.close()


def test_intraday_poll_job_registered_and_runs(tmp_path):
    settings = make_settings(tmp_path)
    init_db(settings.db_path).close()
    config_dir = write_alerts_config(tmp_path, ["10:00"])
    factory = ConnectionFactory(settings.db_path)
    store = StrategyFileStore(settings.strategies_dir)
    client = FakeStockClient()
    scheduler = build_background_scheduler(
        factory,
        settings,
        store,
        lambda: client,
        config_dir=config_dir,
        stock_client_factory=lambda settings_arg: client,
    )
    job = {j.id: j for j in scheduler.get_jobs()}["intraday_poll:10:00"]
    job.func()
    assert client.calls and client.calls[0][0] == "/api/a-share/prices/snapshot"
    assert all(conn.closed for conn in factory.created)
    conn = init_db(settings.db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM intraday_state").fetchone()[0] == 1
    finally:
        conn.close()


def test_app_lifespan_does_not_start_scheduler_by_default(tmp_path):
    settings = make_settings(tmp_path)
    app = create_app(
        db_path=settings.db_path,
        strategies_dir=settings.strategies_dir,
        frontend_dist=tmp_path / "no-dist",
    )
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert getattr(app.state, "scheduler", None) is None


def test_app_lifespan_starts_and_shuts_down_injected_scheduler(tmp_path):
    settings = make_settings(tmp_path)

    class FakeLifecycleScheduler:
        def __init__(self):
            self.started = 0
            self.shutdowns = 0

        def start(self):
            self.started += 1

        def shutdown(self, wait=False):
            self.shutdowns += 1

    fake = FakeLifecycleScheduler()
    app = create_app(
        db_path=settings.db_path,
        strategies_dir=settings.strategies_dir,
        llm_client_factory=lambda: FakeStockClient(),
        frontend_dist=tmp_path / "no-dist",
        start_scheduler=True,
        scheduler=fake,
    )
    with TestClient(app) as client:
        assert fake.started == 1
        assert app.state.scheduler is fake
        assert client.get("/api/health").status_code == 200
    assert fake.shutdowns == 1


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1", True), ("true", True), ("YES", True), ("0", False), ("", False)],
)
def test_scheduler_enabled_flag_from_env(monkeypatch, value, expected):
    from market_monitor.api.app import _scheduler_enabled_from_env

    monkeypatch.setenv("MARKET_MONITOR_ENABLE_SCHEDULER", value)
    assert _scheduler_enabled_from_env() is expected


def test_scheduler_enabled_flag_defaults_false(monkeypatch):
    from market_monitor.api.app import _scheduler_enabled_from_env

    monkeypatch.delenv("MARKET_MONITOR_ENABLE_SCHEDULER", raising=False)
    assert _scheduler_enabled_from_env() is False


def test_create_app_start_scheduler_builds_without_llm_config(tmp_path, monkeypatch):
    config_dir = tmp_path / "empty-config"
    config_dir.mkdir()
    monkeypatch.setenv("MARKET_MONITOR_CONFIG_DIR", str(config_dir))
    for name in (
        "HITHINK_FINANCE_API_KEY",
        "LLM_API_BASE",
        "LLM_API_KEY",
        "LLM_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)

    app = create_app(
        db_path=tmp_path / "market.duckdb",
        strategies_dir=tmp_path / "strategies",
        frontend_dist=tmp_path / "no-dist",
        start_scheduler=True,
    )
    with TestClient(app) as client:
        scheduler = app.state.scheduler
        assert isinstance(scheduler, BackgroundScheduler)
        assert scheduler.running is True
        assert client.get("/api/health").status_code == 200
        job_ids = {job.id for job in scheduler.get_jobs()}
        assert "daily_indicators" in job_ids
        assert "daily_backfill_returns" in job_ids
        assert not any(job_id.startswith("strategy:") for job_id in job_ids)
    assert scheduler.running is False
