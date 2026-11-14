"""Browser session plumbing: refresh/CSRF cookies, OAuth redirect binding cookies, token responses and
WebSocket authentication."""

from __future__ import annotations

import secrets
import uuid

from fastapi import Request, Response, WebSocket

from app import database
from app.config import get_settings
from app.controllers import constants, data_types
from app.models.models import (
    AuthSession,
    User,
)
from app.security import decode_jwt
from app.utils import (
    AppError,
    NotAuthenticated,
    utcnow,
)
from app.views import schemas

REFRESH_COOKIE = "lms_refresh"


CSRF_COOKIE = "lms_csrf"


CSRF_HEADER = "x-csrf-token"


def _set_session_cookies(resp: Response, pair: data_types.TokenPair) -> None:
    s = get_settings()
    resp.set_cookie(
        REFRESH_COOKIE,
        pair.refresh_token,
        max_age=s.refresh_token_days * 86400,
        httponly=True,
        secure=s.cookie_secure,
        samesite="strict",
        path="/api/v1/auth",
        domain=s.cookie_domain,
    )
    resp.set_cookie(
        CSRF_COOKIE,
        secrets.token_urlsafe(24),
        max_age=s.refresh_token_days * 86400,
        httponly=False,
        secure=s.cookie_secure,
        samesite="strict",
        path="/",
        domain=s.cookie_domain,
    )


def _clear_cookies(resp: Response) -> None:
    s = get_settings()
    resp.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth", domain=s.cookie_domain)
    resp.delete_cookie(CSRF_COOKIE, path="/", domain=s.cookie_domain)


def _refresh_from_request(request: Request, body: schemas.RefreshIn | None) -> str:
    if body and body.refresh_token:
        return body.refresh_token  # non-browser client: no cookie, no CSRF exposure
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise NotAuthenticated()
    cookie_csrf = request.cookies.get(CSRF_COOKIE, "")
    header_csrf = request.headers.get(CSRF_HEADER, "")
    if not cookie_csrf or not secrets.compare_digest(cookie_csrf, header_csrf):
        raise AppError("Your session check failed. Reload the page and try again.", code="CSRF_FAILED", status_code=403)
    return raw


WS_AUTH_TIMEOUT = 5.0


WS_RECHECK_SECONDS = 60.0


def _ws_authenticate(token: str) -> tuple[uuid.UUID, float] | None:
    """Same checks as get_principal: valid access JWT, live session, active user."""

    claims = decode_jwt(token, "access")
    if claims is None:
        return None
    try:
        uid, sid = uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"])
    except (KeyError, ValueError):
        return None
    db = database.session_factory()()
    try:
        sess = db.get(AuthSession, sid)
        user = db.get(User, uid)
        now = utcnow()
        if sess is None or sess.user_id != uid or sess.revoked_at is not None or sess.expires_at <= now:
            return None
        if user is None or user.status != "active":
            return None
        return uid, float(claims["exp"])
    finally:
        db.close()


async def _safe_close(websocket: WebSocket, code: int) -> None:
    """Close unless the peer already went away (navigation, StrictMode remount)."""
    from starlette.websockets import WebSocketState

    if (
        websocket.application_state == WebSocketState.DISCONNECTED
        or websocket.client_state == WebSocketState.DISCONNECTED
    ):
        return
    import contextlib

    with contextlib.suppress(RuntimeError):  # the close raced with the client's own close
        await websocket.close(code=code)


OAUTH_SSO_COOKIE = "lms_oauth_sso"


def _set_oauth_cookie(resp: Response, name: str, binder: str) -> None:
    """Binds an OAuth redirect to this browser. Lax (not Strict) so the cookie is still sent on the
    request the callback page makes right after the provider redirects back."""
    s = get_settings()
    resp.set_cookie(
        name,
        binder,
        max_age=constants.OAUTH_STATE_MINUTES * 60,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        path="/api/v1",
        domain=s.cookie_domain,
    )


def _login_out(response: Response, out: data_types.LoginOutcome) -> schemas.LoginOut:
    if out.tokens:
        _set_session_cookies(response, out.tokens)
        return schemas.LoginOut(
            status="authenticated", access_token=out.tokens.access_token, expires_in=out.tokens.expires_in
        )
    if out.signup_token:
        return schemas.LoginOut(
            status="signup_required",
            signup_token=out.signup_token,
            email=out.signup_email,
            full_name=out.signup_name or None,
        )
    if out.enrollment_required:
        return schemas.LoginOut(status="mfa_enrollment_required", mfa_token=out.mfa_token)
    return schemas.LoginOut(status="mfa_required", mfa_token=out.mfa_token, methods=out.mfa_methods)


OAUTH_CAL_COOKIE = "lms_oauth_cal"


def _token_out(response: Response, pair: data_types.TokenPair) -> schemas.TokenOut:
    """Set the browser session cookies and return the access token."""
    _set_session_cookies(response, pair)
    return schemas.TokenOut(access_token=pair.access_token, expires_in=pair.expires_in)
