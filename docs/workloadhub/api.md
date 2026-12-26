# API documentation

REST JSON API under `/api/v1`: **205 operations on 177 paths**, plus `/health`, `/ready` and
`/metrics` at the root. The authoritative contract is the OpenAPI document, served live at
`/api/v1/openapi.json` with Swagger UI at `/api/v1/docs`, and snapshotted in `docs/openapi.json` (CI fails when
the snapshot is stale). `docs/contract-inventory.md` maps every frontend client method to its route. The tables
below are generated from the snapshot.

## Conventions

| Topic | Rule |
| --- | --- |
| Authentication | `Authorization: Bearer <access token>` (15 minutes). Refresh with `POST /auth/refresh`, which needs the HttpOnly `lms_refresh` cookie (path `/api/v1/auth`) **and** an `X-CSRF-Token` header equal to the `lms_csrf` cookie. Refresh tokens rotate; reusing an old one revokes the session. |
| Authorization | Every route needs a live session except sign-in, sign-up, refresh, password reset, email verification, SSO, demo mode/token (development only) and the ops routes. Each route checks a capability and the data scope; resources outside your scope return 404. |
| Origin | State-changing browser requests must carry an allow-listed `Origin` (`LMS_ALLOWED_ORIGINS`), otherwise 403 `ORIGIN_REJECTED`. |
| Errors | `{"error": {"code", "message", "details", "request_id"}}`. Generic codes: `NOT_AUTHENTICATED` 401, `PERMISSION_DENIED` 403, `NOT_FOUND` 404, `CONFLICT` 409, `VALIDATION_FAILED` 422 (with `details.fields`), `TOO_MANY_REQUESTS` 429, `PAYLOAD_TOO_LARGE` 413. Feature codes include `INVALID_CREDENTIALS`, `MFA_REQUIRED`, `WEAK_PASSWORD`, `PUBLISH_WARNINGS`, `VERSION_CONFLICT`, `TERM_ARCHIVED`, `ESCALATION_DENIED`, `FILE_TOO_LARGE`. |
| Rate limits | 429 with `Retry-After`. Defaults: 600 requests/min per caller, 120 state-changing `/auth` calls/min per IP, 3 emails per address and 30 per IP per 15 minutes (`LMS_RATE_LIMIT_*`). Counted per API process. |
| Time | ISO 8601 with an offset; naive datetimes are rejected with 422. Responses are UTC. |
| Concurrency | Versioned resources take `version`; a stale one returns 409 `VERSION_CONFLICT`. |
| Size | Request bodies up to 12 MB; uploads up to 10 MB, type-checked against their content. |
| Request IDs | Send `X-Request-ID` (8–64 letters, digits or hyphens) to trace a call; otherwise one is generated. It is echoed in the response and in error bodies. |
| Naming | Screen routes under `/api/v1/app/*` return the camelCase shapes the frontend renders. Other routes use snake_case. |

## Example

```http
POST /api/v1/auth/login
Content-Type: application/json
Origin: http://localhost:3000

{"email": "amara.chen@demo.example.edu", "password": "…"}

200 OK
Set-Cookie: lms_refresh=…; HttpOnly; SameSite=Strict; Path=/api/v1/auth
{"status": "authenticated", "access_token": "eyJ…", "expires_in": 900}
```

## Endpoints by feature


### F01 authentication (30)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/auth/demo-mode` | Demo Mode |
| POST | `/api/v1/auth/demo-token` | Demo Token |
| POST | `/api/v1/auth/email-verification/confirm` | Verify Email |
| POST | `/api/v1/auth/email-verification/confirm-code` | Verify Email Code |
| POST | `/api/v1/auth/email-verification/resend` | Resend Verification |
| POST | `/api/v1/auth/login` | Login |
| POST | `/api/v1/auth/logout` | Logout |
| POST | `/api/v1/auth/logout-all` | Logout All |
| GET | `/api/v1/auth/mfa` | Mfa Status |
| POST | `/api/v1/auth/mfa/enrollment/confirm` | Mfa Enrollment Confirm |
| POST | `/api/v1/auth/mfa/enrollment/start` | Mfa Enrollment Start |
| POST | `/api/v1/auth/mfa/send-code` | Mfa Send Code |
| POST | `/api/v1/auth/mfa/totp/confirm` | Totp Confirm |
| POST | `/api/v1/auth/mfa/totp/start` | Totp Start |
| POST | `/api/v1/auth/mfa/verify` | Mfa Verify |
| GET | `/api/v1/auth/passkeys` | Passkeys |
| POST | `/api/v1/auth/passkeys` | Passkey Register |
| POST | `/api/v1/auth/passkeys/login` | Passkey Login |
| POST | `/api/v1/auth/passkeys/login/options` | Passkey Login Options |
| POST | `/api/v1/auth/passkeys/register/options` | Passkey Register Options |
| DELETE | `/api/v1/auth/passkeys/{passkey_id}` | Delete Passkey |
| POST | `/api/v1/auth/password-reset/confirm` | Password Reset Confirm |
| POST | `/api/v1/auth/password-reset/request` | Password Reset Request |
| POST | `/api/v1/auth/password/change` | Change Password |
| POST | `/api/v1/auth/refresh` | Refresh |
| GET | `/api/v1/auth/sessions` | Sessions |
| DELETE | `/api/v1/auth/sessions/{session_id}` | Revoke Session |
| GET | `/api/v1/auth/sso/providers` | Sso Providers |
| POST | `/api/v1/auth/sso/{provider}/callback` | Sso Callback |
| GET | `/api/v1/auth/sso/{provider}/start` | Sso Start |

