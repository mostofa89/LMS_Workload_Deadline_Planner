"""HTTP middleware and the request-volume rate limiter.

Order (outermost first): request context -> CORS -> security (headers, body size, origin check, rate limit).
"""

from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.config import get_settings
from app.exceptions import TooManyRequests, error_body
from app.security import token_digest
from app.utils import request_id_ctx

http_log = logging.getLogger("app.http")
ratelimit_log = logging.getLogger("app.ratelimit")

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9-]{8,64}$")
# Sign in with Apple posts back from appleid.apple.com; that route only relays values to the web app.
ORIGIN_CHECK_EXEMPT = frozenset({"/api/v1/auth/sso/apple/return"})

Next = Callable[[Request], Awaitable[Response]]


# ============================================================
# METRICS
# ============================================================


class Metrics:
    """Process-local counters, rendered in Prometheus text format at /metrics."""

    requests: Counter[tuple[str, int]] = Counter()
    latency_sum: defaultdict[str, float] = defaultdict(float)

    @classmethod
    def render(cls) -> str:
        lines = ["# TYPE lms_http_requests_total counter"]
        lines += [
            f'lms_http_requests_total{{route="{r}",status="{s}"}} {n}' for (r, s), n in sorted(cls.requests.items())
        ]
        lines.append("# TYPE lms_http_request_seconds_sum counter")
        lines += [f'lms_http_request_seconds_sum{{route="{r}"}} {t:.6f}' for r, t in sorted(cls.latency_sum.items())]
        return "\n".join(lines) + "\n"


# ============================================================
# RATE LIMITING (fixed window, in process memory)
# ============================================================
# Complements the failure-based login throttling (progressive delay and lockout, stored in the database).
# This limits volume: API flooding and spamming an inbox through reset / verification / OTP emails.
# Keys hold only HMAC digests of tokens, emails and IPs.

_windows: dict[str, tuple[int, int]] = {}
_windows_lock = threading.Lock()


def hit(bucket: str, subject: str, limit: int, window_s: int) -> int | None:
    """Count one request. Returns seconds to wait when over the limit, else None."""
    if not get_settings().rate_limit_enabled or limit <= 0:
        return None
    now = time.time()
    window = int(now // window_s)
    key = f"{bucket}:{token_digest(subject)[:32]}"
    with _windows_lock:
        start, count = _windows.get(key, (window, 0))
        count = count + 1 if start == window else 1
        _windows[key] = (window, count)
        if len(_windows) > 50_000:  # drop expired windows so memory stays bounded
            for k in [k for k, (w, _) in _windows.items() if w < window - 1]:
                del _windows[k]
    return max(1, window_s - int(now) % window_s) if count > limit else None


def enforce(bucket: str, subject: str, limit: int, window_s: int) -> None:
    wait = hit(bucket, subject, limit, window_s)
    if wait is not None:
        ratelimit_log.info("rate_limited", extra={"bucket": bucket})
        raise TooManyRequests("Too many requests. Wait a little, then try again.", headers={"Retry-After": str(wait)})


def enforce_email_send(email: str, ip: str | None) -> None:
    """For endpoints that may send an email. Applies equally to unknown addresses, so a 429 reveals nothing."""
    s = get_settings()
    enforce("email", email.strip().lower(), s.rate_limit_email_per_address, s.rate_limit_email_window_s)
    if ip:
        enforce("email-ip", ip, s.rate_limit_email_per_ip, s.rate_limit_email_window_s)


def reset_rate_limits() -> None:
    """Tests only: start every window fresh."""
    with _windows_lock:
        _windows.clear()


# ============================================================
# MIDDLEWARE
# ============================================================


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Request ID (accepted from X-Request-ID when well-formed), access log by route template, metrics."""

    async def dispatch(self, request: Request, call_next: Next) -> Response:
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if REQUEST_ID_PATTERN.match(incoming) else uuid.uuid4().hex
        token = request_id_ctx.set(request_id)
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            elapsed = time.perf_counter() - start
            route = getattr(request.scope.get("route"), "path", "unmatched")
            Metrics.requests[(route, status)] += 1
            Metrics.latency_sum[route] += elapsed
            http_log.info(
                "request",
                extra={
                    "method": request.method,
                    "route": route,
                    "status": status,
                    "duration_ms": round(elapsed * 1000, 1),
                },
            )
            request_id_ctx.reset(token)


class SecurityMiddleware(BaseHTTPMiddleware):
    """Body-size limit, strict origin check for state-changing requests, rate limits, security headers."""

    async def dispatch(self, request: Request, call_next: Next) -> Response:
        rejection = self._reject(request)
        if rejection is not None:
            return rejection
        response = await call_next(request)
        self._add_headers(request, response)
        return response

    @staticmethod
    def _reject(request: Request) -> Response | None:
        s = get_settings()
        path = request.url.path
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > s.max_request_mb * 1024 * 1024:
            message = f"Upload is too large. Keep files under {s.max_upload_mb} MB."
            return JSONResponse(error_body("PAYLOAD_TOO_LARGE", message), 413)
        if request.method not in SAFE_METHODS and path not in ORIGIN_CHECK_EXEMPT:
            origin = request.headers.get("origin")
            if origin is None and (referer := request.headers.get("referer")):
                match = re.match(r"^(https?://[^/]+)", referer)
                origin = match.group(1) if match else "invalid"
            if origin is not None and origin not in s.allowed_origins:
                message = "This request came from a site that isn't allowed."
                return JSONResponse(error_body("ORIGIN_REJECTED", message), 403)
        if path.startswith("/api/") and not path.endswith("/ws"):
            ip = request.client.host if request.client else "unknown"
            auth = request.headers.get("authorization", "")
            subject = f"t:{auth}" if auth.lower().startswith("bearer ") else f"ip:{ip}"
            wait = hit("api", subject, s.rate_limit_api_per_minute, 60)
            if wait is None and request.method not in SAFE_METHODS and path.startswith("/api/v1/auth/"):
                wait = hit("auth", ip, s.rate_limit_auth_per_minute, 60)
            if wait is not None:
                ratelimit_log.info("rate_limited", extra={"route": path})
                message = "Too many requests. Wait a little, then try again."
                return JSONResponse(error_body("TOO_MANY_REQUESTS", message), 429, headers={"Retry-After": str(wait)})
        return None

    @staticmethod
    def _add_headers(request: Request, response: Response) -> None:
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "no-referrer")
        h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if request.url.path.startswith("/api/") and not request.url.path.endswith("/docs"):
            h.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
            h.setdefault("Cache-Control", "no-store")
        if get_settings().env == "production":
            h.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains")


def install_middleware(app: FastAPI) -> None:
    """Register middleware; the last one added is the outermost."""
    s = get_settings()
    app.add_middleware(SecurityMiddleware)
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
