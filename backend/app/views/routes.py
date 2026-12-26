"""HTTP registrations in dispatch order.

FastAPI calls the named handler directly, using its signature for request validation
and dependency injection. Keep the two workload subrouters after the calendar route.
"""

from collections.abc import Callable

from fastapi import APIRouter, FastAPI, Response, status

from app.views import (
    academic_schemas,
    administration_routes,
    advising_routes,
    analytics_routes,
    assessment_routes,
    assignment_routes,
    assignment_schemas,
    balancing_routes,
    calendar_routes,
    calendar_sync_routes,
    calendar_sync_schemas,
    clash_routes,
    community_routes,
    course_routes,
    course_schemas,
    dashboard_routes,
    dashboard_schemas,
    discussions_routes,
    discussions_schemas,
    escalation_routes,
    escalation_schemas,
    estimate_routes,
    estimate_schemas,
    exam_routes,
    extension_request_routes,
    extension_routes,
    extension_schemas,
    kanban_routes,
    message_routes,
    milestone_routes,
    milestone_schemas,
    parent_summary_routes,
    planner_routes,
    planner_schemas,
    prediction_routes,
    profile_routes,
    profile_schemas,
    project_group_routes,
    reminder_routes,
    report_export_routes,
    report_export_schemas,
    reports_routes,
    risk_routes,
    role_permission_routes,
    schemas,
    settings_routes,
    settings_schemas,
    signup_code_routes,
    student_workload_routes,
    submission_routes,
    submission_schemas,
    ticket_routes,
    time_tracking_routes,
    views,
)
from app.views.academic_routes import AcademicRoute


# Identity
identity_router = APIRouter(prefix="/auth", tags=["auth"])
identity_router.add_api_route("/signup/options", views.signup_options_view, methods=["GET"])
identity_router.add_api_route(
    "/signup",
    views.signup_view,
    methods=["POST"],
    response_model=schemas.MessageOut,
    status_code=202,
)
identity_router.add_api_route("/login", views.login, methods=["POST"], response_model=schemas.LoginOut)
identity_router.add_api_route("/refresh", views.refresh, methods=["POST"], response_model=schemas.TokenOut)
identity_router.add_api_route("/logout", views.logout, methods=["POST"], status_code=204)
identity_router.add_api_route("/logout-all", views.logout_all, methods=["POST"], response_model=schemas.MessageOut)
identity_router.add_api_route(
    "/sessions",
    views.list_sessions,
    methods=["GET"],
    response_model=list[schemas.SessionOut],
)
identity_router.add_api_route("/sessions/{session_id}", views.revoke_session, methods=["DELETE"], status_code=204)
identity_router.add_api_route("/me", views.me, methods=["GET"], response_model=schemas.UserOut)
identity_router.add_api_route("/mfa/verify", views.mfa_verify, methods=["POST"], response_model=schemas.TokenOut)
identity_router.add_api_route(
    "/mfa/send-code",
    views.mfa_send_code,
    methods=["POST"],
    response_model=schemas.MessageOut,
    status_code=202,
)
identity_router.add_api_route(
    "/mfa/enrollment/start",
    views.mfa_enrollment_start,
    methods=["POST"],
    response_model=schemas.TotpStartOut,
)
identity_router.add_api_route(
    "/mfa/enrollment/confirm",
    views.mfa_enrollment_confirm,
    methods=["POST"],
    response_model=schemas.EnrollConfirmOut,
)
identity_router.add_api_route(
    "/mfa",
    views.mfa_status,
    methods=["GET"],
    response_model=schemas.MfaStatusOut,
    response_model_exclude_defaults=True,
)
identity_router.add_api_route(
    "/mfa/totp/start",
    views.totp_start,
    methods=["POST"],
    response_model=schemas.TotpStartOut,
)
identity_router.add_api_route(
    "/mfa/totp/confirm",
    views.totp_confirm,
    methods=["POST"],
    response_model=schemas.RecoveryCodesOut,
)
identity_router.add_api_route(
    "/mfa/totp/remove",
    views.totp_remove,
    methods=["POST"],
    response_model=schemas.MessageOut,
)
identity_router.add_api_route(
    "/mfa/recovery-codes",
    views.new_recovery_codes,
    methods=["POST"],
    response_model=schemas.RecoveryCodesOut,
)
identity_router.add_api_route(
    "/passkeys",
    views.list_passkeys,
    methods=["GET"],
    response_model=list[schemas.PasskeyOut],
)
identity_router.add_api_route(
    "/passkeys/register/options",
    views.start_passkey,
    methods=["POST"],
    response_model=schemas.PasskeyOptionsOut,
)
identity_router.add_api_route(
    "/passkeys",
    views.add_passkey,
    methods=["POST"],
    response_model=schemas.PasskeyOut,
    status_code=201,
)
identity_router.add_api_route("/passkeys/{passkey_id}", views.remove_passkey, methods=["DELETE"], status_code=204)
identity_router.add_api_route(
    "/passkeys/login/options",
    views.start_passkey_sign_in,
    methods=["POST"],
    response_model=schemas.PasskeyOptionsOut,
)
identity_router.add_api_route(
    "/passkeys/login",
    views.passkey_sign_in,
    methods=["POST"],
    response_model=schemas.LoginOut,
)
identity_router.add_api_route("/demo-mode", views.demo_mode, methods=["GET"], response_model=schemas.DemoModeOut)
identity_router.add_api_route("/demo-token", views.demo_token, methods=["POST"], response_model=schemas.TokenOut)
identity_router.add_api_route(
    "/email-verification/confirm",
    views.verify_email,
    methods=["POST"],
    response_model=schemas.MessageOut,
)
identity_router.add_api_route(
    "/email-verification/confirm-code",
    views.verify_email_code,
    methods=["POST"],
    response_model=schemas.MessageOut,
)
identity_router.add_api_route(
    "/email-verification/resend",
    views.resend_verification,
    methods=["POST"],
    response_model=schemas.MessageOut,
    status_code=202,
)
identity_router.add_api_route(
    "/password-reset/request",
    views.reset_request,
    methods=["POST"],
    response_model=schemas.MessageOut,
    status_code=202,
)
identity_router.add_api_route(
    "/password-reset/confirm",
    views.reset_confirm,
    methods=["POST"],
    response_model=schemas.MessageOut,
)
identity_router.add_api_route(
    "/password/change",
    views.change_password,
    methods=["POST"],
    response_model=schemas.MessageOut,
)
identity_router.add_api_route(
    "/sso/providers",
    views.sso_providers,
    methods=["GET"],
    response_model=list[schemas.SsoProviderOut],
)
identity_router.add_api_route(
    "/sso/{provider}/start",
    views.sso_start,
    methods=["GET"],
    response_model=schemas.OAuthStartOut,
)
identity_router.add_api_route(
    "/sso/apple/return",
    views.sso_apple_return,
    methods=["POST"],
    include_in_schema=False,
)
identity_router.add_api_route(
    "/sso/{provider}/callback",
    views.sso_callback,
    methods=["POST"],
    response_model=schemas.LoginOut,
)
identity_router.add_api_route(
    "/signup/sso",
    views.signup_sso,
    methods=["POST"],
    response_model=schemas.LoginOut,
    status_code=201,
)
identity_router.add_api_route(
    "/sso/identities",
    views.linked_identities,
    methods=["GET"],
    response_model=list[schemas.LinkedIdentityOut],
)
identity_router.add_api_route(
    "/sso/identities/{identity_id}",
    views.unlink_identity,
    methods=["DELETE"],
    status_code=204,
)
identity_router.add_api_route(
    "/admin/accounts",
    views.admin_account_status,
    methods=["GET"],
    response_model=schemas.AccountStatusOut,
)
identity_router.add_api_route(
    "/admin/accounts/{user_id}/mfa-reset",
    views.admin_reset_mfa,
    methods=["POST"],
    response_model=schemas.MessageOut,
)
identity_router.add_api_route(
    "/admin/accounts/{user_id}/sign-out",
    views.admin_sign_out,
    methods=["POST"],
    response_model=schemas.MessageOut,
)
identity_router.add_api_route(
    "/admin/accounts/{user_id}/unlock",
    views.admin_unlock,
    methods=["POST"],
    response_model=schemas.MessageOut,
)
identity_router.add_api_route(
    "/registration-keys",
    views.issue_registration_key_view,
    methods=["POST"],
    response_model=schemas.RegistrationKeyIssuedOut,
    status_code=201,
)
identity_router.add_api_route(
    "/registration-keys",
    views.list_registration_keys_view,
    methods=["GET"],
    response_model=list[schemas.RegistrationKeyOut],
)
identity_router.add_api_route(
    "/registration-keys/{key_id}/revoke",
    views.revoke_registration_key_view,
    methods=["POST"],
    response_model=schemas.MessageOut,
)
identity_router.add_api_route(
    "/guardian-invites",
    views.issue_guardian_invite_view,
    methods=["POST"],
    response_model=schemas.GuardianInviteOut,
    status_code=201,
)
identity_router.add_api_route(
    "/guardian-links",
    views.list_guardian_links_view,
    methods=["GET"],
    response_model=list[schemas.GuardianLinkOut],
)
identity_router.add_api_route(
    "/family",
    views.list_family_view,
    methods=["GET"],
    response_model=list[schemas.FamilyLinkOut],
)
identity_router.add_api_route(
    "/guardian-links/{link_id}",
    views.revoke_guardian_link_view,
    methods=["DELETE"],
    status_code=204,
)
identity_router.add_api_route(
    "/admin/users",
    views.admin_list_users_view,
    methods=["GET"],
    response_model=list[schemas.AdminUserOut],
)
identity_router.add_api_route(
    "/admin/users",
    views.admin_create_user_view,
    methods=["POST"],
    response_model=schemas.AdminUserOut,
    status_code=201,
)
identity_router.add_api_route(
    "/admin/users/{user_id}/status",
    views.admin_set_user_status_view,
    methods=["POST"],
    response_model=schemas.AdminUserOut,
)
identity_router.add_api_route(
    "/admin/users/{user_id}/roles",
    views.admin_list_grants_view,
    methods=["GET"],
    response_model=list[schemas.GrantOut],
)
identity_router.add_api_route(
    "/admin/scopes",
    views.admin_list_scopes_view,
    methods=["GET"],
    response_model=schemas.ScopesOut,
)
identity_router.add_api_route(
    "/admin/users/{user_id}/roles",
    views.admin_grant_role_view,
    methods=["POST"],
    response_model=schemas.GrantOut,
    status_code=201,
)
identity_router.add_api_route(
    "/admin/users/{user_id}/roles/{grant_id}",
    views.admin_revoke_role_view,
    methods=["DELETE"],
    status_code=204,
)
identity_router.add_api_route(
    "/admin/roles",
    views.admin_list_roles_view,
    methods=["GET"],
    response_model=list[schemas.RoleOut],
)
identity_router.add_api_route(
    "/admin/roles",
    views.admin_create_role_view,
    methods=["POST"],
    response_model=schemas.RoleOut,
    status_code=201,
)
identity_router.add_api_route(
    "/admin/roles/{role_id}/capabilities",
    views.admin_update_role_caps_view,
    methods=["PUT"],
    response_model=schemas.RoleOut,
)
identity_router.add_api_route(
    "/admin/capabilities",
    views.admin_list_capabilities_view,
    methods=["GET"],
    response_model=list[schemas.CapabilityOut],
)
identity_router.add_api_route(
    "/admin/permissions",
    views.admin_list_permissions_view,
    methods=["GET"],
    response_model=dict[str, dict[str, bool]],
)
identity_router.add_api_route(
    "/admin/permissions/{role_key}",
    views.admin_update_permissions_view,
    methods=["PUT"],
    response_model=schemas.MessageOut,
)
identity_router.add_api_route(
    "/admin/institution/settings",
    views.admin_institution_settings_view,
    methods=["GET"],
)
identity_router.add_api_route(
    "/admin/institution/settings",
    views.admin_update_institution_settings_view,
    methods=["PATCH"],
    response_model=schemas.MessageOut,
)


