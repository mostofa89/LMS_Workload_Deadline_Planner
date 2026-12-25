"""API-level support for views.py: the principal dependency, session and OAuth cookies, CSRF checks and
response builders. No business rules live here."""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import Depends, Request, Response, UploadFile
from sqlalchemy.orm import Session

from app.config import get_settings
from app.constants import CSRF_COOKIE, OAUTH_STATE_MINUTES, REFRESH_COOKIE
from app.controllers.controller_helpers import LoginOutcome, TokenPair
from app.controllers.permissions import Principal, load_principal
from app.database import get_db
from app.exceptions import AppError, NotAuthenticated, ValidationFailed
from app.security import AuthContext, authenticate
from app.views import schemas

CSRF_HEADER = "x-csrf-token"
Json = dict[str, Any]

# ============================================================
# COMMON HELPERS
# ============================================================


def get_principal(auth: AuthContext = Depends(authenticate), db: Session = Depends(get_db)) -> Principal:
    """Authenticated user plus every capability they hold (per scope)."""
    return load_principal(db, auth.user, auth.session_id, auth.ip)


def user_agent(request: Request) -> str | None:
    return request.headers.get("user-agent")


def attachment(content: bytes, filename: str, media_type: str) -> Response:
    """A download served as an attachment (never rendered inline)."""
    safe = "".join(ch for ch in filename if ch.isalnum() or ch in "._- ")[:150] or "download"
    return Response(content, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{safe}"'})


# ============================================================
# FEATURE 01: USER AUTHENTICATION - API HELPERS
# ============================================================


def set_session_cookies(response: Response, pair: TokenPair) -> None:
    """HttpOnly refresh cookie (auth routes only) plus the readable CSRF double-submit cookie."""
    s = get_settings()
    max_age = s.refresh_token_days * 86400
    common: Json = {"max_age": max_age, "secure": s.cookie_secure, "samesite": "strict", "domain": s.cookie_domain}
    response.set_cookie(REFRESH_COOKIE, pair.refresh_token, httponly=True, path="/api/v1/auth", **common)
    response.set_cookie(CSRF_COOKIE, secrets.token_urlsafe(24), httponly=False, path="/", **common)


def clear_session_cookies(response: Response) -> None:
    domain = get_settings().cookie_domain
    response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth", domain=domain)
    response.delete_cookie(CSRF_COOKIE, path="/", domain=domain)


def refresh_token_from(request: Request, body: schemas.RefreshIn | None) -> str:
    """The refresh token: from the body (non-browser clients) or the cookie, which requires the CSRF header."""
    if body and body.refresh_token:
        return body.refresh_token
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise NotAuthenticated()
    cookie_csrf, header_csrf = request.cookies.get(CSRF_COOKIE, ""), request.headers.get(CSRF_HEADER, "")
    if not cookie_csrf or not secrets.compare_digest(cookie_csrf, header_csrf):
        raise AppError("Your session check failed. Reload the page and try again.", code="CSRF_FAILED", status_code=403)
    return raw


def set_oauth_cookie(response: Response, name: str, binder: str) -> None:
    """Bind an OAuth redirect to this browser. SameSite=Lax so the callback request still carries it."""
    s = get_settings()
    response.set_cookie(
        name,
        binder,
        max_age=OAUTH_STATE_MINUTES * 60,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        path="/api/v1",
        domain=s.cookie_domain,
    )


def token_out(response: Response, pair: TokenPair) -> schemas.TokenOut:
    set_session_cookies(response, pair)
    return schemas.TokenOut(access_token=pair.access_token, expires_in=pair.expires_in)


def login_out(response: Response, outcome: LoginOutcome) -> schemas.LoginOut:
    if outcome.tokens:
        set_session_cookies(response, outcome.tokens)
        return schemas.LoginOut(
            status="authenticated", access_token=outcome.tokens.access_token, expires_in=outcome.tokens.expires_in
        )
    if outcome.signup_token:
        return schemas.LoginOut(
            status="signup_required",
            signup_token=outcome.signup_token,
            email=outcome.signup_email,
            full_name=outcome.signup_name or None,
        )
    if outcome.enrollment_required:
        return schemas.LoginOut(status="mfa_enrollment_required", mfa_token=outcome.mfa_token)
    return schemas.LoginOut(status="mfa_required", mfa_token=outcome.mfa_token, methods=outcome.mfa_methods)


# ============================================================
# FEATURE 04 / 08: UPLOADS - API HELPERS
# ============================================================


async def read_upload_limited(file: UploadFile, limit: int, message: str) -> bytes:
    """Read at most `limit` bytes of an upload; larger files are refused without reading the rest."""
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise ValidationFailed(message, code="FILE_TOO_LARGE")
    return data
