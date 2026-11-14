"""FastAPI application factory. Versioned REST under /api/v1 with generated OpenAPI."""

from __future__ import annotations

import logging

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import text

from app import database as dbmod
from app import worker  # noqa: F401  (registers the background tasks that enqueue() looks up by name)
from app.config import get_settings
from app.middleware import (
    BodySizeLimitMiddleware,
    Metrics,
    OriginCheckMiddleware,
    RateLimitMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
)
from app.models import models as _models  # noqa: F401  (registers all models)
from app.utils import configure_logging, install_error_handlers

API_PREFIX = "/api/v1"


def _routers() -> list[APIRouter]:
    from app.views.views import ROUTERS

    return ROUTERS


def create_app() -> FastAPI:
    s = get_settings()
    configure_logging(s.log_level)
    app = FastAPI(
        title=s.app_name,
        version="1.0.0",
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=f"{API_PREFIX}/docs" if s.env != "production" else None,
        redoc_url=None,
    )
    install_error_handlers(app)
    # Order: last added = outermost.
    app.add_middleware(OriginCheckMiddleware)
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After", "Content-Disposition"],
        max_age=600,
    )
    app.add_middleware(RequestContextMiddleware)

    for r in _routers():
        app.include_router(r, prefix=API_PREFIX)

    @app.get("/health", tags=["ops"], include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready", tags=["ops"], include_in_schema=False)
    @app.get(f"{API_PREFIX}/ready", tags=["ops"], include_in_schema=False)
    def ready() -> JSONResponse:
        checks: dict[str, str] = {}
        try:
            with dbmod.session_factory()() as db:
                db.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as exc:  # noqa: BLE001
            logging.getLogger("app.ready").warning("db_unready", extra={"error_type": type(exc).__name__})
            checks["database"] = "unavailable"
        try:
            dbmod.redis_conn().ping()
            checks["redis"] = "ok"
        except Exception:  # noqa: BLE001
            checks["redis"] = "unavailable"
        ok = all(v == "ok" for v in checks.values())
        return JSONResponse({"status": "ready" if ok else "degraded", "checks": checks}, status_code=200 if ok else 503)

    if s.expose_metrics:

        @app.get("/metrics", include_in_schema=False)
        def metrics() -> PlainTextResponse:
            return PlainTextResponse(Metrics.render())

    return app


app = create_app()