# Workload
workload_router = APIRouter(prefix="/workload", tags=["workload"])
workload_router.add_api_route("/heatmap", views.workload_heatmap, methods=["GET"])
workload_router.add_api_route("/term", views.workload_term, methods=["GET"])
workload_router.add_api_route("/clashes", views.workload_clashes, methods=["GET"])
workload_router.add_api_route("/clashes/scan", views.workload_scan_clashes, methods=["POST"])
workload_router.add_api_route(
    "/import",
    views.workload_import,
    methods=["POST"],
    response_model=schemas.WorkloadImportOut,
)
workload_router.add_api_route("/calendar", views.project_calendar, methods=["GET"])

boards = APIRouter(prefix="/boards", tags=["project boards"])
CARD_PATH = "/{board_id}/cards/{card_id}"
FILE_PATH = CARD_PATH + "/attachments/{attachment_id}"
boards.add_api_route("/sections", views.board_sections, methods=["GET"])
boards.add_api_route("", views.list_boards, methods=["GET"])
boards.add_api_route("", views.create_board, methods=["POST"], status_code=201)
boards.add_api_route("/{board_id}", views.board_detail, methods=["GET"])
boards.add_api_route("/{board_id}/columns", views.board_columns, methods=["PUT"])
boards.add_api_route("/{board_id}/activity", views.board_activity, methods=["GET"])
boards.add_api_route("/{board_id}/cards", views.create_card, methods=["POST"], status_code=201)
boards.add_api_route(CARD_PATH, views.edit_card, methods=["PATCH"])
boards.add_api_route(CARD_PATH, views.delete_card, methods=["DELETE"], status_code=204)
boards.add_api_route(CARD_PATH + "/comments", views.comment_card, methods=["POST"], status_code=201)
boards.add_api_route(CARD_PATH + "/attachments", views.attach_file, methods=["POST"], status_code=201)
boards.add_api_route(FILE_PATH, views.download_file, methods=["GET"], response_class=Response)
boards.add_api_route(FILE_PATH, views.remove_file, methods=["DELETE"], status_code=204)
workload_router.include_router(boards)

