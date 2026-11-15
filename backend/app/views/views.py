"""Every HTTP endpoint, one section per feature. Endpoints validate input (schemas), call one controller function,
commit once on success and shape the HTTP response. Business rules live in app/controllers/controllers.py.

Mounted under /api/v1 by app/main.py. Screen routes for the web UI live under /app.
"""

from __future__ import annotations

import json
import uuid
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.constants import DEMO_PERSONAS, OAUTH_SSO_COOKIE
from app.controllers import controllers as c
from app.controllers import providers
from app.controllers.permissions import Principal
from app.database import get_db
from app.exceptions import NotAuthenticated
from app.middleware import enforce_email_send
from app.security import client_ip
from app.views import schemas
from app.views.view_helpers import (
    Json,
    clear_session_cookies,
    get_principal,
    login_out,
    refresh_token_from,
    set_oauth_cookie,
    set_session_cookies,
    token_out,
    user_agent,
)

router = APIRouter()
P = Depends(get_principal)
DB = Depends(get_db)

# ============================================================
# FEATURE 01: USER AUTHENTICATION - API
# ============================================================


@router.post("/auth/login", response_model=schemas.LoginOut, tags=["F01 authentication"])
def login(body: schemas.LoginIn, request: Request, response: Response, db: Session = DB) -> schemas.LoginOut:
    outcome = c.login(db, body.email, body.password, client_ip(request), user_agent(request))
    db.commit()
    return login_out(response, outcome)


@router.post("/auth/refresh", response_model=schemas.TokenOut, tags=["F01 authentication"])
def refresh(request: Request, response: Response, body: schemas.RefreshIn | None = None, db: Session = DB) -> schemas.TokenOut:
    raw = refresh_token_from(request, body)
    try:
        pair = c.refresh_session(db, raw, client_ip(request))
    except NotAuthenticated:
        clear_session_cookies(response)
        raise
    db.commit()
    if not (body and body.refresh_token):
        set_session_cookies(response, pair)
    return schemas.TokenOut(access_token=pair.access_token, expires_in=pair.expires_in)


@router.post("/auth/logout", status_code=204, tags=["F01 authentication"])
def logout(request: Request, body: schemas.RefreshIn | None = None, db: Session = DB) -> Response:
    try:
        c.logout(db, refresh_token_from(request, body))
        db.commit()
    except NotAuthenticated:
        pass  # already signed out
    response = Response(status_code=204)
    clear_session_cookies(response)
    return response


@router.post("/auth/logout-all", response_model=schemas.MessageOut, tags=["F01 authentication"])
def logout_all(p: Principal = P, db: Session = DB) -> schemas.MessageOut:
    count = c.logout_everywhere(db, p)
    db.commit()
    return schemas.MessageOut(message=f"Signed out of {count} sessions.")


