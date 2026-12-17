from __future__ import annotations

import logging
import time
from typing import Any, Callable

import httpx

from market_monitor.config import ConfigError, Settings

logger = logging.getLogger(__name__)


class ApiError(RuntimeError):
    def __init__(self, code: int, message: str, request_id: str | None = None, path: str = ""):
        super().__init__(f"api error code={code} message={message} path={path}")
        self.code = code
        self.message = message
        self.request_id = request_id
        self.path = path


def is_retryable_code(code: int) -> bool:
    return code == 4001 or 5000 <= code <= 5999


class HithinkClient:
    def __init__(
        self,
        settings: Settings,
        http_client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._settings = settings
        self._sleep = sleep
        self._last_request_at = 0.0
        self._http = http_client or httpx.Client(
            base_url=settings.api_base_url,
            timeout=settings.request_timeout_seconds,
            headers={"X-api-key": settings.api_key},
        )

    def close(self) -> None:
        self._http.close()

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        if not self._settings.api_key:
            raise ConfigError("missing API key")
        attempt = 0
        while True:
            self._throttle()
            try:
                response = self._http.get(path, params=params)
                response.raise_for_status()
                payload = response.json()
            except httpx.HTTPError as exc:
                if attempt < self._settings.max_retries:
                    attempt += 1
                    self._sleep(min(2 ** attempt * 0.5, 8.0))
                    continue
                raise RuntimeError(f"request failed path={path}: {exc}") from exc

            code = payload.get("code")
            if code == 0:
                return payload.get("data")

            err = ApiError(
                code=int(code) if code is not None else -1,
                message=str(payload.get("message", "")),
                request_id=payload.get("request_id"),
                path=path,
            )
            logger.warning("api error path=%s code=%s request_id=%s", path, err.code, err.request_id)
            if is_retryable_code(err.code) and attempt < self._settings.max_retries:
                attempt += 1
                self._sleep(min(2 ** attempt * 0.5, 8.0))
                continue
            raise err

    def _throttle(self) -> None:
        now = time.monotonic()
        wait = self._settings.request_interval_seconds - (now - self._last_request_at)
        if wait > 0:
            self._sleep(wait)
        self._last_request_at = time.monotonic()
