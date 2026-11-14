"""Routes under /auth: sign-in, refresh, sessions, MFA, password reset, email verification, SSO and sign-up."""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from sqlalchemy.orm import Session

from app import middleware
from app.config import get_settings
from app.controllers import (
    actions,
    constants,
    queries,
)
from app.controllers.domains import (
    courses,
    identity,
    self_signup,
)
from app.controllers.permissions import (
    Principal,
)
from app.controllers.providers import sso
from app.database import get_db
from app.security import client_ip, get_principal
from app.utils import (
    NotAuthenticated,
)
from app.views import schemas
from app.views.dependencies import (
    J,
)
from app.views.sessions import (
    OAUTH_SSO_COOKIE,
    REFRESH_COOKIE,
    _clear_cookies,
    _login_out,
    _refresh_from_request,
    _set_oauth_cookie,
    _set_session_cookies,
    _token_out,
)

# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
# Controllers: authentication, 2FA, sessions, password reset.
#
# Browser session design (ADR-0002):
# - Access token (15 min) returned in the JSON body; the SPA keeps it in memory.
# - Refresh token in an HttpOnly, Secure, SameSite=Strict cookie scoped to
#   /api/v1/auth. Rotated on every refresh.
# - Double-submit CSRF token: non-HttpOnly `lms_csrf` cookie + `X-CSRF-Token`
#   header, required on cookie-authenticated state-changing auth calls.
router = APIRouter(prefix="/auth", tags=["auth"])


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/login", response_model=schemas.LoginOut)
def login(
    body: schemas.LoginIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.LoginOut:
    out = identity.login(db, body.email, body.password, client_ip(request), request.headers.get("user-agent"))
    return _login_out(response, out)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.get("/demo-mode")
def demo_mode() -> dict[str, Any]:
    """Whether one-click demo sign-in is available (never in production)."""
    on = identity.demo_enabled()
    return {"enabled": on, "roles": list(constants.DEMO_PERSONAS) if on else []}


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/demo-token", response_model=schemas.TokenOut)
def demo_token(
    body: schemas.UIDemoTokenIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.TokenOut:
    pair = identity.demo_session(db, body.role, client_ip(request), request.headers.get("user-agent"))
    db.commit()
    return _token_out(response, pair)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/mfa/verify", response_model=schemas.TokenOut)
def mfa_verify(
    body: schemas.MfaVerifyIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.TokenOut:
    pair = identity.verify_mfa(
        db, body.mfa_token, body.method, body.code, client_ip(request), request.headers.get("user-agent")
    )
    return _token_out(response, pair)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/mfa/send-code", response_model=schemas.MessageOut, status_code=202)
def mfa_send_code(body: schemas.SendCodeIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    middleware.enforce_email_send("otp:" + body.mfa_token[-24:], client_ip(request))
    identity.send_otp(db, body.mfa_token, body.channel)
    db.commit()
    return schemas.MessageOut(message="Code sent. It expires in 10 minutes.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.post("/mfa/enrollment/start", response_model=schemas.TotpStartOut)
def enrollment_start(body: schemas.MfaTokenIn, db: Session = Depends(get_db)) -> schemas.TotpStartOut:
    user = courses.enrollment_user(db, body.mfa_token)
    return schemas.TotpStartOut(**identity.totp_begin(db, user))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.post("/mfa/enrollment/confirm", response_model=schemas.EnrollConfirmOut)
def enrollment_confirm(
    body: schemas.EnrollConfirmIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.EnrollConfirmOut:
    user = courses.enrollment_user(db, body.mfa_token)
    codes = identity.totp_confirm(db, user, body.code, client_ip(request))
    pair = identity.create_session(
        db, user, method="password", mfa_verified=True, ip=client_ip(request), ua=request.headers.get("user-agent")
    )
    db.commit()
    _set_session_cookies(response, pair)
    return schemas.EnrollConfirmOut(recovery_codes=codes, access_token=pair.access_token, expires_in=pair.expires_in)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/refresh", response_model=schemas.TokenOut)
def refresh(
    request: Request, response: Response, body: schemas.RefreshIn | None = None, db: Session = Depends(get_db)
) -> schemas.TokenOut:
    raw = _refresh_from_request(request, body)
    try:
        pair = identity.refresh(db, raw, client_ip(request))
    except NotAuthenticated:
        _clear_cookies(response)
        raise
    if not (body and body.refresh_token):
        _set_session_cookies(response, pair)
    return schemas.TokenOut(access_token=pair.access_token, expires_in=pair.expires_in)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.get("/session")
def session_status(request: Request, response: Response, db: Session = Depends(get_db)) -> J:
    """Read-only sign-in check for the public landing page (never rotates the refresh token)."""
    response.headers["Cache-Control"] = "no-store"
    return identity.session_status(db, request.cookies.get(REFRESH_COOKIE))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/logout", status_code=204)
def logout(
    request: Request, response: Response, body: schemas.RefreshIn | None = None, db: Session = Depends(get_db)
) -> Response:
    try:
        raw = _refresh_from_request(request, body)
        sess = queries.session_for_refresh_token(db, raw)
        if sess:
            identity.revoke_session(db, sess, "logout")
            db.commit()
    except NotAuthenticated:
        pass
    resp = Response(status_code=204)
    _clear_cookies(resp)
    return resp


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/logout-all", response_model=schemas.MessageOut)
def logout_all(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.MessageOut:
    n = actions.sign_out_everywhere(db, p)
    db.commit()
    return schemas.MessageOut(message=f"Signed out of {n} sessions.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.get("/sessions", response_model=list[schemas.SessionOut])
def list_sessions(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.SessionOut]:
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
        for s in queries.active_sessions(db, p)
    ]


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.delete("/sessions/{session_id}", status_code=204)
def identity_revoke(
    session_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> Response:
    actions.revoke_own_session(db, p, session_id)
    db.commit()
    return Response(status_code=204)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.get("/mfa", response_model=schemas.MfaStatusOut)
def mfa_status(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.MfaStatusOut:
    return schemas.MfaStatusOut(**queries.mfa_status(db, p))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/mfa/totp/start", response_model=schemas.TotpStartOut)
def totp_start(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.TotpStartOut:
    return schemas.TotpStartOut(**identity.totp_begin(db, p.user))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/mfa/totp/confirm", response_model=schemas.RecoveryCodesOut)
def totp_confirm(
    body: schemas.CodeIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.RecoveryCodesOut:
    return schemas.RecoveryCodesOut(recovery_codes=identity.totp_confirm(db, p.user, body.code, p.ip))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/mfa/recovery-codes", response_model=schemas.RecoveryCodesOut)
def new_recovery_codes(
    body: schemas.CodeIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.RecoveryCodesOut:
    return schemas.RecoveryCodesOut(recovery_codes=identity.regenerate_recovery_codes(db, p.user, body.code, p.ip))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/mfa/totp/remove", response_model=schemas.MessageOut)
def remove_totp(
    body: schemas.RemoveFactorIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    identity.remove_own_factor(db, p.user, body.password, body.code, p.ip)
    return schemas.MessageOut(message="Authenticator app removed.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/email-verification/confirm", response_model=schemas.MessageOut)
def verify_email(body: schemas.VerifyEmailIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    identity.confirm_email_verification(db, body.token, body.new_password, client_ip(request))
    return schemas.MessageOut(message="Your email address is confirmed. You can sign in now.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/email-verification/confirm-code", response_model=schemas.MessageOut)
def verify_email_code(
    body: schemas.VerifyEmailCodeIn, request: Request, db: Session = Depends(get_db)
) -> schemas.MessageOut:
    """Confirm the email address with the 6-digit code from the confirmation email."""
    identity.confirm_email_verification_code(db, body.email, body.code, body.new_password, client_ip(request))
    return schemas.MessageOut(message="Your email address is confirmed. You can sign in now.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/email-verification/resend", response_model=schemas.MessageOut, status_code=202)
def resend_verification(
    body: schemas.ResendVerificationIn, request: Request, db: Session = Depends(get_db)
) -> schemas.MessageOut:
    middleware.enforce_email_send(body.email, client_ip(request))
    identity.resend_email_verification(db, body.email)
    db.commit()
    return schemas.MessageOut(
        message="If that account needs confirming, we've sent a new code and link. Check your inbox."
    )


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/password-reset/request", response_model=schemas.MessageOut, status_code=202)
def reset_request(body: schemas.ResetRequestIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    middleware.enforce_email_send(body.email, client_ip(request))
    identity.request_password_reset(db, body.email, client_ip(request))
    return schemas.MessageOut(message="If an account exists for that email, we've sent a reset link. Check your inbox.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/password-reset/confirm", response_model=schemas.MessageOut)
def reset_confirm(body: schemas.ResetConfirmIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    identity.confirm_password_reset(db, body.token, body.new_password, client_ip(request))
    db.commit()
    return schemas.MessageOut(message="Password changed. Sign in with your new password.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/password/change", response_model=schemas.MessageOut)
def change_password(
    body: schemas.ChangePasswordIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    identity.change_password(db, p.user, body.current_password, body.new_password, p.session_id, p.ip)
    db.commit()
    return schemas.MessageOut(message="Password changed. Other devices were signed out.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.get("/sso/providers", response_model=list[schemas.SsoProviderOut])
def sso_providers() -> list[schemas.SsoProviderOut]:
    return [schemas.SsoProviderOut(**p) for p in sso.available()]


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.get("/sso/{provider}/start", response_model=schemas.OAuthStartOut)
def sso_start(provider: str, response: Response) -> schemas.OAuthStartOut:
    """Begins sign-in with Google or Apple: returns the provider's consent URL and binds the attempt
    to this browser. 501 while the provider has no credentials."""
    url, binder = identity.sso_start(provider)
    _set_oauth_cookie(response, OAUTH_SSO_COOKIE, binder)
    response.headers["Cache-Control"] = "no-store"
    return schemas.OAuthStartOut(url=url)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/sso/apple/return", include_in_schema=False)
def sso_apple_return(
    code: str = Form(default="", max_length=2000),
    state: str = Form(default="", max_length=4000),
    error: str = Form(default="", max_length=100),
    user: str = Form(default="", max_length=2000),
) -> Response:
    """Apple posts its result here (`response_mode=form_post`). Nothing is trusted or stored at this
    step: the values are handed to the web app's callback page, which completes the sign-in through
    the normal callback route where the state and browser binding are checked."""
    from urllib.parse import urlencode

    from fastapi.responses import RedirectResponse

    params = {"code": code, "state": state} if code and not error else {"error": error or "cancelled"}
    if user and not error:
        # Apple sends the person's name only the first time they approve the app; pass it on as a
        # sign-up form suggestion (the user can edit it).
        try:
            name = json.loads(user).get("name") or {}
            full = " ".join(str(name.get(k) or "").strip() for k in ("firstName", "lastName")).strip()
            if full:
                params["name"] = full[:100]
        except (ValueError, AttributeError):
            pass
    return RedirectResponse(f"{get_settings().public_app_url}/sso/callback/apple?{urlencode(params)}", status_code=303)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/sso/{provider}/callback", response_model=schemas.LoginOut)
def sso_callback(
    provider: str,
    code: str,
    request: Request,
    response: Response,
    state: str | None = Query(default=None, max_length=4000),
    db: Session = Depends(get_db),
) -> schemas.LoginOut:
    """Completes a provider sign-in. Answers `signup_required` (with a signup token) when the identity
    is genuine but has no account yet."""
    out = identity.sso_sign_in(
        db,
        provider,
        code,
        client_ip(request),
        request.headers.get("user-agent"),
        state=state,
        binder=request.cookies.get(OAUTH_SSO_COOKIE),
    )
    db.commit()
    response.delete_cookie(OAUTH_SSO_COOKIE, path="/api/v1", domain=get_settings().cookie_domain)
    return _login_out(response, out)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.get("/signup/options", response_model=schemas.SignupOptionsOut)
def signup_options(db: Session = Depends(get_db)) -> schemas.SignupOptionsOut:
    """Public: institutions that accept self sign-up (names only)."""
    return schemas.SignupOptionsOut(
        institutions=[schemas.SignupInstitutionOut(**i) for i in queries.signup_options(db)],
        staff_roles=list(constants.STAFF_SIGNUP_ROLES),
    )


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.post("/signup", response_model=schemas.MessageOut, status_code=202)
def signup(body: schemas.SignupIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    middleware.enforce_email_send(body.email, client_ip(request))
    self_signup.signup(
        db,
        account_type=body.account_type,
        full_name=body.full_name,
        email=body.email,
        password=body.password,
        timezone=body.timezone,
        institution_id=body.institution_id,
        registration_key=body.registration_key,
        role_key=body.role_key,
        guardian_code=body.guardian_code,
        ip=client_ip(request),
    )
    return schemas.MessageOut(
        message="Check your inbox for a link to confirm your email address. You can sign in after confirming."
    )


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.post("/signup/sso", response_model=schemas.LoginOut, status_code=201)
def signup_sso(
    body: schemas.SsoSignupIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.LoginOut:
    """Creates the account for an identity Google or Apple verified, then signs the person in. The
    signup key or guardian code is required exactly as for a password signup."""
    out = self_signup.sso_signup(
        db,
        signup_token=body.signup_token,
        account_type=body.account_type,
        full_name=body.full_name,
        timezone=body.timezone,
        institution_id=body.institution_id,
        registration_key=body.registration_key,
        role_key=body.role_key,
        guardian_code=body.guardian_code,
        ip=client_ip(request),
        ua=request.headers.get("user-agent"),
    )
    db.commit()
    return _login_out(response, out)
