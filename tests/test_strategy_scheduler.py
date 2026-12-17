import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from apscheduler.triggers.cron import CronTrigger

from market_monitor.store.schema import init_db
from market_monitor.strategies import scheduler as scheduler_module
from market_monitor.strategies.scheduler import (
    list_confirmed_strategies,
    parse_schedule_time,
    register_strategy_jobs,
)
from market_monitor.strategies.service import confirm_strategy, create_strategy
from market_monitor.strategies.store import StrategyFileStore

REPO_ROOT = Path(__file__).resolve().parents[1]


class FakeScheduler:
    def __init__(self):
        self.jobs = {}
        self.added = []
        self.removed = []

    def add_job(self, func, trigger=None, id=None, **kwargs):
        self.jobs[id] = {"func": func, "trigger": trigger, "kwargs": kwargs}
        self.added.append(id)

    def get_job(self, job_id):
        return self.jobs.get(job_id)

    def remove_job(self, job_id):
        self.removed.append(job_id)
        self.jobs.pop(job_id, None)


@pytest.fixture
def env(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    store = StrategyFileStore(tmp_path / "strategies")
    yield conn, store
    conn.close()


def make_confirmed(conn, store, name="策略A", schedule=None):
    record = create_strategy(conn, store, name)
    confirm_strategy(conn, store, record["strategy_id"], {"goal": name}, schedule=schedule)
    return record["strategy_id"]


def test_parse_schedule_time_valid_and_default():
    assert parse_schedule_time({"cron": "15:45"}) == (15, 45)
    assert parse_schedule_time({"cron": "09:05"}) == (9, 5)
    assert parse_schedule_time({"cron": "7:30"}) == (7, 30)
    assert parse_schedule_time({}) == (15, 45)
    assert parse_schedule_time({"cron": None}) == (15, 45)


@pytest.mark.parametrize("value", ["25:00", "12:60", "abc", "1545", "12:5", "12:30:00", "", -1])
def test_parse_schedule_time_invalid(value):
    with pytest.raises(ValueError):
        parse_schedule_time({"cron": value})


def test_list_confirmed_strategies_filters_and_parses(env):
    conn, store = env
    confirmed_id = make_confirmed(conn, store, schedule={"cron": "14:50", "intraday_monitor": True})
    draft = create_strategy(conn, store, "草稿策略")
    rows = list_confirmed_strategies(conn)
    assert [row["strategy_id"] for row in rows] == [confirmed_id]
    assert rows[0]["status"] == "confirmed"
    assert rows[0]["schedule"] == {"cron": "14:50", "intraday_monitor": True}
    assert draft["strategy_id"] not in [row["strategy_id"] for row in rows]


def test_register_strategy_jobs_registers_confirmed_and_skips_draft(env):
    conn, store = env
    confirmed_id = make_confirmed(conn, store, schedule={"cron": "15:45"})
    create_strategy(conn, store, "草稿策略")
    fake_scheduler = FakeScheduler()
    invoked = []
    factory_calls = []

    def factory():
        factory_calls.append(1)
        return "fake-client"

    def job_func(strategy_id):
        invoked.append(strategy_id)

    register_strategy_jobs(fake_scheduler, conn, store, factory, job_func=job_func)
    job_id = f"strategy:{confirmed_id}"
    assert list(fake_scheduler.jobs.keys()) == [job_id]
    assert fake_scheduler.jobs[job_id]["trigger"].__class__ is CronTrigger
    trigger_repr = str(fake_scheduler.jobs[job_id]["trigger"])
    assert "15" in trigger_repr and "45" in trigger_repr
    fake_scheduler.jobs[job_id]["func"]()
    assert invoked == [confirmed_id]
    assert factory_calls == []


def test_register_strategy_jobs_default_job_calls_run_strategy(env, monkeypatch):
    conn, store = env
    strategy_id = make_confirmed(conn, store, schedule={"cron": "15:45"})
    fake_scheduler = FakeScheduler()
    calls = []

    def fake_run_strategy(conn_arg, store_arg, llm_client, sid, trade_date, trigger="scheduled"):
        calls.append((conn_arg, store_arg, llm_client, sid, trade_date, trigger))
        return {"ok": True}

    monkeypatch.setattr(scheduler_module, "run_strategy", fake_run_strategy)
    register_strategy_jobs(fake_scheduler, conn, store, lambda: "fake-client")
    job = fake_scheduler.jobs[f"strategy:{strategy_id}"]
    assert isinstance(job["trigger"], CronTrigger)
    job["func"]()
    assert len(calls) == 1
    conn_arg, store_arg, client, sid, trade_date, trigger = calls[0]
    assert conn_arg is conn
    assert store_arg is store
    assert client == "fake-client"
    assert sid == strategy_id
    assert trade_date == date.today()
    assert trigger == "scheduled"


def test_register_strategy_jobs_is_idempotent(env):
    conn, store = env
    strategy_id = make_confirmed(conn, store, schedule={"cron": "15:45"})
    fake_scheduler = FakeScheduler()
    register_strategy_jobs(fake_scheduler, conn, store, lambda: None, job_func=lambda sid: None)
    register_strategy_jobs(fake_scheduler, conn, store, lambda: None, job_func=lambda sid: None)
    job_id = f"strategy:{strategy_id}"
    assert len(fake_scheduler.jobs) == 1
    assert fake_scheduler.added == [job_id, job_id]
    assert fake_scheduler.removed == [job_id]


def test_register_strategy_jobs_rejects_invalid_cron(env):
    conn, store = env
    strategy_id = make_confirmed(conn, store, schedule={"cron": "15:45"})
    conn.execute(
        "UPDATE strategies SET schedule_json = ? WHERE strategy_id = ?",
        ['{"cron": "bad"}', strategy_id],
    )
    fake_scheduler = FakeScheduler()
    with pytest.raises(ValueError):
        register_strategy_jobs(fake_scheduler, conn, store, lambda: None, job_func=lambda sid: None)
    assert fake_scheduler.jobs == {}
    assert strategy_id


def test_register_strategy_jobs_closes_client(env, monkeypatch):
    conn, store = env
    strategy_id = make_confirmed(conn, store, schedule={"cron": "15:45"})
    fake_scheduler = FakeScheduler()
    closed = []

    class Client:
        def close(self):
            closed.append(True)

    monkeypatch.setattr(scheduler_module, "run_strategy", lambda *a, **k: {"ok": True})
    register_strategy_jobs(fake_scheduler, conn, store, Client)
    fake_scheduler.jobs[f"strategy:{strategy_id}"]["func"]()
    assert closed == [True]


def script_env():
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def test_script_help_runs():
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "run_strategy.py"), "--help"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=script_env(),
    )
    assert result.returncode == 0
    assert "--strategy-id" in result.stdout
    assert "--date" in result.stdout


def test_script_invalid_date_returns_2():
    result = subprocess.run(
        [
            sys.executable, str(REPO_ROOT / "scripts" / "run_strategy.py"),
            "--strategy-id", "stg_missing", "--date", "not-a-date",
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=script_env(),
    )
    assert result.returncode == 2
