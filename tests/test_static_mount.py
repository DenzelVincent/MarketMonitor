from fastapi.testclient import TestClient

from market_monitor.api.app import create_app


def make_app(tmp_path, frontend_dist):
    return create_app(
        db_path=tmp_path / "market.duckdb",
        strategies_dir=tmp_path / "strategies",
        frontend_dist=frontend_dist,
    )


def test_no_dist_keeps_health_and_root_404(tmp_path):
    app = make_app(tmp_path, tmp_path / "missing-dist")
    client = TestClient(app)
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    root = client.get("/")
    assert root.status_code == 404


def test_dist_mounted_after_api_routes(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text(
        "<!doctype html><html><body>MarketMonitor Dashboard</body></html>",
        encoding="utf-8",
    )
    assets = dist / "assets"
    assets.mkdir()
    (assets / "app.js").write_text("console.log('ok');", encoding="utf-8")

    app = make_app(tmp_path, dist)
    client = TestClient(app)

    root = client.get("/")
    assert root.status_code == 200
    assert "MarketMonitor Dashboard" in root.text

    asset = client.get("/assets/app.js")
    assert asset.status_code == 200
    assert "console.log" in asset.text

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    strategies = client.get("/api/strategies")
    assert strategies.status_code == 200
    assert strategies.json() == []
