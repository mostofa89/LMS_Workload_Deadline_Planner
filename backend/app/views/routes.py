"""VIEWS — every HTTP route (the V in MVC): parse the request, call a controller, shape the answer.

Feature F1 — User Authentication routes (plus F31 sign-up), mounted at /api/v1/auth.

Browser flow: the access token comes back in the JSON body and lives in memory only; the refresh
token is an HttpOnly cookie. Cookie-authenticated calls (/refresh, /logout) need the X-CSRF-Token
header (copy of the `lms_csrf` cookie).

Google / Apple: GET /sso/{provider}/start -> send the browser to `url` -> the provider returns to the
web app's /sso/callback/{provider} page (Apple via POST /sso/apple/return) -> that page calls
POST /sso/{provider}/callback with `code` and `state`.
"""

from __future__ import annotations

import json
import uuid
from datetime import date
from typing import Literal
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, Form, Query, Request, Response, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers import controls, sso
from app.controllers.exceptions import NotAuthenticated, NotFound, PermissionDenied
from app.controllers.roles import CAPABILITY_CATALOG, SYSTEM_ROLE_CAPABILITIES, user_role_keys
from app.database import get_db
from app.models import User
from app.views import schemas
from app.views.helpers import (
    OAUTH_COOKIE,
    clear_oauth_cookie,
    clear_session_cookies,
    client_ip,
    get_principal,
    refresh_token_from_request,
    require_capability,
    set_oauth_cookie,
    set_session_cookies,
)
from app.views.schemas import Principal

identity_router = APIRouter(prefix="/auth", tags=["auth"])
workload_router = APIRouter(prefix="/workload", tags=["workload"])


