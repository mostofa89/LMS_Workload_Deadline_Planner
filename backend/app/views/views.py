"""Every HTTP endpoint, one section per feature. Endpoints validate input (schemas), call one controller function,
commit once on success and shape the HTTP response. Business rules live in app/controllers/controllers.py.

Mounted under /api/v1 by app/main.py. Screen routes for the web UI live under /app.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.constants import DEMO_PERSONAS, OAUTH_CALENDAR_COOKIE, OAUTH_SSO_COOKIE
from app.controllers import controllers as c
from app.controllers import providers
from app.controllers.controller_helpers import AnalyticsScope
from app.controllers.permissions import Principal
from app.database import get_db
from app.exceptions import NotAuthenticated
from app.middleware import enforce_email_send
from app.security import client_ip
from app.views import schemas
from app.views.view_helpers import (
    Json,
    attachment,
    clear_session_cookies,
    get_principal,
    login_out,
    read_upload_limited,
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
def refresh(
    request: Request, response: Response, body: schemas.RefreshIn | None = None, db: Session = DB
) -> schemas.TokenOut:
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


@router.get("/auth/passkeys", response_model=list[schemas.PasskeyOut], tags=["F01 authentication"])
def passkeys(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.passkeys(db, p)


@router.post("/auth/passkeys/register/options", response_model=schemas.PasskeyOptionsOut, tags=["F01 authentication"])
def passkey_register_options(body: schemas.PasskeyRegisterOptionsIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.passkey_register_options(db, p, body.password)
    db.commit()
    return out


@router.post("/auth/passkeys", response_model=schemas.PasskeyOut, status_code=201, tags=["F01 authentication"])
def passkey_register(body: schemas.PasskeyRegisterIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.passkey_register(db, p, body.challenge_id, body.credential, body.name)
    db.commit()
    return out


@router.delete("/auth/passkeys/{passkey_id}", status_code=204, tags=["F01 authentication"])
def delete_passkey(passkey_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    c.delete_passkey(db, p, passkey_id)
    db.commit()
    return Response(status_code=204)


@router.post("/auth/passkeys/login/options", response_model=schemas.PasskeyOptionsOut, tags=["F01 authentication"])
def passkey_login_options(db: Session = DB) -> Json:
    out = c.passkey_login_options(db)
    db.commit()
    return out


@router.post("/auth/passkeys/login", response_model=schemas.LoginOut, tags=["F01 authentication"])
def passkey_login(
    body: schemas.PasskeyLoginIn, request: Request, response: Response, db: Session = DB
) -> schemas.LoginOut:
    outcome = c.passkey_login(db, body.challenge_id, body.credential, client_ip(request), user_agent(request))
    db.commit()
    return login_out(response, outcome)


@router.post("/auth/password/change", response_model=schemas.MessageOut, tags=["F01 authentication"])
def change_password(body: schemas.ChangePasswordIn, p: Principal = P, db: Session = DB) -> schemas.MessageOut:
    c.change_password(db, p, body.current_password, body.new_password)
    db.commit()
    return schemas.MessageOut(message="Password changed. Other devices were signed out.")


@router.post(
    "/auth/password-reset/request", response_model=schemas.MessageOut, status_code=202, tags=["F01 authentication"]
)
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


@router.post(
    "/auth/email-verification/resend", response_model=schemas.MessageOut, status_code=202, tags=["F01 authentication"]
)
def resend_verification(body: schemas.EmailIn, request: Request, db: Session = DB) -> schemas.MessageOut:
    enforce_email_send(body.email, client_ip(request))
    c.resend_email_verification(db, body.email)
    db.commit()
    return schemas.MessageOut(
        message="If that account needs confirming, we've sent a new code and link. Check your inbox."
    )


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
    db.commit()
    return schemas.MessageOut(
        message="Check your inbox for a link to confirm your email address. You can sign in after confirming."
    )


@router.post("/auth/signup/sso", response_model=schemas.LoginOut, status_code=201, tags=["F31 self sign-up"])
def signup_sso(body: schemas.SsoSignupIn, request: Request, response: Response, db: Session = DB) -> schemas.LoginOut:
    outcome = c.sso_signup(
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
        ua=user_agent(request),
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


# ============================================================
# FEATURE 04: COURSE AND SECTION MANAGEMENT - API
# ============================================================


@router.get("/departments", response_model=list[schemas.DepartmentOut], tags=["F04 courses"])
def departments(p: Principal = P, db: Session = DB) -> Any:
    return c.departments(db, p)


@router.get("/cohorts", response_model=list[schemas.CohortOut], tags=["F04 courses"])
def cohorts(p: Principal = P, db: Session = DB) -> Any:
    return c.cohorts(db, p)


@router.get("/terms", response_model=list[schemas.TermOut], tags=["F04 courses"])
def terms(p: Principal = P, db: Session = DB) -> Any:
    return c.terms(db, p)


@router.post("/terms", response_model=schemas.TermOut, status_code=201, tags=["F04 courses"])
def create_term(body: schemas.TermIn, p: Principal = P, db: Session = DB) -> Any:
    term = c.create_term(db, p, body.model_dump())
    db.commit()
    return term


@router.patch("/terms/{term_id}", response_model=schemas.TermOut, tags=["F04 courses"])
def update_term(term_id: uuid.UUID, body: schemas.TermPatch, p: Principal = P, db: Session = DB) -> Any:
    term = c.update_term(db, p, term_id, body.model_dump(exclude_unset=True, exclude_none=True))
    db.commit()
    return term


@router.post("/terms/{term_id}/archive", response_model=schemas.TermOut, tags=["F04 courses"])
def archive_term(term_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Any:
    term = c.archive_term(db, p, term_id)
    db.commit()
    return term


@router.post("/holidays", response_model=schemas.HolidayOut, status_code=201, tags=["F04 courses"])
def create_holiday(body: schemas.HolidayIn, p: Principal = P, db: Session = DB) -> Any:
    holiday = c.create_holiday(db, p, body.day, body.name)
    db.commit()
    return holiday


@router.delete("/holidays/{holiday_id}", status_code=204, tags=["F04 courses"])
def delete_holiday(holiday_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    c.delete_holiday(db, p, holiday_id)
    db.commit()
    return Response(status_code=204)


@router.get("/app/terms", tags=["F04 courses"])
def terms_overview(p: Principal = P, db: Session = DB) -> Json:
    return c.terms_overview(db, p)


@router.get("/app/semester", tags=["F04 courses"])
def semester(p: Principal = P, db: Session = DB) -> Json:
    return c.semester(db, p)


@router.get("/courses", response_model=list[schemas.CourseOut], tags=["F04 courses"])
def courses(p: Principal = P, db: Session = DB) -> Any:
    return c.managed_courses(db, p)


@router.post("/courses", response_model=schemas.CourseOut, status_code=201, tags=["F04 courses"])
def create_course(body: schemas.CourseIn, p: Principal = P, db: Session = DB) -> Any:
    out = c.create_course(db, p, body.model_dump())
    db.commit()
    return out


@router.post("/courses/{course_id}/sections", response_model=schemas.SectionOut, status_code=201, tags=["F04 courses"])
def create_section(course_id: uuid.UUID, body: schemas.SectionIn, p: Principal = P, db: Session = DB) -> Any:
    out = c.create_section(db, p, course_id, body.code, body.cohort_id, [m.model_dump() for m in body.schedule])
    db.commit()
    return out


@router.get("/sections/{section_id}/roster", response_model=list[schemas.RosterRow], tags=["F04 courses"])
def roster(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Any:
    return c.section_roster(db, p, section_id)


@router.post("/sections/{section_id}/enrollments", status_code=201, tags=["F04 courses"])
def enroll(section_id: uuid.UUID, body: schemas.EnrollIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.enroll_by_email(db, p, section_id, str(body.email))
    db.commit()
    return out


@router.delete("/sections/{section_id}/enrollments/{student_id}", status_code=204, tags=["F04 courses"])
def drop(section_id: uuid.UUID, student_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    c.drop_student(db, p, section_id, student_id)
    db.commit()
    return Response(status_code=204)


@router.post("/sections/{section_id}/enrollments/import", response_model=schemas.ImportReport, tags=["F04 courses"])
async def import_roster(
    section_id: uuid.UUID,
    file: UploadFile = File(...),
    dry_run: bool = Query(False),
    p: Principal = P,
    db: Session = DB,
) -> Any:
    content = await read_upload_limited(file, 1024 * 1024, "Keep roster files under 1 MB.")
    report = await run_in_threadpool(c.import_roster, db, p, section_id, content, dry_run)
    if report["applied"]:  # validation errors mean nothing was written
        await run_in_threadpool(db.commit)
    return report


@router.get("/sections/{section_id}/staff", response_model=list[schemas.StaffRow], tags=["F04 courses"])
def staff(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Any:
    return c.section_staff(db, p, section_id)


@router.put("/sections/{section_id}/staff", response_model=schemas.StaffRow, tags=["F04 courses"])
def set_staff(section_id: uuid.UUID, body: schemas.StaffIn, p: Principal = P, db: Session = DB) -> Any:
    out = c.set_section_staff(db, p, section_id, str(body.email), body.role_key, body.granted_capabilities)
    db.commit()
    return out


@router.delete("/sections/{section_id}/staff/{user_id}", status_code=204, tags=["F04 courses"])
def remove_staff(
    section_id: uuid.UUID,
    user_id: uuid.UUID,
    role_key: Literal["instructor", "teaching_assistant"] = Query(...),
    p: Principal = P,
    db: Session = DB,
) -> Response:
    c.remove_section_staff(db, p, section_id, user_id, role_key)
    db.commit()
    return Response(status_code=204)


@router.get("/app/courses", tags=["F04 courses"])
def my_courses(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.my_courses(db, p)


@router.get("/app/course-catalog", tags=["F04 courses"])
def course_catalog(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.course_catalog(db, p)


@router.get("/app/courses/{section_id}", tags=["F04 courses"])
def course_detail(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return c.course_detail(db, p, section_id)


@router.post("/app/courses/{section_id}/enroll", tags=["F04 courses"])
def self_enroll(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.self_enroll(db, p, section_id)
    db.commit()
    return out


@router.get("/app/courses/{section_id}/modules", tags=["F04 courses"])
def course_modules(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> list[Json]:
    return c.course_modules(db, p, section_id)


@router.post("/app/lessons/{lesson_id}/complete", tags=["F04 courses"])
def complete_lesson(lesson_id: uuid.UUID, body: schemas.LessonIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.complete_lesson(db, p, lesson_id, body.done)
    db.commit()
    return out


# ============================================================
# FEATURE 05: ASSESSMENT AND DEADLINE CREATION - API
# ============================================================


@router.get("/assessments/{assessment_id}", response_model=schemas.AssessmentOut, tags=["F05 assessments"])
def get_assessment(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return c.get_assessment(db, p, assessment_id)


@router.patch("/assessments/{assessment_id}", response_model=schemas.AssessmentOut, tags=["F05 assessments"])
def update_assessment(
    assessment_id: uuid.UUID, body: schemas.AssessmentPatch, p: Principal = P, db: Session = DB
) -> Json:
    changes = body.model_dump(
        exclude_unset=True, exclude={"expected_version", "confirm_reschedule", "confirm_warnings", "late_policy"}
    )
    out = c.update_assessment(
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


@router.post("/assessments/{assessment_id}/publish", response_model=schemas.AssessmentOut, tags=["F05 assessments"])
def publish_assessment(assessment_id: uuid.UUID, body: schemas.PublishIn, p: Principal = P, db: Session = DB) -> Json:
    a, _ = c.publish_assessment(db, p, assessment_id, body.publish_at, body.confirm_warnings)
    db.commit()
    return c.assessment_detail(db, a)


@router.post("/assessments/{assessment_id}/cancel", response_model=schemas.AssessmentOut, tags=["F05 assessments"])
def cancel_assessment(assessment_id: uuid.UUID, body: schemas.ReasonIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.cancel_assessment(db, p, assessment_id, body.reason)
    db.commit()
    return out


@router.get("/app/assessments", tags=["F05 assessments"])
def staff_assessments(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.staff_assessments(db, p)


@router.post("/app/assessments", status_code=201, tags=["F05 assessments"])
def create_assessment(body: schemas.UIAssessmentIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.create_assessment_from_ui(db, p, body.model_dump())
    db.commit()
    return out


@router.get("/app/assignments", tags=["F05 assessments"])
def my_assignments(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.my_assignments(db, p)


@router.get("/app/assignments/{assessment_id}", tags=["F05 assessments"])
def my_assignment(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return c.my_assignment(db, p, assessment_id)


# ============================================================
# FEATURE 06: UNIFIED DEADLINE CALENDAR - API
# ============================================================


@router.get("/app/calendar-events", tags=["F06 calendar"])
def calendar_events(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.calendar_events(db, p)


@router.get("/calendar/export.ics", tags=["F06 calendar"])
def calendar_ics(p: Principal = P, db: Session = DB) -> Response:
    return attachment(c.calendar_ics(db, p).encode(), "deadlines.ics", "text/calendar; charset=utf-8")


# ============================================================
# FEATURE 07: DEADLINE EXTENSION WORKFLOW - API
# ============================================================


@router.get("/app/extensions", tags=["F07 extensions"])
def extensions(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.list_extensions(db, p)


@router.post("/app/extensions", status_code=201, tags=["F07 extensions"])
def request_extension(body: schemas.ExtensionIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.request_extension(db, p, body.assignment_id, body.reason, body.requested_deadline, body.file_ids)
    db.commit()
    return out


@router.post("/app/extensions/{request_id}/review", tags=["F07 extensions"])
def review_extension(
    request_id: uuid.UUID, body: schemas.ExtensionReviewIn, p: Principal = P, db: Session = DB
) -> Json:
    out = c.review_extension(db, p, request_id, body.decision, body.comment, body.approved_deadline)
    db.commit()
    return out


@router.post("/app/extensions/{request_id}/withdraw", tags=["F07 extensions"])
def withdraw_extension(request_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.withdraw_extension(db, p, request_id)
    db.commit()
    return out


@router.post("/app/extensions/{request_id}/advise", tags=["F07 extensions"])
def advise_extension(
    request_id: uuid.UUID, body: schemas.ExtensionAdviseIn, p: Principal = P, db: Session = DB
) -> Json:
    out = c.advise_extension(db, p, request_id, body.recommendation, body.comment)
    db.commit()
    return out


@router.get("/app/advisees/extensions", tags=["F07 extensions"])
def advisee_extensions(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.advisee_extensions(db, p)


@router.get("/app/support/disputes", tags=["F07 extensions"])
def support_disputes(p: Principal = P, db: Session = DB) -> list[Json]:
    out = c.support_disputes(db, p)
    db.commit()  # the view is audited
    return out


# ============================================================
# FEATURE 08: LATE SUBMISSION POLICIES - API
# ============================================================


@router.post("/files", response_model=schemas.FileOut, status_code=201, tags=["F08 submissions"])
async def upload_file(
    purpose: Literal["submission", "extension", "card", "post", "assessment"] = Form(...),
    file: UploadFile = File(...),
    p: Principal = P,
    db: Session = DB,
) -> Any:
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = await read_upload_limited(file, limit, f"Files must be under {get_settings().max_upload_mb} MB.")
    stored = await run_in_threadpool(c.upload_file, db, p, purpose, file.filename or "upload", data)
    await run_in_threadpool(db.commit)
    return stored


@router.get("/files/{file_id}", tags=["F08 submissions"])
def download_file(file_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    stored, data = c.download_file(db, p, file_id)
    return attachment(data, stored.original_name, stored.content_type)


@router.post("/app/assignments/{assessment_id}/submit", status_code=201, tags=["F08 submissions"])
def submit(assessment_id: uuid.UUID, body: schemas.SubmitIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.submit_assignment(db, p, assessment_id, body.note, body.file_id)
    db.commit()
    return out


@router.get("/app/submissions", tags=["F08 submissions"])
def submissions(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.list_submissions(db, p)


@router.get("/app/grading-queue", tags=["F08 submissions"])
def grading_queue(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.grading_queue(db, p)


@router.post("/app/grading-queue/{submission_id}/grade", tags=["F08 submissions"])
def grade(submission_id: uuid.UUID, body: schemas.GradeIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.grade_submission(db, p, submission_id, body.marks, body.feedback)
    db.commit()
    return out


@router.post("/submissions/{submission_id}/waive", tags=["F08 submissions"])
def waive_penalty(submission_id: uuid.UUID, body: schemas.ReasonIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.waive_penalty(db, p, submission_id, body.reason)
    db.commit()
    return out


@router.put("/assessments/{assessment_id}/late-policy", response_model=schemas.AssessmentOut, tags=["F08 submissions"])
def set_late_policy(assessment_id: uuid.UUID, body: schemas.LatePolicyIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.set_late_policy(db, p, assessment_id, body.model_dump())
    db.commit()
    return out


@router.get("/app/assessments/{assessment_id}/late-submissions", tags=["F08 submissions"])
def late_submissions(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> list[Json]:
    return c.late_submissions(db, p, assessment_id)


# ============================================================
# FEATURE 09: PROJECT MILESTONES - API
# ============================================================


@router.get(
    "/assessments/{assessment_id}/milestones", response_model=list[schemas.MilestoneOut], tags=["F09 milestones"]
)
def milestones(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> list[Json]:
    return c.milestones(db, p, assessment_id)


@router.post(
    "/assessments/{assessment_id}/milestones",
    response_model=list[schemas.MilestoneOut],
    status_code=201,
    tags=["F09 milestones"],
)
def add_milestone(
    assessment_id: uuid.UUID, body: schemas.MilestoneIn, p: Principal = P, db: Session = DB
) -> list[Json]:
    out = c.save_milestone(db, p, body.model_dump(), assessment_id=assessment_id)
    db.commit()
    return out


@router.put("/milestones/{milestone_id}", response_model=list[schemas.MilestoneOut], tags=["F09 milestones"])
def edit_milestone(
    milestone_id: uuid.UUID, body: schemas.MilestoneIn, p: Principal = P, db: Session = DB
) -> list[Json]:
    out = c.save_milestone(db, p, body.model_dump(), milestone_id=milestone_id)
    db.commit()
    return out


# ============================================================
# FEATURE 10: TASK EFFORT ESTIMATION - API
# ============================================================


@router.get("/assessments/{assessment_id}/my-estimate", response_model=schemas.MyEstimateOut, tags=["F10 estimation"])
def my_estimate(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return c.my_estimate(db, p, assessment_id)


@router.put("/assessments/{assessment_id}/my-estimate", response_model=schemas.MyEstimateOut, tags=["F10 estimation"])
def set_my_estimate(assessment_id: uuid.UUID, body: schemas.EstimateIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.set_my_estimate(db, p, assessment_id, body.hours, body.note)
    db.commit()
    return out


@router.get(
    "/assessments/{assessment_id}/estimates/summary", response_model=schemas.EstimateSummaryOut, tags=["F10 estimation"]
)
def estimate_summary(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return c.estimate_summary(db, p, assessment_id)


# ============================================================
# FEATURE 11: PERSONAL WORKLOAD DASHBOARD - API
# ============================================================


@router.get("/app/workload/by-course", tags=["F11 workload"])
def workload_by_course(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.workload_by_course(db, p)


# ============================================================
# FEATURE 12: WEEKLY WORKLOAD HEATMAP - API
# ============================================================


@router.get("/app/workload/cells", tags=["F12 heatmap"])
def workload_cells(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.workload_cells(db, p)


@router.get("/app/workload/calendar", tags=["F12 heatmap"])
def workload_calendar(month: str | None = Query(None, max_length=7), p: Principal = P, db: Session = DB) -> Json:
    return c.workload_calendar(db, p, month)


@router.get("/app/workload/week", tags=["F12 heatmap"])
def workload_week(week: str | None = Query(None, max_length=10), p: Principal = P, db: Session = DB) -> Json:
    return c.workload_week(db, p, week)


@router.get("/app/workload/monthly", tags=["F12 heatmap"])
def workload_monthly(p: Principal = P, db: Session = DB) -> Json:
    return c.workload_monthly(db, p)


@router.get("/app/coordinator/calendar", tags=["F12 heatmap"])
def coordinator_calendar(month: str | None = Query(None, max_length=7), p: Principal = P, db: Session = DB) -> Json:
    return c.coordinator_calendar(db, p, month)


@router.get("/app/coordinator/heatmap", tags=["F12 heatmap"])
def coordinator_heatmap(
    week: str | None = Query(None, max_length=10), p: Principal = P, db: Session = DB
) -> list[Json]:
    return c.coordinator_heatmap(db, p, week)


# ============================================================
# FEATURE 13: DEADLINE CLASH AND OVERLOAD DETECTION - API
# ============================================================


@router.get("/app/workload/clashes", tags=["F13 clashes"])
def clash_alerts(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.clash_alerts(db, p)


# ============================================================
# FEATURE 14: SMART STUDY PLANNER - API
# ============================================================


@router.get("/app/study-blocks", tags=["F14 planner"])
def study_blocks(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.study_blocks(db, p)


@router.post("/app/study-blocks/generate", tags=["F14 planner"])
def generate_plan(p: Principal = P, db: Session = DB) -> list[Json]:
    c.regenerate_plan(db, p)
    db.commit()
    return c.study_blocks(db, p)


@router.post("/study-plan/regenerate", response_model=schemas.PlanRegenerateOut, tags=["F14 planner"])
def regenerate_plan(p: Principal = P, db: Session = DB) -> Json:
    out = c.regenerate_plan(db, p)
    db.commit()
    return out


@router.post("/app/study-blocks/{block_id}/accept", tags=["F14 planner"])
def accept_block(block_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.accept_block(db, p, block_id)
    db.commit()
    return out


@router.patch("/app/study-blocks/{block_id}", tags=["F14 planner"])
def move_block(block_id: uuid.UUID, body: schemas.BlockMoveIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.move_block(db, p, block_id, body.date, body.start_time, body.end_time)
    db.commit()
    return out


@router.delete("/app/study-blocks/{block_id}", tags=["F14 planner"])
def delete_block(block_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.delete_block(db, p, block_id)
    db.commit()
    return out


# ============================================================
# FEATURE 15: CROSS-COURSE WORKLOAD BALANCING - API
# ============================================================


@router.get("/app/instructor-workload", tags=["F15 balancing"])
def instructor_workload(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.instructor_workload(db, p)


@router.get("/app/deadline-swaps", tags=["F15 balancing"])
def deadline_swaps(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.deadline_swaps(db, p)


@router.post("/app/deadline-swaps/{swap_id}/review", tags=["F15 balancing"])
def review_swap(swap_id: uuid.UUID, body: schemas.SwapReviewIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.review_swap(db, p, swap_id, body.decision, body.comment)
    db.commit()
    return out


@router.get("/app/coordinator/deadline-distribution", tags=["F15 balancing"])
def deadline_distribution(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.deadline_distribution(db, p)


# ============================================================
# FEATURE 16: TIME TRACKING PER TASK - API
# ============================================================


@router.get("/app/timer-sessions", tags=["F16 time tracking"])
def timer_sessions(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.timer_sessions(db, p)


@router.post("/app/timer-sessions", status_code=201, tags=["F16 time tracking"])
def log_timer_session(body: schemas.TimerIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.log_timer_session(db, p, body.task_id, body.minutes, body.mode, body.task_title, body.date)
    db.commit()
    return out


@router.get("/app/advisees/{student_id}/time-tracking", tags=["F16 time tracking"])
def advisee_time_tracking(
    student_id: uuid.UUID, days: int = Query(28, ge=7, le=120), p: Principal = P, db: Session = DB
) -> Json:
    out = c.advisee_time_tracking(db, p, student_id, days)
    db.commit()  # the read is audited
    return out


# ============================================================
# FEATURE 17: MULTI-CHANNEL REMINDERS - API
# ============================================================


@router.get("/app/notifications", tags=["F17 reminders"])
def notifications(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.notifications(db, p)


@router.post("/app/notifications/read-all", tags=["F17 reminders"])
def read_all_notifications(p: Principal = P, db: Session = DB) -> Json:
    out = c.mark_all_notifications_read(db, p)
    db.commit()
    return out


@router.post("/app/notifications/{notification_id}/read", tags=["F17 reminders"])
def read_notification(notification_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.mark_notification_read(db, p, notification_id)
    db.commit()
    return out


@router.delete("/app/notifications/{notification_id}", tags=["F17 reminders"])
def delete_notification(notification_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.delete_notification(db, p, notification_id)
    db.commit()
    return out


@router.get("/app/notification-templates", tags=["F17 reminders"])
def notification_templates(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.notification_templates(db, p)


@router.put("/app/notification-templates/{kind}", tags=["F17 reminders"])
def update_notification_template(kind: str, body: schemas.TemplateIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.update_notification_template(db, p, kind, body.model_dump(exclude_none=True))
    db.commit()
    return out


@router.delete("/app/notification-templates/{kind}", tags=["F17 reminders"])
def reset_notification_template(kind: str, p: Principal = P, db: Session = DB) -> Json:
    out = c.reset_notification_template(db, p, kind)
    db.commit()
    return out


# ============================================================
# FEATURE 18: ESCALATION ALERTS - API
# ============================================================


@router.get("/alerts", response_model=list[schemas.AlertOut], tags=["F18 escalations"])
def alerts(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.alerts(db, p)


@router.post("/alerts/{alert_id}/acknowledge", response_model=schemas.AlertOut, tags=["F18 escalations"])
def acknowledge_alert(alert_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.acknowledge_alert(db, p, alert_id)
    db.commit()
    return out


# ============================================================
# FEATURE 19: GROUP PROJECT TASK BOARD - API
# ============================================================


@router.get("/app/kanban/projects", tags=["F19 task boards"])
def kanban_projects(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.kanban_projects(db, p)


@router.patch("/app/kanban/projects/{board_id}/roles", tags=["F19 task boards"])
def update_project_roles(board_id: uuid.UUID, body: schemas.ProjectRolesIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.update_project_roles(db, p, board_id, body.role_requirements, body.member_roles)
    db.commit()
    return out


@router.get("/app/kanban/projects/{board_id}/chat", tags=["F19 task boards"])
def project_chat(board_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.project_chat(db, p, board_id)
    db.commit()  # the chat is created on first open
    return out


@router.get("/app/kanban/tasks", tags=["F19 task boards"])
def kanban_tasks(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.kanban_tasks(db, p)


@router.get("/app/kanban/activity", tags=["F19 task boards"])
def kanban_activity(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.kanban_activity(db, p)


@router.post("/app/kanban/tasks", tags=["F19 task boards"])
def create_card(body: schemas.CardIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.create_card(db, p, body.model_dump())
    db.commit()
    return out


@router.post("/app/kanban/tasks/{card_id}/move", tags=["F19 task boards"])
def move_card(card_id: uuid.UUID, body: schemas.ColumnIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.move_card(db, p, card_id, body.column)
    db.commit()
    return out


@router.patch("/app/kanban/tasks/{card_id}", tags=["F19 task boards"])
def update_card(card_id: uuid.UUID, body: schemas.CardPatch, p: Principal = P, db: Session = DB) -> Json:
    out = c.update_card(db, p, card_id, body.model_dump(exclude_unset=True))
    db.commit()
    return out


@router.delete("/app/kanban/tasks/{card_id}", tags=["F19 task boards"])
def delete_card(card_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.delete_card(db, p, card_id)
    db.commit()
    return out


@router.get("/app/project-groups", tags=["F19 task boards"])
def project_groups(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.project_groups(db, p)


@router.post("/app/project-groups/{assessment_id}/assign", tags=["F19 task boards"])
def assign_project_groups(
    assessment_id: uuid.UUID, body: schemas.GroupAssignIn, p: Principal = P, db: Session = DB
) -> Json:
    out = c.assign_project_groups(db, p, assessment_id, body.group_size)
    db.commit()
    return out


@router.post("/app/project-groups/{assessment_id}/move", tags=["F19 task boards"])
def move_group_member(assessment_id: uuid.UUID, body: schemas.GroupMoveIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.move_group_member(db, p, assessment_id, body.student_id, body.board_id)
    db.commit()
    return out


# ============================================================
# FEATURE 20: ANNOUNCEMENTS AND DISCUSSION THREADS - API
# ============================================================


@router.get("/app/announcements", tags=["F20 announcements and discussions"])
def announcements(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.announcements(db, p)


@router.post("/app/announcements", tags=["F20 announcements and discussions"])
def create_announcement(body: schemas.AnnouncementIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.create_announcement(db, p, body.course_id, body.title, body.body, body.pinned, body.publish_at)
    db.commit()
    return out


@router.get("/app/discussions", tags=["F20 announcements and discussions"])
def discussions(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.discussions(db, p)


@router.post("/app/discussions", tags=["F20 announcements and discussions"])
def create_discussion(body: schemas.DiscussionIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.create_discussion(db, p, body.assignment_id, body.title, body.body, body.tags)
    db.commit()
    return out


@router.post("/app/discussions/{thread_id}/reply", tags=["F20 announcements and discussions"])
def reply_discussion(thread_id: uuid.UUID, body: schemas.ReplyIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.reply_discussion(db, p, thread_id, body.text)
    db.commit()
    return out


@router.post("/app/discussions/{thread_id}/like", tags=["F20 announcements and discussions"])
def like_discussion(thread_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.like_discussion(db, p, thread_id)
    db.commit()
    return out


@router.post("/app/discussions/{thread_id}/view", tags=["F20 announcements and discussions"])
def view_discussion(thread_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.view_discussion(db, p, thread_id)
    db.commit()
    return out


@router.post("/app/discussions/{thread_id}/accept-reply", tags=["F20 announcements and discussions"])
def accept_reply(thread_id: uuid.UUID, body: schemas.AcceptReplyIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.accept_reply(db, p, thread_id, body.reply_id)
    db.commit()
    return out


@router.get("/app/directory", tags=["F20 announcements and discussions"])
def directory(q: str = Query("", max_length=100), p: Principal = P, db: Session = DB) -> list[Json]:
    return c.directory(db, p, q)


@router.get("/app/conversations", tags=["F20 announcements and discussions"])
def conversations(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.conversations(db, p)


@router.post("/app/conversations", tags=["F20 announcements and discussions"])
def start_conversation(body: schemas.ConversationIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.start_conversation(db, p, body.recipient_ids, body.subject, body.body)
    db.commit()
    return out


@router.get("/app/conversations/{conversation_id}/messages", tags=["F20 announcements and discussions"])
def messages(conversation_id: uuid.UUID, p: Principal = P, db: Session = DB) -> list[Json]:
    out = c.messages(db, p, conversation_id)
    db.commit()  # marks the conversation read
    return out


@router.post("/app/conversations/{conversation_id}/messages", tags=["F20 announcements and discussions"])
def send_message(conversation_id: uuid.UUID, body: schemas.MessageIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.send_message(db, p, conversation_id, body.body)
    db.commit()
    return out


# ============================================================
# FEATURE 21: SUBMISSION AND PROGRESS ANALYTICS - API
# ============================================================


@router.get("/app/analytics/submissions", tags=["F21 analytics"])
def submission_analytics(p: Principal = P, db: Session = DB) -> Json:
    return c.submission_analytics(db, p)


@router.get("/app/analytics/study-hours", tags=["F21 analytics"])
def study_hours(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.study_hours(db, p)


@router.get("/app/analytics/monthly-activity", tags=["F21 analytics"])
def monthly_activity(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.monthly_activity(db, p)


@router.get("/app/activity/recent", tags=["F21 analytics"])
def recent_activity(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.recent_activity(db, p)


@router.get("/app/analytics/department", tags=["F21 analytics"])
def department_performance(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.department_performance(db, p)


# ============================================================
# FEATURE 22: AT-RISK STUDENT EARLY WARNING - API
# ============================================================


@router.get("/app/students-at-risk", tags=["F22 early warning"])
def students_at_risk(p: Principal = P, db: Session = DB) -> list[Json]:
    out = c.students_at_risk(db, p)
    db.commit()  # the view is audited
    return out


@router.get("/app/analytics/risk-distribution", tags=["F22 early warning"])
def risk_distribution(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.risk_distribution(db, p)


# ============================================================
# FEATURE 23: REPORT EXPORT - API
# ============================================================


@router.get("/reports", response_model=list[schemas.ReportOut], tags=["F23 reports"])
def reports(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.my_reports(db, p)


@router.post("/reports", response_model=schemas.ReportOut, status_code=202, tags=["F23 reports"])
def request_report(body: schemas.ReportIn, background: BackgroundTasks, p: Principal = P, db: Session = DB) -> Json:
    scope = AnalyticsScope(body.date_from, body.date_to, body.section_id, body.student_id)
    out = c.request_report(db, p, body.kind, body.file_format, scope)
    db.commit()
    background.add_task(c.build_report_in_background, out["id"])
    return out


@router.get("/reports/students", tags=["F23 reports"])
def report_students(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.report_students(db, p)


@router.get("/reports/{report_id}/download", tags=["F23 reports"])
def download_report(report_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    filename, media_type, data = c.download_report(db, p, report_id)
    db.commit()  # the download is audited
    return attachment(data, filename, media_type)


# ============================================================
# FEATURE 24: CALENDAR SYNCHRONIZATION - API
# ============================================================


@router.get("/calendar-connections", response_model=list[schemas.CalendarConnectionOut], tags=["F24 calendar sync"])
def calendar_connections(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.calendar_connections(db, p)


@router.get("/calendar-providers", response_model=list[schemas.CalendarProviderOut], tags=["F24 calendar sync"])
def calendar_providers(p: Principal = P) -> list[dict[str, str]]:
    return providers.calendar_providers()


@router.post("/calendar-connections/{provider}/start", response_model=schemas.UrlOut, tags=["F24 calendar sync"])
def calendar_connect_start(
    provider: Literal["google", "microsoft"], response: Response, p: Principal = P
) -> schemas.UrlOut:
    url, binder = c.calendar_connect_start(p, provider)
    set_oauth_cookie(response, OAUTH_CALENDAR_COOKIE, binder)
    return schemas.UrlOut(url=url)


@router.post(
    "/calendar-connections", response_model=schemas.CalendarConnectionOut, status_code=201, tags=["F24 calendar sync"]
)
def calendar_connect(
    body: schemas.CalendarConnectIn, request: Request, response: Response, p: Principal = P, db: Session = DB
) -> Json:
    out = c.calendar_connect(
        db, p, body.provider, body.authorization_code, body.state, request.cookies.get(OAUTH_CALENDAR_COOKIE)
    )
    db.commit()
    response.delete_cookie(OAUTH_CALENDAR_COOKIE, path="/api/v1", domain=get_settings().cookie_domain)
    return out


@router.post("/calendar-connections/{connection_id}/sync", tags=["F24 calendar sync"])
def sync_calendar(connection_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.sync_calendar(db, p, connection_id)
    db.commit()
    return out


@router.post(
    "/calendar-connections/{connection_id}/revoke",
    response_model=schemas.CalendarConnectionOut,
    tags=["F24 calendar sync"],
)
def revoke_calendar(connection_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.revoke_calendar(db, p, connection_id)
    db.commit()
    return out


# ============================================================
# FEATURE 25: AUDIT LOGS AND SYSTEM CONFIGURATION - API
# ============================================================


@router.get("/app/audit-logs", tags=["F25 audit and configuration"])
def audit_logs(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.audit_logs(db, p)


@router.get("/admin/settings", response_model=list[schemas.SettingOut], tags=["F25 audit and configuration"])
def settings(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.settings_rows(db, p)


@router.put("/admin/settings/{key}", response_model=schemas.SettingOut, tags=["F25 audit and configuration"])
def update_setting(key: str, body: schemas.SettingIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.update_setting(db, p, key, body.value)
    db.commit()
    return out


@router.delete("/admin/settings/{key}", response_model=schemas.SettingOut, tags=["F25 audit and configuration"])
def reset_setting(key: str, p: Principal = P, db: Session = DB) -> Json:
    out = c.reset_setting(db, p, key)
    db.commit()
    return out


@router.get("/app/system-thresholds", tags=["F25 audit and configuration"])
def system_thresholds(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.system_thresholds(db, p)


@router.post("/app/system-thresholds/{threshold_id}", tags=["F25 audit and configuration"])
def update_threshold(threshold_id: str, body: schemas.ThresholdIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.update_threshold(db, p, threshold_id, body.value)
    db.commit()
    return out


@router.get("/app/admin/overview", tags=["F25 audit and configuration"])
def admin_overview(p: Principal = P, db: Session = DB) -> Json:
    return c.admin_overview(db, p)


# ============================================================
# FEATURE 26: ROLE DASHBOARDS - API
# ============================================================


@router.get("/app/parent/summary", tags=["F26 role dashboards"])
def parent_summary(p: Principal = P, db: Session = DB) -> Json:
    return c.parent_summary(db, p)


# ============================================================
# FEATURE 27: EXAM TIMETABLE - API
# ============================================================


@router.get("/app/exams", tags=["F27 exam timetable"])
def exams(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.exams(db, p)


@router.post("/app/exams", status_code=201, tags=["F27 exam timetable"])
def schedule_exam(body: schemas.ExamIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.schedule_exam(db, p, body.model_dump())
    db.commit()
    return out


@router.post("/app/exams/publish", tags=["F27 exam timetable"])
def publish_exam_timetable(body: schemas.ConfirmIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.publish_exam_timetable(db, p, body.confirm)
    db.commit()
    return out


# ============================================================
# FEATURE 28: SUPPORT TICKETS - API
# ============================================================


@router.get("/app/tickets", tags=["F28 support tickets"])
def tickets(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.tickets(db, p)


@router.post("/app/tickets", tags=["F28 support tickets"])
def create_ticket(body: schemas.TicketIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.create_ticket(db, p, body.subject, body.description, body.category, body.priority)
    db.commit()
    return out


@router.post("/app/tickets/{ticket_id}/reply", tags=["F28 support tickets"])
def reply_ticket(ticket_id: uuid.UUID, body: schemas.TicketReplyIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.reply_ticket(db, p, ticket_id, body.text, body.internal)
    db.commit()
    return out


@router.post("/app/tickets/{ticket_id}/status", tags=["F28 support tickets"])
def set_ticket_status(ticket_id: uuid.UUID, body: schemas.TicketStatusIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.set_ticket_status(db, p, ticket_id, body.status)
    db.commit()
    return out


@router.get("/app/support/users", tags=["F28 support tickets"])
def support_user_lookup(q: str = Query("", max_length=80), p: Principal = P, db: Session = DB) -> list[Json]:
    out = c.support_user_lookup(db, p, q)
    db.commit()  # the lookup is audited
    return out


# ============================================================
# FEATURE 29: ADVISING AND INTERVENTIONS - API
# ============================================================


@router.get("/app/advisees", tags=["F29 advising"])
def advisees(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.advisees(db, p)


@router.post("/app/advisees/{student_id}/interventions", tags=["F29 advising"])
def add_intervention(student_id: uuid.UUID, body: schemas.InterventionIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.add_intervention(db, p, student_id, body.model_dump())
    db.commit()
    return out


# ============================================================
# FEATURE 32: MACHINE-LEARNING MODELS - API
# ============================================================


@router.get("/app/ml/models", tags=["F32 machine learning"])
def ml_models(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.ml_models(db, p)


@router.post("/app/ml/retrain", tags=["F32 machine learning"])
def retrain_models(p: Principal = P, db: Session = DB) -> Json:
    out = c.request_retraining(db, p)
    db.commit()
    return out


@router.get("/app/ml/{role}", tags=["F32 machine learning"])
def role_predictions(role: str, p: Principal = P, db: Session = DB) -> Json:
    return c.role_predictions(db, p, role)


@router.get("/app/ml/{role}/chat", tags=["F32 machine learning"])
def model_chat_info(role: str, p: Principal = P, db: Session = DB) -> Json:
    return c.model_chat_info(db, p, role)


@router.post("/app/ml/{role}/chat", tags=["F32 machine learning"])
def ask_model(role: str, body: schemas.ChatIn, p: Principal = P, db: Session = DB) -> Json:
    return c.ask_model(db, p, role, [m.model_dump() for m in body.messages])
