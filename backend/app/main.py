"""FastAPI application: settings, logging, error handlers, middleware, the /api/v1 router and ops endpoints.

Run:  uvicorn app.main:app --reload            (development)
      uvicorn app.main:app --proxy-headers     (behind the reverse proxy)
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import text

from app.config import get_settings
from app.database import get_engine, new_session
from app.exceptions import install_error_handlers
from app.middleware import Metrics, install_middleware
from app.utils import configure_logging
from app.views.views import router

API_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    get_engine()
    yield
    get_engine().dispose()


def create_app() -> FastAPI:
    s = get_settings()
    configure_logging(s.log_level)
    app = FastAPI(
        title=s.app_name,
        version="2.0.0",
        lifespan=lifespan,
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=f"{API_PREFIX}/docs" if s.env != "production" else None,
        redoc_url=None,
    )
    install_error_handlers(app)
    install_middleware(app)
    app.include_router(router, prefix=API_PREFIX)

    @app.get("/health", include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready", include_in_schema=False)
    @app.get(f"{API_PREFIX}/ready", include_in_schema=False)
    def ready() -> JSONResponse:
        try:
            with new_session() as db:
                db.execute(text("SELECT 1"))
            database = "ok"
        except Exception as exc:  # noqa: BLE001 - readiness reports, never raises
            logging.getLogger("app.ready").warning("db_unready", extra={"error_type": type(exc).__name__})
            database = "unavailable"
        ok = database == "ok"
        body = {"status": "ready" if ok else "degraded", "checks": {"database": database}}
        return JSONResponse(body, status_code=200 if ok else 503)

    if s.expose_metrics:

        @app.get("/metrics", include_in_schema=False)
        def metrics() -> PlainTextResponse:
            return PlainTextResponse(Metrics.render())

    return app


app = create_app()