warnings_router = APIRouter(prefix="/early-warning", tags=["early warning"])
warnings_router.add_api_route("/assignments", views.list_advisor_assignments, methods=["GET"])
warnings_router.add_api_route("/assignments", views.advisor_assignment, methods=["PUT"])
warnings_router.add_api_route("/import", views.progress_import, methods=["POST"])
warnings_router.add_api_route("/students", views.warning_list, methods=["GET"], response_model=schemas.WarningList)
warnings_router.add_api_route(
    "/students/{student_id}",
    views.student_warning,
    methods=["GET"],
    response_model=schemas.StudentWarning,
)
warnings_router.add_api_route(
    "/me",
    views.personal_workloads,
    methods=["GET"],
    response_model=list[schemas.PersonalWarning],
)
warnings_router.add_api_route(
    "/me/{role_key}",
    views.update_personal_workload,
    methods=["PUT"],
    response_model=schemas.PersonalWarning,
)
warnings_router.add_api_route("/shares", views.list_warning_shares, methods=["GET"])
warnings_router.add_api_route("/shares", views.share_warning, methods=["PUT"])
warnings_router.add_api_route("/shares/{grant_id}", views.revoke_warning_share, methods=["DELETE"])
workload_router.include_router(warnings_router)


# Academic
academic_router = APIRouter(prefix="/academics", tags=["academics", "F5 assessments"])
academic_router.add_api_route(
    "/courses",
    assessment_routes.post_course,
    methods=["POST"],
    response_model=academic_schemas.CourseOut,
    status_code=status.HTTP_201_CREATED,
)
academic_router.add_api_route(
    "/courses",
    assessment_routes.get_courses,
    methods=["GET"],
    response_model=list[academic_schemas.CourseOut],
)
academic_router.add_api_route(
    "/courses/{course_id}/sections",
    assessment_routes.post_section,
    methods=["POST"],
    response_model=academic_schemas.SectionOut,
    status_code=201,
)
academic_router.add_api_route(
    "/sections/{section_id}/enrollments",
    assessment_routes.post_enrollment,
    methods=["POST"],
    status_code=201,
)
academic_router.add_api_route(
    "/sections/{section_id}/assessments",
    assessment_routes.post_assessment,
    methods=["POST"],
    response_model=academic_schemas.AssessmentOut,
    status_code=201,
)
academic_router.add_api_route(
    "/sections/{section_id}/assessments",
    assessment_routes.get_assessments,
    methods=["GET"],
    response_model=list[academic_schemas.AssessmentOut],
)
academic_router.add_api_route(
    "/assessments/{assessment_id}",
    assessment_routes.patch_assessment,
    methods=["PATCH"],
    response_model=academic_schemas.AssessmentOut,
)
academic_router.add_api_route(
    "/assessments/{assessment_id}",
    assessment_routes.remove_assessment,
    methods=["DELETE"],
    response_model=schemas.MessageOut,
)


# Extension
extension_router = APIRouter(prefix="/academics", tags=["F7 extensions", "F8 late policy"])
extension_router.add_api_route(
    "/assessments/{assessment_id}/extensions",
    extension_routes.post_extension,
    methods=["POST"],
    response_model=extension_schemas.ExtensionRequestOut,
    status_code=status.HTTP_201_CREATED,
)
extension_router.add_api_route(
    "/extensions/me",
    extension_routes.get_my_extensions,
    methods=["GET"],
    response_model=list[extension_schemas.ExtensionRequestOut],
)
extension_router.add_api_route(
    "/assessments/{assessment_id}/extensions",
    extension_routes.get_assessment_extensions,
    methods=["GET"],
    response_model=list[extension_schemas.ExtensionRequestOut],
)
extension_router.add_api_route(
    "/extensions/{request_id}/review",
    extension_routes.patch_extension_review,
    methods=["PATCH"],
    response_model=extension_schemas.ExtensionRequestOut,
)
extension_router.add_api_route(
    "/assessments/{assessment_id}/late-policy",
    extension_routes.put_late_policy,
    methods=["PUT"],
    response_model=extension_schemas.LatePolicyOut,
)
extension_router.add_api_route(
    "/assessments/{assessment_id}/submissions",
    extension_routes.post_submission,
    methods=["POST"],
    response_model=extension_schemas.SubmissionOut,
    status_code=status.HTTP_201_CREATED,
)
extension_router.add_api_route(
    "/submissions/{submission_id}/grade",
    extension_routes.patch_grade,
    methods=["PATCH"],
    response_model=extension_schemas.SubmissionOut,
)
extension_router.add_api_route(
    "/submissions/{submission_id}/waive-penalty",
    extension_routes.patch_waive_penalty,
    methods=["PATCH"],
    response_model=extension_schemas.SubmissionOut,
)


# Dashboard
dashboard_router = APIRouter(prefix="/dashboard", tags=["F11 dashboard"])
dashboard_router.add_api_route(
    "/me",
    dashboard_routes.get_my_dashboard,
    methods=["GET"],
    response_model=dashboard_schemas.PersonalDashboardOut,
)


# Discussions
discussions_router = APIRouter(prefix="/community", tags=["F20 announcements & discussions"])
discussions_router.add_api_route(
    "/announcements",
    discussions_routes.post_announcement,
    methods=["POST"],
    response_model=discussions_schemas.AnnouncementOut,
    status_code=status.HTTP_201_CREATED,
)
discussions_router.add_api_route(
    "/announcements",
    discussions_routes.get_announcements,
    methods=["GET"],
    response_model=list[discussions_schemas.AnnouncementOut],
)
discussions_router.add_api_route(
    "/announcements/{announcement_id}",
    discussions_routes.patch_announcement,
    methods=["PATCH"],
    response_model=discussions_schemas.AnnouncementOut,
)
discussions_router.add_api_route(
    "/assessments/{assessment_id}/threads",
    discussions_routes.post_thread,
    methods=["POST"],
    response_model=discussions_schemas.ThreadOut,
    status_code=status.HTTP_201_CREATED,
)
discussions_router.add_api_route(
    "/assessments/{assessment_id}/threads",
    discussions_routes.get_threads,
    methods=["GET"],
    response_model=list[discussions_schemas.ThreadOut],
)
discussions_router.add_api_route(
    "/threads/{thread_id}/replies",
    discussions_routes.post_reply,
    methods=["POST"],
    response_model=discussions_schemas.ReplyOut,
    status_code=status.HTTP_201_CREATED,
)
discussions_router.add_api_route(
    "/threads/{thread_id}/replies",
    discussions_routes.get_replies,
    methods=["GET"],
    response_model=list[discussions_schemas.ReplyOut],
)
discussions_router.add_api_route(
    "/replies/{reply_id}/accept",
    discussions_routes.patch_accept_answer,
    methods=["PATCH"],
    response_model=discussions_schemas.ReplyOut,
)
discussions_router.add_api_route(
    "/replies/{reply_id}/moderate",
    discussions_routes.patch_moderate_reply,
    methods=["PATCH"],
    response_model=discussions_schemas.ReplyOut,
)


