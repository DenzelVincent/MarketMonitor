from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from market_monitor.api.deps import (
    ApiContext,
    resolve_db_path,
    resolve_effective_settings,
    resolve_strategies_dir,
)
from market_monitor.api.routes_data import router as data_router
from market_monitor.api.routes_settings import router as settings_router
from market_monitor.api.routes_strategies import router as strategies_router
from market_monitor.config import ConfigError, Settings, load_settings
from market_monitor.store.schema import init_db
from market_monitor.strategies.store import StrategyFileStore


def _env_flag(name: str) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return False
    return raw.strip().lower() in {"1", "true", "yes"}


def _scheduler_enabled_from_env() -> bool:
    return _env_flag("MARKET_MONITOR_ENABLE_SCHEDULER")


def _default_frontend_dist() -> Path | None:
    candidates: list[Path] = []
    env_value = os.environ.get("MARKET_MONITOR_FRONTEND_DIST")
    if env_value:
        candidates.append(Path(env_value))
    candidates.append(Path("/app/frontend/dist"))
    candidates.append(Path.cwd() / "frontend" / "dist")
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def _fallback_settings(db_path: Path, strategies_dir: Path) -> Settings:
    return Settings(
        api_base_url=os.environ.get("MARKET_MONITOR_API_BASE_URL", "https://fuyao.aicubes.cn"),
        api_key="",
        api_key_env="HITHINK_FINANCE_API_KEY",
        db_path=db_path,
        strategies_dir=strategies_dir,
        timezone=os.environ.get("TZ") or "Asia/Shanghai",
        request_timeout_seconds=20.0,
        request_interval_seconds=0.2,
        max_retries=3,
        llm_base_url=os.environ.get("LLM_API_BASE", "").strip(),
        llm_api_key=os.environ.get("LLM_API_KEY", "").strip(),
        llm_model=os.environ.get("LLM_MODEL", "").strip(),
    )


def create_app(
    db_path: Path | str | None = None,
    strategies_dir: Path | str | None = None,
    llm_client_factory: Callable[[], Any] | None = None,
    frontend_dist: Path | str | None = None,
    start_scheduler: bool = False,
    settings: Settings | None = None,
    scheduler: Any | None = None,
) -> FastAPI:
    resolved_db = Path(db_path) if db_path is not None else resolve_db_path(settings)
    resolved_strategies = (
        Path(strategies_dir)
        if strategies_dir is not None
        else resolve_strategies_dir(resolved_db, settings)
    )
    resolved_dist = (
        Path(frontend_dist) if frontend_dist is not None else _default_frontend_dist()
    )
    context = ApiContext(
        db_path=resolved_db,
        strategies_dir=resolved_strategies,
        settings=settings,
        llm_client_factory=llm_client_factory,
        frontend_dist=resolved_dist,
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        active_scheduler = scheduler if start_scheduler else None
        started = False
        if start_scheduler:
            if active_scheduler is None:
                active_settings = resolve_effective_settings(context)

                def conn_factory():
                    return init_db(resolved_db)

                store = StrategyFileStore(resolved_strategies)
                factory = llm_client_factory
                if factory is None:
                    def default_llm_factory():
                        from market_monitor.llm.client import OpenAiCompatClient

                        effective = resolve_effective_settings(context)
                        if not (effective.llm_base_url and effective.llm_model):
                            raise RuntimeError("LLM 未配置")
                        return OpenAiCompatClient(effective)

                    factory = default_llm_factory

                def stock_client_factory(_settings):
                    from market_monitor.datasource.client import HithinkClient

                    return HithinkClient(resolve_effective_settings(context))

                from market_monitor.jobs.scheduler import build_background_scheduler

                active_scheduler = build_background_scheduler(
                    conn_factory,
                    active_settings,
                    store,
                    factory,
                    stock_client_factory=stock_client_factory,
                )
            application.state.scheduler = active_scheduler
            active_scheduler.start()
            started = True
        try:
            yield
        finally:
            if started and active_scheduler is not None:
                active_scheduler.shutdown(wait=False)

    application = FastAPI(title="MarketMonitor", version="0.1.0", lifespan=lifespan)
    application.state.api_context = context
    application.state.start_scheduler = start_scheduler

    @application.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    application.include_router(data_router)
    application.include_router(settings_router)
    application.include_router(strategies_router)

    if resolved_dist is not None and resolved_dist.is_dir():
        application.mount(
            "/",
            StaticFiles(directory=str(resolved_dist), html=True),
            name="frontend",
        )
    return application


app = create_app(start_scheduler=_scheduler_enabled_from_env())
