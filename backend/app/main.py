"""The FastAPI application: start-up, CORS, routers and the handler for application errors."""

from __future__ import annotations

import logging
import time
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app import database
from app.config import get_settings
from app.controllers.security import AppError, TooManyRequests, token_digest
from app.views.routes import register_routes

logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
log = logging.getLogger("app.startup")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Seed the built-in system roles and their capabilities once at start-up.

    Without this the roles table stays empty until each role happens to be created on demand, so
    GET /admin/roles would list almost nothing. Skipped with a warning when the database is not
    ready yet (e.g. before `alembic upgrade head`, or in unit tests that use their own tables).
    """
    from app.controllers.controls import ensure_system_roles

    try:
        with database.SessionLocal() as db:
            ensure_system_roles(db)
            db.commit()
        log.info("system roles ensured")
    except Exception as exc:  # pragma: no cover - startup guard
        log.warning("Skipped system-role seeding (database not ready): %s", type(exc).__name__)
    yield


app = FastAPI(title="LMS Workload Deadline Planner", lifespan=lifespan)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
_minute = 0
_requests: Counter[str] = Counter()  # requests in the current minute, for this process


def _seconds_to_wait(request: Request) -> int:
    """Count a request to the API. 0 while its session (or address, when signed out) is within the limit."""
    global _minute
    limit = get_settings().api_requests_per_minute
    if not limit or not request.url.path.startswith("/api/v1/"):
        return 0
    now = int(time.time())
    if now // 60 != _minute:
        _minute = now // 60
        _requests.clear()
    caller = token_digest(request.headers.get("authorization") or (request.client.host if request.client else ""))
    _requests[caller] += 1
    return 60 - now % 60 if _requests[caller] > limit else 0


@app.middleware("http")
async def protect(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """Refuse requests that are too big or too many, and add the security headers to every answer."""
    settings = get_settings()
    size = request.headers.get("content-length", "")
    if size.isdigit() and int(size) > settings.max_request_mb * 1024 * 1024:
        too_big = {"error": f"This request is too large. Keep files under {settings.max_upload_mb} MB.",
                   "code": "PAYLOAD_TOO_LARGE"}
        response: Response = JSONResponse(too_big, status_code=413)
    elif wait := _seconds_to_wait(request):
        error = TooManyRequests("Too many requests. Wait a little, then try again.", headers={"Retry-After": str(wait)})
        response = await app_error_handler(request, error)
    else:
        response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    if settings.env == "production":
        response.headers["Cache-Control"] = "private, no-store"
        response.headers.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains")
    return response


# Added after `protect`, so refused requests get the CORS headers too.
# The Next.js web app calls this API from another origin (localhost:3000 -> localhost:8080) with
# cookies for /refresh and /logout, so credentialed CORS is required.
settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.public_app_url],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=jsonable_encoder(exc.to_dict()), headers=exc.headers)


def root() -> dict[str, str]:
    return {"message": "LMS Workload Deadline Planner API", "health": "/api/health"}


def health() -> dict[str, str]:
    return {"status": "ok"}


def ready() -> JSONResponse:
    """Can the API reach its database? `health` only says that the process runs."""
    try:
        with database.SessionLocal() as db:
            db.execute(text("SELECT 1"))
    except Exception as exc:
        log.warning("The database isn't available: %s", type(exc).__name__)
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return JSONResponse({"status": "ready"})


register_routes(app, root, health, ready)