# Reports
reports_router = APIRouter(prefix="/reports", tags=["F23 report exports"])
reports_router.add_api_route("/workload.xlsx", reports_routes.download_workload_xlsx, methods=["GET"])
reports_router.add_api_route("/workload.pdf", reports_routes.download_workload_pdf, methods=["GET"])
reports_router.add_api_route(
    "/sections/{section_id}/submissions.xlsx",
    reports_routes.download_section_submissions_xlsx,
    methods=["GET"],
)


# Profile
profile_router = APIRouter()
profile_router.add_api_route("/app/me", profile_routes.me, methods=["GET"], tags=["F03 profile"])
profile_router.add_api_route("/me", profile_routes.update_profile, methods=["PATCH"], tags=["F03 profile"])
profile_router.add_api_route(
    "/me/preferences",
    profile_routes.get_preferences,
    methods=["GET"],
    response_model=profile_schemas.PreferencesModel,
    tags=["F03 profile"],
)
profile_router.add_api_route(
    "/me/preferences",
    profile_routes.save_preferences,
    methods=["PUT"],
    response_model=profile_schemas.PreferencesModel,
    tags=["F03 profile"],
)


# Course
course_router = APIRouter()
course_router.add_api_route(
    "/departments",
    course_routes.departments,
    methods=["GET"],
    response_model=list[course_schemas.DepartmentOut],
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/cohorts",
    course_routes.cohorts,
    methods=["GET"],
    response_model=list[course_schemas.CohortOut],
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/terms",
    course_routes.terms,
    methods=["GET"],
    response_model=list[course_schemas.TermOut],
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/terms",
    course_routes.create_term,
    methods=["POST"],
    response_model=course_schemas.TermOut,
    status_code=201,
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/terms/{term_id}",
    course_routes.update_term,
    methods=["PATCH"],
    response_model=course_schemas.TermOut,
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/terms/{term_id}/archive",
    course_routes.archive_term,
    methods=["POST"],
    response_model=course_schemas.TermOut,
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/holidays",
    course_routes.create_holiday,
    methods=["POST"],
    response_model=course_schemas.HolidayOut,
    status_code=201,
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/holidays/{holiday_id}",
    course_routes.delete_holiday,
    methods=["DELETE"],
    status_code=204,
    tags=["F04 courses"],
)
course_router.add_api_route("/app/terms", course_routes.terms_overview, methods=["GET"], tags=["F04 courses"])
course_router.add_api_route("/app/semester", course_routes.semester, methods=["GET"], tags=["F04 courses"])
course_router.add_api_route(
    "/courses",
    course_routes.courses,
    methods=["GET"],
    response_model=list[course_schemas.CourseOut],
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/courses",
    course_routes.create_course,
    methods=["POST"],
    response_model=course_schemas.CourseOut,
    status_code=201,
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/courses/{course_id}/sections",
    course_routes.create_section,
    methods=["POST"],
    response_model=course_schemas.SectionOut,
    status_code=201,
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/sections/{section_id}/roster",
    course_routes.roster,
    methods=["GET"],
    response_model=list[course_schemas.RosterRow],
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/sections/{section_id}/enrollments",
    course_routes.enroll,
    methods=["POST"],
    status_code=201,
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/sections/{section_id}/enrollments/{student_id}",
    course_routes.drop,
    methods=["DELETE"],
    status_code=204,
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/sections/{section_id}/enrollments/import",
    course_routes.import_roster,
    methods=["POST"],
    response_model=course_schemas.ImportReport,
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/sections/{section_id}/staff",
    course_routes.staff,
    methods=["GET"],
    response_model=list[course_schemas.StaffRow],
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/sections/{section_id}/staff",
    course_routes.set_staff,
    methods=["PUT"],
    response_model=course_schemas.StaffRow,
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/sections/{section_id}/staff/{user_id}",
    course_routes.remove_staff,
    methods=["DELETE"],
    status_code=204,
    tags=["F04 courses"],
)
course_router.add_api_route("/app/courses", course_routes.my_courses, methods=["GET"], tags=["F04 courses"])
course_router.add_api_route(
    "/app/course-catalog",
    course_routes.course_catalog,
    methods=["GET"],
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/app/courses/{section_id}",
    course_routes.course_detail,
    methods=["GET"],
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/app/courses/{section_id}/enroll",
    course_routes.self_enroll,
    methods=["POST"],
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/app/courses/{section_id}/modules",
    course_routes.course_modules,
    methods=["GET"],
    tags=["F04 courses"],
)
course_router.add_api_route(
    "/app/lessons/{lesson_id}/complete",
    course_routes.complete_lesson,
    methods=["POST"],
    tags=["F04 courses"],
)


# Calendar
calendar_router = APIRouter(tags=["F06 calendar"])
calendar_router.add_api_route("/app/calendar-events", calendar_routes.calendar_events, methods=["GET"])
calendar_router.add_api_route("/calendar/export.ics", calendar_routes.calendar_ics, methods=["GET"])


# Estimate
estimate_router = APIRouter(route_class=AcademicRoute)
estimate_router.add_api_route(
    "/assessments/{assessment_id}/my-estimate",
    estimate_routes.my_estimate,
    methods=["GET"],
    response_model=estimate_schemas.MyEstimateOut,
    tags=["F10 estimation"],
)
estimate_router.add_api_route(
    "/assessments/{assessment_id}/my-estimate",
    estimate_routes.set_my_estimate,
    methods=["PUT"],
    response_model=estimate_schemas.MyEstimateOut,
    tags=["F10 estimation"],
)
estimate_router.add_api_route(
    "/assessments/{assessment_id}/estimates/summary",
    estimate_routes.estimate_summary,
    methods=["GET"],
    response_model=estimate_schemas.EstimateSummaryOut,
    tags=["F10 estimation"],
)


# Milestone
milestone_router = APIRouter(route_class=AcademicRoute)
milestone_router.add_api_route(
    "/assessments/{assessment_id}/milestones",
    milestone_routes.milestones,
    methods=["GET"],
    response_model=list[milestone_schemas.MilestoneOut],
    tags=["F09 milestones"],
)
milestone_router.add_api_route(
    "/assessments/{assessment_id}/milestones",
    milestone_routes.add_milestone,
    methods=["POST"],
    response_model=list[milestone_schemas.MilestoneOut],
    status_code=201,
    tags=["F09 milestones"],
)
milestone_router.add_api_route(
    "/milestones/{milestone_id}",
    milestone_routes.edit_milestone,
    methods=["PUT"],
    response_model=list[milestone_schemas.MilestoneOut],
    tags=["F09 milestones"],
)


