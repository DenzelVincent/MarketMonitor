from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from market_monitor.api.app import create_app

ENV_NAMES = (
    "HITHINK_FINANCE_API_KEY",
    "LLM_API_BASE",
    "LLM_API_KEY",
    "LLM_MODEL",
    "LLM_TIMEOUT_SECONDS",
    "LLM_MAX_RETRIES",
    "LLM_PROVIDER",
    "MARKET_MONITOR_API_BASE_URL",
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    empty_config = tmp_path / "empty-config"
    empty_config.mkdir()
    monkeypatch.setenv("MARKET_MONITOR_CONFIG_DIR", str(empty_config))
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    db_path = tmp_path / "market.duckdb"
    strategies_dir = tmp_path / "strategies"
    app = create_app(
        db_path=db_path,
        strategies_dir=strategies_dir,
        frontend_dist=tmp_path / "no-dist",
    )
    with TestClient(app) as test_client:
        test_client.db_path = db_path
        yield test_client


def runtime_file(client) -> Path:
    return client.db_path.parent / "runtime_config.yaml"


def test_get_settings_masked_and_providers_present(client):
    response = client.get("/api/settings")
    assert response.status_code == 200
    assert "sk-" not in response.text
    data = response.json()
    assert "api_key" not in data["hithink"]
    assert "api_key" not in data["llm"]
    assert data["hithink"]["api_key_set"] is False
    assert data["hithink"]["api_key_source"] == "none"
    assert data["hithink"]["api_base_url"].startswith("http")
    assert data["llm"]["provider"] == ""
    assert data["llm"]["base_url"] == ""
    assert data["llm"]["model"] == ""
    assert data["llm"]["api_key_set"] is False
    assert data["llm"]["api_key_source"] == "none"
    assert data["llm"]["timeout_seconds"] == 60.0
    assert data["llm"]["max_retries"] == 2
    provider_ids = {item["id"] for item in data["providers"]}
    assert {
        "deepseek",
        "dashscope",
        "zhipu",
        "moonshot",
        "siliconflow",
        "openai",
        "openrouter",
        "ollama",
        "custom",
    } <= provider_ids
    deepseek = next(item for item in data["providers"] if item["id"] == "deepseek")
    assert deepseek["name"] == "DeepSeek"
    assert deepseek["base_url"] == "https://api.deepseek.com/v1"
    assert "deepseek-chat" in deepseek["models"]


def test_put_settings_updates_hithink_and_llm_and_masks_keys(client):
    payload = {
        "hithink": {
            "api_base_url": "https://fuyao.example.test",
            "api_key": "sk-hithink-secret",
        },
        "llm": {
            "provider": "deepseek",
            "base_url": "",
            "api_key": "sk-llm-secret",
            "model": "deepseek-chat",
            "timeout_seconds": 45,
            "max_retries": 3,
        },
    }
    response = client.put("/api/settings", json=payload)
    assert response.status_code == 200, response.text
    assert "sk-hithink-secret" not in response.text
    assert "sk-llm-secret" not in response.text
    data = response.json()
    assert data["hithink"]["api_base_url"] == "https://fuyao.example.test"
    assert data["hithink"]["api_key_set"] is True
    assert data["hithink"]["api_key_source"] == "page"
    assert data["llm"]["provider"] == "deepseek"
    assert data["llm"]["base_url"] == "https://api.deepseek.com/v1"
    assert data["llm"]["model"] == "deepseek-chat"
    assert data["llm"]["api_key_set"] is True
    assert data["llm"]["api_key_source"] == "page"
    assert data["llm"]["timeout_seconds"] == 45
    assert data["llm"]["max_retries"] == 3

    path = runtime_file(client)
    assert path.exists()
    stored = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert stored["hithink"]["api_base_url"] == "https://fuyao.example.test"
    assert stored["hithink"]["api_key"] == "sk-hithink-secret"
    assert stored["llm"]["provider"] == "deepseek"
    assert stored["llm"]["base_url"] == "https://api.deepseek.com/v1"
    assert stored["llm"]["api_key"] == "sk-llm-secret"
    assert stored["llm"]["model"] == "deepseek-chat"
    assert stored["llm"]["timeout_seconds"] == 45
    assert stored["llm"]["max_retries"] == 3


def test_put_without_api_key_preserves_existing_runtime_key(client):
    first = client.put(
        "/api/settings",
        json={
            "hithink": {
                "api_base_url": "https://fuyao.example.test",
                "api_key": "sk-hithink-secret",
            },
            "llm": {
                "provider": "deepseek",
                "base_url": "https://api.deepseek.com/v1",
                "api_key": "sk-llm-secret",
                "model": "deepseek-chat",
                "timeout_seconds": 60,
                "max_retries": 2,
            },
        },
    )
    assert first.status_code == 200

    second = client.put(
        "/api/settings",
        json={
            "hithink": {"api_base_url": "https://new.example.test", "api_key": ""},
            "llm": {
                "provider": "deepseek",
                "base_url": "https://api.deepseek.com/v1",
                "api_key": None,
                "model": "deepseek-reasoner",
                "timeout_seconds": 30,
                "max_retries": 1,
            },
        },
    )
    assert second.status_code == 200, second.text
    assert "sk-" not in second.text
    data = second.json()
    assert data["hithink"]["api_base_url"] == "https://new.example.test"
    assert data["hithink"]["api_key_set"] is True
    assert data["hithink"]["api_key_source"] == "page"
    assert data["llm"]["api_key_set"] is True
    assert data["llm"]["model"] == "deepseek-reasoner"
    assert data["llm"]["timeout_seconds"] == 30
    assert data["llm"]["max_retries"] == 1

    stored = yaml.safe_load(runtime_file(client).read_text(encoding="utf-8"))
    assert stored["hithink"]["api_key"] == "sk-hithink-secret"
    assert stored["llm"]["api_key"] == "sk-llm-secret"


def test_get_after_save_returns_persisted_fields(client):
    saved = client.put(
        "/api/settings",
        json={
            "llm": {
                "provider": "openai",
                "base_url": "",
                "model": "gpt-4o-mini",
                "timeout_seconds": 20,
                "max_retries": 0,
            }
        },
    )
    assert saved.status_code == 200, saved.text
    fetched = client.get("/api/settings")
    assert fetched.status_code == 200
    data = fetched.json()
    assert data["llm"]["provider"] == "openai"
    assert data["llm"]["base_url"] == "https://api.openai.com/v1"
    assert data["llm"]["model"] == "gpt-4o-mini"
    assert data["llm"]["timeout_seconds"] == 20
    assert data["llm"]["max_retries"] == 0
    # Existing hithink fields remain intact when only llm is updated.
    assert data["hithink"]["api_base_url"].startswith("http")


def test_put_settings_accepts_custom_provider(client):
    response = client.put(
        "/api/settings",
        json={
            "llm": {
                "provider": "custom",
                "base_url": "http://127.0.0.1:9000/v1",
                "model": "my-model",
                "timeout_seconds": 120,
                "max_retries": 5,
            }
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["llm"]["provider"] == "custom"
    assert data["llm"]["base_url"] == "http://127.0.0.1:9000/v1"
    assert data["llm"]["model"] == "my-model"


@pytest.mark.parametrize(
    "payload",
    [
        {"hithink": {"api_base_url": "ftp://bad.example.test"}},
        {"hithink": {"api_base_url": "fuyao.aicubes.cn"}},
        {"llm": {"provider": "unknown-vendor"}},
        {"llm": {"provider": "custom", "base_url": "not-a-url"}},
        {"llm": {"provider": "custom", "timeout_seconds": 0}},
        {"llm": {"provider": "custom", "timeout_seconds": 601}},
        {"llm": {"provider": "custom", "timeout_seconds": "abc"}},
        {"llm": {"provider": "custom", "max_retries": 11}},
        {"llm": {"provider": "custom", "max_retries": -1}},
        {"llm": {"provider": "custom", "max_retries": "abc"}},
    ],
)
def test_put_settings_validation_errors(client, payload):
    response = client.put("/api/settings", json=payload)
    assert response.status_code == 400, response.text
    assert not runtime_file(client).exists()
