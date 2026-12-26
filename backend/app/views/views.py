"""What the frontend receives: each function reads the request, calls a controller and returns the answer.

routes.py connects these functions to their addresses. The refresh token travels in an HttpOnly cookie, and requests that
use it must repeat the `lms_csrf` cookie in the X-CSRF-Token header. The access token is only in the JSON answer.
"""

from __future__ import annotations

import hmac
import io
import json
import secrets
import uuid
from collections.abc import Iterable
from datetime import date
from typing import Any, Literal
from urllib.parse import quote, urlencode

from fastapi import BackgroundTasks, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse, StreamingResponse
from fastapi.routing import APIRoute
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers import (
    administration,
    analytics,
    assessments,
    balancing,
    calendar,
    community,
    controls,
    courses,
    dashboard,
    predictions,
    security,
)
from app.controllers.analytics import AnalyticsScope
from app.controllers.controls import OAUTH_STATE_MINUTES, TokenPair, demo_roles, demo_sign_in, session_is_active
from app.controllers.security import (
    CAPABILITY_CATALOG,
    AppError,
    NotAuthenticated,
    PermissionDenied,
    Principal,
    ValidationFailed,
    academic_principal,
    decode_jwt_token,
    is_admin,
    role_capabilities,
    session_ended,
    user_capabilities,
    user_role_keys,
)
from app.database import get_db, utcnow
from app.models import AuthSession, PasskeyCredential, RegistrationKey, Role, User, UserRole
from app.views import schemas
from app.views.schemas import (
    AnnouncementCreate,
    AnnouncementUpdate,
    AssessmentCreate,
    AssessmentUpdate,
    CourseCreate,
    EnrollmentCreate,
    ExtensionRequestCreate,
    ExtensionReview,
    LatePolicyUpsert,
    LatePolicyValues,
    LongReasonIn,
    MessageOut,
    PenaltyWaiver,
    Principal as SignedInUser,
    RefreshIn,
    ReplyCreate,
    ReplyModerate,
    SectionCreate,
    SubmissionCreate,
    SubmissionGrade,
    ThreadCreate,
)


# ==================================================================================================
# SHARED BY THE VIEWS — FastAPI dependencies and browser session cookies used by the routes. Session
# cookies: - Refresh token: HttpOnly, SameSite=Strict cookie scoped to the auth routes, so scripts
# can't read it and other sites can't send it. - CSRF: double-submit. A readable `lms_csrf` cookie
# is set alongside; requests that authenticate with the refresh cookie must echo it in the `X-CSRF-
# Token` header.
# ==================================================================================================


#=============================================================================================
# The signed-in caller                                                                      ||
#=============================================================================================


def client_ip(request: Request) -> str | None:
    """The direct peer address. X-Forwarded-For is client-controlled, so it isn't trusted here; run
    uvicorn with --proxy-headers --forwarded-allow-ips=<proxy> behind a reverse proxy instead."""
    return request.client.host if request.client else None


def get_principal(request: Request, db: Session = Depends(get_db)) -> SignedInUser:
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
    session = db.get(AuthSession, session_id)
    if not session_is_active(session, utcnow()) or session.user_id != user_id:  # type: ignore[union-attr]
        raise session_ended()
    user = db.get(User, user_id)
    if user is None or user.status != "active":
        raise session_ended()
    return SignedInUser(
        id=user.id,
        email=user.email,
        roles=sorted(user_role_keys(user)),
        capabilities=user_capabilities(db, user),
        institution_id=user.institution_id,
        session_id=session_id,
        ip=client_ip(request),
    )


def require_capability(capability: str):  # noqa: ANN201 - FastAPI dependency factory
    """Dependency: the signed-in caller, who must hold `capability`."""

    def dependency(principal: SignedInUser = Depends(get_principal)) -> SignedInUser:
        if capability not in principal.capabilities:
            raise PermissionDenied()
        return principal

    return dependency


#=============================================================================================
# session cookies                                                                           ||
#=============================================================================================

REFRESH_COOKIE = "lms_refresh"
CSRF_COOKIE = "lms_csrf"
CSRF_HEADER = "x-csrf-token"
AUTH_COOKIE_PATH = "/api/v1/auth"


def set_session_cookies(resp: Response, pair: TokenPair) -> None:
    settings = get_settings()
    max_age = settings.refresh_token_days * 86400
    resp.set_cookie(
        REFRESH_COOKIE,
        pair.refresh_token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path=AUTH_COOKIE_PATH,
        domain=settings.cookie_domain,
    )
    resp.set_cookie(
        CSRF_COOKIE,
        secrets.token_urlsafe(24),
        max_age=max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
        domain=settings.cookie_domain,
    )


def clear_session_cookies(resp: Response) -> None:
    settings = get_settings()
    resp.delete_cookie(REFRESH_COOKIE, path=AUTH_COOKIE_PATH, domain=settings.cookie_domain)
    resp.delete_cookie(CSRF_COOKIE, path="/", domain=settings.cookie_domain)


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
OAUTH_CALENDAR_COOKIE = "lms_oauth_cal"
CALENDAR_COOKIE_PATH = "/api/v1/calendar-connections"


def set_oauth_cookie(resp: Response, binder: str, name: str = OAUTH_COOKIE, path: str = AUTH_COOKIE_PATH) -> None:
    """Lax, not Strict: the browser must still send it on the request the callback page makes right
    after the provider redirects back."""
    settings = get_settings()
    resp.set_cookie(name, binder, max_age=OAUTH_STATE_MINUTES * 60, httponly=True,
                    secure=settings.cookie_secure, samesite="lax", path=path, domain=settings.cookie_domain)


def clear_oauth_cookie(resp: Response, name: str = OAUTH_COOKIE, path: str = AUTH_COOKIE_PATH) -> None:
    resp.delete_cookie(name, path=path, domain=get_settings().cookie_domain)


#=============================================================================================
# Files                                                                                     ||
#=============================================================================================