# Reminder
reminder_router = APIRouter(route_class=AcademicRoute)
reminder_router.add_api_route(
    "/app/notifications",
    reminder_routes.notifications,
    methods=["GET"],
    tags=["F17 reminders"],
)
reminder_router.add_api_route(
    "/app/notifications/read-all",
    reminder_routes.read_all_notifications,
    methods=["POST"],
    tags=["F17 reminders"],
)
reminder_router.add_api_route(
    "/app/notifications/{notification_id}/read",
    reminder_routes.read_notification,
    methods=["POST"],
    tags=["F17 reminders"],
)
reminder_router.add_api_route(
    "/app/notifications/{notification_id}",
    reminder_routes.delete_notification,
    methods=["DELETE"],
    tags=["F17 reminders"],
)
reminder_router.add_api_route(
    "/app/notification-templates",
    reminder_routes.notification_templates,
    methods=["GET"],
    tags=["F17 reminders"],
)
reminder_router.add_api_route(
    "/app/notification-templates/{kind}",
    reminder_routes.update_notification_template,
    methods=["PUT"],
    tags=["F17 reminders"],
)
reminder_router.add_api_route(
    "/app/notification-templates/{kind}",
    reminder_routes.reset_notification_template,
    methods=["DELETE"],
    tags=["F17 reminders"],
)


# Settings
settings_router = APIRouter(route_class=AcademicRoute)
settings_router.add_api_route(
    "/admin/settings",
    settings_routes.settings,
    methods=["GET"],
    response_model=list[settings_schemas.SettingOut],
    tags=["F25 audit and configuration"],
)
settings_router.add_api_route(
    "/admin/settings/{key}",
    settings_routes.update_setting,
    methods=["PUT"],
    response_model=settings_schemas.SettingOut,
    tags=["F25 audit and configuration"],
)
settings_router.add_api_route(
    "/admin/settings/{key}",
    settings_routes.reset_setting,
    methods=["DELETE"],
    response_model=settings_schemas.SettingOut,
    tags=["F25 audit and configuration"],
)
settings_router.add_api_route(
    "/app/system-thresholds",
    settings_routes.system_thresholds,
    methods=["GET"],
    tags=["F25 audit and configuration"],
)
settings_router.add_api_route(
    "/app/system-thresholds/{threshold_id}",
    settings_routes.update_threshold,
    methods=["POST"],
    tags=["F25 audit and configuration"],
)


# Assignment
assignment_router = APIRouter(route_class=AcademicRoute)
assignment_router.add_api_route(
    "/assessments/{assessment_id}",
    assignment_routes.get_assessment,
    methods=["GET"],
    response_model=assignment_schemas.AssessmentDetailOut,
    tags=["F05 assessments"],
)
assignment_router.add_api_route(
    "/assessments/{assessment_id}",
    assignment_routes.update_assessment,
    methods=["PATCH"],
    response_model=assignment_schemas.AssessmentDetailOut,
    tags=["F05 assessments"],
)
assignment_router.add_api_route(
    "/assessments/{assessment_id}/publish",
    assignment_routes.publish_assessment,
    methods=["POST"],
    response_model=assignment_schemas.AssessmentDetailOut,
    tags=["F05 assessments"],
)
assignment_router.add_api_route(
    "/assessments/{assessment_id}/cancel",
    assignment_routes.cancel_assessment,
    methods=["POST"],
    response_model=assignment_schemas.AssessmentDetailOut,
    tags=["F05 assessments"],
)
assignment_router.add_api_route(
    "/app/assessments",
    assignment_routes.staff_assessments,
    methods=["GET"],
    tags=["F05 assessments"],
)
assignment_router.add_api_route(
    "/app/assessments",
    assignment_routes.create_assessment,
    methods=["POST"],
    status_code=201,
    tags=["F05 assessments"],
)
assignment_router.add_api_route(
    "/app/assignments",
    assignment_routes.my_assignments,
    methods=["GET"],
    tags=["F05 assessments"],
)
assignment_router.add_api_route(
    "/app/assignments/{assessment_id}",
    assignment_routes.my_assignment,
    methods=["GET"],
    tags=["F05 assessments"],
)


# Extension request
extension_request_router = APIRouter(route_class=AcademicRoute)
extension_request_router.add_api_route(
    "/app/extensions",
    extension_request_routes.extensions,
    methods=["GET"],
    tags=["F07 extensions"],
)
extension_request_router.add_api_route(
    "/app/extensions",
    extension_request_routes.request_extension,
    methods=["POST"],
    status_code=201,
    tags=["F07 extensions"],
)
extension_request_router.add_api_route(
    "/app/extensions/{request_id}/review",
    extension_request_routes.review_extension,
    methods=["POST"],
    tags=["F07 extensions"],
)
extension_request_router.add_api_route(
    "/app/extensions/{request_id}/withdraw",
    extension_request_routes.withdraw_extension,
    methods=["POST"],
    tags=["F07 extensions"],
)
extension_request_router.add_api_route(
    "/app/extensions/{request_id}/advise",
    extension_request_routes.advise_extension,
    methods=["POST"],
    tags=["F07 extensions"],
)
extension_request_router.add_api_route(
    "/app/advisees/extensions",
    extension_request_routes.advisee_extensions,
    methods=["GET"],
    tags=["F07 extensions"],
)
extension_request_router.add_api_route(
    "/app/support/disputes",
    extension_request_routes.support_disputes,
    methods=["GET"],
    tags=["F07 extensions"],
)


# Submission
submission_router = APIRouter(route_class=AcademicRoute)
submission_router.add_api_route(
    "/files",
    submission_routes.upload_file,
    methods=["POST"],
    response_model=submission_schemas.FileOut,
    status_code=201,
    tags=["F08 submissions"],
)
submission_router.add_api_route(
    "/files/{file_id}",
    submission_routes.download_file,
    methods=["GET"],
    tags=["F08 submissions"],
)
submission_router.add_api_route(
    "/app/assignments/{assessment_id}/submit",
    submission_routes.submit,
    methods=["POST"],
    status_code=201,
    tags=["F08 submissions"],
)
submission_router.add_api_route(
    "/app/submissions",
    submission_routes.submissions,
    methods=["GET"],
    tags=["F08 submissions"],
)
submission_router.add_api_route(
    "/app/grading-queue",
    submission_routes.grading_queue,
    methods=["GET"],
    tags=["F08 submissions"],
)
submission_router.add_api_route(
    "/app/grading-queue/{submission_id}/grade",
    submission_routes.grade,
    methods=["POST"],
    tags=["F08 submissions"],
)
submission_router.add_api_route(
    "/submissions/{submission_id}/waive",
    submission_routes.waive_penalty,
    methods=["POST"],
    tags=["F08 submissions"],
)
submission_router.add_api_route(
    "/assessments/{assessment_id}/late-policy",
    submission_routes.set_late_policy,
    methods=["PUT"],
    response_model=assignment_schemas.AssessmentDetailOut,
    tags=["F08 submissions"],
)
submission_router.add_api_route(
    "/app/assessments/{assessment_id}/late-submissions",
    submission_routes.late_submissions,
    methods=["GET"],
    tags=["F08 submissions"],
)


