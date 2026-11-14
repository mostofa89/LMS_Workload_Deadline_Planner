"""Shared utilities: clock and time zones, error types and handlers, structured logging, pagination."""

from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, Generic, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

# Single source of 'now' so time-dependent rules are testable.


def utcnow() -> datetime:
    return datetime.now(UTC)


def zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def is_valid_zone(name: str) -> bool:
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


# Structured JSON logging with correlation IDs and secret redaction.
#
# Never log passwords, OTPs, tokens, full Authorization headers, or unneeded PII.
# `redact()` is also used by the audit service so audit metadata is scrubbed too.

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)
user_id_ctx: ContextVar[str | None] = ContextVar("user_id", default=None)

SENSITIVE_KEYS = re.compile(
    r"(pass(word)?|secret|token|otp|code|authorization|cookie|recovery|api[_-]?key|totp|pepper)",
    re.IGNORECASE,
)
# Values that look like bearer tokens / JWTs even under innocent keys.
JWT_LIKE = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")
BEARER = re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+")
REDACTED = "[REDACTED]"

# Keys that match SENSITIVE_KEYS but are safe, non-secret identifiers.
SAFE_KEYS = {"course_code", "section_code", "error_code", "code_hint", "status_code", "term_code"}


def redact(value: Any, key: str | None = None) -> Any:
    if key is not None and key.lower() not in SAFE_KEYS and SENSITIVE_KEYS.search(key):
        return REDACTED
    if isinstance(value, dict):
        return {k: redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact(v) for v in value]
    if isinstance(value, str):
        value = JWT_LIKE.sub(REDACTED, value)
        value = BEARER.sub("Bearer " + REDACTED, value)
    return value


class JsonFormatter(logging.Formatter):
    RESERVED = set(vars(logging.makeLogRecord({})).keys()) | {"message", "asctime"}

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": request_id_ctx.get(),
            "user_id": user_id_ctx.get(),
        }
        for k, v in record.__dict__.items():
            if k not in self.RESERVED:
                payload[k] = v
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
        return json.dumps(redact(payload), default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # Uvicorn access logs include query strings; keep them but they go through redaction.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).handlers[:] = [handler]
        logging.getLogger(name).propagate = False


# Error codes with user-safe messages, and the handlers that render them.
#
# Response shape: {"error": {"code", "message", "details", "request_id"}}.
# Messages state what happened and how to fix it. Internal details never leak.

log = logging.getLogger("app.errors")


class AppError(Exception):
    status_code = 400
    code = "BAD_REQUEST"
    message = "The request could not be processed. Check the fields and try again."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message or self.message
        self.code = code or self.code
        self.status_code = status_code or self.status_code
        self.details = details
        self.headers = headers
        super().__init__(self.message)


class NotAuthenticated(AppError):
    status_code = 401
    code = "NOT_AUTHENTICATED"
    message = "Your session has ended. Sign in again to continue."


class PermissionDenied(AppError):
    status_code = 403
    code = "PERMISSION_DENIED"
    message = "You don't have access to this. Ask your administrator if you need it."


class NotFound(AppError):
    status_code = 404
    code = "NOT_FOUND"
    message = "We couldn't find that item. It may have been removed or you may not have access."


class Conflict(AppError):
    status_code = 409
    code = "CONFLICT"
    message = "This change conflicts with the current state. Refresh and try again."


class ValidationFailed(AppError):
    status_code = 422
    code = "VALIDATION_FAILED"
    message = "Some fields need attention. Fix the highlighted fields and try again."


class TooManyRequests(AppError):
    status_code = 429
    code = "TOO_MANY_REQUESTS"
    message = "Too many attempts. Wait a moment, then try again."


def _body(code: str, message: str, details: Any = None) -> dict[str, Any]:
    from fastapi.encoders import jsonable_encoder

    return {
        "error": {
            "code": code,
            "message": message,
            "details": jsonable_encoder(details),
            "request_id": request_id_ctx.get(),
        }
    }


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            _body(exc.code, exc.message, exc.details),
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [
            {
                "field": ".".join(str(p) for p in e.get("loc", ()) if p != "body"),
                "message": e.get("msg", "Invalid value"),
            }
            for e in exc.errors()
        ]
        return JSONResponse(
            _body("VALIDATION_FAILED", ValidationFailed.message, {"fields": fields}),
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 413: "PAYLOAD_TOO_LARGE"}.get(
            exc.status_code, "HTTP_ERROR"
        )
        msg = exc.detail if isinstance(exc.detail, str) else "The request could not be processed."
        return JSONResponse(_body(code, msg), status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled_error", extra={"error_type": type(exc).__name__})
        return JSONResponse(
            _body(
                "INTERNAL_ERROR",
                "Something went wrong on our side. Try again; if it continues, contact support "
                "and quote the request ID.",
            ),
            status_code=500,
        )


# Pagination, sorting and search conventions shared by list endpoints.
#
# - `limit` 1..100 (default 25), `offset` >= 0.
# - `sort` is a field name from an allowlist, prefixed with '-' for descending.
# - `q` search uses ILIKE with escaped wildcards.

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class PageParams:
    def __init__(
        self,
        limit: int = Query(25, ge=1, le=100),
        offset: int = Query(0, ge=0, le=100_000),
        sort: str | None = Query(None, max_length=40),
        q: str | None = Query(None, max_length=100),
    ) -> None:
        self.limit = limit
        self.offset = offset
        self.sort = sort
        self.q = q


def escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def apply_sort(stmt: Select[Any], sort: str | None, allowed: dict[str, Any], default: Any) -> Select[Any]:
    if not sort:
        return stmt.order_by(default)
    desc = sort.startswith("-")
    key = sort.lstrip("-")
    if key not in allowed:
        raise ValidationFailed(
            f"You can't sort by '{key}'. Use one of: {', '.join(sorted(allowed))}.",
            code="INVALID_SORT",
        )
    col = allowed[key]
    return stmt.order_by(col.desc() if desc else col.asc())


def paginate(db: Session, stmt: Select[Any], params: PageParams) -> tuple[list[Any], int]:
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = list(db.scalars(stmt.limit(params.limit).offset(params.offset)))
    return rows, int(total)