@workload_router.get("/heatmap")
def workload_heatmap(
    weeks: int = Query(4, ge=1, le=16),
    start: date | None = Query(None),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    """Daily workload grid. Staff receive a cohort total plus per-student mean and task details."""
    return controls.heatmap_cells(db, p, weeks, start)


@workload_router.get("/term")
def workload_term(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict:
    """Weekly workload for the active/upcoming term, including its peak week."""
    return controls.term_heatmap(db, p)


@workload_router.get("/clashes")
def workload_clashes(
    term_id: uuid.UUID | None = Query(None),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    """Current clash and daily/weekly overload findings visible to this user."""
    return controls.workload_deadline_checks(db, p, term_id)


@workload_router.post("/clashes/scan")
def workload_scan_clashes(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict:
    """Run and save a whole-institution scan for active and upcoming terms."""
    if p.institution_id is None or not (set(p.roles) & {"admin", "superadmin"}):
        raise PermissionDenied()
    try:
        result = controls.scan_institution_deadlines(db, p.institution_id)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


@workload_router.post("/import", response_model=schemas.WorkloadImportOut)
def workload_import(
    body: schemas.WorkloadImportIn,
    p: Principal = Depends(get_principal),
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


def _ua(request: Request) -> str | None:
    return request.headers.get("user-agent")


def _user(db: Session, p: Principal) -> User:
    user = db.get(User, p.id)
    if user is None:
        raise NotAuthenticated()
    return user


def _signed_in(response: Response, pair: controls.TokenPair) -> schemas.TokenOut:
    set_session_cookies(response, pair)
    return schemas.TokenOut(access_token=pair.access_token, expires_in=pair.expires_in)


def _login_out(response: Response, out: controls.LoginOutcome) -> schemas.LoginOut:
    if out.tokens:
        tok = _signed_in(response, out.tokens)
        return schemas.LoginOut(status="authenticated", access_token=tok.access_token, expires_in=tok.expires_in)
    if out.signup_token:
        return schemas.LoginOut(status="signup_required", signup_token=out.signup_token, email=out.signup_email,
                                full_name=out.signup_name)
    if out.enrollment_required:
        return schemas.LoginOut(status="mfa_enrollment_required", mfa_token=out.mfa_token)
    return schemas.LoginOut(status="mfa_required", mfa_token=out.mfa_token, methods=out.mfa_methods)


def _signup_profile(body: schemas.SignupIn) -> controls.SignupProfile:
    return controls.SignupProfile(
        account_type=body.account_type,
        full_name=body.full_name,
        timezone=body.timezone,
        institution_id=body.institution_id,
        registration_key=body.registration_key,
        role_key=body.role_key,
        guardian_code=body.guardian_code,
    )


@identity_router.post("/signup", response_model=schemas.MessageOut, status_code=202)
def signup_view(body: schemas.SignupIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    controls.signup(
        db,
        _signup_profile(body),
        email=body.email,
        password=body.password,
        ip=client_ip(request),
    )
    return schemas.MessageOut(message="Check your inbox for a code to confirm your email address.")


@identity_router.post("/login", response_model=schemas.LoginOut)
def login(
    body: schemas.LoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> schemas.LoginOut:
    return _login_out(response, controls.login(db, body.email, body.password, client_ip(request), _ua(request)))


@identity_router.post("/refresh", response_model=schemas.TokenOut)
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

    return schemas.TokenOut(access_token=pair.access_token, expires_in=pair.expires_in, refresh_token=pair.refresh_token)


@identity_router.post("/logout", status_code=204)
def logout(request: Request, body: schemas.RefreshIn | None = None, db: Session = Depends(get_db)) -> Response:
    try:
        raw, _ = refresh_token_from_request(request, body)
        controls.logout(db, raw, client_ip(request))
    except NotAuthenticated:
        pass

    resp = Response(status_code=204)
    clear_session_cookies(resp)
    return resp


@identity_router.post("/logout-all", response_model=schemas.MessageOut)
def logout_all(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.MessageOut:
    n = controls.logout_everywhere(db, _user(db, p), p.ip)
    return schemas.MessageOut(message=f"Signed out of {n} sessions.")


@identity_router.get("/sessions", response_model=list[schemas.SessionOut])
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
        for s in controls.list_sessions(db, p.id)
    ]


@identity_router.delete("/sessions/{session_id}", status_code=204)
def revoke_session(session_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Response:
    controls.revoke_own_session(db, _user(db, p), session_id, p.ip)
    return Response(status_code=204)


@identity_router.get("/me", response_model=schemas.UserOut)
def me(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.UserOut:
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


@identity_router.post("/mfa/verify", response_model=schemas.TokenOut)
def mfa_verify(
    body: schemas.MfaVerifyIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.TokenOut:
    pair = controls.verify_mfa(db, body.mfa_token, body.method, body.code, client_ip(request), _ua(request))
    return _signed_in(response, pair)


@identity_router.post("/mfa/send-code", response_model=schemas.MessageOut, status_code=202)
def mfa_send_code(body: schemas.SendCodeIn, db: Session = Depends(get_db)) -> schemas.MessageOut:
    controls.send_otp(db, body.mfa_token, body.channel)
    return schemas.MessageOut(message="Code sent. It expires in 10 minutes.")


@identity_router.post("/mfa/enrollment/start", response_model=schemas.TotpStartOut)
def mfa_enrollment_start(body: schemas.MfaTokenIn, db: Session = Depends(get_db)) -> schemas.TotpStartOut:
    """For roles that must use 2FA: set up the authenticator during sign-in."""
    return schemas.TotpStartOut(**controls.totp_begin(db, controls.enrollment_user(db, body.mfa_token)))


@identity_router.post("/mfa/enrollment/confirm", response_model=schemas.EnrollConfirmOut)
def mfa_enrollment_confirm(body: schemas.EnrollConfirmIn, request: Request, response: Response, db: Session = Depends(get_db)) -> schemas.EnrollConfirmOut:
    codes, pair = controls.complete_enrollment(db, body.mfa_token, body.code, client_ip(request), _ua(request))
    tok = _signed_in(response, pair)
    return schemas.EnrollConfirmOut(recovery_codes=codes, access_token=tok.access_token, expires_in=tok.expires_in)


# ---------------------------------------------------------------- managing two-step verification


@identity_router.get("/mfa", response_model=schemas.MfaStatusOut)
def mfa_status(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.MfaStatusOut:
    return schemas.MfaStatusOut(**controls.mfa_status(db, _user(db, p)))


@identity_router.post("/mfa/totp/start", response_model=schemas.TotpStartOut)
def totp_start(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.TotpStartOut:
    return schemas.TotpStartOut(**controls.totp_begin(db, _user(db, p)))


@identity_router.post("/mfa/totp/confirm", response_model=schemas.RecoveryCodesOut)
def totp_confirm(
    body: schemas.CodeIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.RecoveryCodesOut:
    return schemas.RecoveryCodesOut(recovery_codes=controls.totp_confirm(db, _user(db, p), body.code, p.ip))


@identity_router.post("/mfa/totp/remove", response_model=schemas.MessageOut)
def totp_remove(
    body: schemas.RemoveFactorIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controls.remove_own_factor(db, _user(db, p), body.password, body.code, p.ip)
    return schemas.MessageOut(message="Authenticator app removed.")


@identity_router.post("/mfa/recovery-codes", response_model=schemas.RecoveryCodesOut)
def new_recovery_codes(
    body: schemas.CodeIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.RecoveryCodesOut:
    return schemas.RecoveryCodesOut(recovery_codes=controls.regenerate_recovery_codes(db, _user(db, p), body.code, p.ip))


#=============================================================================================
# email verification                                                                        ||
#=============================================================================================
@identity_router.post("/email-verification/confirm", response_model=schemas.MessageOut)
def verify_email(body: schemas.VerifyEmailIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    controls.confirm_email_verification(db, body.token, client_ip(request))
    return schemas.MessageOut(message="Your email address is confirmed. You can sign in now.")


@identity_router.post("/email-verification/confirm-code", response_model=schemas.MessageOut)
def verify_email_code(
    body: schemas.VerifyEmailCodeIn, request: Request, db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controls.confirm_email_verification_code(db, body.email, body.code, client_ip(request))
    return schemas.MessageOut(message="Your email address is confirmed. You can sign in now.")


@identity_router.post("/email-verification/resend", response_model=schemas.MessageOut, status_code=202)
def resend_verification(body: schemas.EmailIn, db: Session = Depends(get_db)) -> schemas.MessageOut:
    controls.resend_email_verification(db, body.email)
    return schemas.MessageOut(message="If that account needs confirming, we've sent a new code. Check your inbox.")


#=============================================================================================
# password reset                                                                            ||
#=============================================================================================


@identity_router.post("/password-reset/request", response_model=schemas.MessageOut, status_code=202)
def reset_request(body: schemas.EmailIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    controls.request_password_reset(db, body.email, client_ip(request))
    return schemas.MessageOut(message="If an account exists for that email, we've sent a reset link.")


@identity_router.post("/password-reset/confirm", response_model=schemas.MessageOut)
def reset_confirm(body: schemas.ResetConfirmIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    controls.confirm_password_reset(db, body.token, body.new_password, client_ip(request))
    return schemas.MessageOut(message="Password changed. Sign in with your new password.")


@identity_router.post("/password/change", response_model=schemas.MessageOut)
def change_password(
    body: schemas.ChangePasswordIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controls.change_password(db, _user(db, p), body.current_password, body.new_password, p.session_id, p.ip)
    return schemas.MessageOut(message="Password changed. Your other devices were signed out.")


#=============================================================================================
# Sign in with SSO                                                                          ||
#=============================================================================================


@identity_router.get("/sso/providers", response_model=list[schemas.SsoProviderOut])
def sso_providers() -> list[schemas.SsoProviderOut]:
    return [schemas.SsoProviderOut(**p) for p in sso.available()]


@identity_router.get("/sso/{provider}/start", response_model=schemas.OAuthStartOut)
def sso_start(provider: str, response: Response) -> schemas.OAuthStartOut:
    """The provider's consent URL. Also binds this attempt to the browser with a short-lived cookie."""
    url, binder = controls.sso_start(provider)
    set_oauth_cookie(response, binder)
    response.headers["Cache-Control"] = "no-store"
    return schemas.OAuthStartOut(url=url)


@identity_router.post("/sso/apple/return", include_in_schema=False)
def sso_apple_return(
    code: str = Form(default="", max_length=2000),
    state: str = Form(default="", max_length=4000),
    error: str = Form(default="", max_length=100),
    user: str = Form(default="", max_length=2000),
) -> Response:
    """Apple posts its result here. Nothing is trusted or stored at this step: the values are passed
    to the web app's callback page, which completes sign-in through the callback route below."""
    params = {"code": code, "state": state} if code and not error else {"error": error or "cancelled"}
    if user and not error:
        # Apple sends the name only on first consent; pass it on as a suggestion for the sign-up form.
        try:
            name = json.loads(user).get("name") or {}
            full = " ".join(str(name.get(k) or "").strip() for k in ("firstName", "lastName")).strip()
            if full:
                params["name"] = full[:100]
        except (ValueError, AttributeError):
            pass
    url = f"{get_settings().public_app_url.rstrip('/')}/sso/callback/apple?{urlencode(params)}"
    return RedirectResponse(url, status_code=303)


@identity_router.post("/sso/{provider}/callback", response_model=schemas.LoginOut)
def sso_callback(
    provider: str,
    request: Request,
    response: Response,
    code: str = Query(max_length=2000),
    state: str = Query(max_length=4000),
    db: Session = Depends(get_db),
) -> schemas.LoginOut:
    out = controls.sso_sign_in(db, provider, code, state, request.cookies.get(OAUTH_COOKIE),
                               client_ip(request), _ua(request))
    clear_oauth_cookie(response)
    return _login_out(response, out)


@identity_router.post("/signup/sso", response_model=schemas.LoginOut, status_code=201)
def signup_sso(
    body: schemas.SsoSignupIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.LoginOut:
    """Creates the account for a Google/Apple identity (after `signup_required`), then signs in."""
    out = controls.sso_signup(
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
        ua=_ua(request),
    )
    return _login_out(response, out)


@identity_router.get("/sso/identities", response_model=list[schemas.LinkedIdentityOut])
def linked_identities(
    p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.LinkedIdentityOut]:
    return [schemas.LinkedIdentityOut(id=i.id, provider=i.provider, email=i.email, created_at=i.created_at)
            for i in controls.linked_identities(db, p.id)]


@identity_router.delete("/sso/identities/{identity_id}", status_code=204)
def unlink_identity(
    identity_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> Response:
    controls.unlink_identity(db, _user(db, p), identity_id, p.ip)
    return Response(status_code=204)


#=============================================================================================
# Admin                                                                                     ||
#=============================================================================================

_admin = require_capability("auth.manage")


@identity_router.get("/admin/accounts", response_model=schemas.AccountStatusOut)
def admin_account_status(
    email: str = Query(max_length=254), p: Principal = Depends(_admin), db: Session = Depends(get_db)
) -> schemas.AccountStatusOut:
    return schemas.AccountStatusOut(**controls.admin_account_status(db, p, email))


@identity_router.post("/admin/accounts/{user_id}/mfa-reset", response_model=schemas.MessageOut)
def admin_reset_mfa(
    user_id: uuid.UUID, body: schemas.ReasonIn, p: Principal = Depends(_admin), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controls.admin_reset_mfa(db, p, user_id, body.reason)
    return schemas.MessageOut(message="Two-step verification was reset and the user was signed out everywhere.")


@identity_router.post("/admin/accounts/{user_id}/sign-out", response_model=schemas.MessageOut)
def admin_sign_out(
    user_id: uuid.UUID, body: schemas.ReasonIn, p: Principal = Depends(_admin), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    n = controls.admin_sign_out_user(db, p, user_id, body.reason)
    return schemas.MessageOut(message=f"Signed the user out of {n} sessions.")


@identity_router.post("/admin/accounts/{user_id}/unlock", response_model=schemas.MessageOut)
def admin_unlock(
    user_id: uuid.UUID, body: schemas.ReasonIn, p: Principal = Depends(_admin), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controls.admin_unlock_user(db, p, user_id, body.reason)
    return schemas.MessageOut(message="The account can sign in again.")


#=============================================================================================
# Registration keys & Guardian invites                                                      ||
#=============================================================================================

_regkeys = require_capability("regkeys.manage")


@identity_router.post("/registration-keys", response_model=schemas.RegistrationKeyIssuedOut, status_code=201)
def issue_registration_key_view(
    body: schemas.RegistrationKeyIn, p: Principal = Depends(_regkeys), db: Session = Depends(get_db)
) -> schemas.RegistrationKeyIssuedOut:
    if p.institution_id is None:
        raise NotAuthenticated("An institution context is required.")
    k, raw = controls.issue_registration_key(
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
    return schemas.RegistrationKeyIssuedOut(
        id=k.id,
        role_key=k.role_key,
        scope_type=k.scope_type,
        scope_id=k.scope_id,
        label=k.label,
        key_hint=k.key_hint,
        max_uses=k.max_uses,
        uses=k.uses,
        expires_at=k.expires_at,
        revoked_at=k.revoked_at,
        raw_key=raw,
    )


@identity_router.get("/registration-keys", response_model=list[schemas.RegistrationKeyOut])
def list_registration_keys_view(
    p: Principal = Depends(_regkeys), db: Session = Depends(get_db)
) -> list[schemas.RegistrationKeyOut]:
    return [
        schemas.RegistrationKeyOut(
            id=k.id,
            role_key=k.role_key,
            scope_type=k.scope_type,
            scope_id=k.scope_id,
            label=k.label,
            key_hint=k.key_hint,
            max_uses=k.max_uses,
            uses=k.uses,
            expires_at=k.expires_at,
            revoked_at=k.revoked_at,
        )
        for k in controls.list_registration_keys(db, p.institution_id)
    ]


@identity_router.post("/registration-keys/{key_id}/revoke", response_model=schemas.MessageOut)
def revoke_registration_key_view(
    key_id: uuid.UUID, body: schemas.ReasonIn, p: Principal = Depends(_regkeys), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controls.revoke_registration_key(db, p, key_id, body.reason)
    return schemas.MessageOut(message="Registration key revoked.")


@identity_router.post("/guardian-invites", response_model=schemas.GuardianInviteOut, status_code=201)
def issue_guardian_invite_view(
    body: schemas.GuardianInviteIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.GuardianInviteOut:
    invite, raw = controls.issue_guardian_invite(
        db,
        _user(db, p),
        guardian_email=body.guardian_email,
        relation=body.relation,
        permitted_fields=body.permitted_fields,
        notify=body.notify,
        expires_in_days=body.expires_in_days,
        ip=p.ip,
    )
    return schemas.GuardianInviteOut(
        id=invite.id,
        code=raw,
        code_hint=invite.code_hint,
        expires_at=invite.expires_at,
    )


@identity_router.get("/guardian-links", response_model=list[schemas.GuardianLinkOut])
def list_guardian_links_view(
    p: Principal = Depends(get_principal), db: Session = Depends(get_db)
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


@identity_router.delete("/guardian-links/{link_id}", status_code=204)
def revoke_guardian_link_view(
    link_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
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


@identity_router.get("/admin/users", response_model=list[schemas.AdminUserOut])
def admin_list_users_view(
    p: Principal = Depends(_users_write), db: Session = Depends(get_db)
) -> list[schemas.AdminUserOut]:
    return [
        schemas.AdminUserOut(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            status=user.status,
            timezone=user.timezone,
            last_login_at=user.last_login_at,
            roles=sorted(user_role_keys(user)),
        )
        for user in controls.list_users(db, p.institution_id)
    ]


@identity_router.post("/admin/users", response_model=schemas.AdminUserOut, status_code=201)
def admin_create_user_view(
    body: schemas.UserCreateIn, p: Principal = Depends(_users_write), db: Session = Depends(get_db)
) -> schemas.AdminUserOut:
    user = controls.create_user(db, p, body.email, body.full_name, body.timezone, body.role_key)
    return schemas.AdminUserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        status=user.status,
        timezone=user.timezone,
        last_login_at=user.last_login_at,
        roles=sorted(user_role_keys(user)),
    )


@identity_router.post("/admin/users/{user_id}/status", response_model=schemas.AdminUserOut)
def admin_set_user_status_view(
    user_id: uuid.UUID, body: schemas.UserStatusIn, p: Principal = Depends(_users_write), db: Session = Depends(get_db)
) -> schemas.AdminUserOut:
    user = controls.admin_set_user_status(db, p, user_id, body.status, body.reason)
    return schemas.AdminUserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        status=user.status,
        timezone=user.timezone,
        last_login_at=user.last_login_at,
        roles=sorted(user_role_keys(user)),
    )


@identity_router.post("/admin/users/{user_id}/roles", response_model=schemas.GrantOut, status_code=201)
def admin_grant_role_view(
    user_id: uuid.UUID, body: schemas.GrantIn, p: Principal = Depends(_roles_write), db: Session = Depends(get_db)
) -> schemas.GrantOut:
    target = db.get(User, user_id)
    if target is None or target.institution_id != p.institution_id:
        raise NotFound("We couldn't find that user.")
    grant = controls.grant_role(
        db, p, target, body.role_key, body.scope_type, body.scope_id, body.granted_capabilities
    )
    db.commit()
    return schemas.GrantOut(
        id=grant.id,
        role_key=grant.role.key,
        role_name=grant.role.name,
        scope_type=grant.scope_type,
        scope_id=grant.scope_id,
        granted_capabilities=grant.granted_capabilities,
    )


@identity_router.delete("/admin/users/{user_id}/roles/{grant_id}", status_code=204)
def admin_revoke_role_view(
    user_id: uuid.UUID, grant_id: uuid.UUID, p: Principal = Depends(_roles_write), db: Session = Depends(get_db)
) -> Response:
    controls.revoke_role(db, p, user_id, grant_id)
    return Response(status_code=204)


@identity_router.get("/admin/roles", response_model=list[schemas.RoleOut])
def admin_list_roles_view(
    p: Principal = Depends(_roles_read), db: Session = Depends(get_db)
) -> list[schemas.RoleOut]:
    roles = controls.list_roles(db, p.institution_id)
    return [
        schemas.RoleOut(
            id=r.id,
            key=r.key,
            name=r.name,
            description=r.description,
            is_system=r.is_system,
            default_scope=r.default_scope,
            capabilities=sorted({c.capability for c in r.capabilities} | SYSTEM_ROLE_CAPABILITIES.get(r.key, set())),
        )
        for r in roles
    ]


@identity_router.post("/admin/roles", response_model=schemas.RoleOut, status_code=201)
def admin_create_role_view(
    body: schemas.RoleIn, p: Principal = Depends(_roles_write), db: Session = Depends(get_db)
) -> schemas.RoleOut:
    role = controls.create_custom_role(
        db, p, body.key, body.name, body.default_scope, body.capabilities, body.description or ""
    )
    return schemas.RoleOut(
        id=role.id,
        key=role.key,
        name=role.name,
        description=role.description,
        is_system=role.is_system,
        default_scope=role.default_scope,
        capabilities=sorted(c.capability for c in role.capabilities),
    )


@identity_router.put("/admin/roles/{role_id}/capabilities", response_model=schemas.RoleOut)
def admin_update_role_caps_view(
    role_id: uuid.UUID, body: schemas.RoleCapsIn, p: Principal = Depends(_roles_write), db: Session = Depends(get_db)
) -> schemas.RoleOut:
    role = controls.update_role_capabilities(db, p, role_id, body.capabilities)
    return schemas.RoleOut(
        id=role.id,
        key=role.key,
        name=role.name,
        description=role.description,
        is_system=role.is_system,
        default_scope=role.default_scope,
        capabilities=sorted(c.capability for c in role.capabilities),
    )


@identity_router.get("/admin/capabilities", response_model=list[schemas.CapabilityOut])
def admin_list_capabilities_view(p: Principal = Depends(_roles_read)) -> list[schemas.CapabilityOut]:
    return [schemas.CapabilityOut(key=k, name=v) for k, v in sorted(CAPABILITY_CATALOG.items())]


@identity_router.get("/admin/permissions", response_model=dict[str, dict[str, bool]])
def admin_list_permissions_view(
    p: Principal = Depends(_roles_read), db: Session = Depends(get_db)
) -> dict[str, dict[str, bool]]:
    """This institution's overrides by role key; a role without any is left out."""
    return controls.list_permission_overrides(db, p.institution_id)


@identity_router.put("/admin/permissions/{role_key}", response_model=schemas.MessageOut)
def admin_update_permissions_view(
    role_key: str, body: schemas.UIPermissionsIn, p: Principal = Depends(_roles_write), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controls.update_permission_override(db, p, role_key, body.overrides, body.reset)
    return schemas.MessageOut(message="Permission overrides updated.")


@identity_router.patch("/admin/institution/settings", response_model=schemas.MessageOut)
def admin_update_institution_settings_view(
    body: schemas.InstitutionSettingsIn, p: Principal = Depends(_inst_manage), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controls.update_institution_settings(db, p, body.settings)
    return schemas.MessageOut(message="Institution settings updated.")


# Feature 19 — project boards
boards = APIRouter(prefix="/boards", tags=["project boards"])
CARD_PATH = "/{board_id}/cards/{card_id}"
FILE_PATH = CARD_PATH + "/attachments/{attachment_id}"


@boards.get("/sections")
def board_sections(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return controls.board_sections(db, p)


@boards.get("")
def list_boards(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return controls.list_boards(db, p)


@boards.post("", status_code=201)
def create_board(body: schemas.BoardCreate, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    result = controls.create_board(db, p, body)
    db.commit()
    return result


@boards.get("/{board_id}")
def board_detail(board_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return controls.board_detail(db, p, board_id)


@boards.put("/{board_id}/columns")
def board_columns(board_id: uuid.UUID, body: schemas.BoardLayout,
                  p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    result = controls.update_columns(db, p, board_id, body)
    db.commit()
    return result


@boards.get("/{board_id}/activity")
def board_activity(board_id: uuid.UUID, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                   p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return controls.board_activity(db, p, board_id, offset, limit)


@boards.post("/{board_id}/cards", status_code=201)
def create_card(board_id: uuid.UUID, body: schemas.CardCreate,
                p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    result = controls.save_card(db, p, board_id, body)
    db.commit()
    return result


@boards.patch(CARD_PATH)
def edit_card(board_id: uuid.UUID, card_id: uuid.UUID, body: schemas.CardUpdate,
              p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    result = controls.save_card(db, p, board_id, body, card_id)
    db.commit()
    return result


@boards.delete(CARD_PATH, status_code=204)
def delete_card(board_id: uuid.UUID, card_id: uuid.UUID,
                p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    controls.delete_card(db, p, board_id, card_id)
    db.commit()
    return Response(status_code=204)


@boards.post(CARD_PATH + "/comments", status_code=201)
def comment_card(board_id: uuid.UUID, card_id: uuid.UUID, body: schemas.CardComment,
                 p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    result = controls.comment_card(db, p, board_id, card_id, body)
    db.commit()
    return result


@boards.post(CARD_PATH + "/attachments", status_code=201)
def attach_file(board_id: uuid.UUID, card_id: uuid.UUID, file: UploadFile,
                p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    result = controls.attach_file(db, p, board_id, card_id, file)
    db.commit()
    return result


@boards.get(FILE_PATH, response_class=Response)
def download_file(board_id: uuid.UUID, card_id: uuid.UUID, attachment_id: uuid.UUID,
                  p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    file = controls.card_file(db, p, board_id, card_id, attachment_id)
    return Response(file.content, media_type="application/octet-stream", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(file.filename, safe=""),
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


@boards.delete(FILE_PATH, status_code=204)
def remove_file(board_id: uuid.UUID, card_id: uuid.UUID, attachment_id: uuid.UUID,
                p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    controls.card_file(db, p, board_id, card_id, attachment_id, remove=True)
    db.commit()
    return Response(status_code=204)


@workload_router.get("/calendar")
def project_calendar(start: AwareDatetime | None = None, end: AwareDatetime | None = None,
                     p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    """Team card deadlines in the interval [start, end)."""
    return controls.project_calendar(db, p, start, end)


workload_router.include_router(boards)


# Feature 22 — early warning
warnings_router = APIRouter(prefix="/early-warning", tags=["early warning"])


@warnings_router.put("/assignments")
def advisor_assignment(body: schemas.AdvisorLink, p: Principal = Depends(get_principal),
                       db: Session = Depends(get_db)):
    """Activate or revoke one advisor/student assignment."""
    result = controls.set_advisor_link(db, p, body)
    db.commit()
    return result


@warnings_router.post("/import")
def progress_import(body: schemas.ProgressImport, p: Principal = Depends(get_principal),
                    db: Session = Depends(get_db)):
    """Sync complete LMS progress observations for a term."""
    result = controls.import_progress(db, p, body)
    db.commit()
    return result


@warnings_router.get("/students", response_model=schemas.WarningList)
def warning_list(
    response: Response,
    term_id: uuid.UUID | None = None,
    level: Literal["Low", "Medium", "High", "Unscored"] | None = None,
    days: int = Query(42, ge=1, le=366),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    """List accessible students by descending score. Unscored students appear last."""
    response.headers["Cache-Control"] = "private, no-store"
    result = controls.early_warnings(db, p, term_id=term_id, days=days, level=level, offset=offset, limit=limit)
    db.commit()
    return result


@warnings_router.get("/students/{student_id}", response_model=schemas.StudentWarning)
def student_warning(
    student_id: uuid.UUID,
    response: Response,
    term_id: uuid.UUID | None = None,
    days: int = Query(42, ge=1, le=366),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    """Return a student's score, explanations and support options within the caller's scope."""
    response.headers["Cache-Control"] = "private, no-store"
    result = controls.early_warnings(db, p, student_id=student_id, term_id=term_id, days=days)
    db.commit()
    return result["students"][0]


@warnings_router.get("/me", response_model=list[schemas.PersonalWarning])
def personal_workloads(response: Response, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    """Return the caller's private workload score for each currently assigned role."""
    response.headers["Cache-Control"] = "private, no-store"
    return controls.personal_warnings(db, p)


@warnings_router.put("/me/{role_key}", response_model=schemas.PersonalWarning)
def update_personal_workload(role_key: str, body: schemas.WeeklyWorkload, response: Response,
                             p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    """Replace this week's workload snapshot for one of your roles."""
    response.headers["Cache-Control"] = "private, no-store"
    result = controls.personal_warnings(db, p, role_key, body)
    db.commit()
    return result


@warnings_router.get("/shares")
def list_warning_shares(response: Response, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    return controls.warning_shares(db, p)


@warnings_router.put("/shares")
def share_warning(body: schemas.ShareWarning, response: Response,
                  p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    """Give a named staff member temporary access to your academic warning summary."""
    response.headers["Cache-Control"] = "private, no-store"
    result = controls.warning_shares(db, p, body=body)
    db.commit()
    return result


@warnings_router.delete("/shares/{grant_id}")
def revoke_warning_share(grant_id: uuid.UUID, response: Response,
                         p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    result = controls.warning_shares(db, p, revoke=grant_id)
    db.commit()
    return result


workload_router.include_router(warnings_router)
