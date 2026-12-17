from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from market_monitor.api.deps import (
    ApiContext,
    resolve_db_path,
    resolve_strategies_dir,
)
from market_monitor.api.routes_data import router as data_router
from market_monitor.api.routes_strategies import router as strategies_router
from market_monitor.config import ConfigError, Settings, load_settings
from market_monitor.store.schema import init_db
from market_monitor.strategies.store import StrategyFileStore


def _default_frontend_dist() -> Path:
    return Path(__file__).resolve().parents[3] / "frontend" / "dist"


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
                active_settings = settings
                if active_settings is None:
                    try:
                        active_settings = load_settings()
                    except ConfigError as exc:
                        raise RuntimeError(f"无法加载配置以启动调度器: {exc}") from exc

                def conn_factory():
                    return init_db(resolved_db)

                store = StrategyFileStore(resolved_strategies)
                factory = llm_client_factory
                if factory is None:
                    def default_llm_factory():
                        from market_monitor.llm.client import OpenAiCompatClient

                        return OpenAiCompatClient(active_settings)

                    factory = default_llm_factory
                from market_monitor.jobs.scheduler import build_background_scheduler

                active_scheduler = build_background_scheduler(
                    conn_factory, active_settings, store, factory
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
    application.include_router(strategies_router)

    if resolved_dist.is_dir():
        application.mount(
            "/",
            StaticFiles(directory=str(resolved_dist), html=True),
            name="frontend",
        )
    return application


app = create_app()
