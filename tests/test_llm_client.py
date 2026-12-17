import json

import httpx
import pytest

from market_monitor.config import Settings
from market_monitor.llm.client import LlmError, OpenAiCompatClient, ToolCall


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
        llm_base_url="http://llm.test/v1",
        llm_api_key="llm-secret",
        llm_model="fake-model",
        llm_timeout_seconds=10.0,
        llm_max_retries=2,
    )
    values.update(overrides)
    return Settings(**values)


def make_client(handler, settings=None, sleeps=None):
    settings = settings or make_settings()
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    recorded = sleeps if sleeps is not None else []
    client = OpenAiCompatClient(settings, http_client=http_client, sleep=recorded.append)
    return client, recorded, http_client


def test_chat_plain_text_response_and_request_shape():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={
            "model": "fake-model",
            "choices": [{"message": {"role": "assistant", "content": "你好"}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 5},
        })

    client, sleeps, http_client = make_client(handler)
    messages = [{"role": "user", "content": "hi"}]
    resp = client.chat(messages)
    assert captured["url"] == "http://llm.test/v1/chat/completions"
    assert captured["headers"]["authorization"] == "Bearer llm-secret"
    assert captured["body"] == {
        "model": "fake-model",
        "messages": messages,
        "temperature": 0,
    }
    assert resp.content == "你好"
    assert resp.tool_calls == []
    assert resp.prompt_tokens == 12
    assert resp.completion_tokens == 5
    assert resp.model == "fake-model"
    assert sleeps == []
    client.close()
    assert not http_client.is_closed
    http_client.close()


def test_chat_parses_tool_calls_and_sends_tools():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={
            "model": "fake-model",
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "get_market_state",
                            "arguments": "{\"trade_date\": \"2026-12-16\"}",
                        },
                    }],
                },
            }],
            "usage": {"prompt_tokens": 20, "completion_tokens": 7},
        })

    tools = [{"type": "function", "function": {"name": "get_market_state", "parameters": {}}}]
    client, _, _ = make_client(handler)
    resp = client.chat([{"role": "user", "content": "查市场状态"}], tools=tools)
    assert captured["body"]["tools"] == tools
    assert captured["body"]["tool_choice"] == "auto"
    assert resp.content == ""
    assert resp.tool_calls == [
        ToolCall(id="call_1", name="get_market_state", arguments_json="{\"trade_date\": \"2026-12-16\"}")
    ]
    client.close()


def test_chat_retries_on_500_then_succeeds():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(500, text="server error")
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
        })

    sleeps = []
    client, recorded, _ = make_client(handler, sleeps=sleeps)
    resp = client.chat([{"role": "user", "content": "hi"}])
    assert resp.content == "ok"
    assert calls["n"] == 2
    assert len(sleeps) == 1
    assert sleeps[0] > 0
    assert recorded is sleeps
    client.close()


def test_chat_retries_on_429_and_network_error():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, text="rate limited")
        if calls["n"] == 2:
            raise httpx.ConnectError("boom", request=request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    client, sleeps, _ = make_client(handler)
    resp = client.chat([{"role": "user", "content": "hi"}])
    assert resp.content == "ok"
    assert calls["n"] == 3
    assert len(sleeps) == 2
    assert sleeps[1] >= sleeps[0]
    client.close()


def test_chat_exhausts_retries_and_raises():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503, text="unavailable")

    client, sleeps, _ = make_client(handler)
    with pytest.raises(LlmError):
        client.chat([{"role": "user", "content": "hi"}])
    assert calls["n"] == 3
    assert len(sleeps) == 2
    client.close()


def test_chat_400_does_not_retry():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(400, text="bad request")

    client, sleeps, _ = make_client(handler)
    with pytest.raises(LlmError):
        client.chat([{"role": "user", "content": "hi"}])
    assert calls["n"] == 1
    assert sleeps == []
    client.close()


def test_chat_non_json_does_not_retry():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, text="not json")

    client, sleeps, _ = make_client(handler)
    with pytest.raises(LlmError):
        client.chat([{"role": "user", "content": "hi"}])
    assert calls["n"] == 1
    assert sleeps == []
    client.close()


def test_chat_missing_choices_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"model": "fake-model"})

    client, _, _ = make_client(handler)
    with pytest.raises(LlmError):
        client.chat([{"role": "user", "content": "hi"}])
    client.close()


def test_missing_config_raises_llm_error():
    with pytest.raises(LlmError, match="LLM 未配置"):
        OpenAiCompatClient(make_settings(llm_base_url=""))
    with pytest.raises(LlmError, match="LLM 未配置"):
        OpenAiCompatClient(make_settings(llm_model=""))


def test_close_does_not_close_injected_client():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    client, _, http_client = make_client(handler)
    client.close()
    assert not http_client.is_closed
    http_client.close()


def test_close_own_http_client():
    client = OpenAiCompatClient(make_settings())
    client.close()
    assert client._http.is_closed
