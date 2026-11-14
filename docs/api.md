# API documentation

REST JSON API, versioned under `/api/v1`. **216 operations on 182 paths**, plus the WebSocket
`/api/v1/ws`. The authoritative contract is the OpenAPI 3.1 document: live at `/api/v1/openapi.json`
(interactive docs at `/api/v1/docs` outside production) and snapshotted in `openapi.json` (CI fails when the
snapshot is stale). The endpoint list below is generated from that snapshot.

## Conventions

| Topic | Rule |
|---|---|
| Authentication | `Authorization: Bearer <access token>` (15 min). Refresh: `POST /auth/refresh` with the HttpOnly `lms_refresh` cookie **and** the `X-CSRF-Token` header (value of the `lms_csrf` cookie). |
| Authorization | Every route except sign-in, **sign-up** (`/auth/signup`, `/auth/signup/options`), refresh, password reset, email verification, SSO callback, `/health`, `/ready` requires a valid session (default deny). Capability per route + data scope per resource; resources outside scope return **404**. |
| Origin | State-changing requests from browsers must carry an allow-listed `Origin` (else 403 `ORIGIN_REJECTED`). |
| Errors | `{"error": {"code", "message", "details", "request_id"}}`. Stable codes, e.g. `VALIDATION_FAILED`, `INVALID_CREDENTIALS`, `EMAIL_NOT_VERIFIED`, `MFA_REQUIRED`, `PERMISSION_DENIED`, `NOT_FOUND`, `VERSION_CONFLICT`, `PUBLISH_WARNINGS`, `LATE_NOT_ACCEPTED`, `TOO_MANY_REQUESTS`, `INTERNAL_ERROR`. |
| Rate limits | 429 `TOO_MANY_REQUESTS` with `Retry-After`. Defaults: 600 req/min per token (or per IP when anonymous), 6000/min per IP ceiling, 120 state-changing `/auth` calls/min per IP, 3 emails per address and 30 per IP per 15 min on reset/verification/OTP. Configurable (`LMS_RATE_LIMIT_*`). |
| Pagination | `limit` (1–100, default 25) and `offset`; responses `{"items", "total", "limit", "offset"}`. |
| Sorting / search | `sort=field` or `-field` from a per-endpoint allow-list; `q` is matched with escaped `ILIKE`. |
| Time | ISO 8601 with offset; naive datetimes are rejected (422). Responses are UTC. |
| Concurrency | Versioned resources take `version`; a stale version returns 409 `VERSION_CONFLICT`. |
| Request size | 12 MB body limit; uploads 10 MB, type-checked. |
| Versioning | Additive changes only within v1; breaking changes go to `/api/v2`. |

## WebSocket `/api/v1/ws`

1. Connect from an allow-listed Origin (otherwise closed with 4403).
2. Within 5 s send `{"type": "auth", "token": "<access token>"}` (never in the URL). Reply `{"type": "ready"}`.
3. Server events: `{"type": "notification", "id", "kind", "title", "data"}`. Send `{"type": "ping"}` to get `{"type": "pong"}` (keep-alive).
4. The session is re-checked every 60 s; on sign-out, expiry or disablement the socket closes with 4401.

## Example

```http
POST /api/v1/auth/login
Content-Type: application/json
Origin: https://planner.example.edu

{"email": "student1@demo.example.edu", "password": "…"}

200 OK
Set-Cookie: lms_refresh=…; HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth
{"status": "authenticated", "access_token": "eyJ…", "expires_in": 900}
```

```http
GET /api/v1/dashboards/student
Authorization: Bearer eyJ…

200 OK
{"role": "student", "kpis": {…}, "heatmap": {…}, "upcoming": […], "generated_at": "…"}
```

## Endpoints by module

### auth (24)

