from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from market_monitor.api.deps import (
    ApiContext,
    get_api_context,
    resolve_effective_settings,
)
from market_monitor.runtime_config import load_runtime_config, save_runtime_config

router = APIRouter(prefix="/api/settings", tags=["settings"])

LLM_PROVIDERS: list[dict[str, Any]] = [
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "models": ["deepseek-chat", "deepseek-reasoner"],
    },
    {
        "id": "dashscope",
        "name": "通义千问",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "models": ["qwen-plus", "qwen-max", "qwen-turbo"],
    },
    {
        "id": "zhipu",
        "name": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "models": ["glm-4-plus", "glm-4-air", "glm-4-flash"],
    },
    {
        "id": "moonshot",
        "name": "Kimi",
        "base_url": "https://api.moonshot.cn/v1",
        "models": [
            "moonshot-v1-8k",
            "moonshot-v1-32k",
            "moonshot-v1-128k",
        ],
    },
    {
        "id": "siliconflow",
        "name": "硅基流动",
        "base_url": "https://api.siliconflow.cn/v1",
        "models": ["deepseek-ai/DeepSeek-V3", "Qwen/Qwen2.5-72B-Instruct"],
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "models": ["gpt-4o", "gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini"],
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "models": [],
    },
    {
        "id": "ollama",
        "name": "Ollama 本地",
        "base_url": "http://127.0.0.1:11434/v1",
        "models": ["qwen2.5:7b", "llama3.1:8b", "deepseek-r1:8b"],
    },
    {
        "id": "custom",
        "name": "自定义",
        "base_url": "",
        "models": [],
    },
]

_PROVIDERS_BY_ID = {item["id"]: item for item in LLM_PROVIDERS}
_ALLOWED_PROVIDERS = set(_PROVIDERS_BY_ID) | {""}


class SettingsUpdate(BaseModel):
    hithink: dict[str, Any] | None = None
    llm: dict[str, Any] | None = None


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _validate_base_url(value: str, field: str) -> str:
    if value and not (value.startswith("http://") or value.startswith("https://")):
        raise HTTPException(
            status_code=400, detail=f"{field} 必须以 http:// 或 https:// 开头"
        )
    return value


def _parse_timeout(value: Any) -> float:
    if isinstance(value, bool) or value is None:
        raise HTTPException(status_code=400, detail="timeout_seconds 必须为 1-600 之间的数字")
    try:
        timeout = float(value)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=400, detail="timeout_seconds 必须为 1-600 之间的数字"
        ) from exc
    if not (1 <= timeout <= 600):
        raise HTTPException(status_code=400, detail="timeout_seconds 必须为 1-600 之间的数字")
    return int(timeout) if timeout.is_integer() else timeout


def _parse_max_retries(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        raise HTTPException(status_code=400, detail="max_retries 必须为 0-10 之间的整数")
    try:
        if isinstance(value, float):
            if not value.is_integer():
                raise ValueError("not integer")
            retries = int(value)
        elif isinstance(value, int):
            retries = value
        else:
            retries = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=400, detail="max_retries 必须为 0-10 之间的整数"
        ) from exc
    if not (0 <= retries <= 10):
        raise HTTPException(status_code=400, detail="max_retries 必须为 0-10 之间的整数")
    return retries


def _runtime_section(runtime: Mapping[str, Any], name: str) -> dict[str, Any]:
    section = runtime.get(name)
    if isinstance(section, Mapping):
        return copy.deepcopy(dict(section))
    return {}


def _settings_payload(context: ApiContext) -> dict[str, Any]:
    effective = resolve_effective_settings(context)
    runtime = load_runtime_config(context.db_path)
    runtime_hithink = _runtime_section(runtime, "hithink")
    runtime_llm = _runtime_section(runtime, "llm")

    def key_source(runtime_key: str, effective_key: str) -> str:
        if runtime_key:
            return "page"
        if effective_key:
            return "env"
        return "none"

    return {
        "hithink": {
            "api_base_url": effective.api_base_url,
            "api_key_set": bool(effective.api_key),
            "api_key_source": key_source(
                _clean_text(runtime_hithink.get("api_key")), effective.api_key
            ),
        },
        "llm": {
            "provider": effective.llm_provider,
            "base_url": effective.llm_base_url,
            "model": effective.llm_model,
            "api_key_set": bool(effective.llm_api_key),
            "api_key_source": key_source(
                _clean_text(runtime_llm.get("api_key")), effective.llm_api_key
            ),
            "timeout_seconds": effective.llm_timeout_seconds,
            "max_retries": effective.llm_max_retries,
        },
        "providers": LLM_PROVIDERS,
    }


@router.get("")
def get_settings(context: ApiContext = Depends(get_api_context)) -> dict[str, Any]:
    return _settings_payload(context)


@router.put("")
def update_settings(
    payload: SettingsUpdate,
    context: ApiContext = Depends(get_api_context),
) -> dict[str, Any]:
    runtime = load_runtime_config(context.db_path)
    merged: dict[str, Any] = copy.deepcopy(dict(runtime))

    if payload.hithink is not None:
        hithink = _runtime_section(merged, "hithink")
        if "api_base_url" in payload.hithink and payload.hithink.get("api_base_url") is not None:
            base_url = _clean_text(payload.hithink.get("api_base_url"))
            if base_url:
                hithink["api_base_url"] = _validate_base_url(
                    base_url, "hithink.api_base_url"
                )
        if "api_key" in payload.hithink:
            api_key = _clean_text(payload.hithink.get("api_key"))
            if api_key:
                hithink["api_key"] = api_key
        merged["hithink"] = hithink

    if payload.llm is not None:
        llm_req = payload.llm
        llm = _runtime_section(merged, "llm")
        provider_supplied = "provider" in llm_req and llm_req.get("provider") is not None
        if provider_supplied:
            provider = _clean_text(llm_req.get("provider"))
            if provider not in _ALLOWED_PROVIDERS:
                raise HTTPException(status_code=400, detail=f"不支持的大模型厂商: {provider}")
            llm["provider"] = provider
        else:
            provider = _clean_text(llm.get("provider"))

        default_base_url = str(
            _PROVIDERS_BY_ID.get(provider, {}).get("base_url") or ""
        )
        if "base_url" in llm_req and llm_req.get("base_url") is not None:
            base_url = _clean_text(llm_req.get("base_url"))
            if base_url:
                llm["base_url"] = _validate_base_url(base_url, "llm.base_url")
            elif default_base_url:
                llm["base_url"] = default_base_url
            else:
                llm["base_url"] = ""
        elif provider_supplied and not _clean_text(llm.get("base_url")) and default_base_url:
            llm["base_url"] = default_base_url

        if "api_key" in llm_req:
            api_key = _clean_text(llm_req.get("api_key"))
            if api_key:
                llm["api_key"] = api_key
        if "model" in llm_req and llm_req.get("model") is not None:
            model = _clean_text(llm_req.get("model"))
            if model:
                llm["model"] = model
        if "timeout_seconds" in llm_req and llm_req.get("timeout_seconds") not in (None, ""):
            llm["timeout_seconds"] = _parse_timeout(llm_req.get("timeout_seconds"))
        if "max_retries" in llm_req and llm_req.get("max_retries") not in (None, ""):
            llm["max_retries"] = _parse_max_retries(llm_req.get("max_retries"))
        merged["llm"] = llm

    save_runtime_config(context.db_path, merged)
    return _settings_payload(context)
