import httpx
import pytest

from market_monitor.config import Settings
from market_monitor.datasource.client import ApiError, HithinkClient


def make_settings(**overrides):
    values = dict(
        api_base_url="https://example.test",
        api_key="test-key",
        api_key_env="TEST_API_KEY",
        db_path=None,
        strategies_dir=None,
        timezone="Asia/Shanghai",
        request_timeout_seconds=5.0,
        request_interval_seconds=0.0,
        max_retries=2,
    )
    values.update(overrides)
    return Settings(**values)


def make_client(handler, **overrides):
    http_client = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url="https://example.test",
        headers={"X-api-key": "test-key"},
    )
    return HithinkClient(make_settings(**overrides), http_client=http_client, sleep=lambda _: None)


def test_get_success_returns_data():
    calls = []

    def handler(request):
        calls.append(request)
        assert request.headers["X-api-key"] == "test-key"
        return httpx.Response(200, json={"code": 0, "message": "ok", "request_id": "r1", "data": {"item": [1]}})

    client = make_client(handler)
    assert client.get("/api/x", params={"a": 1}) == {"item": [1]}
    assert len(calls) == 1


def test_auth_error_not_retried():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"code": 2001, "message": "未认证", "request_id": "r2", "data": None})

    client = make_client(handler)
    with pytest.raises(ApiError) as exc:
        client.get("/api/x")
    assert exc.value.code == 2001
    assert exc.value.request_id == "r2"
    assert len(calls) == 1


def test_server_error_retries_then_succeeds():
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(200, json={"code": 5001, "message": "busy", "request_id": "r3", "data": None})
        return httpx.Response(200, json={"code": 0, "message": "ok", "request_id": "r4", "data": {"value": 1}})

    client = make_client(handler, max_retries=2)
    assert client.get("/api/x") == {"value": 1}
    assert len(calls) == 2


def test_rate_limit_exhausts_retries():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"code": 4001, "message": "limit", "request_id": "r5", "data": None})

    client = make_client(handler, max_retries=2)
    with pytest.raises(ApiError) as exc:
        client.get("/api/x")
    assert exc.value.code == 4001
    assert len(calls) == 3