# Student workload
student_workload_router = APIRouter(route_class=AcademicRoute)
student_workload_router.add_api_route(
    "/app/workload/by-course",
    student_workload_routes.workload_by_course,
    methods=["GET"],
    tags=["F11 workload"],
)
student_workload_router.add_api_route(
    "/app/workload/cells",
    student_workload_routes.workload_cells,
    methods=["GET"],
    tags=["F12 heatmap"],
)
student_workload_router.add_api_route(
    "/app/workload/calendar",
    student_workload_routes.workload_calendar,
    methods=["GET"],
    tags=["F12 heatmap"],
)
student_workload_router.add_api_route(
    "/app/workload/week",
    student_workload_routes.workload_week,
    methods=["GET"],
    tags=["F12 heatmap"],
)
student_workload_router.add_api_route(
    "/app/workload/monthly",
    student_workload_routes.workload_monthly,
    methods=["GET"],
    tags=["F12 heatmap"],
)
student_workload_router.add_api_route(
    "/app/coordinator/calendar",
    student_workload_routes.coordinator_calendar,
    methods=["GET"],
    tags=["F12 heatmap"],
)
student_workload_router.add_api_route(
    "/app/coordinator/heatmap",
    student_workload_routes.coordinator_heatmap,
    methods=["GET"],
    tags=["F12 heatmap"],
)


# Clash
clash_router = APIRouter(route_class=AcademicRoute)
clash_router.add_api_route(
    "/app/workload/clashes",
    clash_routes.clash_alerts,
    methods=["GET"],
    tags=["F13 clashes"],
)


# Planner
planner_router = APIRouter(route_class=AcademicRoute)
planner_router.add_api_route(
    "/app/study-blocks",
    planner_routes.study_blocks,
    methods=["GET"],
    tags=["F14 planner"],
)
planner_router.add_api_route(
    "/app/study-blocks/generate",
    planner_routes.generate_plan,
    methods=["POST"],
    tags=["F14 planner"],
)
planner_router.add_api_route(
    "/study-plan/regenerate",
    planner_routes.regenerate_plan,
    methods=["POST"],
    response_model=planner_schemas.PlanRegenerateOut,
    tags=["F14 planner"],
)
planner_router.add_api_route(
    "/app/study-blocks/{block_id}/accept",
    planner_routes.accept_block,
    methods=["POST"],
    tags=["F14 planner"],
)
planner_router.add_api_route(
    "/app/study-blocks/{block_id}",
    planner_routes.move_block,
    methods=["PATCH"],
    tags=["F14 planner"],
)
planner_router.add_api_route(
    "/app/study-blocks/{block_id}",
    planner_routes.delete_block,
    methods=["DELETE"],
    tags=["F14 planner"],
)


# Balancing
balancing_router = APIRouter(route_class=AcademicRoute)
balancing_router.add_api_route(
    "/app/instructor-workload",
    balancing_routes.instructor_workload,
    methods=["GET"],
    tags=["F15 balancing"],
)
balancing_router.add_api_route(
    "/app/deadline-swaps",
    balancing_routes.deadline_swaps,
    methods=["GET"],
    tags=["F15 balancing"],
)
balancing_router.add_api_route(
    "/app/deadline-swaps/{swap_id}/review",
    balancing_routes.review_swap,
    methods=["POST"],
    tags=["F15 balancing"],
)
balancing_router.add_api_route(
    "/app/coordinator/deadline-distribution",
    balancing_routes.deadline_distribution,
    methods=["GET"],
    tags=["F15 balancing"],
)


# Time tracking
time_tracking_router = APIRouter(route_class=AcademicRoute)
time_tracking_router.add_api_route(
    "/app/timer-sessions",
    time_tracking_routes.timer_sessions,
    methods=["GET"],
    tags=["F16 time tracking"],
)
time_tracking_router.add_api_route(
    "/app/timer-sessions",
    time_tracking_routes.log_timer_session,
    methods=["POST"],
    status_code=201,
    tags=["F16 time tracking"],
)
time_tracking_router.add_api_route(
    "/app/advisees/{student_id}/time-tracking",
    time_tracking_routes.advisee_time_tracking,
    methods=["GET"],
    tags=["F16 time tracking"],
)


# Community
community_router = APIRouter(route_class=AcademicRoute)
community_router.add_api_route(
    "/app/announcements",
    community_routes.announcements,
    methods=["GET"],
    tags=["F20 announcements and discussions"],
)
community_router.add_api_route(
    "/app/announcements",
    community_routes.create_announcement,
    methods=["POST"],
    tags=["F20 announcements and discussions"],
)
community_router.add_api_route(
    "/app/discussions",
    community_routes.discussions,
    methods=["GET"],
    tags=["F20 announcements and discussions"],
)
community_router.add_api_route(
    "/app/discussions",
    community_routes.create_discussion,
    methods=["POST"],
    tags=["F20 announcements and discussions"],
)
community_router.add_api_route(
    "/app/discussions/{thread_id}/reply",
    community_routes.reply_discussion,
    methods=["POST"],
    tags=["F20 announcements and discussions"],
)
community_router.add_api_route(
    "/app/discussions/{thread_id}/like",
    community_routes.like_discussion,
    methods=["POST"],
    tags=["F20 announcements and discussions"],
)
community_router.add_api_route(
    "/app/discussions/{thread_id}/view",
    community_routes.view_discussion,
    methods=["POST"],
    tags=["F20 announcements and discussions"],
)
community_router.add_api_route(
    "/app/discussions/{thread_id}/accept-reply",
    community_routes.accept_reply,
    methods=["POST"],
    tags=["F20 announcements and discussions"],
)


# Message
message_router = APIRouter(route_class=AcademicRoute)
message_router.add_api_route(
    "/app/directory",
    message_routes.directory,
    methods=["GET"],
    tags=["F20 announcements and discussions"],
)
message_router.add_api_route(
    "/app/conversations",
    message_routes.conversations,
    methods=["GET"],
    tags=["F20 announcements and discussions"],
)
message_router.add_api_route(
    "/app/conversations",
    message_routes.start_conversation,
    methods=["POST"],
    tags=["F20 announcements and discussions"],
)
message_router.add_api_route(
    "/app/conversations/{conversation_id}/messages",
    message_routes.messages,
    methods=["GET"],
    tags=["F20 announcements and discussions"],
)
message_router.add_api_route(
    "/app/conversations/{conversation_id}/messages",
    message_routes.send_message,
    methods=["POST"],
    tags=["F20 announcements and discussions"],
)


# Kanban
kanban_router = APIRouter(route_class=AcademicRoute)
kanban_router.add_api_route(
    "/app/kanban/projects",
    kanban_routes.kanban_projects,
    methods=["GET"],
    tags=["F19 task boards"],
)
kanban_router.add_api_route(
    "/app/kanban/projects/{board_id}/roles",
    kanban_routes.update_project_roles,
    methods=["PATCH"],
    tags=["F19 task boards"],
)
kanban_router.add_api_route(
    "/app/kanban/tasks",
    kanban_routes.kanban_tasks,
    methods=["GET"],
    tags=["F19 task boards"],
)
kanban_router.add_api_route(
    "/app/kanban/activity",
    kanban_routes.kanban_activity,
    methods=["GET"],
    tags=["F19 task boards"],
)
kanban_router.add_api_route(
    "/app/kanban/tasks",
    kanban_routes.create_card,
    methods=["POST"],
    tags=["F19 task boards"],
)
kanban_router.add_api_route(
    "/app/kanban/tasks/{card_id}/move",
    kanban_routes.move_card,
    methods=["POST"],
    tags=["F19 task boards"],
)
kanban_router.add_api_route(
    "/app/kanban/tasks/{card_id}",
    kanban_routes.update_card,
    methods=["PATCH"],
    tags=["F19 task boards"],
)
kanban_router.add_api_route(
    "/app/kanban/tasks/{card_id}",
    kanban_routes.delete_card,
    methods=["DELETE"],
    tags=["F19 task boards"],
)


