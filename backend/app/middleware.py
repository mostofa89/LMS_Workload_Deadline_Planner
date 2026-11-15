"""HTTP middleware: request context and metrics, security headers, body-size limit, origin check, rate limiting."""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app import database
from app.config import get_settings
from app.exceptions import TooManyRequests
from app.security import token_digest
from app.utils import request_id_ctx

# HTTP middleware: request IDs + access logs + metrics, security headers,
# request size limit, and origin enforcement for state-changing requests.

middleware_log = logging.getLogger("app.http")
MIDDLEWARE_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_RID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


class Metrics:
    """Process-local counters exposed in Prometheus text format at /metrics.
    Aggregation across instances is the scraper's job (stateless API)."""

    requests: Counter[tuple[str, int]] = Counter()
    latency_sum: defaultdict[str, float] = defaultdict(float)

    @classmethod
    def render(cls) -> str:
        lines = ["# TYPE lms_http_requests_total counter"]
        for (route, status), n in sorted(cls.requests.items()):
            lines.append(f'lms_http_requests_total{{route="{route}",status="{status}"}} {n}')
        lines.append("# TYPE lms_http_request_seconds_sum counter")
        for route, total in sorted(cls.latency_sum.items()):
            lines.append(f'lms_http_request_seconds_sum{{route="{route}"}} {total:.6f}')
        return "\n".join(lines) + "\n"


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if _RID.match(incoming) else uuid.uuid4().hex
        token = request_id_ctx.set(rid)
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = rid
            return response
        finally:
            elapsed = time.perf_counter() - start
            route = request.scope.get("route")
            path = getattr(route, "path", "unmatched")
            Metrics.requests[(path, status)] += 1
            Metrics.latency_sum[path] += elapsed
            # Path template only: never the query string (may contain tokens).
            middleware_log.info(
                "request",
                extra={
                    "method": request.method,
                    "route": path,
                    "status": status,
                    "duration_ms": round(elapsed * 1000, 1),
                },
            )
            request_id_ctx.reset(token)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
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
        return response


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        limit = get_settings().max_request_mb * 1024 * 1024
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > limit:
            return JSONResponse(
                {
                    "error": {
                        "code": "PAYLOAD_TOO_LARGE",
                        "message": f"Upload is too large. Keep files under {get_settings().max_upload_mb} MB.",
                        "request_id": request_id_ctx.get(),
                    }
                },
                status_code=413,
            )
        return await call_next(request)


# Sign in with Apple posts its result from appleid.apple.com (form_post). That route changes nothing
# and trusts nothing: it only relays the values to the web app, where state and browser binding are
# verified by the normal callback.
ORIGIN_CHECK_EXEMPT = frozenset({"/api/v1/auth/sso/apple/return"})


class OriginCheckMiddleware(BaseHTTPMiddleware):
    """Strict origin check: a state-changing browser request whose Origin (or
    Referer) is not an allowed origin is rejected, independent of CORS."""

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if request.method not in MIDDLEWARE_SAFE_METHODS and request.url.path not in ORIGIN_CHECK_EXEMPT:
            origin = request.headers.get("origin")
            if origin is None and (ref := request.headers.get("referer")):
                m = re.match(r"^(https?://[^/]+)", ref)
                origin = m.group(1) if m else "invalid"
            if origin is not None and origin not in get_settings().allowed_origins:
                return JSONResponse(
                    {
                        "error": {
                            "code": "ORIGIN_REJECTED",
                            "message": "This request came from a site that isn't allowed.",
                            "request_id": request_id_ctx.get(),
                        }
                    },
                    status_code=403,
                )
        return await call_next(request)


# Request-volume rate limiting (fixed window, shared through Redis).
#
# This complements the failure-based throttling in identity (progressive delay
# and lockout after wrong passwords/codes). That stops guessing; this stops
# volume abuse: flooding the API, or spamming someone's inbox through the
# password-reset / verification-resend / email-OTP endpoints.
#
# Buckets
#   api        per access token (or per client IP when anonymous), every /api call
#   api-ip     per client IP for token-bearing calls (a ceiling shared by a campus NAT)
#   auth       per client IP, state-changing /api/v1/auth/* calls
#   email      per normalised email address AND per IP on endpoints that send email
#
# Keys hold only HMAC digests of tokens, emails and IPs. When Redis is
# unreachable the limiter fails open (logged): availability of sign-in matters
# more than volume limits, and failure-based throttling still applies.

ratelimit_log = logging.getLogger("app.ratelimit")
RATELIMIT_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _digest(value: str) -> str:
    return token_digest(value)[:32]


def hit(bucket: str, subject: str, limit: int, window_s: int) -> int | None:
    """Count one request. Returns seconds to wait when over the limit, else None."""
    if not get_settings().rate_limit_enabled or limit <= 0:
        return None
    now = time.time()
    key = f"lms:rl:{bucket}:{_digest(subject)}:{int(now // window_s)}"
    try:
        pipe = database.redis_conn().pipeline()
        pipe.incr(key)
        pipe.expire(key, window_s + 1)
        count = int(pipe.execute()[0])
    except Exception as exc:  # noqa: BLE001 - fail open, see module docstring
        ratelimit_log.warning("rate_limit_unavailable", extra={"bucket": bucket, "error_type": type(exc).__name__})
        return None
    if count > limit:
        return max(1, window_s - int(now) % window_s)
    return None


def enforce(bucket: str, subject: str, limit: int, window_s: int) -> None:
    wait = hit(bucket, subject, limit, window_s)
    if wait is not None:
        ratelimit_log.info("rate_limited", extra={"bucket": bucket})
        raise TooManyRequests("Too many requests. Wait a little, then try again.", headers={"Retry-After": str(wait)})


def enforce_email_send(email: str, ip: str | None) -> None:
    """For endpoints that may send an email. Applies equally to unknown
    addresses, so a 429 reveals nothing about whether an account exists."""
    s = get_settings()
    enforce("email", (email or "").strip().lower(), s.rate_limit_email_per_address, s.rate_limit_email_window_s)
    if ip:
        enforce("email-ip", ip, s.rate_limit_email_per_ip, s.rate_limit_email_window_s)


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        path = request.url.path
        if path.startswith("/api/") and not path.endswith("/ws"):
            s = get_settings()
            ip = request.client.host if request.client else "unknown"
            auth = request.headers.get("authorization", "")
            subject = ("t:" + auth) if auth.lower().startswith("bearer ") else ("ip:" + ip)
            wait = hit("api", subject, s.rate_limit_api_per_minute, 60)
            if wait is None and subject.startswith("t:"):
                # Ceiling per IP too, so made-up bearer strings can't mint fresh buckets.
                wait = hit("api-ip", ip, s.rate_limit_ip_per_minute, 60)
            if wait is None and request.method not in RATELIMIT_SAFE_METHODS and path.startswith("/api/v1/auth/"):
                wait = hit("auth", ip, s.rate_limit_auth_per_minute, 60)
            if wait is not None:
                ratelimit_log.info("rate_limited", extra={"route": path})
                return JSONResponse(
                    {
                        "error": {
                            "code": "TOO_MANY_REQUESTS",
                            "message": "Too many requests. Wait a little, then try again.",
                            "details": None,
                            "request_id": request_id_ctx.get(),
                        }
                    },
                    status_code=429,
                    headers={"Retry-After": str(wait)},
                )
        return await call_next(request)
