# Feature registry (F01–F32)

Each feature has a `FEATURE nn` section in `models/models.py`, `controllers/controllers.py`,
`views/schemas.py` and `views/views.py` (where it has tables, logic, schemas or routes), and its routes carry
the OpenAPI tag shown. Shared steps are in `controllers/controller_helpers.py` under the same numbers.
Route counts are operations in `docs/openapi.json`. Tests are in `backend/tests/`.

| ID | Feature | Tag (routes) | Main users | Tests |
| --- | --- | --- | --- | --- |
| F01 | User authentication: passkeys (WebAuthn), password, refresh rotation, sessions, TOTP, recovery codes, email codes, email verification, password reset, Google/Apple sign-in, demo sign-in | F01 authentication (30) | everyone | `test_auth.py`: login, throttling, refresh reuse, CSRF, origin, MFA, reset, SSO, sessions, 4 passkey tests with a software authenticator |
| F02 | Role-based access control: users, status, role permissions and overrides, administrators | F02 access control (8) | admins | `test_auth.py`: user manage, permission switch, escalation guard, last super admin |
| F03 | Profile and notification preferences | F03 profile (4) | everyone | `test_profile_update`, `test_preferences_round_trip_and_validation` |
| F04 | Courses, sections, terms, holidays, rosters, CSV import, staff, catalog, modules | F04 courses (26) | staff, students | 10 tests in `test_features.py` (course cards to semester) |
| F05 | Assessments and deadlines: create, publish with clash warnings, reschedule, cancel | F05 assessments (8) | instructors | 7 tests (`test_create_and_publish_notifies_students` ...) |
| F06 | Unified deadline calendar and ICS export | F06 calendar (2) | students, guardians | `test_calendar_and_ics`, `test_guardian_sees_shared_deadlines_only` |
| F07 | Extension requests: review, counter-offer, coordinator approval, advisor input | F07 extensions (7) | students, staff | 6 tests |
| F08 | Submissions, files, grading, late policies and waivers | F08 submissions (9) | students, instructors, TAs | 4 tests |
| F09 | Project milestones with dependencies | F09 milestones (3) | instructors, students | `test_milestones_with_dependencies` |
| F10 | Effort estimation (own estimates, suppressed class summary) | F10 estimation (3) | students, instructors | `test_student_estimates_and_suppressed_summary` |
| F11 | Personal workload dashboard | F11 workload (1) | students | `test_workload_by_course` |
| F12 | Weekly and monthly heatmaps, coordinator calendar | F12 heatmap (6) | students, coordinators | `test_workload_cells_week_and_month`, `test_coordinator_views` |
| F13 | Clash and overload detection, daily term clash pass | F13 clashes (1) | students, staff | `test_student_clash_alerts`, `test_term_clash_pass_feeds_staff_alerts` |
| F14 | Smart study planner (quiet hours, logged time) | F14 planner (6) | students | 2 tests |
| F15 | Cross-course balancing: instructor workload, deadline swaps, distribution | F15 balancing (4) | instructors, coordinators | `test_instructor_workload_and_swap_review` |
| F16 | Time tracking per task | F16 time tracking (3) | students, advisors | `test_timer_sessions_and_advisor_view` |
| F17 | Reminders, notifications, email deliveries, templates, digests | F17 reminders (7) | everyone | 3 tests |
| F18 | Escalation alerts after repeated misses | F18 escalations (2) | advisors, staff | `test_repeated_misses_escalate` |
| F19 | Group project task boards, groups, chat | F19 task boards (12) | students, instructors | `test_groups_boards_cards_and_chat` |
| F20 | Announcements, discussions (mentions, accepted answers), direct messages | F20 announcements and discussions (13) | everyone | 3 tests |
| F21 | Submission and progress analytics (small groups suppressed) | F21 analytics (5) | staff, students | 2 tests |
| F22 | At-risk early warning and weekly advisor review | F22 early warning (2) | advisors, staff | `test_at_risk_list_and_distribution` |
| F23 | Report exports (XLSX/PDF) built in the background | F23 reports (4) | staff, advisors | 2 tests |
| F24 | Calendar sync (simulated and Google) | F24 calendar sync (6) | everyone | `test_simulated_calendar_sync` |
| F25 | Audit log, settings, thresholds, retention, admin overview | F25 audit and configuration (7) | admins | `test_settings_thresholds_and_audit` |
| F26 | Role dashboards (guardian summary) | F26 role dashboards (1) | guardians | `test_parent_summary_respects_permitted_fields` |
| F27 | Exam timetable with clash checks | F27 exam timetable (3) | registrar | `test_exam_scheduling_clash_and_publish` |
| F28 | Support tickets | F28 support tickets (5) | everyone, support | `test_ticket_lifecycle` |
| F29 | Advising and interventions | F29 advising (2) | advisors | `test_advisees_and_interventions` |
| F30 | Global search | none (uses F04/F05 routes) | everyone | Built in the frontend (`components/layout/global-search.tsx`): it searches the courses, assignments and menu items it already loads, so it needs no backend route. Covered by the F04/F05 tests |
| F31 | Self sign-up: signup keys, staff registration keys, guardian invites | F31 self sign-up (10) | new users, admins | 7 tests in `test_auth.py` |
| F32 | Machine learning: 10 role prediction cards, retraining, model chat with role-specific suggested questions | F32 machine learning (5) | every role | 5 tests + 1 worker test |

Also tagged: `ops` (`/health`, `/ready`, `/metrics`). Cross-cutting tests in `test_api.py` cover the
frontend contract, error envelope, request IDs, security headers, body limit, rate limit and injection.

## Additional features (beyond the original F01–F25 list)

F26–F29, F31 and F32 were added to the product after the first 25 and are kept with their IDs. The rebuild
added no new user-facing features; afterwards (2026-11-15) came passkey sign-in and management (F01),
role-specific chat suggestions for all 11 roles (F32), and the split-screen sign-in design with an app-wide theme.
The rebuild did change how the system runs:

- one `python -m app.worker` process with a PostgreSQL job ledger, replacing Celery, Beat and Redis;
- in-memory rate limits per API process, replacing Redis rate limits;
- the frontend contract test and inventory, so a missing route fails the build.

## Removed in the rebuild

| What | Why |
| --- | --- |
| WebSocket `/api/v1/ws` | The frontend never opens it; notifications are fetched over REST |
| Microsoft Entra and SAML sign-in rows | Never implemented beyond "not configured" placeholders |
| Nightly ML risk scoring, personal models, 5 unused models | No frontend screen reads them; the 10 card models remain |
| Celery, Beat, Redis | Replaced by the worker and the `job_runs` ledger |