| Method | Path | Operation |
|---|---|---|
| POST | `/api/v1/auth/email-verification/confirm` | Verify Email |
| POST | `/api/v1/auth/email-verification/confirm-code` | Verify Email Code (body `{email, code, new_password?}`; 6 digits, 5 wrong tries per code, throttled; `400 VERIFY_CODE_INVALID` for wrong code or unknown email) |
| POST | `/api/v1/auth/email-verification/resend` | Resend Verification |
| POST | `/api/v1/auth/login` | Login |
| POST | `/api/v1/auth/logout` | Logout |
| POST | `/api/v1/auth/logout-all` | Logout All |
| GET | `/api/v1/auth/mfa` | Mfa Status |
| POST | `/api/v1/auth/mfa/enrollment/confirm` | Enrollment Confirm |
| POST | `/api/v1/auth/mfa/enrollment/start` | Enrollment Start |
| POST | `/api/v1/auth/mfa/recovery-codes` | New Recovery Codes |
| POST | `/api/v1/auth/mfa/send-code` | Mfa Send Code |
| POST | `/api/v1/auth/mfa/totp/confirm` | Totp Confirm |
| POST | `/api/v1/auth/mfa/totp/remove` | Remove Totp |
| POST | `/api/v1/auth/mfa/totp/start` | Totp Start |
| POST | `/api/v1/auth/mfa/verify` | Mfa Verify |
| POST | `/api/v1/auth/password-reset/confirm` | Reset Confirm |
| POST | `/api/v1/auth/password-reset/request` | Reset Request |
| POST | `/api/v1/auth/password/change` | Change Password |
| POST | `/api/v1/auth/refresh` | Refresh |
| GET | `/api/v1/auth/sessions` | List Sessions |
| DELETE | `/api/v1/auth/sessions/{session_id}` | Identity Revoke |
| POST | `/api/v1/auth/signup` | Signup |
| GET | `/api/v1/auth/signup/options` | Signup Options |
| GET | `/api/v1/auth/sso/providers` | Sso Providers |
| POST | `/api/v1/auth/sso/{provider}/callback` | Sso Callback |

### users (29)

| Method | Path | Operation |
|---|---|---|
| GET | `/api/v1/admin/registration-keys` | List Keys |
| POST | `/api/v1/admin/registration-keys` | Issue Key |
| POST | `/api/v1/admin/registration-keys/{key_id}/revoke` | Revoke Key |
| POST | `/api/v1/advisor-assignments` | Assign Advisor |
| GET | `/api/v1/capabilities` | Capabilities |
| GET | `/api/v1/guardian-links` | My Links |
| POST | `/api/v1/guardian-links` | Create Link |
| POST | `/api/v1/guardian-links/{link_id}/consent` | Consent |
| POST | `/api/v1/guardian-links/{link_id}/revoke` | Revoke Link |
| POST | `/api/v1/guardian-links/{link_id}/verify` | Verify |
| GET | `/api/v1/me` | Me |
| PATCH | `/api/v1/me` | Update Me |
| GET | `/api/v1/me/guardian-invites` | My Invites |
| POST | `/api/v1/me/guardian-invites` | Create Invite |
| GET | `/api/v1/me/guardian-invites/options` | Invite Field Options |
| POST | `/api/v1/me/guardian-invites/{invite_id}/revoke` | Revoke Invite |
| POST | `/api/v1/me/guardian-links/redeem` | Redeem Invite |
| GET | `/api/v1/me/preferences` | Get Prefs |
| PUT | `/api/v1/me/preferences` | Put Prefs |
| GET | `/api/v1/roles` | List Roles |
| POST | `/api/v1/roles` | Create Role |
| PUT | `/api/v1/roles/{role_id}/capabilities` | Set Role Caps |
| GET | `/api/v1/users` | List Users |
| POST | `/api/v1/users` | Create User |
| POST | `/api/v1/users/{user_id}/mfa-reset` | Mfa Reset |
| GET | `/api/v1/users/{user_id}/roles` | User Grants |
| POST | `/api/v1/users/{user_id}/roles` | Add Grant |
| DELETE | `/api/v1/users/{user_id}/roles/{grant_id}` | Remove Grant |
| PATCH | `/api/v1/users/{user_id}/status` | Set Status |

