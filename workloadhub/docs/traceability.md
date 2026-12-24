# Requirements traceability matrix (V-model)

Every requirement in `srs.md` → responsible module → implementation status → test cases → result → acceptance.
Test IDs resolve to functions in `test-catalogue.md`; results are from the runs recorded in `evidence/`
(backend 233 passed, frontend unit 26 passed, Playwright E2E 18 passed, 2026-11-05). Rows marked *(2026-11-07)* were
re-verified on 2026-11-07: backend **261 passed, 0 failed** (the 2026-11-07 baseline before the changes was 249 passed,
6 failed), frontend vitest 14 passed, `tsc` 0 errors, ESLint 0 errors, `next build` success, `alembic check` clean,
contract inventory 143 methods / 0 missing. Playwright E2E was **not re-run** on 2026-11-07 (browsers not installed).

Status vocabulary: **Done** (implemented end-to-end) · **Done (Simulated)** (works end-to-end against a labelled
local stand-in; the real provider is not connected) · **In progress**. Acceptance is **Accepted** only when the
Definition of Done holds and all linked tests pass; it is never granted because an interface exists.

| Req ID | Requirement | Module(s) | Implementation | Test case IDs | Result | Acceptance |
|---|---|---|---|---|---|---|
| REQ-F01 | Auth: password, JWT + rotating refresh, 2FA, email verification, reset, sessions, lockout | identity, users | Done; SSO **Done (Simulated)** | AUTH-01…11, AUTH-TEST-001…004, SEC-TEST-RL, E2E-SEC-001…004 | Pass | Accepted (SSO: accepted as Simulated) |
| REQ-F02 | RBAC with scopes, resource checks, custom roles, TA narrowing | core/authz, core/permissions, users | Done | RBAC-01…14, RBAC-TEST-001…002, ASMT-TEST-002, E2E-SEC-002 | Pass | Accepted |
| REQ-F03 | Profile and notification preferences | users, notifications | Done | NOTIF-01, NOTIF-02 (opt-out), RBAC-07 (visibility), FE-UNIT (PreferencesForm via nav/components) | Pass | Accepted |
| REQ-F04 | Departments, terms, holidays, courses, sections, enrolment, staff assignments | courses, users; frontend Terms & holidays (create/edit/archive terms, add/remove holidays) *(2026-11-07)* | Done | RBAC-TEST-001…002, EXAM-TEST-002, ACAD-06 (CSV import), RBAC-10, CFG-TEST-002 | Pass | Accepted |
| REQ-F05 | Assessment creation, scheduled publication, clash warnings, confirmed reschedule | assessments, workload | Done | ACAD-05, RBAC-02, ASMT-TEST-001, E2E-TEST-001 | Pass | Accepted |
| REQ-F06 | Unified calendar + ICS export | workload, integrations; frontend workload/CalendarPage | Done | INT-02 (view filters, ICS escaping), E2E-ROLE-student1 | Pass | Accepted |
| REQ-F07 | Extension workflow incl. coordinator routing, counter-offer, conflicting decisions | extensions | Done | ACAD-02, ACAD-03, EXT-TEST-001, E2E-TEST-001 | Pass | Accepted |
| REQ-F08 | Late policy, cut-off, waivers | assessments | Done | ACAD-01, ACAD-02, ACAD-04 | Pass | Accepted |
| REQ-F09 | Milestones with dependencies | assessments | Done | ACAD-06 | Pass | Accepted |
| REQ-F10 | Effort estimation, effort logs, estimate history, ML suggestion | assessments, workload, ml | Done | WORK-TEST-001, ML-TEST-004 | Pass | Accepted |
| REQ-F11 | Personal workload dashboard | workload, dashboards | Done | WL-04, DASH-TEST-001…002, E2E-ROLE-student1 | Pass | Accepted |
| REQ-F12 | Weekly heatmap + cohort heatmaps with suppression | workload; frontend Heatmap | Done | WL-01, WL-02, WL-05, FE-UNIT components, E2E-ROLE-* (axe) | Pass | Accepted |
| REQ-F13 | Clash and overload detection | workload | Done | WL-03, ACAD-05 | Pass | Accepted |
| REQ-F14 | Smart study planner, recorded plans | planner | Done | WL-06, WL-07, PLAN-TEST-001 | Pass | Accepted |
| REQ-F15 | Cross-course balancing, deadline swaps | workload, analytics | Done | WL-09, RBAC-06 | Pass | Accepted |
| REQ-F16 | Time tracking | planner | Done | WL-08 | Pass | Accepted |
| REQ-F17 | Multi-channel reminders, async delivery, real-time push | notifications, jobs, core/realtime | Done; email/SMS **Done (Simulated)** | NOTIF-01…03, NOTIF-TEST-ASYNC, NOTIF-TEST-ASYNC-2, JOB-01, JOB-02 (real Celery worker), RT-TEST-001…002, SMOKE-ASYNC | Pass | Accepted (providers Simulated) |
| REQ-F18 | Escalation alerts | notifications | Done | NOTIF-04 | Pass | Accepted |
| REQ-F19 | Kanban | collaboration | Done | COL-01 | Pass | Accepted |
| REQ-F20 | Announcements and discussions | collaboration | Done | COL-01 (announcements, discussions) | Pass | Accepted |
| REQ-F21 | Submission and progress analytics | analytics | Done | ANA-01 | Pass | Accepted |
| REQ-F22 | At-risk early warning | analytics, ml, advising | Done. *(2026-11-07)* Fixed: department heads held `risk.read` and could read named risk lists; now aggregate-only (suppressed counts), named list/export refused | ANA-02 (risk list), ANA-02.2, ML-TEST-001, ML-TEST-003, ADV-TEST-001, RISK-SCOPE-TEST-001 | Pass | Accepted |
| REQ-F23 | PDF/Excel export, audited, schedulable | analytics | Done; scheduled email delivery **Simulated** | ANA-02 | Pass | Accepted |
| REQ-F24 | Calendar sync without duplicates | integrations | **Done (Simulated)** (Google/Microsoft not connected); ICS Done | INT-02 | Pass | Accepted as Simulated |
| REQ-F25 | Audit log and system configuration | audit, admin; frontend Admin → Configuration (thresholds, notification templates, all settings), Terms & holidays | Done *(2026-11-07)*: threshold edits from the UI are now audited (they weren't); every setting has a UI and a reset; notification templates editable per institution (validated placeholders, security templates locked, audited); terms/holidays editable in the UI | AUD-01, AUD-01.1, RBAC-11, EXAM-TEST-002, CFG-TEST-002…004, TPL-TEST-001…002, FE-UNIT-CFG-01 | Pass | Accepted |
| REQ-F26 | Ten role dashboards from live data | dashboards; frontend features/* | Done | DASH-TEST-001…003, E2E-ROLE-* (10) | Pass | Accepted |
| REQ-F27 | Exam timetable with clash-guarded publication | exams | Done | EXAM-TEST-001, PLAT registrar exam calendar | Pass | Accepted |
| REQ-F28 | Support tickets | support | Done | SUP-TEST-001, RBAC-09 | Pass | Accepted |
| REQ-F29 | Advising and interventions | advising | Done | ADV-TEST-001, RBAC-07 | Pass | Accepted |
| REQ-F30 | Global search | search | Done | SRCH-TEST-001, SEC-01 (safe search) | Pass | Accepted |
| REQ-F31 | Self sign-up (student with key / guardian with code / staff with key), email confirmation, non-enumerating, throttled, no escalation | identity, users (signup, registration keys, guardian invites) | Done. *(2026-11-07)* Student keys can now be issued from the Registration keys screen (it hid the student role although sign-up required a key); SIGNUP-TEST-001…005 updated to the key-based flow | SIGNUP-TEST-001…009, RBAC-14, E2E-SIGNUP-001…003 (E2E not re-run) | Pass (backend) | Accepted |
| REQ-ML01 | Risk classification, explained, advisory | ml, app/ml | Done (synthetic training data) | ML-TEST-001, 002, 003, 009 | Pass | Accepted for pipeline; **real-world accuracy not established** |
| REQ-ML02 | Effort prediction | ml | Done (synthetic) | ML-TEST-004, 009 | Pass | Same as above |
| REQ-ML03 | Workload forecasting | ml | Done (synthetic) | ML-TEST-005, 009 | Pass | Same as above |
| REQ-ML04 | Estimation analysis | ml | Done (synthetic) | ML-TEST-006, 009 | Pass | Same as above |
| REQ-ML05 | ML lifecycle: integrity, gates, activation, drift, fallback | ml, app/controllers/ml.py (registry) | Done | ML-TEST-002, 007, 008, SMOKE-ML | Pass | Accepted |
| REQ-ML06 | ML insight card for all 10 roles | ml, dashboards; frontend MLInsightCard | Done (synthetic training data) | ML-TEST-013, 014, 015, 017, 018, E2E-ROLE-* | Pass | Accepted for pipeline; real-world accuracy not established |
| REQ-ML07 | Personal models (student effort, instructor calibration), pooled, nightly + on-demand refit | ml | Done | ML-TEST-011, 012, 016 | Pass | Accepted (personalisation quality depends on real effort reports) |
| REQ-ML08 | Ticket triage model with rule fallback | ml, support | Done (synthetic) | ML-TEST-010 | Pass | Same as REQ-ML01 |
| REQ-ML09 | Dedicated model per role (models 6–10), each beating its rule baseline | ml; role cards in controllers; ML models page | Done (synthetic training data) | ML-TEST-018…024, E2E-ROLE-* | Pass | Accepted for pipeline; real-world accuracy not established |
| REQ-NF-SEC01 | Argon2id, weak-password refusal | core/security | Done | AUTH-01, AUTH-10 | Pass | Accepted |
| REQ-NF-SEC02 | Token lifetimes, rotation, cookies, CSRF, origin, CORS | identity, core/middleware | Done | AUTH-04…06, AUTH-11, SEC-01, E2E-SEC-003 | Pass | Accepted |
| REQ-NF-SEC03 | Throttling, lockout, rate limiting | identity, core/ratelimit | Done | AUTH-03, SEC-TEST-RL | Pass | Accepted |
| REQ-NF-SEC04 | Default deny, IDOR 404, scope in SQL | core/authz, all views | Done | RBAC-04, RBAC-12, RBAC-13, E2E-SEC-001…002 | Pass | Accepted |
| REQ-NF-SEC05 | Log/audit redaction, no enumeration | core/logging, audit | Done | AUTH-02, AUD-01, AUTH-TEST-001, SMOKE log scan | Pass | Accepted |
| REQ-NF-SEC06 | Headers, limits, uploads, injection safety | core/middleware, integrations | Done | SEC-01, INT-01 | Pass | Accepted |
| REQ-NF-SEC07 | Production config refusal | core/config | Done | CFG-TEST-001, SMOKE-STACK (production boot with real secrets) | Pass | Accepted |
| REQ-NF-ASYNC | Background workers, idempotent jobs | jobs, notifications | Done | JOB-01, JOB-02, NOTIF-TEST-ASYNC, SMOKE-ASYNC, SMOKE-ML | Pass | Accepted |
| REQ-NF-RT | Authenticated WebSocket push | notifications/views, core/realtime | Done | RT-TEST-001…002 | Pass | Accepted |
| REQ-NF-A11Y | axe clean, keyboard, contrast | frontend | Done (automated) | E2E-ROLE-* (axe serious/critical = 0), FE-UNIT | Pass | Accepted for automated checks; manual screen-reader pass **not done** |
| REQ-NF-RESP | No horizontal scroll at 390 px | frontend | Done | E2E-ROLE-* (390 px check) | Pass | Accepted |
| REQ-NF-DATA | Normalised schema, FKs, migrations, locks | all models, migrations | Done | MIG-01, MIG-TEST-001, EXT-TEST-001, ASMT-TEST-001 | Pass | Accepted |
| REQ-NF-OPS | Docker Compose + CI | repo root, .github | Compose config validated and its services run natively in production mode; **images not built here** (Docker Hub blocked in the build environment); CI job builds and boots them | SMOKE-STACK, CI `compose` job | Pass (native) | **Accepted conditionally**: first CI run must build and boot the images |
| REQ-NF-PERF | p95 < 1 s at 50 users / 2 vCPU | all | **In progress** (not re-measured in this build) | LOAD-01 (`ops/loadtest.py`) | Not run | Not accepted |
| REQ-NF-HONEST | Simulated and synthetic labels | all | Done | ML-TEST-001, AUTH-11 (SSO status), E2E screenshots | Pass | Accepted |

## Test-level coverage (right side of the V)

| V level | Verifies | Suites |
|---|---|---|
| Unit | Module design (level 4) | `test_academic_rules.py` policy table, `test_workload.py` levels/distribution/planner, `app/ml` metrics in ML-TEST-009, frontend `src/test/*.test.ts(x)` |
| Integration | System design (level 2–3) | All backend suites via FastAPI TestClient on real PostgreSQL + Redis; real Celery worker (JOB-02); WebSocket (RT-TEST-*) |
| System | SRS (level 1) | E2E-TEST-001 (API journey), Playwright `journey.spec.ts`, `roles.spec.ts`, `security.spec.ts`, production-mode stack smoke |
| Acceptance | Brief / user needs | Role walkthroughs (10 dashboards, Playwright + screenshots in `evidence/screenshots`), this matrix |

## Re-audit of F1–F25 (2026-11-07, corrected, then completed)

Classification: **Complete** (the actor can finish the workflow from the screens; persisted, validated,
authorized) · **Simulated** (works against a labelled stand-in). A first pass on 2026-11-07 marked several
features Complete from backend tests alone; a screen-by-screen check found missing screens in F1, F4–F6,
F8–F10, F14, F18 and F22, which were then built the same day. Per-feature model/controller/view links:
[feature-registry.md](feature-registry.md). Evidence: backend 273 passed; frontend vitest 15 passed, `tsc` and
ESLint clean, `next build` success; each new screen's route exercised against the running app. Playwright
was not re-run (browsers not installed).

| Req | State | What closed the gap (2026-11-07) | Tests |
|---|---|---|---|
| F1 | Complete; SSO **Simulated** | Sign-in lists SSO providers with their status; simulated SSO labelled, demo mode only; email verification by 6-digit code | AUTH-11, VERIFY-CODE-TEST-001…004 |
| F2, F3 | Complete | | RBAC-*, NOTIF-01/02 |
| F4 | Complete | *Course management* page: courses, sections, roster (email, CSV with preview), staff and TA grants; `GET /courses`; enrol/assign by email | SCREEN-TEST-001, 002, 006, CFG-TEST-002 |
| F5 | Complete | *Manage* dialog: edit with version check, publish now or scheduled, cancel with reason, clash warnings | ASMT-TEST-001, ACAD-05 |
| F6 | Complete | *Export .ics* on the calendar (students) | INT-02 |
| F7 | Complete | | ACAD-02/03, EXT-TEST-001 |
| F8 | Complete | Custom late-policy editor; *Waive late penalty* with reason in grading; queue shows waivers | ACAD-01/04, SCREEN-TEST-005 |
| F9 | Complete | Milestones dialog (dependencies, progress, cycle refusal) and student timeline | ACAD-06 |
| F10 | Complete | New `student_estimates` (history); student card with history beside instructor/timer/actual hours; staff aggregate with suppression | SCREEN-TEST-003 |
| F11–F13 | Complete | | WL-*, DASH-TEST-* |
| F14 | Complete | Block moves saved (they weren't); unscheduled work listed after generating; error handling | WL-06/07, PLAN-TEST-001 |
| F15, F16 | Complete | | WL-08/09, RBAC-06 |
| F17 | Complete; email **Simulated** until SMTP is set, SMS **Simulated** | Real-provider emails now carry their text (were empty) | NOTIF-*, VERIFY-CODE-TEST-004 |
| F18 | Complete | Escalation alert list with reasons, names and audited *Acknowledge* | NOTIF-04, SCREEN-TEST-004 |
| F19–F21 | Complete | | COL-01, ANA-01 |
| F22 | Complete | Model/Rules tag with reasons in at-risk tables; department heads aggregate-only | ANA-02, RISK-SCOPE-TEST-001 |
| F23 | Complete; scheduled email **Simulated** until SMTP is set | | ANA-02 |
| F24 | ICS Complete; Google/Microsoft **Simulated** | | INT-02 |
| F25 | Complete | | CFG-TEST-002…004, TPL-TEST-* |

## Actor coverage against the team feature table (2026-11-07)

The 23-feature team table names actors per feature. A code check found actors who could not do their part;
each gap below was closed in the backend (capability, controller, route) and the frontend (screen), and is
covered by `backend/tests/test_actor_coverage.py`. Evidence: backend **282 passed** (273 + 9 new), ruff clean;
frontend `tsc` 0 errors, ESLint 0 errors, vitest 15 passed, `next build` success; contract inventory 182
client methods / 0 missing; `alembic check` clean (no schema change). Playwright E2E was not re-run.

| Req | Actor gap (before) | Closed by | Tests |
|---|---|---|---|
| F6 | Parent/Guardian had no calendar | `calendar.access` includes `guardian.read_linked`; `guardian_calendar_events()` adds the linked student's deadlines when the link shares `deadlines` | ACTOR-TEST-001 |
| F7 | Academic Advisor and Help Desk had no part in the workflow | New `extension.review`: `POST /extensions/{id}/advise` and `/app/extensions/{id}/advise` record a review (event + audit + notification to deciders); advisors for advisees, Help Desk for disputed requests; `/app/support/disputes`. Deciding still needs `extension.approve` | ACTOR-TEST-002, 003 |
| F8 | Course Coordinator could not configure late policies or waive | New `latepolicy.manage` + `penalty.waive` for coordinators; `PUT /assessments/{id}/late-policy` (audited before/after); `/app/assessments/{id}/late-submissions`; Manage dialog shows Late policy + waivers | ACTOR-TEST-004 |
| F16 | Academic Advisor could not see time logs vs estimates | New `timelog.read_assigned`; `/app/advisees/{id}/time-tracking` (student must allow "detail"; audited); *Time vs estimate* on Advisees | ACTOR-TEST-005 |
| F17 | Registrar and Help Desk never received reminders | `send_staff_reminders()` (run with `lms.send_reminders`): exam sittings in a published timetable for registrars; tickets nearing their target time for the Help Desk | ACTOR-TEST-006 |
| F18 | TA and Parent/Guardian never received escalations | Repeated-missed escalations add the section's TAs and linked guardians who opted in and may see `submission_status` (`notify_ta`, `notify_guardian` rules) | ACTOR-TEST-007 |
| F19 | TA could view but not manage boards | `board.manage` for TAs | ACTOR-TEST-008 |
| F20 | TA and System Admin could not publish announcements | `announcement.manage` for TAs and admins (+ `discussion.moderate` for admins) | ACTOR-TEST-008 |
| F21 | TA had no analytics | `analytics.read` for TAs (section scope) | ACTOR-TEST-008 |
| F23 | Academic Advisor and Parent/Guardian could not export | New `report.export_student` and report kind `student_progress` (one advisee with "detail" / one linked student; guardians never get study logs); `GET /reports/students`; Reports page in the navigation | ACTOR-TEST-009 |

Existing databases pick up the new role capabilities after `python -m app.seed roles` (idempotent).