# Project group
project_group_router = APIRouter(route_class=AcademicRoute)
project_group_router.add_api_route(
    "/app/kanban/projects/{board_id}/chat",
    project_group_routes.project_chat,
    methods=["GET"],
    tags=["F19 task boards"],
)
project_group_router.add_api_route(
    "/app/project-groups",
    project_group_routes.project_groups,
    methods=["GET"],
    tags=["F19 task boards"],
)
project_group_router.add_api_route(
    "/app/project-groups/{assessment_id}/assign",
    project_group_routes.assign_project_groups,
    methods=["POST"],
    tags=["F19 task boards"],
)
project_group_router.add_api_route(
    "/app/project-groups/{assessment_id}/move",
    project_group_routes.move_group_member,
    methods=["POST"],
    tags=["F19 task boards"],
)


# Escalation
escalation_router = APIRouter(route_class=AcademicRoute)
escalation_router.add_api_route(
    "/alerts",
    escalation_routes.alerts,
    methods=["GET"],
    response_model=list[escalation_schemas.AlertOut],
    tags=["F18 escalations"],
)
escalation_router.add_api_route(
    "/alerts/{alert_id}/acknowledge",
    escalation_routes.acknowledge_alert,
    methods=["POST"],
    response_model=escalation_schemas.AlertOut,
    tags=["F18 escalations"],
)


# Analytics
analytics_router = APIRouter(route_class=AcademicRoute)
analytics_router.add_api_route(
    "/app/analytics/submissions",
    analytics_routes.submission_analytics,
    methods=["GET"],
    tags=["F21 analytics"],
)
analytics_router.add_api_route(
    "/app/analytics/study-hours",
    analytics_routes.study_hours,
    methods=["GET"],
    tags=["F21 analytics"],
)
analytics_router.add_api_route(
    "/app/analytics/monthly-activity",
    analytics_routes.monthly_activity,
    methods=["GET"],
    tags=["F21 analytics"],
)
analytics_router.add_api_route(
    "/app/activity/recent",
    analytics_routes.recent_activity,
    methods=["GET"],
    tags=["F21 analytics"],
)
analytics_router.add_api_route(
    "/app/analytics/department",
    analytics_routes.department_performance,
    methods=["GET"],
    tags=["F21 analytics"],
)


# Risk
risk_router = APIRouter(route_class=AcademicRoute)
risk_router.add_api_route(
    "/app/students-at-risk",
    risk_routes.students_at_risk,
    methods=["GET"],
    tags=["F22 early warning"],
)
risk_router.add_api_route(
    "/app/analytics/risk-distribution",
    risk_routes.risk_distribution,
    methods=["GET"],
    tags=["F22 early warning"],
)


# Report export
report_export_router = APIRouter(route_class=AcademicRoute)
report_export_router.add_api_route(
    "/reports",
    report_export_routes.reports,
    methods=["GET"],
    response_model=list[report_export_schemas.ReportOut],
    tags=["F23 reports"],
)
report_export_router.add_api_route(
    "/reports",
    report_export_routes.request_report,
    methods=["POST"],
    response_model=report_export_schemas.ReportOut,
    status_code=202,
    tags=["F23 reports"],
)
report_export_router.add_api_route(
    "/reports/students",
    report_export_routes.report_students,
    methods=["GET"],
    tags=["F23 reports"],
)
report_export_router.add_api_route(
    "/reports/{report_id}/download",
    report_export_routes.download_report,
    methods=["GET"],
    tags=["F23 reports"],
)


# Calendar sync
calendar_sync_router = APIRouter(route_class=AcademicRoute)
calendar_sync_router.add_api_route(
    "/calendar-connections",
    calendar_sync_routes.calendar_connections,
    methods=["GET"],
    response_model=list[calendar_sync_schemas.CalendarConnectionOut],
    tags=["F24 calendar sync"],
)
calendar_sync_router.add_api_route(
    "/calendar-providers",
    calendar_sync_routes.calendar_providers,
    methods=["GET"],
    response_model=list[calendar_sync_schemas.CalendarProviderOut],
    tags=["F24 calendar sync"],
)
calendar_sync_router.add_api_route(
    "/calendar-connections/{provider}/start",
    calendar_sync_routes.calendar_connect_start,
    methods=["POST"],
    response_model=calendar_sync_schemas.UrlOut,
    tags=["F24 calendar sync"],
)
calendar_sync_router.add_api_route(
    "/calendar-connections",
    calendar_sync_routes.calendar_connect,
    methods=["POST"],
    response_model=calendar_sync_schemas.CalendarConnectionOut,
    status_code=201,
    tags=["F24 calendar sync"],
)
calendar_sync_router.add_api_route(
    "/calendar-connections/{connection_id}/sync",
    calendar_sync_routes.sync_calendar,
    methods=["POST"],
    tags=["F24 calendar sync"],
)
calendar_sync_router.add_api_route(
    "/calendar-connections/{connection_id}/revoke",
    calendar_sync_routes.revoke_calendar,
    methods=["POST"],
    response_model=calendar_sync_schemas.CalendarConnectionOut,
    tags=["F24 calendar sync"],
)


# Parent summary
parent_summary_router = APIRouter(route_class=AcademicRoute)
parent_summary_router.add_api_route(
    "/app/parent/summary",
    parent_summary_routes.parent_summary,
    methods=["GET"],
    tags=["F26 role dashboards"],
)


# Exam
exam_router = APIRouter(route_class=AcademicRoute)
exam_router.add_api_route("/app/exams", exam_routes.exams, methods=["GET"], tags=["F27 exam timetable"])
exam_router.add_api_route(
    "/app/exams",
    exam_routes.schedule_exam,
    methods=["POST"],
    status_code=201,
    tags=["F27 exam timetable"],
)
exam_router.add_api_route(
    "/app/exams/publish",
    exam_routes.publish_exam_timetable,
    methods=["POST"],
    tags=["F27 exam timetable"],
)


# Administration
administration_router = APIRouter(route_class=AcademicRoute)
administration_router.add_api_route(
    "/app/audit-logs",
    administration_routes.audit_logs,
    methods=["GET"],
    tags=["F25 audit and configuration"],
)
administration_router.add_api_route(
    "/app/admin/overview",
    administration_routes.admin_overview,
    methods=["GET"],
    tags=["F25 audit and configuration"],
)


# Ticket
ticket_router = APIRouter(route_class=AcademicRoute)
ticket_router.add_api_route("/app/tickets", ticket_routes.tickets, methods=["GET"], tags=["F28 support tickets"])
ticket_router.add_api_route(
    "/app/tickets",
    ticket_routes.create_ticket,
    methods=["POST"],
    tags=["F28 support tickets"],
)
ticket_router.add_api_route(
    "/app/tickets/{ticket_id}/reply",
    ticket_routes.reply_ticket,
    methods=["POST"],
    tags=["F28 support tickets"],
)
ticket_router.add_api_route(
    "/app/tickets/{ticket_id}/status",
    ticket_routes.set_ticket_status,
    methods=["POST"],
    tags=["F28 support tickets"],
)
ticket_router.add_api_route(
    "/app/support/users",
    ticket_routes.support_user_lookup,
    methods=["GET"],
    tags=["F28 support tickets"],
)


