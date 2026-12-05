"""VIEW HELPERS — FastAPI dependencies and browser session cookies used by the routes.

Session cookies:

  - Refresh token: HttpOnly, SameSite=Strict cookie scoped to the auth routes, so scripts can't read
    it and other sites can't send it.
  - CSRF: double-submit. A readable `lms_csrf` cookie is set alongside; requests that authenticate
    with the refresh cookie must echo it in the `X-CSRF-Token` header.
"""

from __future__ import annotations

import hmac
import secrets
import uuid

from fastapi import Depends, Request, Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.controls import OAUTH_STATE_MINUTES, TokenPair, session_is_active
from app.controllers.exceptions import AppError, NotAuthenticated, PermissionDenied
from app.controllers.roles import user_capabilities, user_role_keys
from app.controllers.security import decode_jwt_token
from app.database import get_db, utcnow
from app.models import AuthSession, User
from app.views.schemas import Principal, RefreshIn

#=============================================================================================
# The signed-in caller                                                                      ||
#=============================================================================================


def client_ip(request: Request) -> str | None:
    """The direct peer address. X-Forwarded-For is client-controlled, so it isn't trusted here; run
    uvicorn with --proxy-headers --forwarded-allow-ips=<proxy> behind a reverse proxy instead."""
    return request.client.host if request.client else None


def get_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    """Bearer access token -> signed-in caller. The session and the account are re-checked on every
    request, so signing out or disabling an account takes effect immediately."""
    auth_header = request.headers.get("authorization", "")
    if not auth_header.lower().startswith("bearer "):
        raise NotAuthenticated()
    claims = decode_jwt_token(auth_header[7:].strip(), "access")
    if claims is None:
        raise NotAuthenticated("Your session has expired. Sign in again.", code="TOKEN_EXPIRED")
    try:
        user_id, session_id = uuid.UUID(claims["sub"]), uuid.UUID(claims.get("sid", ""))
    except ValueError as exc:
        raise NotAuthenticated() from exc
    sess = db.get(AuthSession, session_id)
    if not session_is_active(sess, utcnow()) or sess.user_id != user_id:  # type: ignore[union-attr]
        raise NotAuthenticated("Your session has ended. Sign in again.", code="SESSION_EXPIRED")
    user = db.get(User, user_id)
    if user is None or user.status != "active":
        raise NotAuthenticated("Your session has ended. Sign in again.", code="SESSION_EXPIRED")
    return Principal(
        id=user.id,
        email=user.email,
        roles=sorted(user_role_keys(user)),
        capabilities=user_capabilities(user, db),
        institution_id=user.institution_id,
        session_id=session_id,
        ip=client_ip(request),
    )


def require_capability(capability: str):  # noqa: ANN201 - FastAPI dependency factory
    """Dependency: the signed-in caller, who must hold `capability`."""

    def dependency(p: Principal = Depends(get_principal)) -> Principal:
        if capability not in p.capabilities:
            raise PermissionDenied()
        return p

    return dependency


#=============================================================================================
# session cookies                                                                           ||
#=============================================================================================

REFRESH_COOKIE = "lms_refresh"
CSRF_COOKIE = "lms_csrf"
CSRF_HEADER = "x-csrf-token"
AUTH_COOKIE_PATH = "/api/v1/auth"


def set_session_cookies(resp: Response, pair: TokenPair) -> None:
    s = get_settings()
    max_age = s.refresh_token_days * 86400
    resp.set_cookie(
        REFRESH_COOKIE,
        pair.refresh_token,
        max_age=max_age,
        httponly=True,
        secure=s.cookie_secure,
        samesite="strict",
        path=AUTH_COOKIE_PATH,
        domain=s.cookie_domain,
    )
    resp.set_cookie(
        CSRF_COOKIE,
        secrets.token_urlsafe(24),
        max_age=max_age,
        httponly=False,
        secure=s.cookie_secure,
        samesite="strict",
        path="/",
        domain=s.cookie_domain,
    )


def clear_session_cookies(resp: Response) -> None:
    s = get_settings()
    resp.delete_cookie(REFRESH_COOKIE, path=AUTH_COOKIE_PATH, domain=s.cookie_domain)
    resp.delete_cookie(CSRF_COOKIE, path="/", domain=s.cookie_domain)


def refresh_token_from_request(request: Request, body: RefreshIn | None) -> tuple[str, bool]:
    """Returns (raw refresh token, whether it came from the cookie)."""
    if body is not None and body.refresh_token:
        return body.refresh_token, False
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise NotAuthenticated("Sign in to continue.")
    cookie_csrf = request.cookies.get(CSRF_COOKIE, "")
    header_csrf = request.headers.get(CSRF_HEADER, "")
    if not cookie_csrf or not header_csrf or not hmac.compare_digest(cookie_csrf, header_csrf):
        raise AppError("The security check failed. Reload the page and try again.", code="CSRF_FAILED",
                       status_code=403)
    return raw, True



#=============================================================================================
# Google / Apple sign-in (binds the redirect to this browser).                              ||
#=============================================================================================

OAUTH_COOKIE = "lms_oauth"


def set_oauth_cookie(resp: Response, binder: str) -> None:
    """Lax, not Strict: the browser must still send it on the request the callback page makes right
    after the provider redirects back."""
    s = get_settings()
    resp.set_cookie(OAUTH_COOKIE, binder, max_age=OAUTH_STATE_MINUTES * 60, httponly=True,
                    secure=s.cookie_secure, samesite="lax", path=AUTH_COOKIE_PATH, domain=s.cookie_domain)


def clear_oauth_cookie(resp: Response) -> None:
    resp.delete_cookie(OAUTH_COOKIE, path=AUTH_COOKIE_PATH, domain=get_settings().cookie_domain)