def attachment(content: bytes, filename: str, media_type: str) -> Response:
    """A download served as an attachment (never rendered inline)."""
    safe = "".join(ch for ch in filename if ch.isalnum() or ch in "._- ")[:150] or "download"
    return Response(content, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{safe}"'})


async def read_upload_limited(file: UploadFile, limit: int, message: str) -> bytes:
    """Read at most `limit` bytes of an upload; larger files are refused without reading the rest."""
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise ValidationFailed(message, code="FILE_TOO_LARGE")
    return data


# ==================================================================================================
# app.views.academic_routes
# ==================================================================================================


class AcademicRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                fields = [
                    {"field": ".".join(str(part) for part in e["loc"] if part != "body"), "message": e["msg"]}
                    for e in exc.errors()
                ]
                raise ValidationFailed(
                    "Some fields need attention. Fix the highlighted fields and try again.",
                    status_code=422,
                    details={"fields": fields},
                ) from exc

        return handle


# ==================================================================================================
# Handlers for identity, workload, project boards and early warnings. Feature F1 — User
# Authentication routes (plus F31 sign-up), mounted at /api/v1/auth. Browser flow: the access token
# comes back in the JSON body and lives in memory only; the refresh token is an HttpOnly cookie.
# Cookie-authenticated calls (/refresh, /logout) need the X-CSRF-Token header (copy of the
# `lms_csrf` cookie). Google / Apple: GET /sso/{provider}/start -> send the browser to `url` -> the
# provider returns to the web app's /sso/callback/{provider} page (Apple via POST /sso/apple/return)
# -> that page calls POST /sso/{provider}/callback with `code` and `state`.
# ==================================================================================================


def workload_heatmap(
    weeks: int = Query(4, ge=1, le=16),
    start: date | None = Query(None),
    p: SignedInUser = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    """Daily workload grid. Staff receive a cohort total plus per-student mean and task details."""
    return controls.heatmap_cells(db, p, weeks, start)


def workload_term(p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)) -> dict:
    """Weekly workload for the active/upcoming term, including its peak week."""
    return controls.term_heatmap(db, p)


def workload_clashes(
    term_id: uuid.UUID | None = Query(None),
    p: SignedInUser = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    """Current clash and daily/weekly overload findings visible to this user."""
    return controls.workload_deadline_checks(db, p, term_id)


def workload_scan_clashes(p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)) -> dict:
    """Run and save a whole-institution scan for active and upcoming terms."""
    if p.institution_id is None or not is_admin(p):
        raise PermissionDenied()
    try:
        result = controls.scan_institution_deadlines(db, p.institution_id)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def workload_import(
    body: schemas.WorkloadImportIn,
    p: SignedInUser = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.WorkloadImportOut:
    """Upsert a program/term snapshot from the institution's LMS sync."""
    try:
        result = controls.import_workload(db, p, body)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return schemas.WorkloadImportOut(**result)


def _client(request: Request) -> controls.ClientInfo:
    return controls.ClientInfo(client_ip(request), request.headers.get("user-agent"))


def _user(db: Session, p: SignedInUser) -> User:
    user = db.get(User, p.id)
    if user is None:
        raise NotAuthenticated()
    return user


def _signed_in(response: Response, pair: controls.TokenPair) -> schemas.TokenOut:
    set_session_cookies(response, pair)
    return schemas.TokenOut(access_token=pair.access_token, expires_in=pair.expires_in)


def _login_out(response: Response, out: controls.LoginOutcome) -> schemas.LoginOut:
    if out.tokens:
        token = _signed_in(response, out.tokens)
        return schemas.LoginOut(status="authenticated", access_token=token.access_token, expires_in=token.expires_in)
    if out.signup_token:
        return schemas.LoginOut(status="signup_required", signup_token=out.signup_token, email=out.signup_email,
                                full_name=out.signup_name)
    if out.enrollment_required:
        return schemas.LoginOut(status="mfa_enrollment_required", mfa_token=out.mfa_token, methods=out.mfa_methods)
    return schemas.LoginOut(status="mfa_required", mfa_token=out.mfa_token, methods=out.mfa_methods)


def _signup_profile(body: schemas.SignupIn | schemas.SsoSignupIn) -> controls.SignupProfile:
    return controls.SignupProfile(
        account_type=body.account_type,
        full_name=body.full_name,
        timezone=body.timezone,
        institution_id=body.institution_id,
        registration_key=body.registration_key,
        role_key=body.role_key,
        guardian_code=body.guardian_code,
    )


def signup_options_view(db: Session = Depends(get_db)) -> dict[str, object]:
    return controls.signup_options(db)


def signup_view(body: schemas.SignupIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    controls.signup(
        db,
        _signup_profile(body),
        email=body.email,
        password=body.password,
        ip=client_ip(request),
    )
    return schemas.MessageOut(message="Check your inbox for a code to confirm your email address.")


def login(
    body: schemas.LoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> schemas.LoginOut:
    return _login_out(response, controls.login(db, body.email, body.password, _client(request)))


def refresh(
    request: Request, response: Response, body: schemas.RefreshIn | None = None, db: Session = Depends(get_db)
) -> schemas.TokenOut:
    raw, from_cookie = refresh_token_from_request(request, body)
    try:
        pair = controls.refresh(db, raw, client_ip(request))
    except NotAuthenticated:
        if from_cookie:
            clear_session_cookies(response)

        raise

    if from_cookie:
        return _signed_in(response, pair)

    return schemas.TokenOut(access_token=pair.access_token, expires_in=pair.expires_in,
                            refresh_token=pair.refresh_token)


def logout(request: Request, body: schemas.RefreshIn | None = None, db: Session = Depends(get_db)) -> Response:
    try:
        raw, _ = refresh_token_from_request(request, body)
        controls.logout(db, raw, client_ip(request))
    except NotAuthenticated:
        pass

    resp = Response(status_code=204)
    clear_session_cookies(resp)
    return resp


def logout_all(p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.MessageOut:
    count = controls.logout_everywhere(db, _user(db, p), p.ip)
    return schemas.MessageOut(message=f"Signed out of {count} sessions.")


def list_sessions(p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.SessionOut]:
    return [
        schemas.SessionOut(
            id=s.id,
            created_at=s.created_at,
            last_seen_at=s.last_seen_at,
            ip=s.ip,
            user_agent=s.user_agent,
            auth_method=s.auth_method,
            mfa_verified=s.mfa_verified,
            current=s.id == p.session_id,
        )
        for s in controls.list_sessions(db, p.id)
    ]


def revoke_session(
    session_id: uuid.UUID, p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)
) -> Response:
    controls.revoke_own_session(db, _user(db, p), session_id, p.ip)
    return Response(status_code=204)


def me(p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.UserOut:
    user = _user(db, p)
    return schemas.UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        status=user.status,
        institution_id=user.institution_id,
        timezone=user.timezone,
        email_verified=user.email_verified_at is not None,
        roles=sorted(user_role_keys(user)),
        capabilities=sorted(p.capabilities),
    )


#=============================================================================================
# Two-step verification                                                                     ||
#=============================================================================================


def mfa_verify(
    body: schemas.MfaVerifyIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.TokenOut:
    pair = controls.verify_mfa(db, body.mfa_token, body.method, body.code, _client(request))
    return _signed_in(response, pair)


def mfa_send_code(body: schemas.SendCodeIn, db: Session = Depends(get_db)) -> schemas.MessageOut:
    controls.send_otp(db, body.mfa_token, body.channel)
    return schemas.MessageOut(message="Code sent. It expires in 10 minutes.")


def mfa_enrollment_start(body: schemas.MfaTokenIn, db: Session = Depends(get_db)) -> schemas.TotpStartOut:
    """For roles that must use 2FA: set up the authenticator during sign-in."""
    return schemas.TotpStartOut(**controls.totp_begin(db, controls.enrollment_user(db, body.mfa_token)))


def mfa_enrollment_confirm(
    body: schemas.EnrollConfirmIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.EnrollConfirmOut:
    codes, pair = controls.complete_enrollment(db, body.mfa_token, body.code, _client(request))
    token = _signed_in(response, pair)
    return schemas.EnrollConfirmOut(recovery_codes=codes, access_token=token.access_token, expires_in=token.expires_in)


# ---------------------------------------------------------------- managing two-step verification


def mfa_status(p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.MfaStatusOut:
    return schemas.MfaStatusOut(**controls.mfa_status(db, _user(db, p)))


def totp_start(p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.TotpStartOut:
    return schemas.TotpStartOut(**controls.totp_begin(db, _user(db, p)))


def totp_confirm(
    body: schemas.CodeIn, p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.RecoveryCodesOut:
    return schemas.RecoveryCodesOut(recovery_codes=controls.totp_confirm(db, _user(db, p), body.code, p.ip))


def totp_remove(
    body: schemas.RemoveFactorIn, p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controls.remove_own_factor(db, _user(db, p), body.password, body.code, p.ip)
    return schemas.MessageOut(message="Authenticator app removed.")


def new_recovery_codes(
    body: schemas.CodeIn, p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.RecoveryCodesOut:
    codes = controls.regenerate_recovery_codes(db, _user(db, p), body.code, p.ip)
    return schemas.RecoveryCodesOut(recovery_codes=codes)


#=============================================================================================
# Passkeys and demo mode                                                                    ||
#=============================================================================================


def list_passkeys(p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)) -> list[PasskeyCredential]:
    return controls.passkeys(db, p.id)


def start_passkey(
    body: schemas.PasskeyStartIn, p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return controls.start_passkey_registration(db, _user(db, p), p.session_id, body.password)


def add_passkey(
    body: schemas.PasskeyIn, p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)
) -> PasskeyCredential:
    return controls.finish_passkey_registration(db, _user(db, p), body.challenge_id, body.credential, body.name, p.ip)


def remove_passkey(
    passkey_id: uuid.UUID, p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)
) -> Response:
    controls.remove_passkey(db, _user(db, p), passkey_id, p.ip)
    return Response(status_code=204)


def start_passkey_sign_in(db: Session = Depends(get_db)) -> dict[str, Any]:
    return controls.start_passkey_sign_in(db)


def passkey_sign_in(
    body: schemas.PasskeyAnswerIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.LoginOut:
    return _login_out(response, controls.passkey_sign_in(db, body.challenge_id, body.credential, _client(request)))


def demo_mode() -> schemas.DemoModeOut:
    roles = demo_roles()
    return schemas.DemoModeOut(enabled=bool(roles), roles=roles)


def demo_token(
    body: schemas.DemoTokenIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.TokenOut:
    return _signed_in(response, demo_sign_in(db, body.role, _client(request)))


#=============================================================================================
# email verification                                                                        ||
#=============================================================================================
def verify_email(body: schemas.VerifyEmailIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    controls.confirm_email_verification(db, body.token, client_ip(request))
    return schemas.MessageOut(message="Your email address is confirmed. You can sign in now.")


def verify_email_code(
    body: schemas.VerifyEmailCodeIn, request: Request, db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controls.confirm_email_verification_code(db, body.email, body.code, client_ip(request))
    return schemas.MessageOut(message="Your email address is confirmed. You can sign in now.")


def resend_verification(body: schemas.EmailIn, db: Session = Depends(get_db)) -> schemas.MessageOut:
    controls.resend_email_verification(db, body.email)
    return schemas.MessageOut(message="If that account needs confirming, we've sent a new code. Check your inbox.")


#=============================================================================================
# password reset                                                                            ||
#=============================================================================================


def reset_request(body: schemas.EmailIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    controls.request_password_reset(db, body.email, client_ip(request))
    return schemas.MessageOut(message="If an account exists for that email, we've sent a reset link.")


def reset_confirm(body: schemas.ResetConfirmIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    controls.confirm_password_reset(db, body.token, body.new_password, client_ip(request))
    return schemas.MessageOut(message="Password changed. Sign in with your new password.")


def change_password(
    body: schemas.ChangePasswordIn, p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controls.change_password(db, _user(db, p), body, p)
    return schemas.MessageOut(message="Password changed. Your other devices were signed out.")


#=============================================================================================
# Sign in with SSO                                                                          ||
#=============================================================================================


def sso_providers() -> list[schemas.SsoProviderOut]:
    return [schemas.SsoProviderOut(**p) for p in security.available_sso_providers()]


def sso_start(provider: str, response: Response) -> schemas.OAuthStartOut:
    """The provider's consent URL. Also binds this attempt to the browser with a short-lived cookie."""
    url, binder = controls.sso_start(provider)
    set_oauth_cookie(response, binder)
    response.headers["Cache-Control"] = "no-store"
    return schemas.OAuthStartOut(url=url)


def _apple_name(user: str) -> str:
    """The name Apple sends with the first consent only: a suggestion for the sign-up form."""
    try:
        name = json.loads(user).get("name") or {}
        return " ".join(str(name.get(k) or "").strip() for k in ("firstName", "lastName")).strip()[:100]
    except (ValueError, AttributeError):
        return ""


def sso_apple_return(
    code: str = Form(default="", max_length=2000),
    state: str = Form(default="", max_length=4000),
    error: str = Form(default="", max_length=100),
    user: str = Form(default="", max_length=2000),
) -> Response:
    """Apple posts its result here. Nothing is trusted or stored at this step: the values are passed
    to the web app's callback page, which completes sign-in through the callback route below."""
    params = {"code": code, "state": state} if code and not error else {"error": error or "cancelled"}
    name = _apple_name(user) if not error else ""
    if name:
        params["name"] = name
    url = f"{get_settings().public_app_url.rstrip('/')}/sso/callback/apple?{urlencode(params)}"
    return RedirectResponse(url, status_code=303)


def sso_callback(
    provider: str,
    request: Request,
    response: Response,
    code: str = Query(max_length=2000),
    state: str = Query(max_length=4000),
    db: Session = Depends(get_db),
) -> schemas.LoginOut:
    returned = controls.OAuthReturn(code, state, request.cookies.get(OAUTH_COOKIE))
    out = controls.sso_sign_in(db, provider, returned, _client(request))
    clear_oauth_cookie(response)
    return _login_out(response, out)


def signup_sso(
    body: schemas.SsoSignupIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.LoginOut:
    """Creates the account for a Google/Apple identity (after `signup_required`), then signs in."""
    out = controls.sso_signup(
        db,
        _signup_profile(body),
        signup_token=body.signup_token,
        client=_client(request),
    )
    return _login_out(response, out)


def linked_identities(
    p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.LinkedIdentityOut]:
    return [schemas.LinkedIdentityOut(id=i.id, provider=i.provider, email=i.email, created_at=i.created_at)
            for i in controls.linked_identities(db, p.id)]


def unlink_identity(
    identity_id: uuid.UUID, p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)
) -> Response:
    controls.unlink_identity(db, _user(db, p), identity_id, p.ip)
    return Response(status_code=204)


#=============================================================================================
# Admin                                                                                     ||
#=============================================================================================

_admin = require_capability("auth.manage")


def admin_account_status(
    email: str = Query(max_length=254), p: SignedInUser = Depends(_admin), db: Session = Depends(get_db)
) -> schemas.AccountStatusOut:
    return schemas.AccountStatusOut(**controls.admin_account_status(db, p, email))


def admin_reset_mfa(
    user_id: uuid.UUID, body: schemas.ReasonIn, p: SignedInUser = Depends(_admin), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controls.admin_reset_mfa(db, p, user_id, body.reason)
    return schemas.MessageOut(message="Two-step verification was reset and the user was signed out everywhere.")


def admin_sign_out(
    user_id: uuid.UUID, body: schemas.ReasonIn, p: SignedInUser = Depends(_admin), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    count = controls.admin_sign_out_user(db, p, user_id, body.reason)
    return schemas.MessageOut(message=f"Signed the user out of {count} sessions.")


def admin_unlock(
    user_id: uuid.UUID, body: schemas.ReasonIn, p: SignedInUser = Depends(_admin), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controls.admin_unlock_user(db, p, user_id, body.reason)
    return schemas.MessageOut(message="The account can sign in again.")


#=============================================================================================
# Registration keys & Guardian invites                                                      ||
#=============================================================================================

_regkeys = require_capability("regkeys.manage")


def _key_fields(key: RegistrationKey) -> dict:
    return {
        "id": key.id,
        "role_key": key.role_key,
        "scope_type": key.scope_type,
        "scope_id": key.scope_id,
        "label": key.label,
        "key_hint": key.key_hint,
        "max_uses": key.max_uses,
        "uses": key.uses,
        "expires_at": key.expires_at,
        "revoked_at": key.revoked_at,
    }


def issue_registration_key_view(
    body: schemas.RegistrationKeyIn, p: SignedInUser = Depends(_regkeys), db: Session = Depends(get_db)
) -> schemas.RegistrationKeyIssuedOut:
    if p.institution_id is None:
        raise NotAuthenticated("An institution context is required.")
    key_row, raw = controls.issue_registration_key(
        db,
        institution_id=p.institution_id,
        role_key=body.role_key,
        scope_type=body.scope_type,
        scope_id=body.scope_id,
        label=body.label,
        max_uses=body.max_uses,
        expires_in_days=body.expires_in_days,
        actor_id=p.id,
        ip=p.ip,
        actor=p,
    )
    db.commit()
    return schemas.RegistrationKeyIssuedOut(**_key_fields(key_row), raw_key=raw)


def list_registration_keys_view(
    p: SignedInUser = Depends(_regkeys), db: Session = Depends(get_db)
) -> list[schemas.RegistrationKeyOut]:
    return [schemas.RegistrationKeyOut(**_key_fields(k))
            for k in controls.list_registration_keys(db, p.institution_id)]


def revoke_registration_key_view(
    key_id: uuid.UUID, body: schemas.ReasonIn, p: SignedInUser = Depends(_regkeys), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controls.revoke_registration_key(db, p, key_id, body.reason)
    return schemas.MessageOut(message="Registration key revoked.")


def issue_guardian_invite_view(
    body: schemas.GuardianInviteIn, p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.GuardianInviteOut:
    invite, raw = controls.issue_guardian_invite(db, _user(db, p), body, p.ip)
    return schemas.GuardianInviteOut(
        id=invite.id,
        code=raw,
        code_hint=invite.code_hint,
        expires_at=invite.expires_at,
    )


def list_guardian_links_view(
    p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.GuardianLinkOut]:
    return [
        schemas.GuardianLinkOut(
            id=lnk.id,
            guardian_id=lnk.guardian_id,
            student_id=lnk.student_id,
            status=lnk.status,
            permitted_fields=list(lnk.permitted_fields or []),
            notify=lnk.notify,
            created_at=lnk.created_at,
        )
        for lnk in controls.list_guardian_links(db, p.id)
    ]


def list_family_view(
    p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.FamilyLinkOut]:
    """The caller's guardians and, for a guardian, the students they are linked to."""
    return [schemas.FamilyLinkOut(**link) for link in controls.list_family(db, _user(db, p))]


def revoke_guardian_link_view(
    link_id: uuid.UUID, p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)
) -> Response:
    controls.revoke_guardian_link(db, _user(db, p), link_id, p.ip)
    return Response(status_code=204)


#=============================================================================================
# Admin RBAC, Users & Institution Settings                                                  ||
#=============================================================================================

_users_write = require_capability("users.write")
_roles_read = require_capability("roles.read")
_roles_write = require_capability("roles.write")
_inst_manage = require_capability("institution.manage")


def _user_out(user: User) -> schemas.AdminUserOut:
    return schemas.AdminUserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        status=user.status,
        timezone=user.timezone,
        last_login_at=user.last_login_at,
        roles=sorted(user_role_keys(user)),
    )


def admin_list_users_view(
    p: SignedInUser = Depends(_users_write), db: Session = Depends(get_db)
) -> list[schemas.AdminUserOut]:
    return [_user_out(user) for user in controls.list_users(db, p.institution_id)]


def admin_create_user_view(
    body: schemas.UserCreateIn, p: SignedInUser = Depends(_users_write), db: Session = Depends(get_db)
) -> schemas.AdminUserOut:
    return _user_out(controls.create_user(db, p, body))


def admin_set_user_status_view(
    user_id: uuid.UUID, body: schemas.UserStatusIn, p: SignedInUser = Depends(_users_write), db: Session = Depends(get_db)
) -> schemas.AdminUserOut:
    user = controls.admin_set_user_status(db, p, user_id, body.status, body.reason)
    return _user_out(user)


def _grant_out(grant: UserRole) -> schemas.GrantOut:
    return schemas.GrantOut(
        id=grant.id,
        role_key=grant.role.key,
        role_name=grant.role.name,
        scope_type=grant.scope_type,
        scope_id=grant.scope_id,
        granted_capabilities=grant.granted_capabilities,
    )


def admin_list_grants_view(
    user_id: uuid.UUID, p: SignedInUser = Depends(_roles_write), db: Session = Depends(get_db)
) -> list[schemas.GrantOut]:
    return [_grant_out(grant) for grant in controls.list_role_grants(db, p, user_id)]


def admin_list_scopes_view(p: SignedInUser = Depends(_regkeys), db: Session = Depends(get_db)) -> schemas.ScopesOut:
    """What a role or a registration key can be limited to."""
    return schemas.ScopesOut(**controls.list_scopes(db, p.institution_id))


def admin_grant_role_view(
    user_id: uuid.UUID, body: schemas.GrantIn, p: SignedInUser = Depends(_roles_write), db: Session = Depends(get_db)
) -> schemas.GrantOut:
    target = controls.user_in_institution(db, p, user_id)
    grant = security.grant_role(
        db, p, target, body.role_key, body.scope_type, body.scope_id, body.granted_capabilities
    )
    db.commit()
    return _grant_out(grant)


def admin_revoke_role_view(
    user_id: uuid.UUID, grant_id: uuid.UUID, p: SignedInUser = Depends(_roles_write), db: Session = Depends(get_db)
) -> Response:
    controls.revoke_role(db, p, user_id, grant_id)
    return Response(status_code=204)


def _role_out(role: Role, capabilities: Iterable[str]) -> schemas.RoleOut:
    return schemas.RoleOut(
        id=role.id,
        key=role.key,
        name=role.name,
        description=role.description,
        is_system=role.is_system,
        default_scope=role.default_scope,
        capabilities=sorted(capabilities),
    )


def admin_list_roles_view(
    p: SignedInUser = Depends(_roles_read), db: Session = Depends(get_db)
) -> list[schemas.RoleOut]:
    return [_role_out(role, role_capabilities(role)) for role in controls.list_roles(db, p.institution_id)]


def admin_create_role_view(
    body: schemas.RoleIn, p: SignedInUser = Depends(_roles_write), db: Session = Depends(get_db)
) -> schemas.RoleOut:
    role = controls.create_custom_role(db, p, body)
    return _role_out(role, [c.capability for c in role.capabilities])


def admin_update_role_caps_view(
    role_id: uuid.UUID, body: schemas.RoleCapsIn, p: SignedInUser = Depends(_roles_write), db: Session = Depends(get_db)
) -> schemas.RoleOut:
    role = controls.update_role_capabilities(db, p, role_id, body.capabilities)
    return _role_out(role, [c.capability for c in role.capabilities])


def admin_list_capabilities_view(p: SignedInUser = Depends(_roles_read)) -> list[schemas.CapabilityOut]:
    return [schemas.CapabilityOut(key=k, name=v) for k, v in sorted(CAPABILITY_CATALOG.items())]


def admin_list_permissions_view(
    p: SignedInUser = Depends(_roles_read), db: Session = Depends(get_db)
) -> dict[str, dict[str, bool]]:
    """This institution's overrides by role key; a role without any is left out."""
    return controls.list_permission_overrides(db, p.institution_id)


def admin_update_permissions_view(
    role_key: str, body: schemas.UIPermissionsIn, p: SignedInUser = Depends(_roles_write), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    if body.reset:
        controls.reset_permission_override(db, p, role_key)
    else:
        controls.update_permission_override(db, p, role_key, body.overrides)
    return schemas.MessageOut(message="Permission overrides updated.")


def admin_institution_settings_view(
    p: SignedInUser = Depends(_inst_manage), db: Session = Depends(get_db)
) -> dict[str, object]:
    return controls.read_institution_settings(db, p.institution_id)


def admin_update_institution_settings_view(
    body: schemas.InstitutionSettingsIn, p: SignedInUser = Depends(_inst_manage), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controls.update_institution_settings(db, p, body.settings)
    return schemas.MessageOut(message="Institution settings updated.")


# Feature 19 — project boards


def board_sections(p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    return controls.board_sections(db, p)


def list_boards(p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    return controls.list_boards(db, p)


def create_board(body: schemas.BoardCreate, p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    result = controls.create_board(db, p, body)
    db.commit()
    return result


def board_detail(board_id: uuid.UUID, p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    return controls.board_detail(db, p, board_id)


def board_columns(board_id: uuid.UUID, body: schemas.BoardLayout,
                  p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    result = controls.update_columns(db, p, board_id, body)
    db.commit()
    return result


def board_activity(board_id: uuid.UUID, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                   p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    return controls.board_activity(db, p, board_id, offset, limit)


def create_card(board_id: uuid.UUID, body: schemas.CardCreate,
                p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    result = controls.create_card(db, p, board_id, body)
    db.commit()
    return result


def edit_card(board_id: uuid.UUID, card_id: uuid.UUID, body: schemas.CardUpdate,
              p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    result = controls.update_card(db, p, board_id, card_id, body)
    db.commit()
    return result


def delete_card(board_id: uuid.UUID, card_id: uuid.UUID,
                p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    controls.delete_card(db, p, board_id, card_id)
    db.commit()
    return Response(status_code=204)


def comment_card(board_id: uuid.UUID, card_id: uuid.UUID, body: schemas.CardComment,
                 p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    result = controls.comment_card(db, p, board_id, card_id, body)
    db.commit()
    return result


def attach_file(board_id: uuid.UUID, card_id: uuid.UUID, file: UploadFile,
                p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    result = controls.attach_file(db, p, board_id, card_id, file)
    db.commit()
    return result


def download_file(board_id: uuid.UUID, card_id: uuid.UUID, attachment_id: uuid.UUID,
                  p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    file = controls.card_file(db, p, board_id, card_id, attachment_id)
    return Response(file.content, media_type="application/octet-stream", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(file.filename, safe=""),
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


def remove_file(board_id: uuid.UUID, card_id: uuid.UUID, attachment_id: uuid.UUID,
                p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    controls.remove_card_file(db, p, board_id, card_id, attachment_id)
    db.commit()
    return Response(status_code=204)


def project_calendar(start: AwareDatetime | None = None, end: AwareDatetime | None = None,
                     p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    """Team card deadlines in the interval [start, end)."""
    return controls.project_calendar(db, p, start, end)


# Feature 22 — early warning


def _keep_private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


def list_advisor_assignments(p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    """The institution's active advisor/student assignments."""
    return controls.list_advisor_links(db, p)


def advisor_assignment(body: schemas.AdvisorLink, p: SignedInUser = Depends(get_principal),
                       db: Session = Depends(get_db)):
    """Activate or revoke one advisor/student assignment."""
    result = controls.set_advisor_link(db, p, body)
    db.commit()
    return result


def progress_import(body: schemas.ProgressImport, p: SignedInUser = Depends(get_principal),
                    db: Session = Depends(get_db)):
    """Sync complete LMS progress observations for a term."""
    result = controls.import_progress(db, p, body)
    db.commit()
    return result


def warning_list(
    response: Response,
    term_id: uuid.UUID | None = None,
    level: Literal["Low", "Medium", "High", "Unscored"] | None = None,
    days: int = Query(42, ge=1, le=366),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    p: SignedInUser = Depends(get_principal),
    db: Session = Depends(get_db),
):
    """List accessible students by descending score. Unscored students appear last."""
    _keep_private(response)
    wanted = controls.WarningFilter(term_id=term_id, days=days, level=level, offset=offset, limit=limit)
    result = controls.early_warnings(db, p, wanted)
    db.commit()
    return result


def student_warning(
    student_id: uuid.UUID,
    response: Response,
    term_id: uuid.UUID | None = None,
    days: int = Query(42, ge=1, le=366),
    p: SignedInUser = Depends(get_principal),
    db: Session = Depends(get_db),
):
    """Return a student's score, explanations and support options within the caller's scope."""
    _keep_private(response)
    wanted = controls.WarningFilter(term_id=term_id, student_id=student_id, days=days)
    result = controls.early_warnings(db, p, wanted)
    db.commit()
    return result["students"][0]


def personal_workloads(response: Response, p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    """Return the caller's private workload score for each currently assigned role."""
    _keep_private(response)
    return controls.personal_warnings(db, p)


def update_personal_workload(role_key: str, body: schemas.WeeklyWorkload, response: Response,
                             p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    """Replace this week's workload snapshot for one of your roles."""
    _keep_private(response)
    result = controls.save_personal_warning(db, p, role_key, body)
    db.commit()
    return result


def list_warning_shares(response: Response, p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    _keep_private(response)
    return controls.list_warning_shares(db, p)


def share_warning(body: schemas.ShareWarning, response: Response,
                  p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    """Give a named staff member temporary access to your academic warning summary."""
    _keep_private(response)
    result = controls.share_warning(db, p, body)
    db.commit()
    return result


def revoke_warning_share(grant_id: uuid.UUID, response: Response,
                         p: SignedInUser = Depends(get_principal), db: Session = Depends(get_db)):
    _keep_private(response)
    result = controls.revoke_warning_share(db, p, grant_id)
    db.commit()
    return result


# ==================================================================================================
# F04 HTTP input, responses and transaction boundaries.
# ==================================================================================================


DB = Depends(get_db)
Json = dict[str, Any]


def course_caller(identity: SignedInUser = Depends(get_principal), db: Session = DB) -> Principal:
    return academic_principal(db, identity)


P = Depends(course_caller)


def departments(p: Principal = P, db: Session = DB) -> Any:
    return courses.departments(db, p)


def cohorts(p: Principal = P, db: Session = DB) -> Any:
    return courses.cohorts(db, p)


def terms(p: Principal = P, db: Session = DB) -> Any:
    return courses.terms(db, p)


def create_term(body: schemas.TermIn, p: Principal = P, db: Session = DB) -> Any:
    term = courses.create_term(db, p, body.model_dump())
    db.commit()
    return term


def update_term(term_id: uuid.UUID, body: schemas.TermPatch, p: Principal = P, db: Session = DB) -> Any:
    term = courses.update_term(db, p, term_id, body.model_dump(exclude_unset=True, exclude_none=True))
    db.commit()
    return term


def archive_term(term_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Any:
    term = courses.archive_term(db, p, term_id)
    db.commit()
    return term


def create_holiday(body: schemas.HolidayIn, p: Principal = P, db: Session = DB) -> Any:
    holiday = courses.create_holiday(db, p, body.day, body.name)
    db.commit()
    return holiday


def delete_holiday(holiday_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    courses.delete_holiday(db, p, holiday_id)
    db.commit()
    return Response(status_code=204)


def terms_overview(p: Principal = P, db: Session = DB) -> Json:
    return courses.terms_overview(db, p)


def semester(p: Principal = P, db: Session = DB) -> Json:
    return courses.semester(db, p)


def course_list(p: Principal = P, db: Session = DB) -> Any:
    return courses.managed_courses(db, p)


def create_course(body: schemas.CourseIn, p: Principal = P, db: Session = DB) -> Any:
    out = courses.create_course(db, p, body.model_dump())
    db.commit()
    return out


def create_section(course_id: uuid.UUID, body: schemas.SectionIn, p: Principal = P, db: Session = DB) -> Any:
    out = courses.create_section(db, p, course_id, body.code, body.cohort_id, [m.model_dump() for m in body.schedule])
    db.commit()
    return out


def roster(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Any:
    return courses.section_roster(db, p, section_id)


def enroll(section_id: uuid.UUID, body: schemas.EnrollIn, p: Principal = P, db: Session = DB) -> Json:
    out = courses.enroll_by_email(db, p, section_id, str(body.email))
    db.commit()
    return out


def drop(section_id: uuid.UUID, student_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    courses.drop_student(db, p, section_id, student_id)
    db.commit()
    return Response(status_code=204)


async def import_roster(
    section_id: uuid.UUID,
    file: UploadFile = File(...),
    dry_run: bool = Query(False),
    p: Principal = P,
    db: Session = DB,
) -> Any:
    content = await read_upload_limited(file, 1024 * 1024, "Keep roster files under 1 MB.")
    report = await run_in_threadpool(courses.import_roster, db, p, section_id, content, dry_run)
    if report["applied"]:  # validation errors mean nothing was written
        await run_in_threadpool(db.commit)
    return report


def staff(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Any:
    return courses.section_staff(db, p, section_id)


def set_staff(section_id: uuid.UUID, body: schemas.StaffIn, p: Principal = P, db: Session = DB) -> Any:
    out = courses.set_section_staff(db, p, section_id, str(body.email), body.role_key, body.granted_capabilities)
    db.commit()
    return out


def remove_staff(
    section_id: uuid.UUID,
    user_id: uuid.UUID,
    role_key: Literal["instructor", "teaching_assistant"] = Query(...),
    p: Principal = P,
    db: Session = DB,
) -> Response:
    courses.remove_section_staff(db, p, section_id, user_id, role_key)
    db.commit()
    return Response(status_code=204)


def my_courses(p: Principal = P, db: Session = DB) -> list[Json]:
    return courses.my_courses(db, p)


def course_catalog(p: Principal = P, db: Session = DB) -> list[Json]:
    return courses.course_catalog(db, p)


def course_detail(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return courses.course_detail(db, p, section_id)


def self_enroll(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = courses.self_enroll(db, p, section_id)
    db.commit()
    return out


def course_modules(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> list[Json]:
    return courses.course_modules(db, p, section_id)


def complete_lesson(lesson_id: uuid.UUID, body: schemas.LessonIn, p: Principal = P, db: Session = DB) -> Json:
    out = courses.complete_lesson(db, p, lesson_id, body.done)
    db.commit()
    return out


# ==================================================================================================
# The audit log and the administrator's page (feature 25)
# ==================================================================================================


def audit_logs(p: Principal = P, db: Session = DB) -> list[Json]:
    return administration.audit_logs(db, p)


def admin_overview(p: Principal = P, db: Session = DB) -> Json:
    return administration.admin_overview(db, p)


# ==================================================================================================
# An advisor's students (feature 29)
# ==================================================================================================


def advisees(p: Principal = P, db: Session = DB) -> list[Json]:
    return analytics.advisees(db, p)


def add_intervention(student_id: uuid.UUID, body: schemas.InterventionIn, p: Principal = P, db: Session = DB) -> Json:
    out = analytics.add_intervention(db, p, student_id, body.model_dump())
    db.commit()
    return out


# ==================================================================================================
# Progress and hand-in numbers for the web pages (feature 21)
# ==================================================================================================


def submission_analytics(p: Principal = P, db: Session = DB) -> Json:
    return analytics.submission_analytics(db, p)


def study_hours(p: Principal = P, db: Session = DB) -> list[Json]:
    return analytics.study_hours(db, p)


def monthly_activity(p: Principal = P, db: Session = DB) -> list[Json]:
    return analytics.monthly_activity(db, p)


def recent_activity(p: Principal = P, db: Session = DB) -> list[Json]:
    return analytics.recent_activity(db, p)


def department_performance(p: Principal = P, db: Session = DB) -> list[Json]:
    return analytics.department_performance(db, p)


# ==================================================================================================
# HTTP endpoints for course structure and F5 assessment management.
# ==================================================================================================


def post_course(data: CourseCreate, db: Session = Depends(get_db), p: SignedInUser = Depends(get_principal)):
    return courses.create_academic_course(db, data, p)


def get_courses(db: Session = Depends(get_db), p: SignedInUser = Depends(get_principal)):
    return courses.list_academic_courses(db, p)


def post_section(course_id: uuid.UUID, data: SectionCreate, db: Session = Depends(get_db), p: SignedInUser = Depends(get_principal)):
    return courses.create_academic_section(db, course_id, data, p)


def post_enrollment(section_id: uuid.UUID, data: EnrollmentCreate, db: Session = Depends(get_db), p: SignedInUser = Depends(get_principal)):
    enrollment = courses.enroll_academic_student(db, section_id, data.student_id, p)
    return {"id": str(enrollment.id), "section_id": str(enrollment.section_id), "student_id": str(enrollment.student_id), "status": enrollment.status}


def post_assessment(section_id: uuid.UUID, data: AssessmentCreate, db: Session = Depends(get_db), p: SignedInUser = Depends(get_principal)):
    return courses.create_academic_assessment(db, section_id, data, p)


def get_assessments(section_id: uuid.UUID, db: Session = Depends(get_db), p: SignedInUser = Depends(get_principal)):
    return courses.list_academic_assessments(db, section_id, p)


def patch_assessment(assessment_id: uuid.UUID, data: AssessmentUpdate, db: Session = Depends(get_db), p: SignedInUser = Depends(get_principal)):
    return courses.update_academic_assessment(db, assessment_id, data, p)


def remove_assessment(assessment_id: uuid.UUID, db: Session = Depends(get_db), p: SignedInUser = Depends(get_principal)):
    courses.delete_academic_assessment(db, assessment_id, p)
    return MessageOut(message="Assessment deleted.")


# ==================================================================================================
# Assessments for the web pages (feature 5)
# ==================================================================================================


def get_assessment(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return assessments.get_assessment(db, p, assessment_id)


def update_assessment(
    assessment_id: uuid.UUID, body: schemas.AssessmentPatch, p: Principal = P, db: Session = DB
) -> Json:
    changes = body.model_dump(
        exclude_unset=True, exclude={"expected_version", "confirm_reschedule", "confirm_warnings", "late_policy"}
    )
    out = assessments.update_assessment(
        db,
        p,
        assessment_id,
        body.expected_version,
        changes,
        body.late_policy.model_dump() if body.late_policy else None,
        body.confirm_reschedule,
        body.confirm_warnings,
    )
    db.commit()
    return out


def publish_assessment(assessment_id: uuid.UUID, body: schemas.PublishIn, p: Principal = P, db: Session = DB) -> Json:
    a, _ = assessments.publish_assessment(db, p, assessment_id, body.publish_at, body.confirm_warnings)
    db.commit()
    return assessments.assessment_detail(db, a)


def cancel_assessment(assessment_id: uuid.UUID, body: LongReasonIn, p: Principal = P, db: Session = DB) -> Json:
    out = assessments.cancel_assessment(db, p, assessment_id, body.reason)
    db.commit()
    return out


def staff_assessments(p: Principal = P, db: Session = DB) -> list[Json]:
    return assessments.staff_assessments(db, p)


def create_assessment(body: schemas.UIAssessmentIn, p: Principal = P, db: Session = DB) -> Json:
    out = assessments.create_assessment_from_ui(db, p, body.model_dump())
    db.commit()
    return out


def my_assignments(p: Principal = P, db: Session = DB) -> list[Json]:
    return assessments.my_assignments(db, p)


def my_assignment(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return assessments.my_assignment(db, p, assessment_id)


# ==================================================================================================
# Balancing work between courses (feature 15)
# ==================================================================================================


def instructor_workload(p: Principal = P, db: Session = DB) -> list[Json]:
    return balancing.instructor_workload(db, p)


def deadline_swaps(p: Principal = P, db: Session = DB) -> list[Json]:
    return balancing.deadline_swaps(db, p)


def review_swap(swap_id: uuid.UUID, body: schemas.SwapReviewIn, p: Principal = P, db: Session = DB) -> Json:
    out = balancing.review_swap(db, p, swap_id, body.decision, body.comment)
    db.commit()
    return out


def deadline_distribution(p: Principal = P, db: Session = DB) -> list[Json]:
    return balancing.deadline_distribution(db, p)


# ==================================================================================================
# F06 unified calendar and iCalendar download.
# ==================================================================================================


def calendar_events(p: Principal = Depends(course_caller), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return calendar.calendar_events(db, p)


def calendar_ics(p: Principal = Depends(course_caller), db: Session = Depends(get_db)) -> Response:
    return Response(
        calendar.calendar_ics(db, p).encode(),
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="deadlines.ics"'},
    )


# ==================================================================================================
# A person's own Google or Outlook calendar (feature 24)
# ==================================================================================================


def calendar_connections(p: Principal = P, db: Session = DB) -> list[Json]:
    return calendar.calendar_connections(db, p)


def calendar_providers(p: Principal = P) -> list[dict[str, str]]:
    return calendar.calendar_providers()


def calendar_connect_start(
    provider: Literal["google", "microsoft"], response: Response, p: Principal = P
) -> schemas.UrlOut:
    url, binder = calendar.calendar_connect_start(p, provider)
    set_oauth_cookie(response, binder, OAUTH_CALENDAR_COOKIE, CALENDAR_COOKIE_PATH)
    return schemas.UrlOut(url=url)


def calendar_connect(
    body: schemas.CalendarConnectIn, request: Request, response: Response, p: Principal = P, db: Session = DB
) -> Json:
    out = calendar.calendar_connect(
        db, p, body.provider, body.authorization_code, body.state, request.cookies.get(OAUTH_CALENDAR_COOKIE)
    )
    db.commit()
    clear_oauth_cookie(response, OAUTH_CALENDAR_COOKIE, CALENDAR_COOKIE_PATH)
    return out


def sync_calendar(connection_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = calendar.sync_calendar(db, p, connection_id)
    db.commit()
    return out


def revoke_calendar(connection_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = calendar.revoke_calendar(db, p, connection_id)
    db.commit()
    return out


# ==================================================================================================
# Deadlines that clash (feature 13)
# ==================================================================================================


def clash_alerts(p: Principal = P, db: Session = DB) -> list[Json]:
    return balancing.clash_alerts(db, p)


# ==================================================================================================
# Announcements and discussions for the web pages (feature 20)
# ==================================================================================================


def announcements(p: Principal = P, db: Session = DB) -> list[Json]:
    return community.announcements(db, p)


def create_announcement(body: schemas.AnnouncementIn, p: Principal = P, db: Session = DB) -> Json:
    out = community.create_announcement(db, p, body.course_id, body.title, body.body, body.pinned, body.publish_at)
    db.commit()
    return out


def discussions(p: Principal = P, db: Session = DB) -> list[Json]:
    return community.discussions(db, p)


def create_discussion(body: schemas.DiscussionIn, p: Principal = P, db: Session = DB) -> Json:
    out = community.create_discussion(db, p, body.assignment_id, body.title, body.body, body.tags)
    db.commit()
    return out


def reply_discussion(thread_id: uuid.UUID, body: schemas.ReplyIn, p: Principal = P, db: Session = DB) -> Json:
    out = community.reply_discussion(db, p, thread_id, body.text)
    db.commit()
    return out


def like_discussion(thread_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = community.like_discussion(db, p, thread_id)
    db.commit()
    return out


def view_discussion(thread_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = community.view_discussion(db, p, thread_id)
    db.commit()
    return out


def accept_reply(thread_id: uuid.UUID, body: schemas.AcceptReplyIn, p: Principal = P, db: Session = DB) -> Json:
    out = community.accept_reply(db, p, thread_id, body.reply_id)
    db.commit()
    return out


# ==================================================================================================
# HTTP endpoints for F11 (Personal Workload Dashboard).
# ==================================================================================================


def get_my_dashboard(
    student_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return dashboard.get_personal_dashboard(db, student_id, p)


# ==================================================================================================
# HTTP endpoints for F20
# ==================================================================================================


def post_announcement(
    data: AnnouncementCreate,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return community.create_academic_announcement(db, data, p)


def get_announcements(
    scope_type: str | None = Query(default=None),
    scope_id: uuid.UUID | None = Query(default=None),
    include_scheduled: bool = Query(default=False),
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return community.list_academic_announcements(db, p, scope_type, scope_id, include_scheduled)


def patch_announcement(
    announcement_id: uuid.UUID,
    data: AnnouncementUpdate,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return community.update_academic_announcement(db, announcement_id, data, p)


def post_thread(
    assessment_id: uuid.UUID,
    data: ThreadCreate,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return community.create_thread(db, assessment_id, data, p)


def get_threads(
    assessment_id: uuid.UUID,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return community.list_threads(db, assessment_id, p)


def post_reply(
    thread_id: uuid.UUID,
    data: ReplyCreate,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return community.create_reply(db, thread_id, data, p)


def get_replies(
    thread_id: uuid.UUID,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return community.list_replies(db, thread_id, p)


def patch_accept_answer(
    reply_id: uuid.UUID,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return community.accept_answer(db, reply_id, p)


def patch_moderate_reply(
    reply_id: uuid.UUID,
    data: ReplyModerate,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return community.moderate_reply(db, reply_id, data, p)


# ==================================================================================================
# Alerts about students who may need support (feature 18)
# ==================================================================================================


def alerts(p: Principal = P, db: Session = DB) -> list[Json]:
    return analytics.alerts(db, p)


def acknowledge_alert(alert_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = analytics.acknowledge_alert(db, p, alert_id)
    db.commit()
    return out


# ==================================================================================================
# app.views.estimate_routes
# ==================================================================================================


def my_estimate(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return courses.my_estimate(db, p, assessment_id)


def set_my_estimate(
    assessment_id: uuid.UUID, body: schemas.EstimateIn, p: Principal = P, db: Session = DB
) -> Json:
    out = courses.set_my_estimate(db, p, assessment_id, body.hours, body.note)
    db.commit()
    return out


def estimate_summary(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return courses.estimate_summary(db, p, assessment_id)


# ==================================================================================================
# The exam timetable (feature 27)
# ==================================================================================================


def exams(p: Principal = P, db: Session = DB) -> list[Json]:
    return assessments.exams(db, p)


def schedule_exam(body: schemas.ExamIn, p: Principal = P, db: Session = DB) -> Json:
    out = assessments.schedule_exam(db, p, body.model_dump())
    db.commit()
    return out


def publish_exam_timetable(body: schemas.ConfirmIn, p: Principal = P, db: Session = DB) -> Json:
    out = assessments.publish_exam_timetable(db, p, body.confirm)
    db.commit()
    return out


# ==================================================================================================
# Extension requests for the web pages (feature 7)
# ==================================================================================================


def extensions(p: Principal = P, db: Session = DB) -> list[Json]:
    return assessments.list_extensions(db, p)


def request_extension(body: schemas.ExtensionAskIn, p: Principal = P, db: Session = DB) -> Json:
    out = assessments.request_extension(db, p, body.assignment_id, body.reason, body.requested_deadline, body.file_ids)
    db.commit()
    return out


def review_extension(
    request_id: uuid.UUID, body: schemas.ExtensionReviewIn, p: Principal = P, db: Session = DB
) -> Json:
    out = assessments.review_extension(db, p, request_id, body.decision, body.comment, body.approved_deadline)
    db.commit()
    return out


def withdraw_extension(request_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = assessments.withdraw_extension(db, p, request_id)
    db.commit()
    return out


def advise_extension(
    request_id: uuid.UUID, body: schemas.ExtensionAdviseIn, p: Principal = P, db: Session = DB
) -> Json:
    out = assessments.advise_extension(db, p, request_id, body.recommendation, body.comment)
    db.commit()
    return out


def advisee_extensions(p: Principal = P, db: Session = DB) -> list[Json]:
    return assessments.advisee_extensions(db, p)


def support_disputes(p: Principal = P, db: Session = DB) -> list[Json]:
    out = assessments.support_disputes(db, p)
    db.commit()  # the view is audited
    return out


# ==================================================================================================
# HTTP endpoints for F7 (extensions) and F8 (late policies & submissions).
# ==================================================================================================


def post_extension(
    assessment_id: uuid.UUID,
    data: ExtensionRequestCreate,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return assessments.create_extension_request(db, assessment_id, data, p)


def get_my_extensions(db: Session = Depends(get_db), p: SignedInUser = Depends(get_principal)):
    return assessments.list_my_extensions(db, p)


def get_assessment_extensions(
    assessment_id: uuid.UUID,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return assessments.list_assessment_extensions(db, assessment_id, p)


def patch_extension_review(
    request_id: uuid.UUID,
    data: ExtensionReview,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return assessments.review_extension_request(db, request_id, data, p)


def put_late_policy(
    assessment_id: uuid.UUID,
    data: LatePolicyUpsert,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return assessments.upsert_late_policy(db, assessment_id, data, p)


def post_submission(
    assessment_id: uuid.UUID,
    data: SubmissionCreate,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return assessments.submit_work(db, assessment_id, data, p)


def patch_grade(
    submission_id: uuid.UUID,
    data: SubmissionGrade,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return assessments.grade_academic_submission(db, submission_id, data, p)


def patch_waive_penalty(
    submission_id: uuid.UUID,
    data: PenaltyWaiver,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    return assessments.waive_submission_penalty(db, submission_id, data, p)


# ==================================================================================================
# Task boards for the web pages (feature 19)
# ==================================================================================================


def kanban_projects(p: Principal = P, db: Session = DB) -> list[Json]:
    return community.kanban_projects(db, p)


def update_project_roles(board_id: uuid.UUID, body: schemas.ProjectRolesIn, p: Principal = P, db: Session = DB) -> Json:
    out = community.update_project_roles(db, p, board_id, body.role_requirements, body.member_roles)
    db.commit()
    return out


def kanban_tasks(p: Principal = P, db: Session = DB) -> list[Json]:
    return community.kanban_tasks(db, p)


def kanban_activity(p: Principal = P, db: Session = DB) -> list[Json]:
    return community.kanban_activity(db, p)


def create_kanban_card(body: schemas.CardIn, p: Principal = P, db: Session = DB) -> Json:
    out = community.create_card(db, p, body.model_dump())
    db.commit()
    return out


def move_card(card_id: uuid.UUID, body: schemas.ColumnIn, p: Principal = P, db: Session = DB) -> Json:
    out = community.move_card(db, p, card_id, body.column)
    db.commit()
    return out


def update_card(card_id: uuid.UUID, body: schemas.CardPatch, p: Principal = P, db: Session = DB) -> Json:
    out = community.update_card(db, p, card_id, body.model_dump(exclude_unset=True))
    db.commit()
    return out


def delete_kanban_card(card_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = community.delete_card(db, p, card_id)
    db.commit()
    return out


# ==================================================================================================
# Messages between people (feature 20)
# ==================================================================================================


def directory(q: str = Query("", max_length=100), p: Principal = P, db: Session = DB) -> list[Json]:
    return community.directory(db, p, q)


def conversations(p: Principal = P, db: Session = DB) -> list[Json]:
    return community.conversations(db, p)


def start_conversation(body: schemas.ConversationIn, p: Principal = P, db: Session = DB) -> Json:
    out = community.start_conversation(db, p, body.recipient_ids, body.subject, body.body)
    db.commit()
    return out


def messages(conversation_id: uuid.UUID, p: Principal = P, db: Session = DB) -> list[Json]:
    out = community.messages(db, p, conversation_id)
    db.commit()  # marks the conversation read
    return out


def send_message(conversation_id: uuid.UUID, body: schemas.MessageIn, p: Principal = P, db: Session = DB) -> Json:
    out = community.send_message(db, p, conversation_id, body.body)
    db.commit()
    return out


# ==================================================================================================
# F09 milestone endpoints. Keep error translation local to these routes.
# ==================================================================================================


def milestones(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> list[Json]:
    return courses.milestones(db, p, assessment_id)


def add_milestone(
    assessment_id: uuid.UUID, body: schemas.MilestoneIn, p: Principal = P, db: Session = DB
) -> list[Json]:
    out = courses.save_milestone(db, p, body.model_dump(), assessment_id=assessment_id)
    db.commit()
    return out


def edit_milestone(
    milestone_id: uuid.UUID, body: schemas.MilestoneIn, p: Principal = P, db: Session = DB
) -> list[Json]:
    out = courses.save_milestone(db, p, body.model_dump(), milestone_id=milestone_id)
    db.commit()
    return out


# ==================================================================================================
# What a guardian sees of the linked student (feature 26)
# ==================================================================================================


def parent_summary(p: Principal = P, db: Session = DB) -> Json:
    return analytics.parent_summary(db, p)


# ==================================================================================================
# The study planner (feature 14)
# ==================================================================================================


def study_blocks(p: Principal = P, db: Session = DB) -> list[Json]:
    return balancing.study_blocks(db, p)


def generate_plan(p: Principal = P, db: Session = DB) -> list[Json]:
    balancing.regenerate_plan(db, p)
    db.commit()
    return balancing.study_blocks(db, p)


def regenerate_plan(p: Principal = P, db: Session = DB) -> Json:
    out = balancing.regenerate_plan(db, p)
    db.commit()
    return out


def accept_block(block_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = balancing.accept_block(db, p, block_id)
    db.commit()
    return out


def move_block(block_id: uuid.UUID, body: schemas.BlockMoveIn, p: Principal = P, db: Session = DB) -> Json:
    out = balancing.move_block(db, p, block_id, body.date, body.start_time, body.end_time)
    db.commit()
    return out


def delete_block(block_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = balancing.delete_block(db, p, block_id)
    db.commit()
    return out


# ==================================================================================================
# Prediction models, the prediction card of each role, and questions about it (feature 32)
# ==================================================================================================


def ml_models(p: Principal = P, db: Session = DB) -> list[Json]:
    return predictions.ml_models(db, p)


def retrain_models(p: Principal = P, db: Session = DB) -> Json:
    out = predictions.request_retraining(db, p)
    db.commit()
    return out


def role_predictions(role: str, p: Principal = P, db: Session = DB) -> Json:
    return predictions.role_predictions(db, p, role)


def model_chat_info(role: str, p: Principal = P, db: Session = DB) -> Json:
    return predictions.model_chat_info(db, p, role)


def ask_model(role: str, body: schemas.ChatIn, p: Principal = P, db: Session = DB) -> Json:
    return predictions.ask_model(db, p, role, [m.model_dump() for m in body.messages])


# ==================================================================================================
# F03 endpoints use the same bearer principal and database dependency as identity routes.
# ==================================================================================================


CALLER = Depends(get_principal)


def my_profile(p: SignedInUser = CALLER, db: Session = DB) -> dict[str, Any]:
    out = security.my_profile(db, p)
    db.commit()  # last-active timestamp
    return out


def update_profile(
    body: schemas.ProfileIn, p: SignedInUser = CALLER, db: Session = DB
) -> dict[str, Any]:
    out = security.update_profile(db, p, body.model_dump(exclude_unset=True))
    db.commit()
    return out


def get_preferences(p: SignedInUser = CALLER, db: Session = DB) -> Any:
    pref = security.get_preferences(db, p)
    db.commit()  # created with defaults on first read
    return pref


def save_preferences(
    body: schemas.PreferencesModel, p: SignedInUser = CALLER, db: Session = DB
) -> Any:
    pref = security.save_preferences(db, p, body.model_dump())
    db.commit()
    return pref


# ==================================================================================================
# Groups for a group project (feature 19)
# ==================================================================================================


def project_chat(board_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = community.project_chat(db, p, board_id)
    db.commit()  # the chat is created on first open
    return out


def project_groups(p: Principal = P, db: Session = DB) -> list[Json]:
    return community.project_groups(db, p)


def assign_project_groups(
    assessment_id: uuid.UUID, body: schemas.GroupAssignIn, p: Principal = P, db: Session = DB
) -> Json:
    out = community.assign_project_groups(db, p, assessment_id, body.group_size)
    db.commit()
    return out


def move_group_member(assessment_id: uuid.UUID, body: schemas.GroupMoveIn, p: Principal = P, db: Session = DB) -> Json:
    out = community.move_group_member(db, p, assessment_id, body.student_id, body.board_id)
    db.commit()
    return out


# ==================================================================================================
# Notifications and their wording (feature 17)
# ==================================================================================================


def notifications(p: Principal = P, db: Session = DB) -> list[Json]:
    return dashboard.notifications(db, p)


def read_all_notifications(p: Principal = P, db: Session = DB) -> Json:
    out = dashboard.mark_all_notifications_read(db, p)
    db.commit()
    return out


def read_notification(notification_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = dashboard.mark_notification_read(db, p, notification_id)
    db.commit()
    return out


def delete_notification(notification_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = dashboard.delete_notification(db, p, notification_id)
    db.commit()
    return out


def notification_templates(p: Principal = P, db: Session = DB) -> list[Json]:
    return dashboard.notification_templates(db, p)


def update_notification_template(kind: str, body: schemas.TemplateIn, p: Principal = P, db: Session = DB) -> Json:
    out = dashboard.update_notification_template(db, p, kind, body.model_dump(exclude_none=True))
    db.commit()
    return out


def reset_notification_template(kind: str, p: Principal = P, db: Session = DB) -> Json:
    out = dashboard.reset_notification_template(db, p, kind)
    db.commit()
    return out


# ==================================================================================================
# Reports as files (feature 23)
# ==================================================================================================


def reports(p: Principal = P, db: Session = DB) -> list[Json]:
    return analytics.my_reports(db, p)


def request_report(body: schemas.ReportIn, background: BackgroundTasks, p: Principal = P, db: Session = DB) -> Json:
    scope = AnalyticsScope(body.date_from, body.date_to, body.section_id, body.student_id)
    out = analytics.request_report(db, p, body.kind, body.file_format, scope)
    db.commit()
    background.add_task(analytics.build_report_in_background, out["id"])
    return out


def report_students(p: Principal = P, db: Session = DB) -> list[Json]:
    return analytics.report_students(db, p)


def download_report(report_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    filename, media_type, data = analytics.download_report(db, p, report_id)
    db.commit()  # the download is audited
    return attachment(data, filename, media_type)


# ==================================================================================================
# HTTP endpoints for F23
# ==================================================================================================


XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_MIME = "application/pdf"


def download_workload_xlsx(
    student_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    data, filename = analytics.build_student_workload_xlsx(db, student_id, p)
    return StreamingResponse(
        io.BytesIO(data),
        media_type=XLSX_MIME,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def download_workload_pdf(
    student_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    data, filename = analytics.build_student_workload_pdf(db, student_id, p)
    return StreamingResponse(
        io.BytesIO(data),
        media_type=PDF_MIME,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def download_section_submissions_xlsx(
    section_id: uuid.UUID,
    db: Session = Depends(get_db),
    p: SignedInUser = Depends(get_principal),
):
    data, filename = analytics.build_section_submissions_xlsx(db, section_id, p)
    return StreamingResponse(
        io.BytesIO(data),
        media_type=XLSX_MIME,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ==================================================================================================
# Early warning for the web pages (feature 22)
# ==================================================================================================


def students_at_risk(p: Principal = P, db: Session = DB) -> list[Json]:
    out = analytics.students_at_risk(db, p)
    db.commit()  # the view is audited
    return out


def risk_distribution(p: Principal = P, db: Session = DB) -> list[Json]:
    return analytics.risk_distribution(db, p)


# ==================================================================================================
# Users, the permissions of each role and administrators (feature 2)
# ==================================================================================================


def users(p: Principal = P, db: Session = DB) -> list[Json]:
    return administration.list_users(db, p)


def set_user_status(
    user_id: uuid.UUID,
    body: schemas.UserStatusChangeIn,
    p: SignedInUser = Depends(require_capability("users.write")),
    db: Session = DB,
) -> Json:
    return administration.set_user_status(db, p, user_id, body.status, body.reason)


def role_permission_rows(p: Principal = P, db: Session = DB) -> list[Json]:
    return administration.role_permission_rows(db, p)


def role_permissions(role_key: str, p: Principal = P, db: Session = DB) -> Json:
    return administration.role_permissions(db, p, role_key)


def update_role_permissions(role_key: str, body: schemas.PermissionsIn, p: Principal = P, db: Session = DB) -> Json:
    if body.reset:
        out = administration.reset_role_permissions(db, p, role_key)
    else:
        out = administration.update_role_permissions(db, p, role_key, body.overrides)
    db.commit()
    return out


def super_admin(p: Principal = P, db: Session = DB) -> Json:
    return administration.super_admin_overview(db, p)


def grant_admin(
    body: schemas.AdminGrantIn, p: Principal = P, actor: SignedInUser = Depends(get_principal), db: Session = DB
) -> Json:
    out = administration.grant_admin(db, p, actor, body.email, body.role)
    db.commit()
    return out


def revoke_admin(
    user_id: uuid.UUID,
    role: str = Query(max_length=20),
    p: Principal = P,
    actor: SignedInUser = Depends(get_principal),
    db: Session = DB,
) -> Json:
    out = administration.revoke_admin(db, p, actor, user_id, role)
    db.commit()
    return out


# ==================================================================================================
# Institution settings, the audit log and the numbers for administrators (feature 25)
# ==================================================================================================


def settings(p: Principal = P, db: Session = DB) -> list[Json]:
    return security.settings_rows(db, p)


def update_setting(key: str, body: schemas.SettingIn, p: Principal = P, db: Session = DB) -> Json:
    out = security.update_setting(db, p, key, body.value)
    db.commit()
    return out


def reset_setting(key: str, p: Principal = P, db: Session = DB) -> Json:
    out = security.reset_setting(db, p, key)
    db.commit()
    return out


def system_thresholds(p: Principal = P, db: Session = DB) -> list[Json]:
    return security.system_thresholds(db, p)


def update_threshold(threshold_id: str, body: schemas.ThresholdIn, p: Principal = P, db: Session = DB) -> Json:
    out = security.update_threshold(db, p, threshold_id, body.value)
    db.commit()
    return out


# ==================================================================================================
# Sign-up keys and family codes on the web pages (feature 31)
# ==================================================================================================


def registration_keys(p: Principal = P, db: Session = DB) -> list[Json]:
    return administration.registration_keys(db, p)


def create_registration_key(
    body: schemas.SignupKeyIn, p: Principal = P, actor: SignedInUser = Depends(get_principal), db: Session = DB
) -> Json:
    out = administration.create_registration_key(db, p, actor, body.role, body.note, body.max_uses, body.expires_in_days)
    db.commit()
    return out


def revoke_registration_key(
    key_id: uuid.UUID, p: Principal = P, actor: SignedInUser = Depends(get_principal), db: Session = DB
) -> Json:
    out = administration.revoke_registration_key(db, p, actor, key_id)
    db.commit()
    return out


def delete_registration_key(key_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = administration.delete_registration_key(db, p, key_id)
    db.commit()
    return out


def family_invites(p: Principal = P, db: Session = DB) -> list[Json]:
    return administration.family_invites(db, p)


def create_family_invite(body: schemas.FamilyInviteIn, p: Principal = P, db: Session = DB) -> Json:
    out = administration.create_family_invite(db, p, body.guardian_email, body.relation, body.permitted_fields)
    db.commit()
    return out


def revoke_family_invite(invite_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = administration.revoke_family_invite(db, p, invite_id)
    db.commit()
    return out


# ==================================================================================================
# A student's workload and the averages staff see (features 11 and 12)
# ==================================================================================================


def workload_by_course(p: Principal = P, db: Session = DB) -> list[Json]:
    return dashboard.workload_by_course(db, p)


def workload_cells(p: Principal = P, db: Session = DB) -> list[Json]:
    return dashboard.workload_cells(db, p)


def workload_calendar(month: str | None = Query(None, max_length=7), p: Principal = P, db: Session = DB) -> Json:
    return dashboard.workload_calendar(db, p, month)


def workload_week(week: str | None = Query(None, max_length=10), p: Principal = P, db: Session = DB) -> Json:
    return dashboard.workload_week(db, p, week)


def workload_monthly(p: Principal = P, db: Session = DB) -> Json:
    return dashboard.workload_monthly(db, p)


def coordinator_calendar(month: str | None = Query(None, max_length=7), p: Principal = P, db: Session = DB) -> Json:
    return dashboard.coordinator_calendar(db, p, month)


def coordinator_heatmap(
    week: str | None = Query(None, max_length=10), p: Principal = P, db: Session = DB
) -> list[Json]:
    return dashboard.coordinator_heatmap(db, p, week)


# ==================================================================================================
# Submissions, marks and late penalties for the web pages, and uploaded files (feature 8)
# ==================================================================================================


async def upload_file(
    purpose: Literal["submission", "extension", "card", "post", "assessment"] = Form(...),
    file: UploadFile = File(...),
    p: Principal = P,
    db: Session = DB,
) -> Any:
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = await read_upload_limited(file, limit, f"Files must be under {get_settings().max_upload_mb} MB.")
    stored = await run_in_threadpool(assessments.upload_file, db, p, purpose, file.filename or "upload", data)
    await run_in_threadpool(db.commit)
    return stored


def download_submission_file(file_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    stored, data = assessments.download_file(db, p, file_id)
    return attachment(data, stored.original_name, stored.content_type)


def submit(assessment_id: uuid.UUID, body: schemas.SubmitIn, p: Principal = P, db: Session = DB) -> Json:
    out = assessments.submit_assignment(db, p, assessment_id, body.note, body.file_id)
    db.commit()
    return out


def submissions(p: Principal = P, db: Session = DB) -> list[Json]:
    return assessments.list_submissions(db, p)


def grading_queue(p: Principal = P, db: Session = DB) -> list[Json]:
    return assessments.grading_queue(db, p)


def grade(submission_id: uuid.UUID, body: schemas.GradeIn, p: Principal = P, db: Session = DB) -> Json:
    out = assessments.grade_submission(db, p, submission_id, body.marks, body.feedback)
    db.commit()
    return out


def waive_penalty(submission_id: uuid.UUID, body: LongReasonIn, p: Principal = P, db: Session = DB) -> Json:
    out = assessments.waive_penalty(db, p, submission_id, body.reason)
    db.commit()
    return out


def set_late_policy(assessment_id: uuid.UUID, body: LatePolicyValues, p: Principal = P, db: Session = DB) -> Json:
    out = assessments.set_late_policy(db, p, assessment_id, body.model_dump())
    db.commit()
    return out


def late_submissions(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> list[Json]:
    return assessments.late_submissions(db, p, assessment_id)


# ==================================================================================================
# Support tickets (feature 28)
# ==================================================================================================


def tickets(p: Principal = P, db: Session = DB) -> list[Json]:
    return administration.tickets(db, p)


def create_ticket(body: schemas.TicketIn, p: Principal = P, db: Session = DB) -> Json:
    out = administration.create_ticket(db, p, body.subject, body.description, body.category, body.priority)
    db.commit()
    return out


def reply_ticket(ticket_id: uuid.UUID, body: schemas.TicketReplyIn, p: Principal = P, db: Session = DB) -> Json:
    out = administration.reply_ticket(db, p, ticket_id, body.text, body.internal)
    db.commit()
    return out


def set_ticket_status(ticket_id: uuid.UUID, body: schemas.TicketStatusIn, p: Principal = P, db: Session = DB) -> Json:
    out = administration.set_ticket_status(db, p, ticket_id, body.status)
    db.commit()
    return out


def support_user_lookup(q: str = Query("", max_length=80), p: Principal = P, db: Session = DB) -> list[Json]:
    out = administration.support_user_lookup(db, p, q)
    db.commit()  # the lookup is audited
    return out


# ==================================================================================================
# Time tracking (feature 16)
# ==================================================================================================


def timer_sessions(p: Principal = P, db: Session = DB) -> list[Json]:
    return balancing.timer_sessions(db, p)


def log_timer_session(body: schemas.TimerIn, p: Principal = P, db: Session = DB) -> Json:
    out = balancing.log_timer_session(db, p, body.task_id, body.minutes, body.mode, body.task_title, body.date)
    db.commit()
    return out


def advisee_time_tracking(
    student_id: uuid.UUID, days: int = Query(28, ge=7, le=120), p: Principal = P, db: Session = DB
) -> Json:
    out = balancing.advisee_time_tracking(db, p, student_id, days)
    db.commit()  # the read is audited
    return out