### F02 access control (8)

| Method | Path | Operation |
| --- | --- | --- |
| POST | `/api/v1/app/administrators` | Grant Admin |
| DELETE | `/api/v1/app/administrators/{user_id}` | Revoke Admin |
| GET | `/api/v1/app/permissions/{role_key}` | Role Permissions |
| PUT | `/api/v1/app/permissions/{role_key}` | Update Role Permissions |
| GET | `/api/v1/app/role-permissions` | Role Permission Rows |
| GET | `/api/v1/app/super-admin` | Super Admin |
| GET | `/api/v1/app/users` | Users |
| PATCH | `/api/v1/users/{user_id}/status` | Set User Status |

### F03 profile (4)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/me` | Me |
| PATCH | `/api/v1/me` | Update Profile |
| GET | `/api/v1/me/preferences` | Get Preferences |
| PUT | `/api/v1/me/preferences` | Save Preferences |

### F04 courses (26)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/course-catalog` | Course Catalog |
| GET | `/api/v1/app/courses` | My Courses |
| GET | `/api/v1/app/courses/{section_id}` | Course Detail |
| POST | `/api/v1/app/courses/{section_id}/enroll` | Self Enroll |
| GET | `/api/v1/app/courses/{section_id}/modules` | Course Modules |
| POST | `/api/v1/app/lessons/{lesson_id}/complete` | Complete Lesson |
| GET | `/api/v1/app/semester` | Semester |
| GET | `/api/v1/app/terms` | Terms Overview |
| GET | `/api/v1/cohorts` | Cohorts |
| GET | `/api/v1/courses` | Courses |
| POST | `/api/v1/courses` | Create Course |
| POST | `/api/v1/courses/{course_id}/sections` | Create Section |
| GET | `/api/v1/departments` | Departments |
| POST | `/api/v1/holidays` | Create Holiday |
| DELETE | `/api/v1/holidays/{holiday_id}` | Delete Holiday |
| POST | `/api/v1/sections/{section_id}/enrollments` | Enroll |
| POST | `/api/v1/sections/{section_id}/enrollments/import` | Import Roster |
| DELETE | `/api/v1/sections/{section_id}/enrollments/{student_id}` | Drop |
| GET | `/api/v1/sections/{section_id}/roster` | Roster |
| GET | `/api/v1/sections/{section_id}/staff` | Staff |
| PUT | `/api/v1/sections/{section_id}/staff` | Set Staff |
| DELETE | `/api/v1/sections/{section_id}/staff/{user_id}` | Remove Staff |
| GET | `/api/v1/terms` | Terms |
| POST | `/api/v1/terms` | Create Term |
| PATCH | `/api/v1/terms/{term_id}` | Update Term |
| POST | `/api/v1/terms/{term_id}/archive` | Archive Term |

### F05 assessments (8)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/assessments` | Staff Assessments |
| POST | `/api/v1/app/assessments` | Create Assessment |
| GET | `/api/v1/app/assignments` | My Assignments |
| GET | `/api/v1/app/assignments/{assessment_id}` | My Assignment |
| GET | `/api/v1/assessments/{assessment_id}` | Get Assessment |
| PATCH | `/api/v1/assessments/{assessment_id}` | Update Assessment |
| POST | `/api/v1/assessments/{assessment_id}/cancel` | Cancel Assessment |
| POST | `/api/v1/assessments/{assessment_id}/publish` | Publish Assessment |

### F06 calendar (2)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/calendar-events` | Calendar Events |
| GET | `/api/v1/calendar/export.ics` | Calendar Ics |

### F07 extensions (7)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/advisees/extensions` | Advisee Extensions |
| GET | `/api/v1/app/extensions` | Extensions |
| POST | `/api/v1/app/extensions` | Request Extension |
| POST | `/api/v1/app/extensions/{request_id}/advise` | Advise Extension |
| POST | `/api/v1/app/extensions/{request_id}/review` | Review Extension |
| POST | `/api/v1/app/extensions/{request_id}/withdraw` | Withdraw Extension |
| GET | `/api/v1/app/support/disputes` | Support Disputes |