# Advising
advising_router = APIRouter(route_class=AcademicRoute)
advising_router.add_api_route("/app/advisees", advising_routes.advisees, methods=["GET"], tags=["F29 advising"])
advising_router.add_api_route(
    "/app/advisees/{student_id}/interventions",
    advising_routes.add_intervention,
    methods=["POST"],
    tags=["F29 advising"],
)


# Role permission
role_permission_router = APIRouter(route_class=AcademicRoute)
role_permission_router.add_api_route(
    "/app/users",
    role_permission_routes.users,
    methods=["GET"],
    tags=["F02 access control"],
)
role_permission_router.add_api_route(
    "/users/{user_id}/status",
    role_permission_routes.set_user_status,
    methods=["PATCH"],
    tags=["F02 access control"],
)
role_permission_router.add_api_route(
    "/app/role-permissions",
    role_permission_routes.role_permission_rows,
    methods=["GET"],
    tags=["F02 access control"],
)
role_permission_router.add_api_route(
    "/app/permissions/{role_key}",
    role_permission_routes.role_permissions,
    methods=["GET"],
    tags=["F02 access control"],
)
role_permission_router.add_api_route(
    "/app/permissions/{role_key}",
    role_permission_routes.update_role_permissions,
    methods=["PUT"],
    tags=["F02 access control"],
)
role_permission_router.add_api_route(
    "/app/super-admin",
    role_permission_routes.super_admin,
    methods=["GET"],
    tags=["F02 access control"],
)
role_permission_router.add_api_route(
    "/app/administrators",
    role_permission_routes.grant_admin,
    methods=["POST"],
    tags=["F02 access control"],
)
role_permission_router.add_api_route(
    "/app/administrators/{user_id}",
    role_permission_routes.revoke_admin,
    methods=["DELETE"],
    tags=["F02 access control"],
)


# Signup code
signup_code_router = APIRouter(route_class=AcademicRoute)
signup_code_router.add_api_route(
    "/app/registration-keys",
    signup_code_routes.registration_keys,
    methods=["GET"],
    tags=["F31 self sign-up"],
)
signup_code_router.add_api_route(
    "/app/registration-keys",
    signup_code_routes.create_registration_key,
    methods=["POST"],
    tags=["F31 self sign-up"],
)
signup_code_router.add_api_route(
    "/app/registration-keys/{key_id}/revoke",
    signup_code_routes.revoke_registration_key,
    methods=["POST"],
    tags=["F31 self sign-up"],
)
signup_code_router.add_api_route(
    "/app/registration-keys/{key_id}",
    signup_code_routes.delete_registration_key,
    methods=["DELETE"],
    tags=["F31 self sign-up"],
)
signup_code_router.add_api_route(
    "/app/family-invites",
    signup_code_routes.family_invites,
    methods=["GET"],
    tags=["F31 self sign-up"],
)
signup_code_router.add_api_route(
    "/app/family-invites",
    signup_code_routes.create_family_invite,
    methods=["POST"],
    tags=["F31 self sign-up"],
)
signup_code_router.add_api_route(
    "/app/family-invites/{invite_id}/revoke",
    signup_code_routes.revoke_family_invite,
    methods=["POST"],
    tags=["F31 self sign-up"],
)


# Prediction
prediction_router = APIRouter(route_class=AcademicRoute)
prediction_router.add_api_route(
    "/app/ml/models",
    prediction_routes.ml_models,
    methods=["GET"],
    tags=["F32 machine learning"],
)
prediction_router.add_api_route(
    "/app/ml/retrain",
    prediction_routes.retrain_models,
    methods=["POST"],
    tags=["F32 machine learning"],
)
prediction_router.add_api_route(
    "/app/ml/{role}",
    prediction_routes.role_predictions,
    methods=["GET"],
    tags=["F32 machine learning"],
)
prediction_router.add_api_route(
    "/app/ml/{role}/chat",
    prediction_routes.model_chat_info,
    methods=["GET"],
    tags=["F32 machine learning"],
)
prediction_router.add_api_route(
    "/app/ml/{role}/chat",
    prediction_routes.ask_model,
    methods=["POST"],
    tags=["F32 machine learning"],
)


def register_routes(
    app: FastAPI, root: Callable[[], dict[str, str]], health: Callable[[], dict[str, str]]
) -> None:
    app.include_router(identity_router, prefix="/api/v1")
    app.include_router(workload_router, prefix="/api/v1")
    app.include_router(academic_router, prefix="/api/v1")
    app.include_router(extension_router, prefix="/api/v1")
    app.include_router(dashboard_router, prefix="/api/v1")
    app.include_router(discussions_router, prefix="/api/v1")
    app.include_router(reports_router, prefix="/api/v1")
    app.include_router(profile_router, prefix="/api/v1")
    app.include_router(course_router, prefix="/api/v1")
    app.include_router(calendar_router, prefix="/api/v1")
    app.include_router(estimate_router, prefix="/api/v1")
    app.include_router(milestone_router, prefix="/api/v1")
    app.include_router(reminder_router, prefix="/api/v1")
    app.include_router(settings_router, prefix="/api/v1")
    app.include_router(assignment_router, prefix="/api/v1")
    app.include_router(extension_request_router, prefix="/api/v1")
    app.include_router(submission_router, prefix="/api/v1")
    app.include_router(student_workload_router, prefix="/api/v1")
    app.include_router(clash_router, prefix="/api/v1")
    app.include_router(planner_router, prefix="/api/v1")
    app.include_router(balancing_router, prefix="/api/v1")
    app.include_router(time_tracking_router, prefix="/api/v1")
    app.include_router(community_router, prefix="/api/v1")
    app.include_router(message_router, prefix="/api/v1")
    app.include_router(kanban_router, prefix="/api/v1")
    app.include_router(project_group_router, prefix="/api/v1")
    app.include_router(escalation_router, prefix="/api/v1")
    app.include_router(analytics_router, prefix="/api/v1")
    app.include_router(risk_router, prefix="/api/v1")
    app.include_router(report_export_router, prefix="/api/v1")
    app.include_router(calendar_sync_router, prefix="/api/v1")
    app.include_router(parent_summary_router, prefix="/api/v1")
    app.include_router(exam_router, prefix="/api/v1")
    app.include_router(administration_router, prefix="/api/v1")
    app.include_router(ticket_router, prefix="/api/v1")
    app.include_router(advising_router, prefix="/api/v1")
    app.include_router(role_permission_router, prefix="/api/v1")
    app.include_router(signup_code_router, prefix="/api/v1")
    app.include_router(prediction_router, prefix="/api/v1")
    app.add_api_route("/", root, methods=["GET"])
    app.add_api_route("/api/health", health, methods=["GET"])
