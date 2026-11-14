"""VIEWS - every HTTP route (the V in MVC): parse, authorize, call a controller, commit, return a schema.

Sections are ordered by feature: SHARED first, then F1 … F25, then the extra features (F26–F31, ML).
"""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, WebSocket
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app import middleware
from app.config import get_settings
from app.controllers import (
    actions,
    constants,
    controllers,
    data_types,
    formatting,
    model_chat,
    permissions,
    queries,
    services,
    tasks,
)
from app.controllers.constants import METRICS
from app.controllers.controllers import get_setting
from app.controllers.permissions import (
    CAPABILITIES,
    Principal,
    advisor_level,
    can_on_section,
    require_section,
    section_ctx,
)
from app.controllers.providers import calendar as calendar_provider
from app.controllers.providers import sso
from app.database import get_db
from app.models.models import (
    Assessment,
    DeadlineChangeRequest,
    DiscussionPost,
    GuardianInvite,
    Holiday,
    Milestone,
    Notification,
    RegistrationKey,
    ReportExport,
    ReportSchedule,
    Role,
    Section,
    StoredFile,
    User,
    UserRole,
)
from app.security import client_ip, get_principal, require, require_any
from app.utils import (
    NotAuthenticated,
    NotFound,
    Page,
    PageParams,
    PermissionDenied,
    ValidationFailed,
    apply_sort,
    paginate,
    utcnow,
)
from app.views import schemas
from app.views.helper import (
    DB,
    OAUTH_CAL_COOKIE,
    OAUTH_SSO_COOKIE,
    PRIORITY,
    REFRESH_COOKIE,
    WS_AUTH_TIMEOUT,
    WS_RECHECK_SECONDS,
    J,
    L,
    P,
    _announcement_out,
    _assessments_out,
    _block_out,
    _board,
    _card,
    _clear_cookies,
    _conn,
    _course_out,
    _extensions_out,
    _get,
    _grant_out,
    _grants,
    _heatmap_out,
    _invite_out,
    _key_out,
    _link,
    _link_out,
    _login_out,
    _moderator,
    _mv,
    _personal_models_out,
    _posts,
    _prefetch,
    _refresh_from_request,
    _role_out,
    _safe_close,
    _scope_in_institution,
    _section_out,
    _set_oauth_cookie,
    _set_session_cookies,
    _staff_section,
    _student_self,
    _sub,
    _sub_out,
    _support_out,
    _swap_out,
    _target,
    _te,
    _thread_out,
    _token_out,
    _user_out,
    _visible,
    _ws_authenticate,
    filter_params,
)
from app.views.schemas import (
    AISuggestionOut,
    AlertOut,
    AuditOut,
    ConnectIn,
    ConnectionOut,
    DeliveryOut,
    FileOut,
    IntegrationStatus,
    JobRunOut,
    NotificationOut,
    OutboxItem,
    ReportIn,
    ReportOut,
    ScheduleIn,
    ScheduleOut,
    SettingIn,
    SettingOut,
    UnreadOut,
)

# ==================================================================================================
# SHARED — used by several features (routers, helpers, settings and base classes)
# ==================================================================================================


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
# Controllers + views: configuration, job status, integration health.
admin_router = APIRouter(prefix="/admin", tags=["admin"])


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
# Advising routes: assigned-student detail view and intervention history.
advising_router = APIRouter(prefix="/advising", tags=["advising"])


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
# Feature F23 / FR-23 — Report Export (Owner: Member 4)
# Controllers + views: metric definitions, overview, risk lists, advisor
# view, report exports (audited) and scheduled reports.
analytics_router = APIRouter(tags=["analytics"])


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
# Controllers: assessments, publication, calendar, submissions, grading,
# waivers, milestones.
assessments_router = APIRouter(tags=["assessments"])


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
# Controllers + views: audit log. Full detail for `audit.read`; Helpdesk
# (`audit.read_minimal`) sees only the minimum: what happened, when, and to what.
audit_router = APIRouter(prefix="/audit", tags=["audit"])


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
# Controllers: boards, cards, comments, activity; announcements; discussions.
collaboration_router = APIRouter(tags=["collaboration"])


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Controllers: institution structure, terms, holidays, courses, sections,
# rosters, enrollment and staff assignment.
courses_router = APIRouter(tags=["courses"])


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
# Role dashboard routes. Each payload is computed live from the database.
dashboards_router = APIRouter(prefix="/dashboards", tags=["dashboards"])


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Exam routes (registrar): overview with clash detection, scheduling,
# timetable publication; students read their published sessions.
exams_router = APIRouter(tags=["exams"])


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
# Controllers: extension requests, decisions, counter-offers, withdrawals,
# disputes; redacted Helpdesk dispute view.
extensions_router = APIRouter(prefix="/extensions", tags=["extensions"])


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
# Controllers: authentication, 2FA, sessions, password reset.
#
# Browser session design (ADR-0002):
# - Access token (15 min) returned in the JSON body; the SPA keeps it in memory.
# - Refresh token in an HttpOnly, Secure, SameSite=Strict cookie scoped to
#   /api/v1/auth. Rotated on every refresh.
# - Double-submit CSRF token: non-HttpOnly `lms_csrf` cookie + `X-CSRF-Token`
#   header, required on cookie-authenticated state-changing auth calls.
identity_router = APIRouter(prefix="/auth", tags=["auth"])


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
# Controllers + views: file upload/download, calendar connections & sync, AI suggestions.
integrations_router = APIRouter(tags=["integrations"])


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
# ML routes: model registry and monitoring (admin), predictions with
# explanations (role-scoped), workload forecast, estimate analysis.
ml_router = APIRouter(prefix="/ml", tags=["ml"])


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
# Controllers + views: notification center, delivery status, dev outbox, alerts.
notifications_router = APIRouter(tags=["notifications"])


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
# Planner routes: study plan (generate, accept, move, delete) and time tracking.
planner_router = APIRouter(tags=["planner"])


# Feature F30 / FR-30 — Global Search [extra feature, no owner in the team table]
# Global search route (header search box).
search_router = APIRouter(tags=["search"])


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
# Support ticket routes.
support_router = APIRouter(prefix="/support", tags=["support"])


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
# Controllers: profile, preferences, users, roles, grants, advisor and guardian links.
users_router = APIRouter(tags=["users"])


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
# Controllers: student workload, heatmaps (own / student / cohort / department),
# deadline swaps, guardian read-only summary.
workload_router = APIRouter(tags=["workload"])


# Thin routes over the `ui_*` controllers. Authentication is the normal Bearer access token; every
# rule (capability, scope, ownership) is enforced in the controller the route calls.
app_router = APIRouter(prefix="/app", tags=["web-ui"])