### F08 submissions (9)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/assessments/{assessment_id}/late-submissions` | Late Submissions |
| POST | `/api/v1/app/assignments/{assessment_id}/submit` | Submit |
| GET | `/api/v1/app/grading-queue` | Grading Queue |
| POST | `/api/v1/app/grading-queue/{submission_id}/grade` | Grade |
| GET | `/api/v1/app/submissions` | Submissions |
| PUT | `/api/v1/assessments/{assessment_id}/late-policy` | Set Late Policy |
| POST | `/api/v1/files` | Upload File |
| GET | `/api/v1/files/{file_id}` | Download File |
| POST | `/api/v1/submissions/{submission_id}/waive` | Waive Penalty |

### F09 milestones (3)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/assessments/{assessment_id}/milestones` | Milestones |
| POST | `/api/v1/assessments/{assessment_id}/milestones` | Add Milestone |
| PUT | `/api/v1/milestones/{milestone_id}` | Edit Milestone |

### F10 estimation (3)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/assessments/{assessment_id}/estimates/summary` | Estimate Summary |
| GET | `/api/v1/assessments/{assessment_id}/my-estimate` | My Estimate |
| PUT | `/api/v1/assessments/{assessment_id}/my-estimate` | Set My Estimate |

### F11 workload (1)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/workload/by-course` | Workload By Course |

### F12 heatmap (6)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/coordinator/calendar` | Coordinator Calendar |
| GET | `/api/v1/app/coordinator/heatmap` | Coordinator Heatmap |
| GET | `/api/v1/app/workload/calendar` | Workload Calendar |
| GET | `/api/v1/app/workload/cells` | Workload Cells |
| GET | `/api/v1/app/workload/monthly` | Workload Monthly |
| GET | `/api/v1/app/workload/week` | Workload Week |

### F13 clashes (1)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/workload/clashes` | Clash Alerts |

### F14 planner (6)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/study-blocks` | Study Blocks |
| POST | `/api/v1/app/study-blocks/generate` | Generate Plan |
| DELETE | `/api/v1/app/study-blocks/{block_id}` | Delete Block |
| PATCH | `/api/v1/app/study-blocks/{block_id}` | Move Block |
| POST | `/api/v1/app/study-blocks/{block_id}/accept` | Accept Block |
| POST | `/api/v1/study-plan/regenerate` | Regenerate Plan |

### F15 balancing (4)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/coordinator/deadline-distribution` | Deadline Distribution |
| GET | `/api/v1/app/deadline-swaps` | Deadline Swaps |
| POST | `/api/v1/app/deadline-swaps/{swap_id}/review` | Review Swap |
| GET | `/api/v1/app/instructor-workload` | Instructor Workload |

### F16 time tracking (3)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/advisees/{student_id}/time-tracking` | Advisee Time Tracking |
| GET | `/api/v1/app/timer-sessions` | Timer Sessions |
| POST | `/api/v1/app/timer-sessions` | Log Timer Session |

### F17 reminders (7)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/notification-templates` | Notification Templates |
| DELETE | `/api/v1/app/notification-templates/{kind}` | Reset Notification Template |
| PUT | `/api/v1/app/notification-templates/{kind}` | Update Notification Template |
| GET | `/api/v1/app/notifications` | Notifications |
| POST | `/api/v1/app/notifications/read-all` | Read All Notifications |
| DELETE | `/api/v1/app/notifications/{notification_id}` | Delete Notification |
| POST | `/api/v1/app/notifications/{notification_id}/read` | Read Notification |

### F18 escalations (2)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/alerts` | Alerts |
| POST | `/api/v1/alerts/{alert_id}/acknowledge` | Acknowledge Alert |

### F19 task boards (12)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/kanban/activity` | Kanban Activity |
| GET | `/api/v1/app/kanban/projects` | Kanban Projects |
| GET | `/api/v1/app/kanban/projects/{board_id}/chat` | Project Chat |
| PATCH | `/api/v1/app/kanban/projects/{board_id}/roles` | Update Project Roles |
| GET | `/api/v1/app/kanban/tasks` | Kanban Tasks |
| POST | `/api/v1/app/kanban/tasks` | Create Card |
| DELETE | `/api/v1/app/kanban/tasks/{card_id}` | Delete Card |
| PATCH | `/api/v1/app/kanban/tasks/{card_id}` | Update Card |
| POST | `/api/v1/app/kanban/tasks/{card_id}/move` | Move Card |
| GET | `/api/v1/app/project-groups` | Project Groups |
| POST | `/api/v1/app/project-groups/{assessment_id}/assign` | Assign Project Groups |
| POST | `/api/v1/app/project-groups/{assessment_id}/move` | Move Group Member |