### courses (25)

| Method | Path | Operation |
|---|---|---|
| GET | `/api/v1/cohorts` | Cohorts |
| POST | `/api/v1/cohorts` | Create Cohort |
| POST | `/api/v1/courses` | Create Course |
| POST | `/api/v1/courses/{course_id}/sections` | Create Section |
| GET | `/api/v1/departments` | Departments |
| POST | `/api/v1/departments` | Create Department |
| GET | `/api/v1/holidays` | Holidays |
| POST | `/api/v1/holidays` | Create Holiday |
| DELETE | `/api/v1/holidays/{holiday_id}` | Delete Holiday |
| GET | `/api/v1/programs` | Programs |
| POST | `/api/v1/programs` | Create Program |
| GET | `/api/v1/sections` | My Sections |
| GET | `/api/v1/sections/{section_id}` | Get Section |
| POST | `/api/v1/sections/{section_id}/enrollments` | Enroll |
| POST | `/api/v1/sections/{section_id}/enrollments/import` | Import Roster |
| DELETE | `/api/v1/sections/{section_id}/enrollments/{student_id}` | Drop |
| GET | `/api/v1/sections/{section_id}/roster` | Roster |
| GET | `/api/v1/sections/{section_id}/staff` | Staff |
| PUT | `/api/v1/sections/{section_id}/staff` | Put Staff |
| DELETE | `/api/v1/sections/{section_id}/staff/{user_id}` | Delete Staff |
| GET | `/api/v1/terms` | Terms |
| POST | `/api/v1/terms` | Create Term |
| GET | `/api/v1/terms/current` | Current Term |
| PATCH | `/api/v1/terms/{term_id}` | Patch Term |
| POST | `/api/v1/terms/{term_id}/archive` | Archive Term |

### assessments (18)

| Method | Path | Operation |
|---|---|---|
| GET | `/api/v1/assessments` | List Assessments |
| POST | `/api/v1/assessments` | Assessments Create |
| GET | `/api/v1/assessments/{assessment_id}` | Assessments Get One |
| PATCH | `/api/v1/assessments/{assessment_id}` | Patch |
| POST | `/api/v1/assessments/{assessment_id}/cancel` | Cancel |
| GET | `/api/v1/assessments/{assessment_id}/check` | Check |
| GET | `/api/v1/assessments/{assessment_id}/milestones` | Milestones |
| POST | `/api/v1/assessments/{assessment_id}/milestones` | Add Milestone |
| POST | `/api/v1/assessments/{assessment_id}/publish` | Publish |
| GET | `/api/v1/assessments/{assessment_id}/submission` | My Submission |
| POST | `/api/v1/assessments/{assessment_id}/submission` | Submit |
| GET | `/api/v1/assessments/{assessment_id}/submissions` | Submissions |
| GET | `/api/v1/calendar` | Calendar |
| GET | `/api/v1/calendar/export.ics` | Export Ics |
| PUT | `/api/v1/milestones/{milestone_id}` | Edit Milestone |
| POST | `/api/v1/submissions/{submission_id}/effort` | Effort |
| POST | `/api/v1/submissions/{submission_id}/grade` | Grade |
| POST | `/api/v1/submissions/{submission_id}/waive` | Waive |

### extensions (8)

| Method | Path | Operation |
|---|---|---|
| GET | `/api/v1/extensions` | List Requests |
| POST | `/api/v1/extensions` | Extensions Create |
| GET | `/api/v1/extensions/disputes` | Disputes |
| GET | `/api/v1/extensions/{rid}` | Extensions Get One |
| POST | `/api/v1/extensions/{rid}/counter-response` | Counter Response |
| POST | `/api/v1/extensions/{rid}/decision` | Decide |
| POST | `/api/v1/extensions/{rid}/dispute` | Dispute |
| POST | `/api/v1/extensions/{rid}/withdraw` | Withdraw |

