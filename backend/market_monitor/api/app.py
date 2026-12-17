from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI

from market_monitor.api.deps import (
    ApiContext,
    resolve_db_path,
    resolve_strategies_dir,
)
from market_monitor.api.routes_data import router as data_router
from market_monitor.api.routes_strategies import router as strategies_router
from market_monitor.config import Settings


def create_app(
    db_path: Path | str | None = None,
    strategies_dir: Path | str | None = None,
    llm_client_factory: Callable[[], Any] | None = None,
    frontend_dist: Path | str | None = None,
    start_scheduler: bool = False,
    settings: Settings | None = None,
) -> FastAPI:
    resolved_db = Path(db_path) if db_path is not None else resolve_db_path(settings)
    resolved_strategies = (
        Path(strategies_dir)
        if strategies_dir is not None
        else resolve_strategies_dir(resolved_db, settings)
    )
    resolved_dist = Path(frontend_dist) if frontend_dist is not None else None
    context = ApiContext(
        db_path=resolved_db,
        strategies_dir=resolved_strategies,
        settings=settings,
        llm_client_factory=llm_client_factory,
        frontend_dist=resolved_dist,
    )

    application = FastAPI(title="MarketMonitor", version="0.1.0")
    application.state.api_context = context
    application.state.start_scheduler = start_scheduler

    @application.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    application.include_router(data_router)
    application.include_router(strategies_router)
    return application


app = create_app()
