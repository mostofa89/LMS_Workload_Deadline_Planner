"""Shared utilities: clock and time zones, structured logging, pagination."""

from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, Generic, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Query
from pydantic import BaseModel
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.exceptions import ValidationFailed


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


log = logging.getLogger("app.errors")