### workload (12)

| Method | Path | Operation |
|---|---|---|
| GET | `/api/v1/deadline-swaps` | Swaps |
| POST | `/api/v1/deadline-swaps` | Request Swap |
| POST | `/api/v1/deadline-swaps/{rid}/decision` | Decide Swap |
| GET | `/api/v1/guardian/students` | Guardian Students |
| GET | `/api/v1/guardian/students/{student_id}` | Guardian Student |
| GET | `/api/v1/workload/cohorts/{cohort_id}/heatmap` | Cohort Heatmap |
| GET | `/api/v1/workload/dashboard` | Workload Dashboard |
| GET | `/api/v1/workload/departments/{department_id}/heatmap` | Department Heatmap |
| GET | `/api/v1/workload/heatmap` | Heatmap |
| GET | `/api/v1/workload/sections/{section_id}/heatmap` | Section Heatmap |
| GET | `/api/v1/workload/students/{student_id}/heatmap` | Student Heatmap |
| GET | `/api/v1/workload/week` | Week |

### planner (13)

| Method | Path | Operation |
|---|---|---|
| DELETE | `/api/v1/study-blocks/{block_id}` | Delete Block |
| PATCH | `/api/v1/study-blocks/{block_id}` | Move |
| POST | `/api/v1/study-blocks/{block_id}/accept` | Planner Accept |
| GET | `/api/v1/study-plan` | Study Plan |
| POST | `/api/v1/study-plan/regenerate` | Regenerate |
| GET | `/api/v1/study-plans` | Study Plans |
| GET | `/api/v1/time-entries` | Entries |
| POST | `/api/v1/time-entries` | Manual |
| GET | `/api/v1/time-entries/active` | Active |
| GET | `/api/v1/time-entries/summary` | Summary |
| POST | `/api/v1/time-entries/timer` | Start |
| DELETE | `/api/v1/time-entries/{entry_id}` | Delete Entry |
| POST | `/api/v1/time-entries/{entry_id}/{action}` | Timer Action |

### notifications (7)

| Method | Path | Operation |
|---|---|---|
| GET | `/api/v1/alerts` | Alerts |
| POST | `/api/v1/alerts/{aid}/acknowledge` | Ack |
| GET | `/api/v1/dev/outbox` | Dev Outbox |
| GET | `/api/v1/notifications` | List Notifications |
| POST | `/api/v1/notifications/read-all` | Mark All |
| GET | `/api/v1/notifications/unread-count` | Unread |
| POST | `/api/v1/notifications/{nid}/read` | Mark Read |

### collaboration (19)

| Method | Path | Operation |
|---|---|---|
| GET | `/api/v1/announcements` | Announcements |
| POST | `/api/v1/announcements` | Create Announcement |
| GET | `/api/v1/assessments/{assessment_id}/threads` | Threads |
| POST | `/api/v1/assessments/{assessment_id}/threads` | Create Thread |
| GET | `/api/v1/boards` | Boards |
| POST | `/api/v1/boards` | Create Board |
| GET | `/api/v1/boards/{board_id}` | Get Board |
| POST | `/api/v1/boards/{board_id}/cards` | Create Card |
| PUT | `/api/v1/boards/{board_id}/columns` | Set Columns |
| DELETE | `/api/v1/cards/{card_id}` | Delete Card |
| PATCH | `/api/v1/cards/{card_id}` | Update Card |
| GET | `/api/v1/cards/{card_id}/activity` | Activity |
| GET | `/api/v1/cards/{card_id}/comments` | Comments |
| POST | `/api/v1/cards/{card_id}/comments` | Collaboration Add Comment |
| POST | `/api/v1/cards/{card_id}/move` | Move Card |
| POST | `/api/v1/posts/{post_id}/hide` | Hide |
| GET | `/api/v1/threads/{tid}` | Get Thread |
| POST | `/api/v1/threads/{tid}/accept` | Collaboration Accept |
| POST | `/api/v1/threads/{tid}/posts` | Add Post |