@router.get("/auth/sessions", response_model=list[schemas.SessionOut], tags=["F01 authentication"])
def sessions(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.list_sessions(db, p)


@router.delete("/auth/sessions/{session_id}", status_code=204, tags=["F01 authentication"])
def revoke_session(session_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    c.revoke_own_session(db, p, session_id)
    db.commit()
    return Response(status_code=204)


@router.post("/auth/mfa/verify", response_model=schemas.TokenOut, tags=["F01 authentication"])
def mfa_verify(body: schemas.MfaVerifyIn, request: Request, response: Response, db: Session = DB) -> schemas.TokenOut:
    pair = c.verify_mfa(db, body.mfa_token, body.method, body.code, client_ip(request), user_agent(request))
    db.commit()
    return token_out(response, pair)


@router.post("/auth/mfa/send-code", response_model=schemas.MessageOut, status_code=202, tags=["F01 authentication"])
def mfa_send_code(body: schemas.SendCodeIn, request: Request, db: Session = DB) -> schemas.MessageOut:
    enforce_email_send("otp:" + body.mfa_token[-24:], client_ip(request))
    c.send_email_otp(db, body.mfa_token)
    db.commit()
    return schemas.MessageOut(message="Code sent. It expires in 10 minutes.")


@router.post("/auth/mfa/enrollment/start", response_model=schemas.TotpStartOut, tags=["F01 authentication"])
def mfa_enrollment_start(body: schemas.MfaTokenIn, db: Session = DB) -> Json:
    out = c.totp_begin(db, c.user_from_mfa_token(db, body.mfa_token, "mfa_enroll"))
    db.commit()
    return out


@router.post("/auth/mfa/enrollment/confirm", response_model=schemas.EnrollConfirmOut, tags=["F01 authentication"])
def mfa_enrollment_confirm(
    body: schemas.EnrollConfirmIn, request: Request, response: Response, db: Session = DB
) -> schemas.EnrollConfirmOut:
    codes, pair = c.enrollment_confirm(db, body.mfa_token, body.code, client_ip(request), user_agent(request))
    db.commit()
    set_session_cookies(response, pair)
    return schemas.EnrollConfirmOut(recovery_codes=codes, access_token=pair.access_token, expires_in=pair.expires_in)


@router.get("/auth/mfa", response_model=schemas.MfaStatusOut, tags=["F01 authentication"])
def mfa_status(p: Principal = P, db: Session = DB) -> Json:
    return c.mfa_status(db, p)


@router.post("/auth/mfa/totp/start", response_model=schemas.TotpStartOut, tags=["F01 authentication"])
def totp_start(p: Principal = P, db: Session = DB) -> Json:
    out = c.totp_begin(db, p.user)
    db.commit()
    return out


@router.post("/auth/mfa/totp/confirm", response_model=schemas.RecoveryCodesOut, tags=["F01 authentication"])
def totp_confirm(body: schemas.CodeIn, p: Principal = P, db: Session = DB) -> schemas.RecoveryCodesOut:
    codes = c.totp_confirm(db, p.user, body.code, p.ip)
    db.commit()
    return schemas.RecoveryCodesOut(recovery_codes=codes)


@router.post("/auth/password/change", response_model=schemas.MessageOut, tags=["F01 authentication"])
def change_password(body: schemas.ChangePasswordIn, p: Principal = P, db: Session = DB) -> schemas.MessageOut:
    c.change_password(db, p, body.current_password, body.new_password)
    db.commit()
    return schemas.MessageOut(message="Password changed. Other devices were signed out.")


@router.post("/auth/password-reset/request", response_model=schemas.MessageOut, status_code=202, tags=["F01 authentication"])
def password_reset_request(body: schemas.EmailIn, request: Request, db: Session = DB) -> schemas.MessageOut:
    enforce_email_send(body.email, client_ip(request))
    c.request_password_reset(db, body.email, client_ip(request))
    db.commit()
    return schemas.MessageOut(message="If an account exists for that email, we've sent a reset link. Check your inbox.")


@router.post("/auth/password-reset/confirm", response_model=schemas.MessageOut, tags=["F01 authentication"])
def password_reset_confirm(body: schemas.ResetConfirmIn, request: Request, db: Session = DB) -> schemas.MessageOut:
    c.confirm_password_reset(db, body.token, body.new_password, client_ip(request))
    db.commit()
    return schemas.MessageOut(message="Password changed. Sign in with your new password.")


@router.post("/auth/email-verification/confirm", response_model=schemas.MessageOut, tags=["F01 authentication"])
def verify_email(body: schemas.VerifyEmailIn, request: Request, db: Session = DB) -> schemas.MessageOut:
    c.confirm_email_link(db, body.token, body.new_password, client_ip(request))
    db.commit()
    return schemas.MessageOut(message="Your email address is confirmed. You can sign in now.")


@router.post("/auth/email-verification/confirm-code", response_model=schemas.MessageOut, tags=["F01 authentication"])
def verify_email_code(body: schemas.VerifyEmailCodeIn, request: Request, db: Session = DB) -> schemas.MessageOut:
    c.confirm_email_code(db, body.email, body.code, body.new_password, client_ip(request))
    db.commit()
    return schemas.MessageOut(message="Your email address is confirmed. You can sign in now.")


@router.post("/auth/email-verification/resend", response_model=schemas.MessageOut, status_code=202, tags=["F01 authentication"])
def resend_verification(body: schemas.EmailIn, request: Request, db: Session = DB) -> schemas.MessageOut:
    enforce_email_send(body.email, client_ip(request))
    c.resend_email_verification(db, body.email)
    db.commit()
    return schemas.MessageOut(message="If that account needs confirming, we've sent a new code and link. Check your inbox.")


@router.get("/auth/demo-mode", response_model=schemas.DemoModeOut, tags=["F01 authentication"])
def demo_mode() -> schemas.DemoModeOut:
    enabled = c.demo_enabled()
    return schemas.DemoModeOut(enabled=enabled, roles=list(DEMO_PERSONAS) if enabled else [])


@router.post("/auth/demo-token", response_model=schemas.TokenOut, tags=["F01 authentication"])
def demo_token(body: schemas.DemoTokenIn, request: Request, response: Response, db: Session = DB) -> schemas.TokenOut:
    pair = c.demo_sign_in(db, body.role, client_ip(request), user_agent(request))
    db.commit()
    return token_out(response, pair)


@router.get("/auth/sso/providers", response_model=list[schemas.SsoProviderOut], tags=["F01 authentication"])
def sso_providers() -> list[dict[str, str]]:
    return providers.sso_providers()


@router.get("/auth/sso/{provider}/start", response_model=schemas.UrlOut, tags=["F01 authentication"])
def sso_start(provider: str, response: Response) -> schemas.UrlOut:
    url, binder = c.sso_start(provider)
    set_oauth_cookie(response, OAUTH_SSO_COOKIE, binder)
    return schemas.UrlOut(url=url)


@router.post("/auth/sso/{provider}/callback", response_model=schemas.LoginOut, tags=["F01 authentication"])
def sso_callback(
    provider: str,
    request: Request,
    response: Response,
    code: str = Query(max_length=2000),
    state: str | None = Query(default=None, max_length=4000),
    db: Session = DB,
) -> schemas.LoginOut:
    outcome = c.sso_sign_in(
        db, provider, code, state, request.cookies.get(OAUTH_SSO_COOKIE), client_ip(request), user_agent(request)
    )
    db.commit()
    response.delete_cookie(OAUTH_SSO_COOKIE, path="/api/v1", domain=get_settings().cookie_domain)
    return login_out(response, outcome)


@router.post("/auth/sso/apple/return", include_in_schema=False)
def sso_apple_return(
    code: str = Form(default="", max_length=2000),
    state: str = Form(default="", max_length=4000),
    error: str = Form(default="", max_length=100),
    user: str = Form(default="", max_length=2000),
) -> RedirectResponse:
    """Apple posts its result here (form_post). Nothing is trusted or stored: the values are relayed to the web
    app's callback page, which completes sign-in through /auth/sso/apple/callback (state and binder checked)."""
    params = {"code": code, "state": state} if code and not error else {"error": error or "cancelled"}
    if user and not error:
        try:  # Apple sends the name only on first approval; pass it on as a sign-up suggestion
            name = json.loads(user).get("name") or {}
            full = " ".join(str(name.get(k) or "").strip() for k in ("firstName", "lastName")).strip()
            if full:
                params["name"] = full[:100]
        except (ValueError, AttributeError):
            pass
    return RedirectResponse(f"{get_settings().public_app_url}/sso/callback/apple?{urlencode(params)}", status_code=303)


# ============================================================
# FEATURE 02: ROLE-BASED ACCESS CONTROL - API
# ============================================================


@router.get("/app/users", tags=["F02 access control"])
def users(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.list_users(db, p)


@router.patch("/users/{user_id}/status", tags=["F02 access control"])
def set_user_status(user_id: uuid.UUID, body: schemas.UserStatusIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.set_user_status(db, p, user_id, body.status, body.reason)
    db.commit()
    return out


@router.get("/app/role-permissions", tags=["F02 access control"])
def role_permission_rows(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.role_permission_rows(db, p)


@router.get("/app/permissions/{role_key}", tags=["F02 access control"])
def role_permissions(role_key: str, p: Principal = P, db: Session = DB) -> Json:
    return c.role_permissions(db, p, role_key)


@router.put("/app/permissions/{role_key}", tags=["F02 access control"])
def update_role_permissions(role_key: str, body: schemas.PermissionsIn, p: Principal = P, db: Session = DB) -> Json:
    if body.reset:
        out = c.reset_role_permissions(db, p, role_key)
    else:
        out = c.update_role_permissions(db, p, role_key, body.overrides)
    db.commit()
    return out


@router.get("/app/super-admin", tags=["F02 access control"])
def super_admin(p: Principal = P, db: Session = DB) -> Json:
    return c.super_admin_overview(db, p)


@router.post("/app/administrators", tags=["F02 access control"])
def grant_admin(body: schemas.AdminGrantIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.grant_admin(db, p, body.email, body.role)
    db.commit()
    return out


@router.delete("/app/administrators/{user_id}", tags=["F02 access control"])
def revoke_admin(user_id: uuid.UUID, role: str = Query(max_length=20), p: Principal = P, db: Session = DB) -> Json:
    out = c.revoke_admin(db, p, user_id, role)
    db.commit()
    return out


# ============================================================
# FEATURE 03: PROFILE AND NOTIFICATION PREFERENCES - API
# ============================================================


@router.get("/app/me", tags=["F03 profile"])
def me(p: Principal = P, db: Session = DB) -> Json:
    out = c.me(db, p)
    db.commit()  # last-active timestamp
    return out


@router.patch("/me", tags=["F03 profile"])
def update_profile(body: schemas.ProfileIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.update_profile(db, p, body.model_dump(exclude_unset=True))
    db.commit()
    return out


@router.get("/me/preferences", response_model=schemas.PreferencesModel, tags=["F03 profile"])
def get_preferences(p: Principal = P, db: Session = DB) -> Any:
    pref = c.get_preferences(db, p)
    db.commit()  # created with defaults on first read
    return pref


@router.put("/me/preferences", response_model=schemas.PreferencesModel, tags=["F03 profile"])
def save_preferences(body: schemas.PreferencesModel, p: Principal = P, db: Session = DB) -> Any:
    pref = c.save_preferences(db, p, body.model_dump())
    db.commit()
    return pref


# ============================================================
# FEATURE 31: SELF SIGN-UP - API
# ============================================================


@router.get("/auth/signup/options", response_model=schemas.SignupOptionsOut, tags=["F31 self sign-up"])
def signup_options(db: Session = DB) -> Json:
    return c.signup_options(db)


@router.post("/auth/signup", response_model=schemas.MessageOut, status_code=202, tags=["F31 self sign-up"])
def signup(body: schemas.SignupIn, request: Request, db: Session = DB) -> schemas.MessageOut:
    enforce_email_send(body.email, client_ip(request))
    c.signup(
        db, account_type=body.account_type, full_name=body.full_name, email=body.email, password=body.password,
        timezone=body.timezone, institution_id=body.institution_id, registration_key=body.registration_key,
        role_key=body.role_key, guardian_code=body.guardian_code, ip=client_ip(request),
    )
    db.commit()
    return schemas.MessageOut(message="Check your inbox for a link to confirm your email address. You can sign in after confirming.")


@router.post("/auth/signup/sso", response_model=schemas.LoginOut, status_code=201, tags=["F31 self sign-up"])
def signup_sso(body: schemas.SsoSignupIn, request: Request, response: Response, db: Session = DB) -> schemas.LoginOut:
    outcome = c.sso_signup(
        db, signup_token=body.signup_token, account_type=body.account_type, full_name=body.full_name,
        timezone=body.timezone, institution_id=body.institution_id, registration_key=body.registration_key,
        role_key=body.role_key, guardian_code=body.guardian_code, ip=client_ip(request), ua=user_agent(request),
    )
    db.commit()
    return login_out(response, outcome)


@router.get("/app/registration-keys", tags=["F31 self sign-up"])
def registration_keys(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.registration_keys(db, p)


@router.post("/app/registration-keys", tags=["F31 self sign-up"])
def create_registration_key(body: schemas.RegistrationKeyIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.create_registration_key(db, p, body.role, body.note, body.max_uses, body.expires_in_days)
    db.commit()
    return out


@router.post("/app/registration-keys/{key_id}/revoke", tags=["F31 self sign-up"])
def revoke_registration_key(key_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.revoke_registration_key(db, p, key_id)
    db.commit()
    return out


@router.delete("/app/registration-keys/{key_id}", tags=["F31 self sign-up"])
def delete_registration_key(key_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.delete_registration_key(db, p, key_id)
    db.commit()
    return out


@router.get("/app/family-invites", tags=["F31 self sign-up"])
def family_invites(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.family_invites(db, p)


@router.post("/app/family-invites", tags=["F31 self sign-up"])
def create_family_invite(body: schemas.FamilyInviteIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.create_family_invite(db, p, body.guardian_email, body.relation, body.permitted_fields)
    db.commit()
    return out


@router.post("/app/family-invites/{invite_id}/revoke", tags=["F31 self sign-up"])
def revoke_family_invite(invite_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.revoke_family_invite(db, p, invite_id)
    db.commit()
    return out