### F20 announcements and discussions (13)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/announcements` | Announcements |
| POST | `/api/v1/app/announcements` | Create Announcement |
| GET | `/api/v1/app/conversations` | Conversations |
| POST | `/api/v1/app/conversations` | Start Conversation |
| GET | `/api/v1/app/conversations/{conversation_id}/messages` | Messages |
| POST | `/api/v1/app/conversations/{conversation_id}/messages` | Send Message |
| GET | `/api/v1/app/directory` | Directory |
| GET | `/api/v1/app/discussions` | Discussions |
| POST | `/api/v1/app/discussions` | Create Discussion |
| POST | `/api/v1/app/discussions/{thread_id}/accept-reply` | Accept Reply |
| POST | `/api/v1/app/discussions/{thread_id}/like` | Like Discussion |
| POST | `/api/v1/app/discussions/{thread_id}/reply` | Reply Discussion |
| POST | `/api/v1/app/discussions/{thread_id}/view` | View Discussion |

### F21 analytics (5)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/activity/recent` | Recent Activity |
| GET | `/api/v1/app/analytics/department` | Department Performance |
| GET | `/api/v1/app/analytics/monthly-activity` | Monthly Activity |
| GET | `/api/v1/app/analytics/study-hours` | Study Hours |
| GET | `/api/v1/app/analytics/submissions` | Submission Analytics |

### F22 early warning (2)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/analytics/risk-distribution` | Risk Distribution |
| GET | `/api/v1/app/students-at-risk` | Students At Risk |

### F23 reports (4)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/reports` | Reports |
| POST | `/api/v1/reports` | Request Report |
| GET | `/api/v1/reports/students` | Report Students |
| GET | `/api/v1/reports/{report_id}/download` | Download Report |

### F24 calendar sync (6)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/calendar-connections` | Calendar Connections |
| POST | `/api/v1/calendar-connections` | Calendar Connect |
| POST | `/api/v1/calendar-connections/{connection_id}/revoke` | Revoke Calendar |
| POST | `/api/v1/calendar-connections/{connection_id}/sync` | Sync Calendar |
| POST | `/api/v1/calendar-connections/{provider}/start` | Calendar Connect Start |
| GET | `/api/v1/calendar-providers` | Calendar Providers |

### F25 audit and configuration (7)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/admin/settings` | Settings |
| DELETE | `/api/v1/admin/settings/{key}` | Reset Setting |
| PUT | `/api/v1/admin/settings/{key}` | Update Setting |
| GET | `/api/v1/app/admin/overview` | Admin Overview |
| GET | `/api/v1/app/audit-logs` | Audit Logs |
| GET | `/api/v1/app/system-thresholds` | System Thresholds |
| POST | `/api/v1/app/system-thresholds/{threshold_id}` | Update Threshold |

### F26 role dashboards (1)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/parent/summary` | Parent Summary |

### F27 exam timetable (3)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/exams` | Exams |
| POST | `/api/v1/app/exams` | Schedule Exam |
| POST | `/api/v1/app/exams/publish` | Publish Exam Timetable |

### F28 support tickets (5)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/support/users` | Support User Lookup |
| GET | `/api/v1/app/tickets` | Tickets |
| POST | `/api/v1/app/tickets` | Create Ticket |
| POST | `/api/v1/app/tickets/{ticket_id}/reply` | Reply Ticket |
| POST | `/api/v1/app/tickets/{ticket_id}/status` | Set Ticket Status |

### F29 advising (2)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/advisees` | Advisees |
| POST | `/api/v1/app/advisees/{student_id}/interventions` | Add Intervention |

### F31 self sign-up (10)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/family-invites` | Family Invites |
| POST | `/api/v1/app/family-invites` | Create Family Invite |
| POST | `/api/v1/app/family-invites/{invite_id}/revoke` | Revoke Family Invite |
| GET | `/api/v1/app/registration-keys` | Registration Keys |
| POST | `/api/v1/app/registration-keys` | Create Registration Key |
| DELETE | `/api/v1/app/registration-keys/{key_id}` | Delete Registration Key |
| POST | `/api/v1/app/registration-keys/{key_id}/revoke` | Revoke Registration Key |
| POST | `/api/v1/auth/signup` | Signup |
| GET | `/api/v1/auth/signup/options` | Signup Options |
| POST | `/api/v1/auth/signup/sso` | Signup Sso |

### F32 machine learning (5)

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/v1/app/ml/models` | Ml Models |
| POST | `/api/v1/app/ml/retrain` | Retrain Models |
| GET | `/api/v1/app/ml/{role}` | Role Predictions |
| GET | `/api/v1/app/ml/{role}/chat` | Model Chat Info |
| POST | `/api/v1/app/ml/{role}/chat` | Ask Model |