### analytics (12)

| Method | Path | Operation |
|---|---|---|
| GET | `/api/v1/advisor/students` | Advisor Students |
| GET | `/api/v1/analytics/department-workload` | Dept Workload |
| GET | `/api/v1/analytics/metrics` | Metric Definitions |
| GET | `/api/v1/analytics/overview` | Overview |
| GET | `/api/v1/analytics/risk` | Risk |
| GET | `/api/v1/report-schedules` | Schedules |
| POST | `/api/v1/report-schedules` | Create Schedule |
| DELETE | `/api/v1/report-schedules/{sid}` | Delete Schedule |
| GET | `/api/v1/reports` | My Reports |
| POST | `/api/v1/reports` | Create Report |
| GET | `/api/v1/reports/{rid}` | Report Status |
| GET | `/api/v1/reports/{rid}/download` | Analytics Download |

### exams (5)

| Method | Path | Operation |
|---|---|---|
| DELETE | `/api/v1/assessments/{assessment_id}/exam-session` | Unschedule Exam |
| PUT | `/api/v1/assessments/{assessment_id}/exam-session` | Schedule Exam |
| GET | `/api/v1/me/exams` | My Exams |
| POST | `/api/v1/terms/{term_id}/exam-timetable/publish` | Publish Timetable |
| GET | `/api/v1/terms/{term_id}/exams` | Exam Overview |

### advising (5)

| Method | Path | Operation |
|---|---|---|
| GET | `/api/v1/advising/interventions` | Recent Interventions |
| PATCH | `/api/v1/advising/interventions/{intervention_id}` | Update Intervention |
| GET | `/api/v1/advising/students/{student_id}` | Student Detail |
| GET | `/api/v1/advising/students/{student_id}/interventions` | List Interventions |
| POST | `/api/v1/advising/students/{student_id}/interventions` | Create Intervention |

### support (6)

| Method | Path | Operation |
|---|---|---|
| GET | `/api/v1/support/tickets` | List Tickets |
| POST | `/api/v1/support/tickets` | Create Ticket |
| GET | `/api/v1/support/tickets/stats` | Ticket Stats |
| GET | `/api/v1/support/tickets/{ticket_id}` | Get Ticket |
| PATCH | `/api/v1/support/tickets/{ticket_id}` | Patch Ticket |
| POST | `/api/v1/support/tickets/{ticket_id}/comments` | Support Add Comment |

### ml (18)

| Method | Path | Operation |
|---|---|---|
| POST | `/api/v1/ml/assessments/{assessment_id}/effort-prediction` | Effort Prediction |
| GET | `/api/v1/ml/estimation-analysis` | Estimation Analysis |
| GET | `/api/v1/ml/insights` | My Insight Roles |
| GET | `/api/v1/ml/insights/{role}` | Insight |
| GET | `/api/v1/ml/me/forecast` | My Forecast |
| GET | `/api/v1/ml/models` | List Models |
| POST | `/api/v1/ml/models/train` | Train |
| GET | `/api/v1/ml/models/{version_id}` | Get Model |
| POST | `/api/v1/ml/models/{version_id}/activate` | Activate |
| GET | `/api/v1/ml/models/{version_id}/drift` | Model Drift |
| POST | `/api/v1/ml/models/{version_id}/retire` | Retire |
| GET | `/api/v1/ml/monitoring` | Monitoring |
| GET | `/api/v1/ml/personal/me` | My Personal Models |
| POST | `/api/v1/ml/personal/me/retrain` | Retrain My Personal Models |
| GET | `/api/v1/ml/predictions` | Predictions |
| GET | `/api/v1/ml/students/{student_id}/forecast` | Student Forecast |
| GET | `/api/v1/ml/students/{student_id}/risk` | Get Student Risk |
| GET | `/api/v1/ml/tickets/{ticket_id}/triage` | Ticket Triage |

### dashboards (2)

