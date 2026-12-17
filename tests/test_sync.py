from market_monitor.datasource.client import ApiError
from market_monitor.datasource.sync import SyncContext, run_job
from market_monitor.store.schema import init_db


def test_run_job_records_success_and_failure(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    ctx = SyncContext(conn=conn, client=None, settings=None)

    assert run_job(ctx, "ok_job", "2026-12-16", lambda _: None) is True

    def boom(_):
        raise ApiError(2001, "未认证", "req-1", "/api/x")

    assert run_job(ctx, "bad_job", "2026-12-16", boom) is False

    ok_row = conn.execute(
        "SELECT status, trade_date FROM job_runs WHERE job_name = 'ok_job'"
    ).fetchone()
    bad_row = conn.execute(
        "SELECT status, error, request_id FROM job_runs WHERE job_name = 'bad_job'"
    ).fetchone()
    assert ok_row == ("success", "2026-12-16")
    assert bad_row[0] == "failed"
    assert "2001" in bad_row[1]
    assert bad_row[2] == "req-1"
    conn.close()


def test_run_job_records_unexpected_failure(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    ctx = SyncContext(conn=conn, client=None, settings=None)

    def boom(_):
        raise RuntimeError("boom")

    assert run_job(ctx, "crash_job", "2026-12-16", boom) is False

    row = conn.execute(
        "SELECT status, error, request_id FROM job_runs WHERE job_name = 'crash_job'"
    ).fetchone()
    assert row[0] == "failed"
    assert "RuntimeError" in row[1]
    assert row[2] is None
    conn.close()
