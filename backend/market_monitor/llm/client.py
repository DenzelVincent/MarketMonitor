from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Callable

import httpx

from market_monitor.config import Settings


class LlmError(RuntimeError):
    pass


@dataclass
class ToolCall:
    id: str
    name: str
    arguments_json: str


@dataclass
class LlmResponse:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model: str = ""


class OpenAiCompatClient:
    def __init__(
        self,
        settings: Settings,
        http_client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not settings.llm_base_url or not settings.llm_model:
            raise LlmError("LLM 未配置")
        self.settings = settings
        self._sleep = sleep
        self._owns_http = http_client is None
        self._http = http_client or httpx.Client(timeout=settings.llm_timeout_seconds)

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> LlmResponse:
        url = f"{self.settings.llm_base_url.rstrip('/')}/chat/completions"
        body: dict[str, object] = {
            "model": self.settings.llm_model,
            "messages": messages,
            "temperature": 0,
        }
        if tools is not None:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        headers = {"Authorization": f"Bearer {self.settings.llm_api_key}"}
        attempts = max(0, int(self.settings.llm_max_retries)) + 1
        for attempt in range(attempts):
            try:
                resp = self._http.post(url, json=body, headers=headers)
            except httpx.RequestError as exc:
                if attempt < attempts - 1:
                    self._sleep(2 ** attempt)
                    continue
                raise LlmError(f"LLM 请求失败: {exc}") from exc
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt < attempts - 1:
                    self._sleep(2 ** attempt)
                    continue
                raise LlmError(f"LLM 请求失败: HTTP {resp.status_code}")
            if resp.status_code >= 400:
                raise LlmError(f"LLM 请求失败: HTTP {resp.status_code}")
            try:
                data = resp.json()
            except ValueError as exc:
                raise LlmError("LLM 响应不是合法 JSON") from exc
            return self._parse(data)
        raise LlmError("LLM 请求失败")

    def _parse(self, data: object) -> LlmResponse:
        if not isinstance(data, dict):
            raise LlmError("LLM 响应格式错误")
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LlmError("LLM 响应缺少 choices")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if not isinstance(message, dict):
            raise LlmError("LLM 响应缺少 message")
        content = message.get("content") or ""
        tool_calls: list[ToolCall] = []
        for raw in message.get("tool_calls") or []:
            if not isinstance(raw, dict):
                continue
            function = raw.get("function") or {}
            arguments = function.get("arguments", "")
            if not isinstance(arguments, str):
                arguments = json.dumps(arguments, ensure_ascii=False)
            tool_calls.append(
                ToolCall(
                    id=str(raw.get("id") or ""),
                    name=str(function.get("name") or ""),
                    arguments_json=arguments,
                )
            )
        usage = data.get("usage") or {}
        return LlmResponse(
            content=str(content),
            tool_calls=tool_calls,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            model=str(data.get("model") or self.settings.llm_model),
        )

    def close(self) -> None:
        if self._owns_http:
            self._http.close()