# ==================================================================================================
# F1 / FR-01 — User Authentication
# ==================================================================================================


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/login", response_model=schemas.LoginOut)
def login(
    body: schemas.LoginIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.LoginOut:
    out = controllers.login(db, body.email, body.password, client_ip(request), request.headers.get("user-agent"))
    return _login_out(response, out)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.get("/demo-mode")
def demo_mode() -> dict[str, Any]:
    """Whether one-click demo sign-in is available (never in production)."""
    on = controllers.demo_enabled()
    return {"enabled": on, "roles": list(constants.DEMO_PERSONAS) if on else []}


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/demo-token", response_model=schemas.TokenOut)
def demo_token(
    body: schemas.UIDemoTokenIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.TokenOut:
    pair = controllers.demo_session(db, body.role, client_ip(request), request.headers.get("user-agent"))
    return _token_out(response, pair)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/mfa/verify", response_model=schemas.TokenOut)
def mfa_verify(
    body: schemas.MfaVerifyIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.TokenOut:
    pair = controllers.verify_mfa(
        db, body.mfa_token, body.method, body.code, client_ip(request), request.headers.get("user-agent")
    )
    return _token_out(response, pair)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/mfa/send-code", response_model=schemas.MessageOut, status_code=202)
def mfa_send_code(body: schemas.SendCodeIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    middleware.enforce_email_send("otp:" + body.mfa_token[-24:], client_ip(request))
    controllers.send_otp(db, body.mfa_token, body.channel)
    return schemas.MessageOut(message="Code sent. It expires in 10 minutes.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@identity_router.post("/mfa/enrollment/start", response_model=schemas.TotpStartOut)
def enrollment_start(body: schemas.MfaTokenIn, db: Session = Depends(get_db)) -> schemas.TotpStartOut:
    user = controllers.enrollment_user(db, body.mfa_token)
    return schemas.TotpStartOut(**controllers.totp_begin(db, user))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@identity_router.post("/mfa/enrollment/confirm", response_model=schemas.EnrollConfirmOut)
def enrollment_confirm(
    body: schemas.EnrollConfirmIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.EnrollConfirmOut:
    user = controllers.enrollment_user(db, body.mfa_token)
    codes = controllers.totp_confirm(db, user, body.code, client_ip(request))
    pair = controllers.create_session(
        db, user, method="password", mfa_verified=True, ip=client_ip(request), ua=request.headers.get("user-agent")
    )
    db.commit()
    _set_session_cookies(response, pair)
    return schemas.EnrollConfirmOut(recovery_codes=codes, access_token=pair.access_token, expires_in=pair.expires_in)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/refresh", response_model=schemas.TokenOut)
def refresh(
    request: Request, response: Response, body: schemas.RefreshIn | None = None, db: Session = Depends(get_db)
) -> schemas.TokenOut:
    raw = _refresh_from_request(request, body)
    try:
        pair = controllers.refresh(db, raw, client_ip(request))
    except NotAuthenticated:
        _clear_cookies(response)
        raise
    if not (body and body.refresh_token):
        _set_session_cookies(response, pair)
    return schemas.TokenOut(access_token=pair.access_token, expires_in=pair.expires_in)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.get("/session")
def session_status(request: Request, response: Response, db: Session = Depends(get_db)) -> J:
    """Read-only sign-in check for the public landing page (never rotates the refresh token)."""
    response.headers["Cache-Control"] = "no-store"
    return controllers.session_status(db, request.cookies.get(REFRESH_COOKIE))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/logout", status_code=204)
def logout(
    request: Request, response: Response, body: schemas.RefreshIn | None = None, db: Session = Depends(get_db)
) -> Response:
    try:
        raw = _refresh_from_request(request, body)
        sess = queries.session_for_refresh_token(db, raw)
        if sess:
            controllers.revoke_session(db, sess, "logout")
            db.commit()
    except NotAuthenticated:
        pass
    resp = Response(status_code=204)
    _clear_cookies(resp)
    return resp


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/logout-all", response_model=schemas.MessageOut)
def logout_all(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.MessageOut:
    n = actions.sign_out_everywhere(db, p)
    db.commit()
    return schemas.MessageOut(message=f"Signed out of {n} sessions.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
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
        for s in queries.active_sessions(db, p)
    ]


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.delete("/sessions/{session_id}", status_code=204)
def identity_revoke(
    session_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> Response:
    actions.revoke_own_session(db, p, session_id)
    db.commit()
    return Response(status_code=204)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.get("/mfa", response_model=schemas.MfaStatusOut)
def mfa_status(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.MfaStatusOut:
    return schemas.MfaStatusOut(**queries.mfa_status(db, p))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/mfa/totp/start", response_model=schemas.TotpStartOut)
def totp_start(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.TotpStartOut:
    return schemas.TotpStartOut(**controllers.totp_begin(db, p.user))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/mfa/totp/confirm", response_model=schemas.RecoveryCodesOut)
def totp_confirm(
    body: schemas.CodeIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.RecoveryCodesOut:
    return schemas.RecoveryCodesOut(recovery_codes=controllers.totp_confirm(db, p.user, body.code, p.ip))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/mfa/recovery-codes", response_model=schemas.RecoveryCodesOut)
def new_recovery_codes(
    body: schemas.CodeIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.RecoveryCodesOut:
    return schemas.RecoveryCodesOut(recovery_codes=controllers.regenerate_recovery_codes(db, p.user, body.code, p.ip))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/mfa/totp/remove", response_model=schemas.MessageOut)
def remove_totp(
    body: schemas.RemoveFactorIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controllers.remove_own_factor(db, p.user, body.password, body.code, p.ip)
    return schemas.MessageOut(message="Authenticator app removed.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/email-verification/confirm", response_model=schemas.MessageOut)
def verify_email(body: schemas.VerifyEmailIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    controllers.confirm_email_verification(db, body.token, body.new_password, client_ip(request))
    return schemas.MessageOut(message="Your email address is confirmed. You can sign in now.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/email-verification/confirm-code", response_model=schemas.MessageOut)
def verify_email_code(
    body: schemas.VerifyEmailCodeIn, request: Request, db: Session = Depends(get_db)
) -> schemas.MessageOut:
    """Confirm the email address with the 6-digit code from the confirmation email."""
    controllers.confirm_email_verification_code(db, body.email, body.code, body.new_password, client_ip(request))
    return schemas.MessageOut(message="Your email address is confirmed. You can sign in now.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/email-verification/resend", response_model=schemas.MessageOut, status_code=202)
def resend_verification(
    body: schemas.ResendVerificationIn, request: Request, db: Session = Depends(get_db)
) -> schemas.MessageOut:
    middleware.enforce_email_send(body.email, client_ip(request))
    controllers.resend_email_verification(db, body.email)
    return schemas.MessageOut(
        message="If that account needs confirming, we've sent a new code and link. Check your inbox."
    )


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/password-reset/request", response_model=schemas.MessageOut, status_code=202)
def reset_request(body: schemas.ResetRequestIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    middleware.enforce_email_send(body.email, client_ip(request))
    controllers.request_password_reset(db, body.email, client_ip(request))
    return schemas.MessageOut(message="If an account exists for that email, we've sent a reset link. Check your inbox.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/password-reset/confirm", response_model=schemas.MessageOut)
def reset_confirm(body: schemas.ResetConfirmIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    controllers.confirm_password_reset(db, body.token, body.new_password, client_ip(request))
    return schemas.MessageOut(message="Password changed. Sign in with your new password.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/password/change", response_model=schemas.MessageOut)
def change_password(
    body: schemas.ChangePasswordIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.MessageOut:
    controllers.change_password(db, p.user, body.current_password, body.new_password, p.session_id, p.ip)
    return schemas.MessageOut(message="Password changed. Other devices were signed out.")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.get("/sso/providers", response_model=list[schemas.SsoProviderOut])
def sso_providers() -> list[schemas.SsoProviderOut]:
    return [schemas.SsoProviderOut(**p) for p in sso.available()]


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.get("/sso/{provider}/start", response_model=schemas.OAuthStartOut)
def sso_start(provider: str, response: Response) -> schemas.OAuthStartOut:
    """Begins sign-in with Google or Apple: returns the provider's consent URL and binds the attempt
    to this browser. 501 while the provider has no credentials."""
    url, binder = controllers.sso_start(provider)
    _set_oauth_cookie(response, OAUTH_SSO_COOKIE, binder)
    response.headers["Cache-Control"] = "no-store"
    return schemas.OAuthStartOut(url=url)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@identity_router.post("/sso/apple/return", include_in_schema=False)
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
@identity_router.post("/sso/{provider}/callback", response_model=schemas.LoginOut)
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
    out = controllers.sso_sign_in(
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


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@users_router.post("/users/{user_id}/mfa-reset", status_code=204)
def mfa_reset(
    user_id: uuid.UUID,
    body: schemas.MfaResetIn,
    p: Principal = Depends(require("mfa.reset")),
    db: Session = Depends(get_db),
) -> Response:
    controllers.admin_reset_mfa(db, p.user, _target(db, p, user_id), body.reason, p.ip)
    return Response(status_code=204)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@app_router.post("/lessons/{lesson_id}/complete")
def ui_complete_lesson(lesson_id: uuid.UUID, body: schemas.UILessonIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_complete_lesson(db, p, lesson_id, body.done)


# ==================================================================================================
# F2 / FR-02 — Role-Based Access Control
# ==================================================================================================


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@users_router.get("/capabilities", response_model=list[schemas.CapabilityOut])
def capabilities(_: Principal = Depends(get_principal)) -> list[schemas.CapabilityOut]:
    return [schemas.CapabilityOut(key=k, description=d) for k, d in CAPABILITIES.items()]


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@users_router.get("/users", response_model=Page[schemas.UserOut])
def list_users(
    params: PageParams = Depends(), p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> Page[schemas.UserOut]:
    stmt = queries.users_stmt(p, params.q)
    stmt = apply_sort(stmt, params.sort, {"name": User.full_name, "email": User.email}, User.full_name)
    rows, total = paginate(db, stmt, params)
    if actions.record_user_search(db, p, params.q):
        db.commit()
    return Page(items=[_user_out(u) for u in rows], total=total, limit=params.limit, offset=params.offset)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@users_router.post("/users", response_model=schemas.UserOut, status_code=201)
def create_user(
    body: schemas.UserCreateIn, p: Principal = Depends(require("user.manage")), db: Session = Depends(get_db)
) -> schemas.UserOut:
    # Invitation = an email-confirmation link that also sets the first
    # password; the admin never sees or chooses a password.
    u = controllers.create_user(db, p, body.email, body.full_name, body.timezone, body.role_key)
    db.commit()
    db.refresh(u)
    return _user_out(u)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@users_router.patch("/users/{user_id}/status", response_model=schemas.UserOut)
def set_status(
    user_id: uuid.UUID,
    body: schemas.UserStatusIn,
    p: Principal = Depends(require("user.manage")),
    db: Session = Depends(get_db),
) -> schemas.UserOut:
    u = _target(db, p, user_id)
    controllers.set_status(db, p, u, body.status, body.reason)
    db.commit()
    return _user_out(u)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@users_router.get("/users/{user_id}/roles", response_model=list[schemas.GrantOut])
def user_grants(
    user_id: uuid.UUID, p: Principal = Depends(require("role.manage")), db: Session = Depends(get_db)
) -> list[schemas.GrantOut]:
    return _grants(_target(db, p, user_id))


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@users_router.post("/users/{user_id}/roles", response_model=schemas.GrantOut, status_code=201)
def add_grant(
    user_id: uuid.UUID,
    body: schemas.GrantIn,
    p: Principal = Depends(require("role.manage")),
    db: Session = Depends(get_db),
) -> schemas.GrantOut:
    g = controllers.grant_role(
        db, p, _target(db, p, user_id), body.role_key, body.scope_type, body.scope_id, body.granted_capabilities
    )
    db.commit()
    return _grant_out(g)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@users_router.delete("/users/{user_id}/roles/{grant_id}", status_code=204)
def remove_grant(
    user_id: uuid.UUID,
    grant_id: uuid.UUID,
    p: Principal = Depends(require("role.manage")),
    db: Session = Depends(get_db),
) -> Response:
    g = db.get(UserRole, grant_id)
    if g is None or g.user_id != _target(db, p, user_id).id:
        raise NotFound()
    controllers.revoke_grant(db, p, g)
    db.commit()
    return Response(status_code=204)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@users_router.get("/roles", response_model=list[schemas.RoleOut])
def list_roles(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.RoleOut]:
    return [_role_out(r) for r in queries.visible_roles(db, p)]


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@users_router.post("/roles", response_model=schemas.RoleOut, status_code=201)
def create_role(
    body: schemas.RoleIn, p: Principal = Depends(require("role.manage")), db: Session = Depends(get_db)
) -> schemas.RoleOut:
    r = controllers.create_custom_role(
        db, p, body.key, body.name, body.description, body.default_scope, body.capabilities
    )
    db.commit()
    return _role_out(r)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@users_router.put("/roles/{role_id}/capabilities", response_model=schemas.RoleOut)
def set_role_caps(
    role_id: uuid.UUID,
    body: schemas.RoleCapsIn,
    p: Principal = Depends(require("role.manage")),
    db: Session = Depends(get_db),
) -> schemas.RoleOut:
    r = db.get(Role, role_id)
    if r is None:
        raise NotFound()
    controllers.set_role_caps(db, p, r, body.capabilities)
    db.commit()
    return _role_out(r)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@app_router.get("/users")
def ui_users(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_users(db, p)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@app_router.post("/administrators", status_code=201)
def ui_grant_admin(body: schemas.UIAdminGrantIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_grant_admin(db, p, str(body.email), body.role)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@app_router.delete("/administrators/{user_id}")
def ui_revoke_admin(
    user_id: uuid.UUID, role: Literal["admin", "superadmin"] = Query(...), p: Principal = P, db: Session = DB
) -> J:
    return controllers.ui_revoke_admin(db, p, user_id, role)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@app_router.get("/role-permissions")
def ui_role_permission_rows(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_role_permission_rows(db, p)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@app_router.get("/permissions/{role_key}")
def ui_role_permissions(role_key: str, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_role_permissions(db, p, role_key)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@app_router.put("/permissions/{role_key}")
def ui_update_role_permissions(role_key: str, body: schemas.UIPermissionsIn, p: Principal = P, db: Session = DB) -> J:
    if body.reset:
        return controllers.ui_reset_role_permissions(db, p, role_key)
    return controllers.ui_update_role_permissions(db, p, role_key, body.overrides)


# ==================================================================================================
# F3 / FR-03 — Profile and Notification Preferences
# ==================================================================================================


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
@users_router.get("/me", response_model=schemas.MeOut)
def me(p: Principal = Depends(get_principal)) -> schemas.MeOut:
    u = p.user
    return schemas.MeOut(
        id=u.id,
        email=u.email,
        full_name=u.full_name,
        photo_url=u.photo_url,
        phone=u.phone,
        timezone=u.timezone,
        locale=u.locale,
        roles=sorted(p.role_keys),
        capabilities=sorted({c for g in p.grants for c in g.caps}),
        grants=_grants(u),
        institution_id=u.institution_id,
    )


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
@users_router.patch("/me", response_model=schemas.MeOut)
def update_me(
    body: schemas.ProfileIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.MeOut:
    for k, val in body.model_dump(exclude_unset=True).items():
        setattr(p.user, k, val)
    db.commit()
    return me(p)


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
@users_router.get("/me/preferences", response_model=schemas.PreferencesModel)
def get_prefs(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.PreferencesModel:
    pref = controllers.preferences(db, p.id)
    db.commit()
    return schemas.PreferencesModel.model_validate(pref, from_attributes=True)


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
@users_router.put("/me/preferences", response_model=schemas.PreferencesModel)
def put_prefs(
    body: schemas.PreferencesModel, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.PreferencesModel:
    pref = controllers.preferences(db, p.id)
    for k, val in body.model_dump().items():
        setattr(pref, k, val)
    db.commit()
    return body


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
@app_router.get("/me")
def ui_me(p: Principal = P, db: Session = DB) -> J:
    actions.touch_last_active(db, p.user)
    return controllers.ui_me(db, p)


# ==================================================================================================
# F4 / FR-04 — Course and Section Management
# ==================================================================================================


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.get("/departments", response_model=list[schemas.DepartmentOut])
def departments(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.DepartmentOut]:
    return [
        schemas.DepartmentOut.model_validate(r, from_attributes=True) for r in queries.institution_departments(db, p)
    ]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.post("/departments", response_model=schemas.DepartmentOut, status_code=201)
def create_department(
    body: schemas.DepartmentIn, p: Principal = Depends(require("course.manage")), db: Session = Depends(get_db)
) -> schemas.DepartmentOut:
    d = controllers.create_department(db, p, body.model_dump())
    db.commit()
    return schemas.DepartmentOut.model_validate(d, from_attributes=True)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.get("/programs", response_model=list[schemas.ProgramOut])
def programs(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.ProgramOut]:
    return [schemas.ProgramOut.model_validate(r, from_attributes=True) for r in queries.institution_programs(db, p)]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.post("/programs", response_model=schemas.ProgramOut, status_code=201)
def create_program(
    body: schemas.ProgramIn, p: Principal = Depends(require("course.manage")), db: Session = Depends(get_db)
) -> schemas.ProgramOut:
    pr = controllers.create_program(db, p, body.model_dump())
    db.commit()
    return schemas.ProgramOut.model_validate(pr, from_attributes=True)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.get("/cohorts", response_model=list[schemas.CohortOut])
def cohorts(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.CohortOut]:
    return [schemas.CohortOut.model_validate(r, from_attributes=True) for r in queries.institution_cohorts(db, p)]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.post("/cohorts", response_model=schemas.CohortOut, status_code=201)
def create_cohort(
    body: schemas.CohortIn, p: Principal = Depends(require("course.manage")), db: Session = Depends(get_db)
) -> schemas.CohortOut:
    c = controllers.create_cohort(db, p, body.model_dump())
    db.commit()
    return schemas.CohortOut.model_validate(c, from_attributes=True)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.get("/terms", response_model=list[schemas.TermOut])
def terms(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.TermOut]:
    return [schemas.TermOut.model_validate(r, from_attributes=True) for r in queries.institution_terms(db, p)]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.get("/terms/current", response_model=schemas.TermOut | None)
def current_term(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.TermOut | None:
    t = queries.current_term(db, p.institution_id)
    return schemas.TermOut.model_validate(t, from_attributes=True) if t else None


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@courses_router.post("/terms", response_model=schemas.TermOut, status_code=201)
def create_term(
    body: schemas.TermIn, p: Principal = Depends(require("term.manage")), db: Session = Depends(get_db)
) -> schemas.TermOut:
    t = controllers.create_term(db, p, body)
    db.commit()
    return schemas.TermOut.model_validate(t, from_attributes=True)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@courses_router.patch("/terms/{term_id}", response_model=schemas.TermOut)
def patch_term(
    term_id: uuid.UUID,
    body: schemas.TermPatch,
    p: Principal = Depends(require("term.manage")),
    db: Session = Depends(get_db),
) -> schemas.TermOut:
    t = queries.get_term(db, p, term_id)
    controllers.update_term(db, p, t, body)
    db.commit()
    return schemas.TermOut.model_validate(t, from_attributes=True)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.post("/terms/{term_id}/archive", response_model=schemas.TermOut)
def archive_term(
    term_id: uuid.UUID, p: Principal = Depends(require("term.archive")), db: Session = Depends(get_db)
) -> schemas.TermOut:
    t = queries.get_term(db, p, term_id)
    controllers.archive_term(db, p, t)
    db.commit()
    return schemas.TermOut.model_validate(t, from_attributes=True)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.get("/holidays", response_model=list[schemas.HolidayOut])
def holidays(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.HolidayOut]:
    return [schemas.HolidayOut.model_validate(r, from_attributes=True) for r in queries.institution_holidays(db, p)]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@courses_router.post("/holidays", response_model=schemas.HolidayOut, status_code=201)
def create_holiday(
    body: schemas.HolidayIn, p: Principal = Depends(require("term.manage")), db: Session = Depends(get_db)
) -> schemas.HolidayOut:
    h = controllers.create_holiday(db, p, body)
    db.commit()
    return schemas.HolidayOut.model_validate(h, from_attributes=True)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.delete("/holidays/{holiday_id}", status_code=204)
def delete_holiday(
    holiday_id: uuid.UUID, p: Principal = Depends(require("term.manage")), db: Session = Depends(get_db)
) -> Response:
    h = db.get(Holiday, holiday_id)
    if h is None or h.institution_id != p.institution_id:
        raise NotFound()
    controllers.delete_holiday(db, p, h)
    db.commit()
    return Response(status_code=204)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.get("/sections", response_model=list[schemas.SectionOut])
def my_sections(
    include_archived: bool = False, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.SectionOut]:
    """Sections the caller can read: enrolled (student) or in staff scope."""
    return [_section_out(db, s, p) for s in queries.readable_sections(db, p, include_archived)]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.get("/courses", response_model=list[schemas.CourseOut])
def list_courses(
    include_archived: bool = False, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.CourseOut]:
    """Courses the caller manages or teaches, with the sections they may see. Students use /sections."""
    return [
        _course_out(c, [_section_out(db, s, p) for s in secs])
        for c, secs in controllers.courses_in_scope(db, p, include_archived)
    ]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.post("/courses", response_model=schemas.CourseOut, status_code=201)
def create_course(
    body: schemas.CourseIn, p: Principal = Depends(require("course.manage")), db: Session = Depends(get_db)
) -> schemas.CourseOut:
    c = controllers.create_course(db, p, body.model_dump())
    db.commit()
    return _course_out(c, [])


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.post("/courses/{course_id}/sections", response_model=schemas.SectionOut, status_code=201)
def create_section(
    course_id: uuid.UUID,
    body: schemas.SectionIn,
    p: Principal = Depends(require("course.manage")),
    db: Session = Depends(get_db),
) -> schemas.SectionOut:
    s = controllers.create_section(db, p, course_id, body.code, body.cohort_id, [m.model_dump() for m in body.schedule])
    db.commit()
    return _section_out(db, s)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.get("/sections/{section_id}", response_model=schemas.SectionOut)
def get_section(
    section_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.SectionOut:
    from app.controllers.permissions import can_read_section

    ctx = section_ctx(db, section_id)
    if ctx.institution_id != p.institution_id or not can_read_section(db, p, ctx, "course.read"):
        raise PermissionDenied()
    s = db.get(Section, section_id)
    assert s is not None
    return _section_out(db, s, p)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.get("/sections/{section_id}/roster", response_model=list[schemas.RosterEntry])
def roster(
    section_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.RosterEntry]:
    """Student-level: teaching staff (submission.read) or enrollment managers only.
    Department heads see aggregates, not rosters."""
    return [
        schemas.RosterEntry(student_id=u.id, full_name=u.full_name, email=u.email, status=e.status)
        for e, u in queries.section_roster(db, p, section_id)
    ]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.get("/sections/{section_id}/staff", response_model=list[schemas.StaffEntry])
def staff(
    section_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.StaffEntry]:
    return [
        schemas.StaffEntry(
            user_id=u.id, full_name=u.full_name, role_key=r.key, granted_capabilities=ur.granted_capabilities
        )
        for ur, u, r in queries.section_staff(db, p, section_id)
    ]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.put("/sections/{section_id}/staff", response_model=schemas.StaffEntry)
def put_staff(
    section_id: uuid.UUID, body: schemas.StaffIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.StaffEntry:
    s, admin = _staff_section(db, p, section_id)
    user_id = body.user_id or queries.user_in_institution_by_email(db, p, str(body.email)).id
    ur = controllers.set_staff(db, p, s, user_id, body.role_key, body.granted_capabilities, admin)
    db.commit()
    u = db.get(User, user_id)
    return schemas.StaffEntry(
        user_id=user_id,
        full_name=u.full_name if u else "",
        role_key=body.role_key,
        granted_capabilities=ur.granted_capabilities,
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.delete("/sections/{section_id}/staff/{user_id}", status_code=204)
def delete_staff(
    section_id: uuid.UUID,
    user_id: uuid.UUID,
    role_key: Literal["instructor", "teaching_assistant"] = Query(...),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Response:
    s, admin = _staff_section(db, p, section_id)
    controllers.remove_staff(db, p, s, user_id, role_key, admin)
    db.commit()
    return Response(status_code=204)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.post("/sections/{section_id}/enrollments", status_code=201)
def enroll(
    section_id: uuid.UUID,
    body: schemas.EnrollIn,
    p: Principal = Depends(require("enrollment.manage")),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    require_section(db, p, "enrollment.manage", section_id)
    s = db.get(Section, section_id)
    assert s is not None
    student_id = body.student_id or queries.user_in_institution_by_email(db, p, str(body.email)).id
    e = controllers.enroll(db, p, s, student_id)
    db.commit()
    return {"id": str(e.id), "status": e.status}


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.delete("/sections/{section_id}/enrollments/{student_id}", status_code=204)
def drop(
    section_id: uuid.UUID,
    student_id: uuid.UUID,
    p: Principal = Depends(require("enrollment.manage")),
    db: Session = Depends(get_db),
) -> Response:
    require_section(db, p, "enrollment.manage", section_id)
    s = db.get(Section, section_id)
    assert s is not None
    controllers.drop(db, p, s, student_id)
    db.commit()
    return Response(status_code=204)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@courses_router.post("/sections/{section_id}/enrollments/import", response_model=schemas.ImportReport)
async def import_roster(
    section_id: uuid.UUID,
    file: UploadFile = File(...),
    dry_run: bool = Query(False),
    p: Principal = Depends(require("enrollment.manage")),
    db: Session = Depends(get_db),
) -> schemas.ImportReport:
    require_section(db, p, "enrollment.manage", section_id)
    content = await file.read(1024 * 1024 + 1)
    if len(content) > 1024 * 1024:
        raise ValidationFailed("Keep roster files under 1 MB.", code="CSV_TOO_LARGE")
    s = db.get(Section, section_id)
    assert s is not None
    report = controllers.import_csv(db, p, s, content, dry_run)
    if report.applied:  # validation errors => nothing was written
        db.commit()
    return report


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@workload_router.get("/workload/sections/{section_id}/heatmap", response_model=schemas.CohortHeatmap)
def section_heatmap(
    section_id: uuid.UUID,
    weeks: int = Query(6, ge=1, le=16),
    start: date | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.CohortHeatmap:
    ctx = section_ctx(db, section_id)
    if ctx.institution_id != p.institution_id or not can_on_section(p, "workload.read", ctx):
        raise PermissionDenied()
    return _heatmap_out(db, p, [section_id], weeks, start)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@workload_router.get("/workload/departments/{department_id}/heatmap", response_model=schemas.CohortHeatmap)
def department_heatmap(
    department_id: uuid.UUID,
    weeks: int = Query(6, ge=1, le=16),
    start: date | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.CohortHeatmap:
    ids = queries.department_heatmap_sections(db, p, department_id)
    return _heatmap_out(db, p, ids, weeks, start)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@workload_router.get("/workload/cohorts/{cohort_id}/heatmap", response_model=schemas.CohortHeatmap)
def cohort_heatmap(
    cohort_id: uuid.UUID,
    weeks: int = Query(6, ge=1, le=16),
    start: date | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.CohortHeatmap:
    ids = queries.cohort_heatmap_sections(db, p, cohort_id)
    return _heatmap_out(db, p, ids, weeks, start)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@app_router.get("/courses")
def ui_courses(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_courses(db, p)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@app_router.get("/course-catalog")
def ui_course_catalog(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_course_catalog(db, p)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@app_router.post("/courses/{course_id}/enroll", status_code=201)
def ui_enroll_course(course_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_enroll_in_course(db, p, course_id)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@app_router.get("/courses/{course_id}")
def ui_course(course_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_course(db, p, course_id)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@app_router.get("/courses/{course_id}/modules")
def ui_course_modules(course_id: uuid.UUID, p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_course_modules(db, p, course_id)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@app_router.get("/workload/by-course")
def ui_workload_by_course(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_workload_by_course(db, p)


# ==================================================================================================
# F5 / FR-05 — Assessment and Deadline Creation
# ==================================================================================================


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@assessments_router.get("/assessments", response_model=Page[schemas.AssessmentOut])
def list_assessments(
    params: PageParams = Depends(),
    section_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    kind: schemas.AssessmentsKind | None = None,
    state: Literal["draft", "scheduled", "published", "canceled"] | None = None,
    due_from: datetime | None = None,
    due_to: datetime | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Page[schemas.AssessmentOut]:
    stmt = queries.assessments_list_stmt(
        p,
        section_id=section_id,
        course_id=course_id,
        kind=kind,
        state=state,
        due_from=due_from,
        due_to=due_to,
        q=params.q,
    )
    stmt = apply_sort(
        stmt,
        params.sort,
        {"due_at": Assessment.due_at, "title": Assessment.title, "weight": Assessment.weight},
        Assessment.due_at,
    )
    rows, total = paginate(db, stmt, params)
    pre = _prefetch(db, p, rows)
    return Page(
        items=[_assessments_out(db, p, a, pre) for a in rows],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@assessments_router.post("/assessments", response_model=schemas.AssessmentOut, status_code=201)
def assessments_create(
    body: schemas.AssessmentIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.AssessmentOut:
    a = controllers.assessments_create(db, p, body)
    db.commit()
    return _assessments_out(db, p, a)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@assessments_router.get("/assessments/{assessment_id}", response_model=schemas.AssessmentOut)
def assessments_get_one(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.AssessmentOut:
    return _assessments_out(db, p, _visible(db, p, assessment_id))


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@assessments_router.patch("/assessments/{assessment_id}", response_model=schemas.AssessmentOut)
def patch(
    assessment_id: uuid.UUID,
    body: schemas.AssessmentPatch,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.AssessmentOut:
    a = _visible(db, p, assessment_id)
    controllers.assessments_update(db, p, a, body)
    db.commit()
    return _assessments_out(db, p, a)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
@assessments_router.get("/assessments/{assessment_id}/check", response_model=schemas.WarningsOut)
def check(
    assessment_id: uuid.UUID,
    due_at: datetime | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.WarningsOut:
    """Preview clash/overload warnings and alternative dates before publishing."""
    a = _visible(db, p, assessment_id)
    permissions.require_staff(db, p, a, "assessment.update")
    if due_at is not None and due_at.tzinfo is None:
        raise ValidationFailed("Include a time zone offset in due_at.")
    return schemas.WarningsOut(
        warnings=controllers.prepublish_warnings(db, a, due_at), suggestions=controllers.suggest_dates(db, a)
    )


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@assessments_router.post("/assessments/{assessment_id}/publish", response_model=schemas.AssessmentOut)
def publish(
    assessment_id: uuid.UUID,
    body: schemas.AssessmentsPublishIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.AssessmentOut:
    a = _visible(db, p, assessment_id)
    controllers.assessments_publish(db, p, a, body.publish_at, body.confirm_warnings)
    db.commit()
    return _assessments_out(db, p, a)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@assessments_router.post("/assessments/{assessment_id}/cancel", response_model=schemas.AssessmentOut)
def cancel(
    assessment_id: uuid.UUID,
    body: schemas.WaiveIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.AssessmentOut:
    a = _visible(db, p, assessment_id)
    controllers.cancel(db, p, a, body.reason)
    db.commit()
    return _assessments_out(db, p, a)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@app_router.get("/assignments")
def ui_assignments(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_assignments(db, p)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@app_router.get("/assignments/{assessment_id}")
def ui_assignment(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_assignment(db, p, assessment_id)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@app_router.get("/assessments")
def ui_assessments(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_assessments(db, p)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@app_router.post("/assessments", status_code=201)
def ui_create_assessment(body: schemas.UIAssessmentIn, p: Principal = P, db: Session = DB) -> J:
    data = body.model_dump(by_alias=True, mode="json")
    return controllers.ui_create_assessment(db, p, data)


# ==================================================================================================
# F6 / FR-06 — Unified Deadline Calendar
# ==================================================================================================


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
@assessments_router.get("/calendar", response_model=list[schemas.CalendarEvent])
def calendar(
    start: datetime = Query(...),
    end: datetime = Query(...),
    course_id: uuid.UUID | None = None,
    kind: str | None = Query(None, max_length=20),
    status: Literal["pending", "submitted", "late", "overdue", "missing"] | None = None,
    priority: Literal["high", "normal"] | None = None,
    include_classes: bool = False,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[schemas.CalendarEvent]:
    events = controllers.calendar_events(
        db, p, start, end, course_id=course_id, kind=kind, status=status, priority=priority
    )
    return [schemas.CalendarEvent(**e) for e in events]


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
@app_router.get("/calendar-events")
def ui_calendar(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_calendar(db, p)


# ==================================================================================================
# F7 / FR-07 — Deadline Extension Workflow
# ==================================================================================================


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@extensions_router.post("", response_model=schemas.ExtensionOut, status_code=201)
def extensions_create(
    body: schemas.ExtensionRequestIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ExtensionOut:
    from app.controllers.permissions import can_view
    from app.models.models import StoredFile

    a = db.get(Assessment, body.assessment_id)
    if a is None or not can_view(db, p, a):
        raise NotFound()
    for fid in body.file_ids:
        f = db.get(StoredFile, fid)
        if f is None or f.owner_id != p.id:
            raise PermissionDenied("Attach files you uploaded yourself.")
    r = controllers.request(db, p, a, body.reason, body.requested_due_at, body.file_ids)
    db.commit()
    return _extensions_out(db, r)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@extensions_router.get("", response_model=Page[schemas.ExtensionOut])
def list_requests(
    params: PageParams = Depends(),
    scope: Literal["mine", "review"] = "mine",
    status: str | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Page[schemas.ExtensionOut]:
    rows, total = paginate(db, queries.extension_requests_stmt(p, scope, status), params)
    return Page(items=[_extensions_out(db, r) for r in rows], total=total, limit=params.limit, offset=params.offset)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@extensions_router.get("/disputes", response_model=Page[schemas.ExtensionOut])
def disputes(
    params: PageParams = Depends(), p: Principal = Depends(require("support.read")), db: Session = Depends(get_db)
) -> Page[schemas.ExtensionOut]:
    """Helpdesk: read-only, reason and attachments redacted."""
    rows, total = paginate(db, queries.disputes_stmt(p), params)
    actions.record_disputes_viewed(db, p, len(rows))
    db.commit()
    return Page(
        items=[_extensions_out(db, r, redact_reason=True) for r in rows],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@extensions_router.get("/{rid}", response_model=schemas.ExtensionOut)
def extensions_get_one(
    rid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ExtensionOut:
    return _extensions_out(db, _get(db, p, rid))


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@extensions_router.post("/{rid}/decision", response_model=schemas.ExtensionOut)
def decide(
    rid: uuid.UUID, body: schemas.DecisionIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ExtensionOut:
    r = controllers.decide(db, p, _get(db, p, rid), body.action, body.comment, body.counter_due_at)
    db.commit()
    return _extensions_out(db, r)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@extensions_router.post("/{rid}/counter-response", response_model=schemas.ExtensionOut)
def counter_response(
    rid: uuid.UUID,
    body: schemas.CounterResponseIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.ExtensionOut:
    r = controllers.respond_counter(db, p, _get(db, p, rid), body.accept, body.comment)
    db.commit()
    return _extensions_out(db, r)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@extensions_router.post("/{rid}/withdraw", response_model=schemas.ExtensionOut)
def withdraw(
    rid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ExtensionOut:
    r = controllers.withdraw(db, p, _get(db, p, rid))
    db.commit()
    return _extensions_out(db, r)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@extensions_router.post("/{rid}/dispute", response_model=schemas.ExtensionOut)
def dispute(
    rid: uuid.UUID,
    body: schemas.ExtensionsCommentIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.ExtensionOut:
    r = controllers.dispute(db, p, _get(db, p, rid), body.comment)
    db.commit()
    return _extensions_out(db, r)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@app_router.get("/extensions")
def ui_extensions(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_extensions(db, p)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@app_router.post("/extensions", status_code=201)
def ui_create_extension(body: schemas.UIExtensionIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_create_extension(
        db, p, body.assignment_id, body.reason, body.requested_deadline, body.file_ids
    )


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@app_router.post("/extensions/{request_id}/review")
def ui_review_extension(
    request_id: uuid.UUID, body: schemas.UIExtensionReviewIn, p: Principal = P, db: Session = DB
) -> J:
    return controllers.ui_review_extension(db, p, request_id, body.decision, body.comment, body.approved_deadline)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@app_router.post("/extensions/{request_id}/withdraw")
def ui_withdraw_extension(request_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_withdraw_extension(db, p, request_id)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@app_router.get("/advisees/extensions")
def ui_advisee_extensions(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_advisee_extensions(db, p)


# ------------------------------------------------------------------ actor coverage (F7, F8, F16, F23)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@extensions_router.post("/{rid}/advise")
def extension_advise(rid: uuid.UUID, body: schemas.ExtensionReviewIn, p: Principal = P, db: Session = DB) -> J:
    """F7 — an Academic Advisor or the Help Desk records a review on an extension request (no decision)."""
    return controllers.ui_advise_extension(db, p, rid, body.recommendation, body.comment)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@app_router.post("/extensions/{rid}/advise")
def ui_extension_advise(rid: uuid.UUID, body: schemas.ExtensionReviewIn, p: Principal = P, db: Session = DB) -> J:
    """F7 — same as POST /extensions/{rid}/advise, in the web UI's shape."""
    return controllers.ui_advise_extension(db, p, rid, body.recommendation, body.comment)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@app_router.get("/support/disputes")
def ui_support_disputes(p: Principal = P, db: Session = DB) -> L:
    """F7 — disputed extension decisions the Help Desk can review."""
    out = controllers.ui_support_disputes(db, p)
    actions.record_disputes_viewed(db, p, len(out))
    db.commit()
    return out


# ==================================================================================================
# F8 / FR-08 — Late Submission Policies
# ==================================================================================================


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@assessments_router.post(
    "/assessments/{assessment_id}/submission", response_model=schemas.SubmissionOut, status_code=201
)
def submit(
    assessment_id: uuid.UUID,
    body: schemas.SubmissionIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.SubmissionOut:
    a = _visible(db, p, assessment_id)
    if body.file_id:
        from app.models.models import StoredFile

        f = db.get(StoredFile, body.file_id)
        if f is None or f.owner_id != p.id:
            raise ValidationFailed("Attach a file you uploaded yourself.")
    s = controllers.submit(db, p, a, body.body, body.file_id)
    db.commit()
    return _sub_out(db, s)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@assessments_router.get("/assessments/{assessment_id}/submission", response_model=schemas.SubmissionOut | None)
def my_submission(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.SubmissionOut | None:
    _visible(db, p, assessment_id)
    s = queries.own_submission(db, p, assessment_id)
    return _sub_out(db, s) if s else None


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@assessments_router.get("/assessments/{assessment_id}/submissions", response_model=list[schemas.SubmissionOut])
def submissions(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.SubmissionOut]:
    a = _visible(db, p, assessment_id)
    return [_sub_out(db, s, with_name=True) for s in queries.assessment_submissions(db, p, a)]


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@assessments_router.post("/submissions/{submission_id}/grade", response_model=schemas.SubmissionOut)
def grade(
    submission_id: uuid.UUID,
    body: schemas.GradeIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.SubmissionOut:
    s = controllers.grade(db, p, _sub(db, submission_id), body.raw_score, body.feedback)
    db.commit()
    return _sub_out(db, s, True)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@assessments_router.post("/submissions/{submission_id}/waive", response_model=schemas.SubmissionOut)
def waive(
    submission_id: uuid.UUID,
    body: schemas.WaiveIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.SubmissionOut:
    s = controllers.waive(db, p, _sub(db, submission_id), body.reason)
    db.commit()
    return _sub_out(db, s, True)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@integrations_router.post("/files", response_model=FileOut, status_code=201)
async def upload(
    purpose: Literal["submission", "extension", "card", "post", "assessment"] = Form(...),
    file: UploadFile = File(...),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> FileOut:
    from app.config import get_settings

    data = await file.read(get_settings().max_upload_mb * 1024 * 1024 + 1)
    f = services.save(db, p.id, purpose, file.filename or "upload", data)
    db.commit()
    return FileOut.model_validate(f, from_attributes=True)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@integrations_router.get("/files/{file_id}")
def integrations_download(
    file_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> Response:
    f = db.get(StoredFile, file_id)
    if f is None or not permissions.can_download(db, p, f):
        raise NotFound()
    safe = "".join(c for c in f.original_name if c.isalnum() or c in "._- ")[:100] or "file"
    return Response(
        services.read(f),
        media_type=f.content_type,
        headers={"Content-Disposition": f'attachment; filename="{safe}"', "X-Content-Type-Options": "nosniff"},
    )


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@app_router.post("/assignments/{assessment_id}/submit", status_code=201)
def ui_submit(assessment_id: uuid.UUID, body: schemas.UISubmitIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_submit(db, p, assessment_id, body.note, body.file_id)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@app_router.get("/submissions")
def ui_submissions(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_submissions(db, p)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@app_router.get("/grading-queue")
def ui_grading_queue(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_grading_queue(db, p)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@app_router.post("/grading-queue/{submission_id}/grade")
def ui_grade(submission_id: uuid.UUID, body: schemas.UIGradeIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_grade(db, p, submission_id, body.marks, body.feedback)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@assessments_router.put("/assessments/{assessment_id}/late-policy", response_model=schemas.AssessmentOut)
def put_late_policy(
    assessment_id: uuid.UUID, body: schemas.LatePolicyIn, p: Principal = P, db: Session = DB
) -> schemas.AssessmentOut:
    """F8 — configure an assessment's late policy (instructor/TA editors, Course Coordinator)."""
    a = _visible(db, p, assessment_id)
    controllers.set_late_policy(db, p, a, body)
    db.commit()
    return _assessments_out(db, p, a)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@app_router.get("/assessments/{assessment_id}/late-submissions")
def ui_late_submissions(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> L:
    """F8 — late submissions with their penalty, for staff who may waive."""
    return controllers.ui_late_submissions(db, p, assessment_id)


# ==================================================================================================
# F9 / FR-09 — Project Milestones
# ==================================================================================================


# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
@assessments_router.get("/assessments/{assessment_id}/milestones", response_model=list[schemas.MilestoneOut])
def milestones(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.MilestoneOut]:
    a = _visible(db, p, assessment_id)
    return [schemas.MilestoneOut(**m) for m in controllers.milestone_timeline(db, a)]


# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
@assessments_router.post(
    "/assessments/{assessment_id}/milestones", response_model=list[schemas.MilestoneOut], status_code=201
)
def add_milestone(
    assessment_id: uuid.UUID,
    body: schemas.MilestoneIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[schemas.MilestoneOut]:
    a = _visible(db, p, assessment_id)
    controllers.upsert_milestone(db, p, a, body)
    db.commit()
    db.refresh(a)
    return [schemas.MilestoneOut(**m) for m in controllers.milestone_timeline(db, a)]


# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
@assessments_router.put("/milestones/{milestone_id}", response_model=list[schemas.MilestoneOut])
def edit_milestone(
    milestone_id: uuid.UUID,
    body: schemas.MilestoneIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[schemas.MilestoneOut]:
    m = db.get(Milestone, milestone_id)
    if m is None:
        raise NotFound()
    a = _visible(db, p, m.assessment_id)
    controllers.upsert_milestone(db, p, a, body, m)
    db.commit()
    db.refresh(a)
    return [schemas.MilestoneOut(**x) for x in controllers.milestone_timeline(db, a)]


# ==================================================================================================
# F10 / FR-10 — Task Effort Estimation
# ==================================================================================================


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
@assessments_router.post("/submissions/{submission_id}/effort", response_model=schemas.SubmissionOut)
def effort(
    submission_id: uuid.UUID,
    body: schemas.EffortIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.SubmissionOut:
    s = controllers.report_effort(db, p, _sub(db, submission_id), body.actual_effort_hours)
    db.commit()
    return _sub_out(db, s)


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
@assessments_router.get("/assessments/{assessment_id}/my-estimate", response_model=schemas.MyEstimateOut)
def get_my_estimate(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.MyEstimateOut:
    return schemas.MyEstimateOut(**controllers.my_estimate(db, p, _visible(db, p, assessment_id)))


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
@assessments_router.put("/assessments/{assessment_id}/my-estimate", response_model=schemas.MyEstimateOut)
def put_my_estimate(
    assessment_id: uuid.UUID,
    body: schemas.StudentEstimateIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.MyEstimateOut:
    out = controllers.set_my_estimate(db, p, _visible(db, p, assessment_id), body.hours, body.note)
    db.commit()
    return schemas.MyEstimateOut(**out)


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
@assessments_router.get("/assessments/{assessment_id}/estimates/summary", response_model=schemas.EstimateSummaryOut)
def estimates_summary(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.EstimateSummaryOut:
    return schemas.EstimateSummaryOut(**controllers.estimate_summary(db, p, _visible(db, p, assessment_id)))


# ==================================================================================================
# F11 / FR-11 — Personal Workload Dashboard
# ==================================================================================================


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@integrations_router.post("/ai/workload-summary", response_model=AISuggestionOut)
def ai_summary(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> AISuggestionOut:
    if not p.has_self("self.read"):
        raise PermissionDenied()
    out = services.workload_summary(db, p.user)
    db.commit()
    return AISuggestionOut(**out)


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@workload_router.get("/workload/dashboard", response_model=schemas.Dashboard)
def workload_dashboard(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.Dashboard:
    _student_self(p)
    return schemas.Dashboard(**controllers.dashboard(db, p.user))


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@workload_router.get("/workload/week", response_model=schemas.WeekSummary)
def week(
    week_of: date | None = None, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.WeekSummary:
    _student_self(p)
    return schemas.WeekSummary(**controllers.week_summary(db, p.user, week_of))


# ---------------------------------------------------------------- guardian


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@workload_router.get("/guardian/students", response_model=list[schemas.GuardianSummary])
def guardian_students(
    p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.GuardianSummary]:
    return [guardian_student(sid, p, db) for sid in queries.linked_student_ids(db, p)]


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@workload_router.get("/guardian/students/{student_id}", response_model=schemas.GuardianSummary)
def guardian_student(
    student_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.GuardianSummary:
    out = controllers.guardian_view(db, p, student_id)
    db.commit()
    return schemas.GuardianSummary(**out)


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@app_router.get("/workload/cells")
def ui_workload_cells(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_workload_cells(db, p)


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@app_router.get("/parent/summary")
def ui_parent_summary(p: Principal = P, db: Session = DB) -> J:
    out = controllers.ui_parent_summary_audited(db, p)
    db.commit()
    return out


# ==================================================================================================
# F12 / FR-12 — Weekly Workload Heatmap
# ==================================================================================================


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@workload_router.get("/workload/heatmap", response_model=schemas.Heatmap)
def heatmap(
    weeks: int = Query(6, ge=1, le=16),
    start: date | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.Heatmap:
    _student_self(p)
    return schemas.Heatmap(**controllers.heatmap(db, p.user, weeks, start))


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@workload_router.get("/workload/students/{student_id}/heatmap", response_model=schemas.Heatmap)
def student_heatmap(
    student_id: uuid.UUID,
    weeks: int = Query(6, ge=1, le=16),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.Heatmap:
    out = controllers.student_workload_heatmap(db, p, student_id, weeks)
    db.commit()
    return schemas.Heatmap(**out)


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@app_router.get("/workload/calendar")
def ui_workload_calendar(
    month: str | None = Query(default=None, max_length=7), p: Principal = P, db: Session = DB
) -> J:
    """Day-by-day workload for one calendar month (`month=YYYY-MM`, the current month by default)."""
    return controllers.ui_workload_calendar(db, p, month)


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@app_router.get("/workload/week")
def ui_workload_week(week: str | None = Query(default=None, max_length=10), p: Principal = P, db: Session = DB) -> J:
    """Course x weekday study hours and deadlines for one week (`week=YYYY-MM-DD`, this week by default)."""
    return controllers.ui_workload_week(db, p, week)


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@app_router.get("/workload/monthly")
def ui_workload_monthly(p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_workload_monthly(db, p)


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@app_router.get("/coordinator/calendar")
def ui_coordinator_calendar(
    month: str | None = Query(default=None, max_length=7), p: Principal = P, db: Session = DB
) -> J:
    """Day-by-day deadlines of the coordinated courses for one calendar month (`month=YYYY-MM`)."""
    return controllers.ui_coordinator_calendar(db, p, month)


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@app_router.get("/coordinator/heatmap")
def ui_coordinator_heatmap(
    week: str | None = Query(default=None, max_length=10), p: Principal = P, db: Session = DB
) -> L:
    """Course x weekday deadlines for one week (`week=YYYY-MM-DD`, this week by default) plus per-month counts."""
    return controllers.ui_coordinator_heatmap(db, p, week)


# ==================================================================================================
# F13 / FR-13 — Deadline Clash and Overload Detection
# ==================================================================================================


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
@app_router.get("/workload/clashes")
def ui_clashes(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_clashes(db, p)


# ==================================================================================================
# F14 / FR-14 — Smart Study Planner
# ==================================================================================================


# ------------------------------------------------------------------ study plan


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@planner_router.get("/study-plan", response_model=list[schemas.StudyBlockOut])
def study_plan(
    start: datetime | None = None,
    end: datetime | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[schemas.StudyBlockOut]:
    return [_block_out(db, b) for b in queries.study_blocks_between(db, p, start, end)]


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@planner_router.get("/study-plans", response_model=list[schemas.StudyPlanOut])
def study_plans(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.StudyPlanOut]:
    _student_self(p)
    return [schemas.StudyPlanOut.model_validate(x, from_attributes=True) for x in queries.plan_history(db, p.id)]


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@planner_router.post("/study-plan/regenerate", response_model=schemas.RegenerateOut)
def regenerate(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.RegenerateOut:
    _student_self(p)
    out = controllers.regenerate(db, p.user)
    db.commit()
    return schemas.RegenerateOut(**out)


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@planner_router.post("/study-blocks/{block_id}/accept", response_model=schemas.StudyBlockOut)
def planner_accept(
    block_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.StudyBlockOut:
    b = controllers.accept_block(db, p, block_id)
    db.commit()
    return _block_out(db, b)


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@planner_router.patch("/study-blocks/{block_id}", response_model=schemas.StudyBlockOut)
def move(
    block_id: uuid.UUID, body: schemas.MoveBlockIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.StudyBlockOut:
    b = controllers.move_block(db, p, block_id, body.start_at, body.end_at)
    db.commit()
    return _block_out(db, b)


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@planner_router.delete("/study-blocks/{block_id}", status_code=204)
def delete_block(block_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Response:
    controllers.delete_block(db, p, block_id)
    db.commit()
    return Response(status_code=204)


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@app_router.get("/study-blocks")
def ui_study_blocks(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_study_blocks(db, p)


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@app_router.post("/study-blocks/generate")
def ui_generate_plan(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_generate_plan(db, p)


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@app_router.post("/study-blocks/{block_id}/accept")
def ui_accept_block(block_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_accept_block(db, p, block_id)


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@app_router.patch("/study-blocks/{block_id}")
def ui_move_block(block_id: uuid.UUID, body: schemas.UIBlockMoveIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_move_block(db, p, block_id, body.date, body.start_time, body.end_time)


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@app_router.delete("/study-blocks/{block_id}")
def ui_delete_block(block_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_delete_block(db, p, block_id)


# ==================================================================================================
# F15 / FR-15 — Cross-Course Workload Balancing
# ==================================================================================================


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@analytics_router.get("/analytics/department-workload")
def dept_workload(
    f: data_types.Filters = Depends(filter_params),
    p: Principal = Depends(require("workload.read")),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    f.validate()
    return controllers.department_workload(db, p, f)


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@workload_router.post("/deadline-swaps", response_model=schemas.SwapOut, status_code=201)
def request_swap(
    body: schemas.SwapIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.SwapOut:
    a = db.get(Assessment, body.assessment_id)
    if a is None or a.institution_id != p.institution_id:
        raise NotFound()
    r = controllers.request_swap(db, p, a, body.proposed_due_at, body.reason)
    db.commit()
    return _swap_out(r)


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@workload_router.get("/deadline-swaps", response_model=list[schemas.SwapOut])
def swaps(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.SwapOut]:
    return [_swap_out(r) for r in queries.visible_swaps(db, p)]


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@workload_router.post("/deadline-swaps/{rid}/decision", response_model=schemas.SwapOut)
def decide_swap(
    rid: uuid.UUID, body: schemas.SwapDecisionIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.SwapOut:
    r = db.get(DeadlineChangeRequest, rid)
    if r is None:
        raise NotFound()
    controllers.decide_swap(db, p, r, body.accept, body.comment)
    db.commit()
    return _swap_out(r)


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@app_router.get("/instructor-workload")
def ui_instructor_workload(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_instructor_workload(db, p)


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@app_router.get("/deadline-swaps")
def ui_swaps(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_swaps(db, p)


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@app_router.post("/deadline-swaps/{swap_id}/review")
def ui_review_swap(swap_id: uuid.UUID, body: schemas.UISwapReviewIn, p: Principal = P, db: Session = DB) -> J:
    comment = body.comment.strip() or ("Approved." if body.decision == "approved" else "Not approved.")
    return controllers.ui_review_swap(db, p, swap_id, body.decision, comment)


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@app_router.get("/coordinator/deadline-distribution")
def ui_deadline_distribution(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_deadline_distribution(db, p)


# ==================================================================================================
# F16 / FR-16 — Time Tracking per Task
# ==================================================================================================


# --------------------------------------------------------------- time tracking


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@planner_router.get("/time-entries/active", response_model=schemas.TimeEntryOut | None)
def active(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.TimeEntryOut | None:
    e = queries.active_timer(db, p.id)
    return _te(e) if e else None


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@planner_router.post("/time-entries/timer", response_model=schemas.TimeEntryOut, status_code=201)
def start(
    body: schemas.TimerStartIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.TimeEntryOut:
    p.require("timelog.manage")
    e = controllers.start_timer(db, p, body.assessment_id, body.note)
    db.commit()
    return _te(e)


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@planner_router.post("/time-entries/{entry_id}/{action}", response_model=schemas.TimeEntryOut)
def timer_action(
    entry_id: uuid.UUID,
    action: Literal["pause", "resume", "stop"],
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.TimeEntryOut:
    fn = {"pause": controllers.pause_timer, "resume": controllers.resume_timer, "stop": controllers.stop_timer}[action]
    e = fn(db, p, entry_id)
    db.commit()
    return _te(e)


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@planner_router.post("/time-entries", response_model=schemas.TimeEntryOut, status_code=201)
def manual(
    body: schemas.ManualEntryIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.TimeEntryOut:
    p.require("timelog.manage")
    e = controllers.manual_entry(db, p, body.assessment_id, body.started_at, body.ended_at, body.note)
    db.commit()
    return _te(e)


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@planner_router.get("/time-entries", response_model=list[schemas.TimeEntryOut])
def entries(
    days: int = Query(14, ge=1, le=120), p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.TimeEntryOut]:
    return [_te(e) for e in queries.recent_time_entries(db, p, days)]


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@planner_router.delete("/time-entries/{entry_id}", status_code=204)
def delete_entry(entry_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Response:
    actions.delete_time_entry(db, p, entry_id)
    db.commit()
    return Response(status_code=204)


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@planner_router.get("/time-entries/summary", response_model=schemas.TimeSummary)
def summary(
    week_of: date | None = None, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.TimeSummary:
    return schemas.TimeSummary(**controllers.weekly_time_summary(db, p.user, week_of))


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@app_router.get("/timer-sessions")
def ui_timer_sessions(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_timer_sessions(db, p)


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@app_router.post("/timer-sessions", status_code=201)
def ui_log_timer(body: schemas.UITimerIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_log_timer(db, p, body.task_id, body.minutes, body.mode, body.task_title, body.date)


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@app_router.get("/analytics/study-hours")
def ui_study_hours(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_study_hours(db, p)


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@app_router.get("/advisees/{student_id}/time-tracking")
def ui_advisee_time_tracking(
    student_id: uuid.UUID, days: int = Query(28, ge=7, le=120), p: Principal = P, db: Session = DB
) -> J:
    """F16 — an advisee's logged time vs estimates (advisor; student consent "detail"; audited)."""
    out = controllers.advisee_time_tracking(db, p, student_id, days)
    db.commit()
    return out


# ==================================================================================================
# F17 / FR-17 — Multi-Channel Reminders
# ==================================================================================================


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@notifications_router.get("/notifications", response_model=Page[NotificationOut])
def list_notifications(
    params: PageParams = Depends(),
    unread_only: bool = False,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Page[NotificationOut]:
    rows, total = paginate(db, queries.notifications_stmt(p, unread_only), params)
    deliveries = queries.deliveries_by_notification(db, [n.id for n in rows])
    items = [
        NotificationOut(
            id=n.id,
            kind=n.kind,
            title=n.title,
            body=n.body,
            why=n.why,
            data=n.data,
            created_at=n.created_at,
            read_at=n.read_at,
            deliveries=[DeliveryOut.model_validate(d, from_attributes=True) for d in deliveries.get(n.id, [])],
        )
        for n in rows
    ]
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@notifications_router.get("/notifications/unread-count", response_model=UnreadOut)
def unread(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> UnreadOut:
    return UnreadOut(unread=queries.unread_count(db, p))


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@notifications_router.post("/notifications/{nid}/read", status_code=204)
def mark_read(nid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Response:
    n = db.get(Notification, nid)
    if n is None or n.user_id != p.id:
        raise NotFound()
    n.read_at = n.read_at or utcnow()
    db.commit()
    return Response(status_code=204)


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@notifications_router.post("/notifications/read-all", response_model=UnreadOut)
def mark_all(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> UnreadOut:
    actions.mark_all_notifications_read(db, p)
    db.commit()
    return UnreadOut(unread=0)


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@notifications_router.get("/dev/outbox", response_model=list[OutboxItem])
def dev_outbox(
    limit: int = Query(20, le=100), p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[OutboxItem]:
    """Development only, own messages only: shows simulated deliveries so you
    can follow sign-in codes and reset links locally. 404 in production."""
    return [OutboxItem.model_validate(d, from_attributes=True) for d in queries.dev_outbox(db, p, limit)]


# ------------------------------------------------------------------ real time


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@notifications_router.websocket("/ws")
async def realtime(websocket: WebSocket) -> None:
    """Real-time notifications. Protocol:
    1. Connect (the Origin must be an allowed origin - blocks cross-site use).
    2. Within 5 s send {"type": "auth", "token": "<access token>"}. Tokens are
       never put in the URL, so they don't land in proxy logs.
    3. Receive {"type": "ready"}, then {"type": "notification", ...} events.
       Send {"type": "ping"} for {"type": "pong"}.
    The server closes with 4401 when the token expires or the session is
    revoked (re-checked every 60 s); clients reconnect with a fresh token."""
    import asyncio
    import contextlib
    import json
    import time

    import redis.asyncio as aioredis
    from starlette.concurrency import run_in_threadpool
    from starlette.websockets import WebSocketDisconnect

    from app.controllers.providers.realtime import channel

    origin = websocket.headers.get("origin")
    if origin is not None and origin not in get_settings().allowed_origins:
        await _safe_close(websocket, 4403)
        return
    await websocket.accept()
    try:
        first = await asyncio.wait_for(websocket.receive_json(), timeout=WS_AUTH_TIMEOUT)
    except WebSocketDisconnect:
        return  # client left before authenticating
    except (TimeoutError, json.JSONDecodeError, KeyError):
        await _safe_close(websocket, 4401)
        return
    token = first.get("token") if isinstance(first, dict) and first.get("type") == "auth" else None
    auth = await run_in_threadpool(_ws_authenticate, str(token)[:4096]) if token else None
    if auth is None:
        await _safe_close(websocket, 4401)
        return
    user_id, exp = auth
    r = aioredis.from_url(get_settings().redis_url)
    pubsub = r.pubsub()
    try:
        await pubsub.subscribe(channel(user_id))
    except Exception:  # noqa: BLE001 - Redis down: tell the client to fall back to polling
        await websocket.send_json({"type": "unavailable"})
        await _safe_close(websocket, 1011)
        await r.aclose()
        return
    await websocket.send_json({"type": "ready"})
    last_check = time.monotonic()

    async def client_loop() -> None:
        while True:
            msg = await websocket.receive_json()
            if isinstance(msg, dict) and msg.get("type") == "ping":
                await websocket.send_json({"type": "pong"})

    client = asyncio.create_task(client_loop())
    try:
        while not client.done():
            m = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if m and m.get("type") == "message":
                await websocket.send_text(m["data"].decode() if isinstance(m["data"], bytes) else str(m["data"]))
            now = time.monotonic()
            if time.time() >= exp:
                await _safe_close(websocket, 4401)
                break
            if now - last_check >= WS_RECHECK_SECONDS:
                last_check = now
                if await run_in_threadpool(_ws_authenticate, str(token)) is None:
                    await _safe_close(websocket, 4401)
                    break
    except (WebSocketDisconnect, RuntimeError):
        pass  # peer disconnected mid-send
    finally:
        client.cancel()
        with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
            await client
        await pubsub.unsubscribe()
        await pubsub.aclose()
        await r.aclose()


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@app_router.get("/notifications")
def ui_notifications(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_notifications(db, p)


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@app_router.post("/notifications/read-all")
def ui_notifications_read_all(p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_notifications_read_all(db, p)


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@app_router.post("/notifications/{nid}/read")
def ui_notification_read(nid: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_notification_read(db, p, nid)


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@app_router.delete("/notifications/{nid}")
def ui_notification_delete(nid: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_notification_delete(db, p, nid)


# ==================================================================================================
# F18 / FR-18 — Escalation Alerts
# ==================================================================================================


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
@notifications_router.get("/alerts", response_model=list[AlertOut])
def alerts(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[AlertOut]:
    """Alerts are visible only to the recipients they were addressed to."""
    return [
        AlertOut.model_validate(a, from_attributes=True).model_copy(update={"student_name": name})
        for a, name in controllers.alerts_for(db, p)
    ]


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
@notifications_router.post("/alerts/{aid}/acknowledge", response_model=AlertOut)
def ack(aid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> AlertOut:
    a, name = controllers.acknowledge_alert(db, p, aid)
    db.commit()
    return AlertOut.model_validate(a, from_attributes=True).model_copy(update={"student_name": name})


# ==================================================================================================
# F19 / FR-19 — Group Project Task Board
# ==================================================================================================


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@collaboration_router.get("/boards", response_model=list[schemas.BoardOut])
def boards(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.BoardOut]:
    return [_board(db, p, b) for b in queries.visible_boards(db, p)]


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@collaboration_router.post("/boards", response_model=schemas.BoardOut, status_code=201)
def create_board(
    body: schemas.BoardIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.BoardOut:
    b = controllers.create_board(db, p, body)
    db.commit()
    db.refresh(b)
    return _board(db, p, b)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@collaboration_router.get("/boards/{board_id}", response_model=schemas.BoardOut)
def get_board(
    board_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.BoardOut:
    return _board(db, p, queries.get_board(db, p, board_id))


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@collaboration_router.put("/boards/{board_id}/columns", response_model=schemas.BoardOut)
def set_columns(
    board_id: uuid.UUID, body: schemas.ColumnsIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.BoardOut:
    b = controllers.set_columns(db, p, queries.get_board(db, p, board_id, write=True), body)
    db.commit()
    return _board(db, p, b)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@collaboration_router.post("/boards/{board_id}/cards", response_model=schemas.CardOut, status_code=201)
def create_card(
    board_id: uuid.UUID, body: schemas.CardIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.CardOut:
    c = controllers.create_card(db, p, queries.get_board(db, p, board_id, write=True), body)
    db.commit()
    return _card(c)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@collaboration_router.patch("/cards/{card_id}", response_model=schemas.CardOut)
def update_card(
    card_id: uuid.UUID, body: schemas.CardPatch, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.CardOut:
    c, b = queries._card_and_board(db, p, card_id)
    controllers.update_card(db, p, b, c, body)
    db.commit()
    return _card(c)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@collaboration_router.post("/cards/{card_id}/move", response_model=schemas.CardOut)
def move_card(
    card_id: uuid.UUID, body: schemas.MoveIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.CardOut:
    c, b = queries._card_and_board(db, p, card_id)
    controllers.move_card(db, p, b, c, body.column_id, body.position)
    db.commit()
    return _card(c)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@collaboration_router.delete("/cards/{card_id}", status_code=204)
def delete_card(card_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Response:
    actions.delete_card(db, p, card_id)
    db.commit()
    return Response(status_code=204)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@collaboration_router.get("/cards/{card_id}/comments", response_model=list[schemas.CommentOut])
def comments(
    card_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.CommentOut]:
    return [schemas.CommentOut.model_validate(c, from_attributes=True) for c in queries.card_comments(db, p, card_id)]


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@collaboration_router.post("/cards/{card_id}/comments", response_model=schemas.CommentOut, status_code=201)
def collaboration_add_comment(
    card_id: uuid.UUID,
    body: schemas.CollaborationCommentIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.CommentOut:
    cm = actions.add_card_comment(db, p, card_id, body.body)
    db.commit()
    return schemas.CommentOut.model_validate(cm, from_attributes=True)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@collaboration_router.get("/cards/{card_id}/activity", response_model=list[schemas.ActivityOut])
def activity(
    card_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.ActivityOut]:
    return [schemas.ActivityOut.model_validate(a, from_attributes=True) for a in queries.card_activity(db, p, card_id)]


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@app_router.get("/kanban/projects")
def ui_kanban_projects(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_kanban_projects(db, p)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@app_router.get("/kanban/projects/{board_id}/chat")
def ui_project_chat(board_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_project_chat(db, p, board_id)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@app_router.patch("/kanban/projects/{board_id}/roles")
def ui_project_roles(board_id: uuid.UUID, body: schemas.UIProjectRolesIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_kanban_update_roles(db, p, board_id, body.model_dump(mode="json"))


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@app_router.get("/project-groups")
def ui_project_groups(p: Principal = P, db: Session = DB) -> L:
    """Group projects the caller staffs, with their groups and unplaced students (empty for students)."""
    return controllers.ui_project_groups(db, p)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@app_router.post("/project-groups/{assessment_id}/assign")
def ui_assign_project_groups(
    assessment_id: uuid.UUID, body: schemas.UIGroupAssignIn, p: Principal = P, db: Session = DB
) -> J:
    """Places every enrolled student without a group into one, at random and evenly."""
    return controllers.ui_assign_project_groups(db, p, assessment_id, body.group_size)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@app_router.post("/project-groups/{assessment_id}/move")
def ui_move_group_member(
    assessment_id: uuid.UUID, body: schemas.UIGroupMoveIn, p: Principal = P, db: Session = DB
) -> J:
    return controllers.ui_move_group_member(db, p, assessment_id, body.student_id, body.board_id)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@app_router.get("/kanban/tasks")
def ui_kanban_tasks(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_kanban_tasks(db, p)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@app_router.get("/kanban/activity")
def ui_kanban_activity(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_kanban_activity(db, p)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@app_router.post("/kanban/tasks", status_code=201)
def ui_kanban_create(body: schemas.UIKanbanIn, p: Principal = P, db: Session = DB) -> J:
    data = body.model_dump(by_alias=True, mode="json")
    return controllers.ui_kanban_create(db, p, data)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@app_router.post("/kanban/tasks/{card_id}/move")
def ui_kanban_move(card_id: uuid.UUID, body: schemas.UIColumnIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_kanban_move(db, p, card_id, body.column)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@app_router.patch("/kanban/tasks/{card_id}")
def ui_kanban_update(card_id: uuid.UUID, body: schemas.UIKanbanPatch, p: Principal = P, db: Session = DB) -> J:
    data = body.model_dump(by_alias=True, mode="json", exclude_unset=True)
    return controllers.ui_kanban_update(db, p, card_id, data)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@app_router.delete("/kanban/tasks/{card_id}")
def ui_kanban_delete(card_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_kanban_delete(db, p, card_id)


# ==================================================================================================
# F20 / FR-20 — Announcements and Discussion Threads
# ==================================================================================================


# ------------------------------------------------------------ announcements


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@collaboration_router.get("/announcements", response_model=list[schemas.AnnouncementOut])
def announcements(
    p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.AnnouncementOut]:
    now = utcnow()
    return [_announcement_out(a, now) for a in controllers.visible_announcements(db, p)]


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@collaboration_router.post("/announcements", response_model=schemas.AnnouncementOut, status_code=201)
def create_announcement(
    body: schemas.AnnouncementIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.AnnouncementOut:
    a = controllers.create_announcement(
        db, p, body.scope_type, body.scope_id, body.title, body.body, body.pinned, body.publish_at
    )
    db.commit()
    return _announcement_out(a, utcnow())


# -------------------------------------------------------------- discussions


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@collaboration_router.get("/assessments/{assessment_id}/threads", response_model=list[schemas.ThreadOut])
def threads(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.ThreadOut]:
    return [_thread_out(t) for t in queries.visible_threads(db, p, assessment_id)]


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@collaboration_router.post("/assessments/{assessment_id}/threads", response_model=schemas.ThreadOut, status_code=201)
def create_thread(
    assessment_id: uuid.UUID,
    body: schemas.ThreadIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.ThreadOut:
    t = actions.start_thread(db, p, assessment_id, body.title, body.body)
    db.commit()
    return _thread_out(t)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@collaboration_router.get("/threads/{tid}", response_model=schemas.ThreadOut)
def get_thread(
    tid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ThreadOut:
    t = queries._thread(db, p, tid)[0]
    mod = _moderator(db, p, t.assessment_id)
    return schemas.ThreadOut(
        id=t.id,
        assessment_id=t.assessment_id,
        author_id=t.author_id,
        title=t.title,
        body=t.body,
        accepted_post_id=t.accepted_post_id,
        created_at=t.created_at,
        posts=_posts(db, t, mod),
    )


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@collaboration_router.post("/threads/{tid}/posts", response_model=schemas.PostOut, status_code=201)
def add_post(
    tid: uuid.UUID, body: schemas.PostIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.PostOut:
    t = queries._thread(db, p, tid)[0]
    post = controllers.add_post(db, p, t, body.body, body.parent_id, body.file_ids)
    db.commit()
    return schemas.PostOut(
        id=post.id,
        parent_id=post.parent_id,
        author_id=post.author_id,
        author_name=p.user.full_name,
        body=post.body,
        hidden=False,
        hidden_reason=None,
        accepted=False,
        created_at=post.created_at,
    )


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@collaboration_router.post("/threads/{tid}/accept", response_model=schemas.ThreadOut)
def collaboration_accept(
    tid: uuid.UUID, body: schemas.AcceptIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ThreadOut:
    t = controllers.accept_answer(db, p, queries._thread(db, p, tid)[0], body.post_id)
    db.commit()
    return get_thread(t.id, p, db)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@collaboration_router.post("/posts/{post_id}/hide", response_model=schemas.PostOut)
def hide(
    post_id: uuid.UUID, body: schemas.HideIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.PostOut:
    post = db.get(DiscussionPost, post_id)
    if post is None:
        raise NotFound()
    controllers.hide_post(db, p, post, body.reason)
    db.commit()
    author = db.get(User, post.author_id)
    return schemas.PostOut(
        id=post.id,
        parent_id=post.parent_id,
        author_id=post.author_id,
        author_name=author.full_name if author else "",
        body=post.body,
        hidden=True,
        hidden_reason=post.hidden_reason,
        accepted=False,
        created_at=post.created_at,
    )


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@app_router.get("/directory")
def ui_directory(q: str = Query("", max_length=80), p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_directory(db, p, q)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@app_router.get("/discussions")
def ui_discussions(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_discussions(db, p)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@app_router.post("/discussions", status_code=201)
def ui_create_discussion(body: schemas.UIDiscussionIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_create_discussion(db, p, body.assignment_id, body.title, body.body, body.tags)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@app_router.post("/discussions/{thread_id}/reply")
def ui_reply_discussion(thread_id: uuid.UUID, body: schemas.UITextIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_reply_discussion(db, p, thread_id, body.text)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@app_router.post("/discussions/{thread_id}/like")
def ui_like_discussion(thread_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_like_discussion(db, p, thread_id)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@app_router.post("/discussions/{thread_id}/view")
def ui_view_discussion(thread_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_view_discussion(db, p, thread_id)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@app_router.post("/discussions/{thread_id}/accept-reply")
def ui_accept_reply(thread_id: uuid.UUID, body: schemas.UIAcceptIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_accept_reply(db, p, thread_id, body.reply_id)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@app_router.get("/announcements")
def ui_announcements(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_announcements(db, p)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@app_router.post("/announcements", status_code=201)
def ui_create_announcement(body: schemas.UIAnnouncementIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_create_announcement(
        db, p, body.course_id, body.title, body.body, body.pinned, body.publish_at
    )


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@app_router.get("/conversations")
def ui_conversations(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_conversations(db, p)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@app_router.post("/conversations", status_code=201)
def ui_start_conversation(body: schemas.UIConversationIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_start_conversation(db, p, body.recipient_ids, body.subject, body.body)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@app_router.get("/conversations/{conversation_id}/messages")
def ui_messages(conversation_id: uuid.UUID, p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_messages(db, p, conversation_id)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@app_router.post("/conversations/{conversation_id}/messages", status_code=201)
def ui_send_message(conversation_id: uuid.UUID, body: schemas.UIMessageIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_send_message(db, p, conversation_id, body.body)


# ==================================================================================================
# F21 / FR-21 — Submission and Progress Analytics
# ==================================================================================================


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
@analytics_router.get("/analytics/metrics")
def metric_definitions(_: Principal = Depends(get_principal)) -> list[dict[str, str]]:
    return [m.as_dict() for m in METRICS.values()]


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
@analytics_router.get("/analytics/overview")
def overview(
    f: data_types.Filters = Depends(filter_params),
    p: Principal = Depends(require("analytics.read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return controllers.analytics_overview(db, p, f)


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
@app_router.get("/analytics/submissions")
def ui_submission_analytics(p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_submission_analytics(db, p)


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
@app_router.get("/analytics/monthly-activity")
def ui_monthly_activity(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_monthly_activity(db, p)


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
@app_router.get("/analytics/department")
def ui_department_performance(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_department_performance(db, p)


# ==================================================================================================
# F22 / FR-22 — At-Risk Student Early Warning
# ==================================================================================================


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
@analytics_router.get("/analytics/risk")
def risk(
    f: data_types.Filters = Depends(filter_params),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    out = controllers.risk_list_audited(db, p, f)
    db.commit()
    return out


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
@app_router.get("/students-at-risk")
def ui_students_at_risk(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_students_at_risk(db, p)


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
@app_router.get("/analytics/risk-distribution")
def ui_risk_distribution(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_risk_distribution(db, p)


# ==================================================================================================
# F23 / FR-23 — Report Export
# ==================================================================================================


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@analytics_router.post("/reports", response_model=ReportOut, status_code=202)
def create_report(
    body: ReportIn,
    p: Principal = Depends(require_any("report.export", "report.export_student")),
    db: Session = Depends(get_db),
) -> ReportOut:
    ex = controllers.request_report(db, p, body)
    db.commit()
    from app.controllers.tasks import enqueue

    enqueue("app.controllers.tasks.generate_report", str(ex.id))
    db.refresh(ex)
    return ReportOut.model_validate(ex, from_attributes=True)


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@analytics_router.get("/reports", response_model=list[ReportOut])
def my_reports(
    p: Principal = Depends(require_any("report.export", "report.export_student")), db: Session = Depends(get_db)
) -> list[ReportOut]:
    return [ReportOut.model_validate(r, from_attributes=True) for r in queries.my_report_exports(db, p)]


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@analytics_router.get("/reports/students")
def report_students(
    p: Principal = Depends(require_any("report.export", "report.export_student")), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    """F23 — students the caller may export a progress report for."""
    return controllers.exportable_students(db, p)


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@analytics_router.get("/reports/{rid}", response_model=ReportOut)
def report_status(rid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> ReportOut:
    ex = db.get(ReportExport, rid)
    if ex is None or ex.requested_by != p.id:
        raise NotFound()
    return ReportOut.model_validate(ex, from_attributes=True)


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@analytics_router.get("/reports/{rid}/download")
def analytics_download(
    rid: uuid.UUID,
    p: Principal = Depends(require_any("report.export", "report.export_student")),
    db: Session = Depends(get_db),
) -> Response:
    ex, path = controllers.report_for_download(db, p, rid)
    db.commit()
    media = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if ex.file_format == "xlsx"
        else "application/pdf"
    )
    return FileResponse(path, media_type=media, filename=f"{ex.kind}.{ex.file_format}")


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@analytics_router.post("/report-schedules", response_model=ScheduleOut, status_code=201)
def create_schedule(
    body: ScheduleIn, p: Principal = Depends(require("report.export")), db: Session = Depends(get_db)
) -> ScheduleOut:
    sched = controllers.create_report_schedule(db, p, body)
    db.commit()
    return ScheduleOut.model_validate(sched, from_attributes=True)


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@analytics_router.get("/report-schedules", response_model=list[ScheduleOut])
def schedules(p: Principal = Depends(require("report.export")), db: Session = Depends(get_db)) -> list[ScheduleOut]:
    return [ScheduleOut.model_validate(s, from_attributes=True) for s in queries.my_report_schedules(db, p)]


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@analytics_router.delete("/report-schedules/{sid}", status_code=204)
def delete_schedule(
    sid: uuid.UUID, p: Principal = Depends(require("report.export")), db: Session = Depends(get_db)
) -> Response:
    s = db.get(ReportSchedule, sid)
    if s is None or s.owner_id != p.id:
        raise NotFound()
    s.active = False
    db.commit()
    return Response(status_code=204)


# ==================================================================================================
# F24 / FR-24 — Calendar Synchronization
# ==================================================================================================


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@admin_router.get("/integrations", response_model=list[IntegrationStatus])
def integrations(_: Principal = Depends(require("integration.manage"))) -> list[IntegrationStatus]:
    s = get_settings()
    sso_live = [x["label"] for x in sso.available() if x["status"] == "configured"]
    return [
        IntegrationStatus(
            key="email",
            label="Email",
            status="simulated" if s.email_provider == "simulated" else "unverified",
            note="Simulated: nothing is sent."
            if s.email_provider == "simulated"
            else "SMTP adapter configured; not verified by automated tests.",
        ),
        IntegrationStatus(key="sms", label="Text messages", status="simulated", note="Simulated: nothing is sent."),
        IntegrationStatus(key="push", label="Push", status="not_configured", note="Channel modeled; no provider."),
        IntegrationStatus(
            key="calendar",
            label="Calendar sync",
            status="unverified" if sso.google_configured() else "simulated",
            note="Google Calendar is live (credentials set; not verified by automated tests). Microsoft is simulated."
            if sso.google_configured()
            else "Google/Microsoft adapters simulated until Google credentials are set. ICS export is real.",
        ),
        IntegrationStatus(
            key="sso",
            label="Single sign-on",
            status="unverified" if sso_live else "not_configured",
            note=("Configured: " + ", ".join(sso_live) + " (not verified by automated tests).")
            if sso_live
            else "Google and Apple sign-in need credentials. Microsoft Entra and SAML are boundaries only.",
        ),
        IntegrationStatus(
            key="sis",
            label="Student information system",
            status="not_configured",
            note="CSV import is real; SIS sync is a documented boundary.",
        ),
        IntegrationStatus(
            key="ai",
            label="AI suggestions",
            status="disabled" if s.ai_provider == "none" else "unverified",
            note="Rule-based fallback always available.",
        ),
    ]


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@assessments_router.get("/calendar/export.ics")
def export_ics(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Response:
    from app.controllers.ics import build_ics
    from app.controllers.services import student_events

    ics = build_ics(student_events(db, p))
    return Response(
        ics,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="deadlines.ics"'},
    )


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@integrations_router.get("/calendar-connections", response_model=list[ConnectionOut])
def connections(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[ConnectionOut]:
    return [ConnectionOut.model_validate(c, from_attributes=True) for c in queries.my_calendar_connections(db, p)]


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@integrations_router.get("/calendar-providers", response_model=list[schemas.CalendarProviderOut])
def calendar_providers(_: Principal = Depends(get_principal)) -> list[schemas.CalendarProviderOut]:
    """Which calendars can be connected, and whether each is live or simulated in this deployment."""
    return [schemas.CalendarProviderOut(**c) for c in calendar_provider.calendar_providers()]


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@integrations_router.post("/calendar-connections/{provider}/start", response_model=schemas.OAuthStartOut)
def calendar_connect_start(
    provider: Literal["google", "microsoft"], response: Response, p: Principal = Depends(get_principal)
) -> schemas.OAuthStartOut:
    """Begins a live calendar connection: returns the provider's consent URL."""
    if not p.has_self("self.read"):
        raise PermissionDenied("Calendar sync is available for students' own deadlines.")
    url, binder = controllers.calendar_connect_start(p, provider)
    _set_oauth_cookie(response, OAUTH_CAL_COOKIE, binder)
    return schemas.OAuthStartOut(url=url)


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@integrations_router.post("/calendar-connections", response_model=ConnectionOut, status_code=201)
def connect(
    body: ConnectIn,
    request: Request,
    response: Response,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> ConnectionOut:
    if not p.has_self("self.read"):
        raise PermissionDenied("Calendar sync is available for students' own deadlines.")
    conn = controllers.calendar_connect(
        db, p, body.provider, body.authorization_code, body.state, request.cookies.get(OAUTH_CAL_COOKIE)
    )
    db.commit()
    response.delete_cookie(OAUTH_CAL_COOKIE, path="/api/v1", domain=get_settings().cookie_domain)
    return ConnectionOut.model_validate(conn, from_attributes=True)


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@integrations_router.post("/calendar-connections/{cid}/sync")
def sync_now(cid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Pushes deadlines to the connected calendar. A provider failure is reported in `error` (and on
    the connection) with whatever was synced before it kept."""
    conn = _conn(db, p, cid)
    stats = services.sync(db, conn)
    db.commit()
    return {"simulated": conn.simulated, **stats}


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@integrations_router.post("/calendar-connections/{cid}/revoke", response_model=ConnectionOut)
def integrations_revoke(
    cid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> ConnectionOut:
    c = _conn(db, p, cid)
    services.revoke(db, c)
    db.commit()
    return ConnectionOut.model_validate(c, from_attributes=True)


# ==================================================================================================
# F25 / FR-25 — Audit Logs and System Configuration
# ==================================================================================================


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@admin_router.get("/settings", response_model=list[SettingOut])
def list_settings(p: Principal = Depends(require("config.manage")), db: Session = Depends(get_db)) -> list[SettingOut]:
    return [SettingOut(**s) for s in controllers.all_settings(db, p.institution_id)]


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@admin_router.put("/settings/{key}", response_model=SettingOut)
def put_setting(
    key: str, body: SettingIn, p: Principal = Depends(require("config.manage")), db: Session = Depends(get_db)
) -> SettingOut:
    new = actions.change_setting(db, p, key, body.value)
    db.commit()
    d = constants.REGISTRY[key]
    return SettingOut(key=key, value=new, default=d.default, description=d.description, overridden=True)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@admin_router.delete("/settings/{key}", response_model=SettingOut)
def reset_setting(
    key: str, p: Principal = Depends(require("config.manage")), db: Session = Depends(get_db)
) -> SettingOut:
    """Removes the institution's value so the built-in default applies again (audited)."""
    return SettingOut(**controllers.reset_setting(db, p, key))


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@admin_router.get("/jobs", response_model=list[JobRunOut])
def job_runs(_: Principal = Depends(require("config.manage")), db: Session = Depends(get_db)) -> list[JobRunOut]:
    return [JobRunOut.model_validate(r, from_attributes=True) for r in queries.recent_job_runs(db)]


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@audit_router.get("", response_model=Page[AuditOut])
def list_events(
    params: PageParams = Depends(),
    action: str | None = Query(None, max_length=60),
    category: str | None = Query(None, max_length=20),
    target_id: str | None = Query(None, max_length=64),
    actor_id: uuid.UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Page[AuditOut]:
    stmt, full = queries.audit_events_stmt(
        p, action=action, category=category, target_id=target_id, actor_id=actor_id, since=since, until=until
    )
    rows, total = paginate(db, stmt, params)
    items = []
    for e in rows:
        o = AuditOut(
            id=e.id,
            at=e.at,
            action=e.action,
            category=e.category,
            target_type=e.target_type,
            target_id=e.target_id,
            summary=e.summary,
        )
        if full:
            o.actor_id, o.ip, o.request_id, o.meta = e.actor_id, e.ip, e.request_id, e.meta
        items.append(o)
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@app_router.get("/audit-logs")
def ui_audit_logs(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_audit_logs(db, p)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@app_router.get("/system-thresholds")
def ui_thresholds(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_thresholds(db, p)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@app_router.post("/system-thresholds/{threshold_id}")
def ui_update_threshold(threshold_id: str, body: schemas.UIValueIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_update_threshold(db, p, threshold_id, body.value)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@app_router.get("/notification-templates")
def ui_notification_templates(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_notification_templates(db, p)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@app_router.put("/notification-templates/{kind}")
def ui_update_notification_template(kind: str, body: schemas.UITemplateIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_update_notification_template(db, p, kind, body.model_dump(exclude_none=True))


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@app_router.delete("/notification-templates/{kind}")
def ui_reset_notification_template(kind: str, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_reset_notification_template(db, p, kind)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@app_router.get("/super-admin")
def ui_super_overview(p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_super_overview(db, p)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@app_router.get("/semester")
def ui_semester(p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_semester(db, p)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@app_router.get("/terms")
def ui_terms(p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_terms(db, p)


# ==================================================================================================
# EXTRA FEATURES — implemented in the code but outside the agreed F1–F25 list
# ==================================================================================================


# ==================================================================================================
# F26 / FR-26 — Role Dashboards   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
@dashboards_router.get("", response_model=schemas.AvailableOut)
def available(p: Principal = Depends(get_principal)) -> schemas.AvailableOut:
    roles = controllers.available(p)
    default = next((r for r in PRIORITY if r in roles), None)
    return schemas.AvailableOut(roles=roles, default=default)  # type: ignore[arg-type]


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
@dashboards_router.get("/{role}", response_model=schemas.DashboardOut)
def dashboards_dashboard(
    role: schemas.DashboardKey, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.DashboardOut:
    if role not in controllers.available(p):
        raise NotFound()
    data = controllers.BUILDERS[role](db, p)
    db.commit()  # some panels record audited reads
    return schemas.DashboardOut(role=role, generated_at=utcnow().isoformat(), data=jsonable_encoder(data))


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
@app_router.get("/activity/recent")
def ui_recent_activity(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_recent_activity(db, p)


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
@app_router.get("/admin/overview")
def ui_admin_overview(p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_admin_overview(db, p)


# ==================================================================================================
# F27 / FR-27 — Exam Timetable   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@exams_router.get("/terms/{term_id}/exams", response_model=schemas.ExamOverview)
def exam_overview(
    term_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ExamOverview:
    return schemas.ExamOverview(**controllers.exams_overview(db, p, queries.get_term(db, p, term_id)))


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@exams_router.put("/assessments/{assessment_id}/exam-session", response_model=schemas.ExamOverview)
def schedule_exam(
    assessment_id: uuid.UUID,
    body: schemas.ExamSessionIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.ExamOverview:
    sess = controllers.schedule(db, p, assessment_id, body.starts_at, body.duration_minutes, body.room)
    db.commit()
    return schemas.ExamOverview(**controllers.exams_overview(db, p, queries.get_term(db, p, sess.term_id)))


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@exams_router.delete("/assessments/{assessment_id}/exam-session", status_code=204)
def unschedule_exam(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> Response:
    controllers.unschedule(db, p, assessment_id)
    db.commit()
    return Response(status_code=204)


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@exams_router.post("/terms/{term_id}/exam-timetable/publish", response_model=schemas.PublishOut)
def publish_timetable(
    term_id: uuid.UUID,
    body: schemas.ExamsPublishIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.PublishOut:
    at, n = controllers.exams_publish(db, p, queries.get_term(db, p, term_id), body.confirm_clashes)
    db.commit()
    return schemas.PublishOut(published_at=at, notified_students=n)


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@exams_router.get("/me/exams", response_model=list[schemas.MyExam])
def my_exams(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.MyExam]:
    return [schemas.MyExam(**r) for r in controllers.student_exam_sessions(db, p.id)]


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@app_router.get("/exams")
def ui_exams(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_exams(db, p)


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@app_router.post("/exams", status_code=201)
def ui_schedule_exam(body: schemas.UIExamIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_schedule_exam(db, p, body.model_dump(by_alias=True, mode="json"))


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@app_router.post("/exams/publish")
def ui_publish_exams(body: schemas.UIConfirmIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_publish_exams(db, p, body.confirm)


# ==================================================================================================
# F28 / FR-28 — Support Tickets   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.get("/tickets/{ticket_id}/triage", response_model=schemas.TriageOut)
def ticket_triage(
    ticket_id: uuid.UUID, p: Principal = Depends(require("support.manage")), db: Session = Depends(get_db)
) -> schemas.TriageOut:
    from app.models.models import SupportTicket

    t = db.get(SupportTicket, ticket_id)
    if t is None or t.institution_id != p.institution_id:
        raise NotFound()
    out = controllers.predict_triage(db, t.subject, t.description, ticket_id=t.id)
    db.commit()
    return schemas.TriageOut(**out)


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@support_router.post("/tickets", response_model=schemas.TicketOut, status_code=201)
def create_ticket(
    body: schemas.TicketIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.TicketOut:
    t = controllers.support_create(db, p, body)
    db.commit()
    db.refresh(t)
    return _support_out(db, p, t)


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@support_router.get("/tickets", response_model=Page[schemas.TicketOut])
def list_tickets(
    params: PageParams = Depends(),
    status: str | None = Query(None, pattern="^(active|open|in_progress|waiting|resolved|closed)$"),
    category: str | None = Query(None, max_length=20),
    mine: bool = False,
    assigned_to_me: bool = False,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Page[schemas.TicketOut]:
    rows, total = controllers.list_tickets(
        db, p, params, status=status, category=category, mine_only=mine, assigned_to_me=assigned_to_me
    )
    return Page(
        items=[_support_out(db, p, t, with_events=False) for t in rows],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@support_router.get("/tickets/stats", response_model=schemas.TicketStats)
def ticket_stats(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.TicketStats:
    return schemas.TicketStats(**controllers.stats(db, p))


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@support_router.get("/tickets/{ticket_id}", response_model=schemas.TicketOut)
def get_ticket(
    ticket_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.TicketOut:
    return _support_out(db, p, queries.get_ticket(db, p, ticket_id))


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@support_router.patch("/tickets/{ticket_id}", response_model=schemas.TicketOut)
def patch_ticket(
    ticket_id: uuid.UUID,
    body: schemas.TicketPatch,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.TicketOut:
    t = controllers.support_update(db, p, queries.get_ticket(db, p, ticket_id), body)
    db.commit()
    db.refresh(t)
    return _support_out(db, p, t)


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@support_router.post("/tickets/{ticket_id}/comments", response_model=schemas.TicketOut, status_code=201)
def support_add_comment(
    ticket_id: uuid.UUID,
    body: schemas.SupportCommentIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.TicketOut:
    t = controllers.comment(db, p, queries.get_ticket(db, p, ticket_id), body.body, body.internal)
    db.commit()
    db.refresh(t)
    return _support_out(db, p, t)


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@app_router.get("/tickets")
def ui_tickets(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_tickets(db, p)


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@app_router.post("/tickets", status_code=201)
def ui_create_ticket(body: schemas.UITicketIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_create_ticket(db, p, body.subject, body.description, body.category, body.priority)


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@app_router.post("/tickets/{ticket_id}/reply")
def ui_reply_ticket(ticket_id: uuid.UUID, body: schemas.UITicketReplyIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_reply_ticket(db, p, ticket_id, body.text, body.internal)


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@app_router.post("/tickets/{ticket_id}/status")
def ui_ticket_status(ticket_id: uuid.UUID, body: schemas.UITicketStatusIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_ticket_status(db, p, ticket_id, body.status)


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@app_router.get("/support/users")
def ui_support_lookup(q: str = Query("", max_length=80), p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_support_lookup(db, p, q)


# ==================================================================================================
# F29 / FR-29 — Advising and Interventions   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@advising_router.get("/students/{student_id}", response_model=schemas.StudentDetail)
def student_detail(
    student_id: uuid.UUID, p: Principal = Depends(require("student.read_assigned")), db: Session = Depends(get_db)
) -> schemas.StudentDetail:
    out = schemas.StudentDetail(**controllers.student_detail(db, p, student_id))
    db.commit()  # audit of the read
    return out


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@advising_router.get("/students/{student_id}/interventions", response_model=list[schemas.InterventionOut])
def list_interventions(
    student_id: uuid.UUID, p: Principal = Depends(require("student.read_assigned")), db: Session = Depends(get_db)
) -> list[schemas.InterventionOut]:
    permissions.require_assigned(db, p, student_id)
    return [
        schemas.InterventionOut(**controllers.intervention_out(db, iv))
        for iv in queries.interventions_for(db, student_id)
    ]


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@advising_router.post("/students/{student_id}/interventions", response_model=schemas.InterventionOut, status_code=201)
def create_intervention(
    student_id: uuid.UUID,
    body: schemas.InterventionIn,
    p: Principal = Depends(require("intervention.manage")),
    db: Session = Depends(get_db),
) -> schemas.InterventionOut:
    iv = controllers.create_intervention(db, p, student_id, body)
    db.commit()
    return schemas.InterventionOut(**controllers.intervention_out(db, iv))


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@advising_router.patch("/interventions/{intervention_id}", response_model=schemas.InterventionOut)
def update_intervention(
    intervention_id: uuid.UUID,
    body: schemas.InterventionPatch,
    p: Principal = Depends(require("intervention.manage")),
    db: Session = Depends(get_db),
) -> schemas.InterventionOut:
    iv = controllers.update_intervention(db, p, intervention_id, body)
    db.commit()
    return schemas.InterventionOut(**controllers.intervention_out(db, iv))


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@advising_router.get("/interventions", response_model=list[schemas.InterventionOut])
def recent_interventions(
    p: Principal = Depends(require("student.read_assigned")), db: Session = Depends(get_db)
) -> list[schemas.InterventionOut]:
    return [schemas.InterventionOut(**controllers.intervention_out(db, iv)) for iv in controllers.my_recent(db, p)]


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@analytics_router.get("/advisor/students")
def advisor_students(
    p: Principal = Depends(require("student.read_assigned")), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    out = controllers.advisor_students(db, p)
    db.commit()
    return out


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@users_router.post("/advisor-assignments", status_code=201)
def assign_advisor(
    body: schemas.AdvisorAssignIn, p: Principal = Depends(require("user.manage")), db: Session = Depends(get_db)
) -> dict[str, str]:
    a = controllers.assign_advisor(db, p, body.advisor_id, body.student_id)
    db.commit()
    return {"id": str(a.id)}


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@app_router.post("/advisees/{student_id}/interventions", status_code=201)
def ui_add_intervention(student_id: uuid.UUID, body: schemas.UIInterventionIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_add_intervention(db, p, student_id, body.model_dump())


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@app_router.get("/advisees")
def ui_advisees(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_advisees(db, p)


# ==================================================================================================
# F30 / FR-30 — Global Search   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F30 / FR-30 — Global Search [extra feature, no owner in the team table]
@search_router.get("/search", response_model=schemas.SearchOut)
def search(
    q: str = Query(min_length=2, max_length=100), p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.SearchOut:
    hits = controllers.search(db, p, q)
    db.commit()
    return schemas.SearchOut(query=q, hits=[schemas.SearchHit(**h) for h in hits])


# ==================================================================================================
# F31 / FR-31 — Self Sign-up   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@identity_router.get("/signup/options", response_model=schemas.SignupOptionsOut)
def signup_options(db: Session = Depends(get_db)) -> schemas.SignupOptionsOut:
    """Public: institutions that accept self sign-up (names only)."""
    return schemas.SignupOptionsOut(
        institutions=[schemas.SignupInstitutionOut(**i) for i in queries.signup_options(db)],
        staff_roles=list(constants.STAFF_SIGNUP_ROLES),
    )


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@identity_router.post("/signup", response_model=schemas.MessageOut, status_code=202)
def signup(body: schemas.SignupIn, request: Request, db: Session = Depends(get_db)) -> schemas.MessageOut:
    middleware.enforce_email_send(body.email, client_ip(request))
    controllers.signup(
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
@identity_router.post("/signup/sso", response_model=schemas.LoginOut, status_code=201)
def signup_sso(
    body: schemas.SsoSignupIn, request: Request, response: Response, db: Session = Depends(get_db)
) -> schemas.LoginOut:
    """Creates the account for an identity Google or Apple verified, then signs the person in. The
    signup key or guardian code is required exactly as for a password signup."""
    out = controllers.sso_signup(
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
    return _login_out(response, out)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@users_router.post("/guardian-links", response_model=schemas.GuardianLinkOut, status_code=201)
def create_link(
    body: schemas.GuardianLinkIn, p: Principal = Depends(require("user.manage")), db: Session = Depends(get_db)
) -> schemas.GuardianLinkOut:
    link = controllers.create_guardian_link(
        db, p, body.guardian_id, body.student_id, body.permitted_fields, body.notify
    )
    db.commit()
    return _link_out(db, link)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@users_router.get("/guardian-links", response_model=list[schemas.GuardianLinkOut])
def my_links(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.GuardianLinkOut]:
    return [_link_out(db, link) for link in queries.visible_guardian_links(db, p)]


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@users_router.post("/guardian-links/{link_id}/consent", response_model=schemas.GuardianLinkOut)
def consent(
    link_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.GuardianLinkOut:
    link = _link(db, link_id)
    controllers.consent_guardian_link(db, p, link)
    db.commit()
    return _link_out(db, link)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@users_router.post("/guardian-links/{link_id}/verify", response_model=schemas.GuardianLinkOut)
def verify(
    link_id: uuid.UUID, p: Principal = Depends(require("user.manage")), db: Session = Depends(get_db)
) -> schemas.GuardianLinkOut:
    link = _link(db, link_id)
    student = db.get(User, link.student_id)
    if student is None or student.institution_id != p.institution_id:
        raise NotFound()
    controllers.verify_guardian_link(db, p, link)
    db.commit()
    return _link_out(db, link)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@users_router.post("/guardian-links/{link_id}/revoke", response_model=schemas.GuardianLinkOut)
def revoke_link(
    link_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.GuardianLinkOut:
    link = _link(db, link_id)
    controllers.revoke_guardian_link(db, p, link)
    db.commit()
    return _link_out(db, link)


# ------------------------------------------------------------ registration keys (admin)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@users_router.get("/admin/registration-keys", response_model=list[schemas.RegistrationKeyOut])
def list_keys(
    p: Principal = Depends(require("user.manage")), db: Session = Depends(get_db)
) -> list[schemas.RegistrationKeyOut]:
    return [_key_out(k) for k in queries.institution_registration_keys(db, p)]


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@users_router.post("/admin/registration-keys", response_model=schemas.RegistrationKeyCreatedOut, status_code=201)
def issue_key(
    body: schemas.RegistrationKeyIn, p: Principal = Depends(require("user.manage")), db: Session = Depends(get_db)
) -> schemas.RegistrationKeyCreatedOut:
    if body.scope_id is not None and not _scope_in_institution(db, body.scope_type, body.scope_id, p.institution_id):
        raise NotFound()
    k, raw = controllers.issue_registration_key(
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
    db.refresh(k)
    return schemas.RegistrationKeyCreatedOut(**_key_out(k).model_dump(), key=raw)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@users_router.post("/admin/registration-keys/{key_id}/revoke", response_model=schemas.RegistrationKeyOut)
def revoke_key(
    key_id: uuid.UUID, p: Principal = Depends(require("user.manage")), db: Session = Depends(get_db)
) -> schemas.RegistrationKeyOut:
    k = db.get(RegistrationKey, key_id)
    if k is None or k.institution_id != p.institution_id:
        raise NotFound()
    controllers.revoke_registration_key(db, k, p.id, p.ip)
    db.commit()
    return _key_out(k)


# ------------------------------------------------------------ guardian invite codes (students)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@users_router.get("/me/guardian-invites/options", response_model=list[str])
def invite_field_options(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[str]:
    """Fields the institution allows a guardian link to expose (the policy ceiling)."""

    return sorted(get_setting(db, p.institution_id, "guardian.allowed_fields"))


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@users_router.get("/me/guardian-invites", response_model=list[schemas.GuardianInviteOut])
def my_invites(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.GuardianInviteOut]:
    return [_invite_out(i) for i in queries.my_guardian_invites(db, p)]


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@users_router.post("/me/guardian-invites", response_model=schemas.GuardianInviteCreatedOut, status_code=201)
def create_invite(
    body: schemas.GuardianInviteIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.GuardianInviteCreatedOut:
    inv, raw = controllers.create_guardian_invite(db, p, body.permitted_fields, body.notify)
    db.commit()
    return schemas.GuardianInviteCreatedOut(**_invite_out(inv).model_dump(), code=raw)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@users_router.post("/me/guardian-invites/{invite_id}/revoke", response_model=schemas.GuardianInviteOut)
def revoke_invite(
    invite_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.GuardianInviteOut:
    inv = db.get(GuardianInvite, invite_id)
    if inv is None:
        raise NotFound()
    controllers.revoke_guardian_invite(db, p, inv)
    db.commit()
    return _invite_out(inv)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@users_router.post("/me/guardian-links/redeem", response_model=schemas.GuardianLinkOut, status_code=201)
def redeem_invite(
    body: schemas.RedeemCodeIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.GuardianLinkOut:
    link = controllers.redeem_guardian_invite(db, p, body.code)
    db.commit()
    return _link_out(db, link)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@app_router.get("/registration-keys")
def ui_registration_keys(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_registration_keys(db, p)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@app_router.post("/registration-keys", status_code=201)
def ui_create_registration_key(body: schemas.UIRegKeyIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_create_registration_key(db, p, body.role, body.note, body.max_uses, body.expires_in_days)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@app_router.post("/registration-keys/{key_id}/revoke")
def ui_revoke_registration_key(key_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_revoke_registration_key(db, p, key_id)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@app_router.delete("/registration-keys/{key_id}")
def ui_delete_registration_key(key_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_delete_registration_key(db, p, key_id)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@app_router.get("/family-invites")
def ui_family_invites(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_family_invites(db, p)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@app_router.post("/family-invites", status_code=201)
def ui_create_family_invite(body: schemas.UIFamilyInviteIn, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_create_family_invite(db, p, body.guardian_email, body.relation, body.permitted_fields)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@app_router.post("/family-invites/{invite_id}/revoke")
def ui_revoke_family_invite(invite_id: uuid.UUID, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_revoke_family_invite(db, p, invite_id)


# ==================================================================================================
# ML — Machine-Learning Models ML01–ML09   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.get("/models", response_model=list[schemas.ModelVersionOut])
def list_models(
    task: schemas.Task | None = None, p: Principal = Depends(require("ml.read")), db: Session = Depends(get_db)
) -> list[schemas.ModelVersionOut]:
    return [_mv(m) for m in queries.model_versions(db, task)]


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.get("/models/{version_id}", response_model=schemas.ModelVersionOut)
def get_model(
    version_id: uuid.UUID, p: Principal = Depends(require("ml.read")), db: Session = Depends(get_db)
) -> schemas.ModelVersionOut:
    return _mv(queries.get_version(db, version_id))


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.post("/models/train", response_model=schemas.TrainOut, status_code=202)
def train(
    body: schemas.TrainIn, p: Principal = Depends(require("ml.manage")), db: Session = Depends(get_db)
) -> schemas.TrainOut:
    actions.record_training_requested(db, p, f"ML training requested ({body.task}, synthetic data)", body.model_dump())
    db.commit()
    res = tasks.train_model.delay(body.task, str(p.id), body.rows, body.seed, body.fast)
    if res.ready():  # eager mode (tests / single-process dev)
        return schemas.TrainOut(job_id=res.id, status="completed", version_id=uuid.UUID(res.get()))
    return schemas.TrainOut(job_id=res.id, status="queued")


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.post("/models/{version_id}/activate", response_model=schemas.ModelVersionOut)
def activate(
    version_id: uuid.UUID,
    body: schemas.ActivateIn,
    p: Principal = Depends(require("ml.manage")),
    db: Session = Depends(get_db),
) -> schemas.ModelVersionOut:
    mv = controllers.activate(db, p, queries.get_version(db, version_id), body.acknowledge_synthetic)
    db.commit()
    return _mv(mv)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.post("/models/{version_id}/retire", response_model=schemas.ModelVersionOut)
def retire(
    version_id: uuid.UUID, p: Principal = Depends(require("ml.manage")), db: Session = Depends(get_db)
) -> schemas.ModelVersionOut:
    mv = controllers.retire(db, p, queries.get_version(db, version_id))
    db.commit()
    return _mv(mv)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.get("/models/{version_id}/drift")
def model_drift(
    version_id: uuid.UUID, p: Principal = Depends(require("ml.read")), db: Session = Depends(get_db)
) -> dict[str, object]:
    return controllers.drift_for(db, queries.get_version(db, version_id))


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.get("/monitoring", response_model=list[schemas.MonitoringRow])
def monitoring(
    p: Principal = Depends(require("ml.read")), db: Session = Depends(get_db)
) -> list[schemas.MonitoringRow]:
    return [schemas.MonitoringRow(**row) for row in controllers.monitoring(db)]


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.get("/predictions", response_model=list[schemas.PredictionOut])
def predictions(
    task: schemas.Task | None = None,
    subject_id: uuid.UUID | None = None,
    limit: int = Query(100, ge=1, le=500),
    p: Principal = Depends(require("ml.read")),
    db: Session = Depends(get_db),
) -> list[schemas.PredictionOut]:
    return [
        schemas.PredictionOut.model_validate(r, from_attributes=True)
        for r in queries.history(db, task, subject_id, limit)
    ]


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.get("/students/{student_id}/risk", response_model=schemas.RiskOut)
def get_student_risk(
    student_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.RiskOut:
    out = controllers.student_risk_assessment(db, p, student_id)
    db.commit()
    return schemas.RiskOut(**out)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.post("/assessments/{assessment_id}/effort-prediction", response_model=schemas.EffortOut)
def effort_prediction(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.EffortOut:
    a = db.get(Assessment, assessment_id)
    if a is None or a.institution_id != p.institution_id:
        raise NotFound()
    out = controllers.predict_effort(db, p, a)
    db.commit()
    return schemas.EffortOut(**out)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.get("/me/forecast", response_model=schemas.ForecastOut)
def my_forecast(
    weeks: int = Query(4, ge=1, le=8), p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ForecastOut:
    if not p.has_self("self.read"):
        raise PermissionDenied()
    out = schemas.ForecastOut(**controllers.forecast_student(db, p.user, weeks))
    db.commit()  # prediction history
    return out


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.get("/students/{student_id}/forecast", response_model=schemas.ForecastOut)
def student_forecast(
    student_id: uuid.UUID,
    weeks: int = Query(4, ge=1, le=8),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.ForecastOut:
    u = db.get(User, student_id)
    if u is None or u.institution_id != p.institution_id:
        raise NotFound()
    if not (p.has("ml.read") or advisor_level(db, p, student_id) == "detail"):
        raise NotFound()
    out = schemas.ForecastOut(**controllers.forecast_student(db, u, weeks))
    db.commit()
    return out


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.get("/estimation-analysis", response_model=schemas.EstimationOut)
def estimation_analysis(
    term_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    department_id: uuid.UUID | None = None,
    p: Principal = Depends(require("analytics.read")),
    db: Session = Depends(get_db),
) -> schemas.EstimationOut:
    return schemas.EstimationOut(**controllers.estimation_analysis_in_scope(db, p, term_id, course_id, department_id))


# ------------------------------------------------------------ ML for every role


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.get("/insights", response_model=list[str])
def my_insight_roles(p: Principal = Depends(get_principal)) -> list[str]:
    """Roles the caller holds, each of which has an ML insight card."""
    from app.controllers.controllers import available

    return available(p)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.get("/insights/{role}", response_model=schemas.InsightOut)
def insight(role: str, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.InsightOut:
    out = controllers.insights(db, p, role)
    db.commit()  # personal models may have been (re)fitted
    return schemas.InsightOut(**out)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.get("/personal/me", response_model=list[schemas.PersonalModelOut])
def my_personal_models(
    p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.PersonalModelOut]:
    return _personal_models_out(db, p, refresh=False)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@ml_router.post("/personal/me/retrain", response_model=list[schemas.PersonalModelOut])
def retrain_my_personal_models(
    p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.PersonalModelOut]:
    middleware.enforce("personal-retrain", str(p.id), 5, 3600)
    return _personal_models_out(db, p, refresh=True)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@app_router.get("/ml/models")
def ui_ml_models(p: Principal = P, db: Session = DB) -> L:
    return controllers.ui_ml_models(db, p)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@app_router.post("/ml/retrain", status_code=202)
def ui_ml_retrain(p: Principal = Depends(require("ml.manage")), db: Session = DB) -> J:
    """Queues a training run per model (synthetic data). New versions are candidates: an administrator
    reviews the held-out metrics and activates them; nothing is switched on automatically."""
    from app.controllers.ml import TRAINERS

    actions.record_training_requested(
        db, p, "Retraining of all models requested (synthetic data)", {"tasks": list(TRAINERS)}
    )
    db.commit()
    jobs = []
    for task in TRAINERS:
        res = tasks.train_model.delay(task, str(p.id), 3000, 7, False)
        jobs.append({"task": task, "jobId": res.id, "status": "completed" if res.ready() else "queued"})
    return {"ok": True, "requestedAt": formatting._iso(controllers.utcnow()), "jobs": jobs}


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@app_router.get("/ml/{role}")
def ui_ml_predictions(role: str, p: Principal = P, db: Session = DB) -> J:
    return controllers.ui_ml_predictions(db, p, role)


# Per-role model chat: ask questions about your role's prediction model. Answers come from a local
# open-source model (Ollama) or, when it isn't running, from rules over the same prediction data.
# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@app_router.get("/ml/{role}/chat")
def ui_model_chat_info(role: str, p: Principal = P, db: Session = DB) -> J:
    return model_chat.chat_info(db, p, role)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@app_router.post("/ml/{role}/chat")
def ui_model_chat(role: str, body: schemas.ModelChatIn, p: Principal = P, db: Session = DB) -> J:
    s = get_settings()
    middleware.enforce("model_chat", str(p.id), s.chat_per_minute, 60)
    return model_chat.ask(db, p, role, [m.model_dump() for m in body.messages])


# ==================================================================================================
# ROUTER REGISTRATION — the list app.main mounts under /api/v1 (order matters)
# ==================================================================================================


# Every router, in the order they're mounted under /api/v1 (see app/main.py).
ROUTERS = [
    identity_router,
    users_router,
    audit_router,
    admin_router,
    courses_router,
    assessments_router,
    extensions_router,
    exams_router,
    workload_router,
    planner_router,
    notifications_router,
    collaboration_router,
    analytics_router,
    integrations_router,
    advising_router,
    support_router,
    ml_router,
    dashboards_router,
    search_router,
    app_router,
]