| Method | Path | Operation |
|---|---|---|
| GET | `/api/v1/dashboards` | Available |
| GET | `/api/v1/dashboards/{role}` | Dashboards Dashboard |

### search (1)

| Method | Path | Operation |
|---|---|---|
| GET | `/api/v1/search` | Search |

### integrations (7)

| Method | Path | Operation |
|---|---|---|
| POST | `/api/v1/ai/workload-summary` | Ai Summary |
| GET | `/api/v1/calendar-connections` | Connections |
| POST | `/api/v1/calendar-connections` | Connect |
| POST | `/api/v1/calendar-connections/{cid}/revoke` | Integrations Revoke |
| POST | `/api/v1/calendar-connections/{cid}/sync` | Sync Now |
| POST | `/api/v1/files` | Upload |
| GET | `/api/v1/files/{file_id}` | Integrations Download |

### admin (5)

| Method | Path | Operation |
|---|---|---|
| GET | `/api/v1/admin/integrations` | Integrations |
| GET | `/api/v1/admin/jobs` | Job Runs |
| GET | `/api/v1/admin/settings` | List Settings |
| PUT | `/api/v1/admin/settings/{key}` | Put Setting (validated; audited `config.setting_changed` with before/after) |
| DELETE | `/api/v1/admin/settings/{key}` | Reset Setting to its built-in default (audited `config.setting_reset`; no-op if not changed) |

All three need `config.manage`. `notifications.templates` is validated like the template routes below.

### Screen routes added for configuration (`/api/v1/app/*`, need `config.manage`)

| Method | Path | Operation |
|---|---|---|
| GET | `/api/v1/app/notification-templates` | Every template kind with its effective wording, release default, allowed placeholders, `customized` and `locked` flags |
| PUT | `/api/v1/app/notification-templates/{kind}` | Body `{title?, body?, why?}`. Only placeholders of the built-in template; max 200/2000/300 chars. `422 INVALID_TEMPLATE`, `422 TEMPLATE_LOCKED` for security messages (`otp_email`, `password_reset`, `email_verification`, `signup_existing_account`). Audited `config.template_updated` |
| DELETE | `/api/v1/app/notification-templates/{kind}` | Restore the release wording. Audited `config.template_reset` |
| POST | `/api/v1/app/system-thresholds/{id}` | Now also audited (`config.setting_changed`, before/after) |

`GET /api/v1/app/students-at-risk` now answers `403 AGGREGATE_ONLY` for callers without individual early-warning
access (department heads) instead of an empty list; `GET /api/v1/app/analytics/risk-distribution` gives them
level counts over their analytics scope, or `[]` when fewer students than `analytics.min_cohort_size`.

### audit (1)

| Method | Path | Operation |
|---|---|---|
| GET | `/api/v1/audit` | List Events |

## Routes added on 2026-11-07 for the F1–F23 screens

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/courses` | Courses the caller manages (every section) or teaches (own sections) |
| POST | `/api/v1/sections/{id}/enrollments` | Now also accepts `{email}` instead of `{student_id}` (exactly one) |
| PUT | `/api/v1/sections/{id}/staff` | Now also accepts `{email}` instead of `{user_id}` |
| GET | `/api/v1/assessments/{id}/my-estimate` | Student's own estimate, history, instructor estimate, timer and reported hours |
| PUT | `/api/v1/assessments/{id}/my-estimate` | Body `{hours (0–500], note?}`; adds a history row unless unchanged; enrolled students only |
| GET | `/api/v1/assessments/{id}/estimates/summary` | Staff: count, median, mean of current student estimates; suppressed below `analytics.min_cohort_size` |
| GET | `/api/v1/alerts` | Now includes `student_name` |
| POST | `/api/v1/alerts/{id}/acknowledge` | Now audited (`academic.alert_acknowledged`) |
| GET | `/api/v1/app/grading-queue` | Rows now include `waived` and `waiverReason` |

`/app/me` has a new permission key `courses.manage` (course.manage or enrollment.manage) and a *Course
management* sidebar entry.
