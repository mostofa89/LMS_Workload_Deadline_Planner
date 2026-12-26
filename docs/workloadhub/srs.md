# Software Requirements Specification: LMS Workload & Deadline Planner

Version 2.1 · 2026-11-05 · V-model level 1 (requirements). Each requirement has an ID that the traceability
matrix (`traceability.md`) links to its module, test cases, result and acceptance status.

## 1. Introduction

### 1.1 Purpose
A full-stack academic workload and deadline platform. Unlike a conventional LMS, it turns deadlines into hours,
shows where those hours pile up, and gives each of ten roles the view and actions it needs: students plan their
weeks, instructors avoid scheduling into overloaded weeks, coordinators and department heads balance load
across courses, advisors see who may need a conversation (and why), and administrators run the system.

### 1.2 Objectives (from the brief)
O1 prevent deadline conflicts · O2 calculate and monitor workload · O3 personalised study schedules ·
O4 workload analytics · O5 identify students at academic risk · O6 instructor coordination · O7 automated
reminders · O8 extensions and late policies · O9 ML effort prediction · O10 role dashboards · O11 secure,
traceable records · O12 professional UX.

### 1.3 Definitions
*Assessment*: assignment, quiz, exam, lab, project or presentation with a due date, weight and effort estimate.
*Effective due date*: the due date for one student after any approved extension. *Workload*: estimated hours
spread over the days before each effective due date. *Level*: Light / Moderate / Heavy / Overloaded relative to
the student's available hours. *Clash*: two major assessments for the same cohort within the configured window
or on the same local day. *Simulated*: an integration that runs end-to-end against a local stand-in and is
labelled "Simulated" in the UI and API.

### 1.4 References
`LMSFULLSTACK.md` (master prompt), `Document1.docx` (original feature brief), `assumptions.md`, `threat-model.md`.

## 2. Overall description

### 2.1 Users and roles

| Role | Primary goals | Scope of data |
|---|---|---|
| Student | Know what's due, plan time, submit, request extensions | Own records |
| Instructor | Create/publish assessments without overloading students, grade, decide extensions | Assigned sections |
| Teaching Assistant | Grade and support within granted rights | Assigned sections ∩ granted capabilities |
| Course Coordinator | Balance load across a program, approve long extensions and deadline swaps | Program |
| Department Head | Department-level load and outcomes, no individual student data | Department aggregates |
| Academic Advisor | Early warning for assigned advisees, record interventions | Assigned students; detail only if the student allows |
| Parent/Guardian | Read-only view the student consented to | Verified, consented link; field-limited |
| Registrar / Exam Controller | Terms, holidays, exam timetable, clash-free publication | Institution |
| System Administrator | Users, roles, configuration, audit, ML model lifecycle | Institution (no grading/extension decisions) |
| Support / Helpdesk | Tickets, user lookup, redacted views | Institution, read-only on academic records |

### 2.2 Operating environment
Browser SPA (latest Chrome, Firefox, Safari, Edge; 390 px phones to desktop). Server: Linux containers via
Docker Compose: PostgreSQL 16, Redis 7, FastAPI API, Celery workers (default and `ml` queues), Celery Beat,
Nginx.

### 2.3 Constraints
MVC per backend module (`models.py`, `views.py`, `controllers.py`, `schemas.py`); the stack named in the brief;
no secrets in source control; no passwords, OTPs, tokens or full Authorization headers in logs; ML is advisory
only and never makes consequential decisions automatically; integrations without real credentials are
labelled Simulated; no claims of regulatory compliance or production ML accuracy.

## 3. Functional requirements

Priority: **M** must, **S** should. All 25 features of the original brief are kept (none merged or removed).

### A. Accounts and access
| ID | Requirement | P |
|---|---|---|
| REQ-F01 | Sign-in with email + password (Argon2id), short-lived JWT access token (15 min) and rotating refresh token in an HttpOnly cookie with reuse detection; SSO (Google, Microsoft, SAML) behind an adapter; optional TOTP 2FA (mandatory for configurable roles), email OTP, recovery codes; email verification for new accounts; password reset; session list and sign-out everywhere; lockout and rate limiting. | M |
| REQ-F02 | RBAC: 10 built-in roles, 45 capabilities, each grant evaluated with a data scope (institution / department / program / section / self); resource-level checks; custom roles without privilege escalation; TA narrowing. | M |
| REQ-F03 | Profile and notification preferences: channels, quiet hours, study window and days, digest, per-event opt-out, advisor visibility, time zone. | M |

### B. Course and deadline management
| ID | Requirement | P |
|---|---|---|
| REQ-F04 | Departments, programs, cohorts, terms, holidays, courses, sections, enrolments (incl. CSV import), instructor and TA assignments. | M |
| REQ-F05 | Create assignments, quizzes, exams, labs, projects, presentations with weight, effort estimate, release/due dates; scheduled publication; pre-publish clash/overload warnings with alternative dates; confirmed rescheduling with notifications. | M |
| REQ-F06 | Unified deadline calendar (month, week, agenda), filters, iCalendar export. | M |
| REQ-F07 | Extension request and approval: reasons, attachments, instructor decision, coordinator routing above a threshold, counter-offers, withdrawal, history; conflicting decisions refused. | M |
| REQ-F08 | Late submission policy: no late / grace only / per-day penalty with cap and hard cut-off; waivers with reason and authority. | M |
| REQ-F09 | Project milestones with dependencies and cycle detection. | M |

### C. Workload planning
| ID | Requirement | P |
|---|---|---|
| REQ-F10 | Task effort estimation by instructors, student effort reports (one per student per assessment), estimate history; ML suggestion shown beside the instructor estimate. | M |
| REQ-F11 | Personal workload dashboard: due soon, overdue, hours this week vs available, level, course split. | M |
| REQ-F12 | Weekly workload heatmap (keyboard accessible, table alternative, mobile week strip); cohort heatmaps with small-group suppression. | M |
| REQ-F13 | Deadline clash and overload detection (configurable window, institution time zone, nightly term pass). | M |
| REQ-F14 | Smart study planner: backward scheduling before buffer, respecting classes, quiet hours, study days and window; reports unscheduled hours; accept/move/delete blocks; each run recorded as a study plan. | M |
| REQ-F15 | Cross-course workload balancing: coordinator view, deadline-swap requests decided by authorised staff. | M |
| REQ-F16 | Time tracking: start/pause/resume/stop timer, one active timer, manual entries. | M |

### D. Notifications
| ID | Requirement | P |
|---|---|---|
| REQ-F17 | Multi-channel reminders (in-app, email, SMS) at 7d/3d/24h/2h, extension-aware, quiet hours and digests, retries with backoff, delivery status; delivered asynchronously by workers; real-time in-app push over WebSocket. | M |
| REQ-F18 | Escalation alerts for missed and repeatedly missed work, rule-based with reasons, visible only to permitted recipients. | M |

### E. Collaboration
| ID | Requirement | P |
|---|---|---|
| REQ-F19 | Group project Kanban (drag and a non-drag "Move to"), card activity, cards feeding workload. | M |
| REQ-F20 | Announcements (scoped, pinned, scheduled) and discussion threads (mentions, accepted answers, moderation). | M |

### F. Analytics and reporting
| ID | Requirement | P |
|---|---|---|
| REQ-F21 | Submission and progress analytics with numerator, denominator and cohort; trends; prior-period change; suppression of small groups. | M |
| REQ-F22 | At-risk early warning with reasons (rule-based, and ML when an active model exists), advisor review. | M |
| REQ-F23 | PDF and Excel export from the same metric functions as the screens; audited; schedulable. | M |

### G. Integration and platform
| ID | Requirement | P |
|---|---|---|
| REQ-F24 | Calendar synchronisation (Google, Microsoft) without duplicates, plus ICS export. | M |
| REQ-F25 | Audit log of security, academic, configuration and export events (redacted); system configuration with before/after audit. | M |

### H. Additions from the full-stack brief
| ID | Requirement | P |
|---|---|---|
| REQ-F26 | Ten role-specific dashboards (brief §9.3–9.12) computed from live data, with skeletons, empty states and no hard-coded numbers. | M |
| REQ-F27 | Exam timetable: schedule sessions, detect overlap/same-day clashes, guarded publication with student notification. | M |
| REQ-F28 | Support tickets: requester isolation, internal notes, status notifications, open-ticket cap, optimistic versioning. | M |
| REQ-F29 | Advising: advisee list with risk, student detail honouring the student's visibility choice, intervention records. | M |
| REQ-F30 | Global search across courses, assessments and users within the caller's scope. | S |
| REQ-F31 | Self sign-up: students (with an administrator-issued student signup key, institution open for sign-up, optional email-domain allow-list), parents/guardians (with a single-use, expiring code issued by the student, which links them to that student only) and staff (with a single-use or limited-use, expiring registration key issued by an administrator, which fixes role and scope). Every account confirms its email before first sign-in; responses never reveal whether an email already has an account; codes and keys are throttled against guessing; issuing keys can't grant administrator access the issuer doesn't hold. | M |
| REQ-ML01 | Academic risk classification (low/medium/high) with explanations; advisory only. | M |
| REQ-ML02 | Assignment effort prediction shown to instructors beside their estimate. | M |
| REQ-ML03 | Workload forecasting: weekly hours and overload probability per student. | M |
| REQ-ML04 | Effort estimation analysis: systematic under/over-estimation by assessment kind, with suppression. | M |
| REQ-ML05 | ML lifecycle: versioned artifacts with SHA-256 integrity, validation gates, human activation with synthetic-data acknowledgement, retirement, prediction records, drift monitoring, rule-based fallback. | M |
| REQ-ML06 | An ML insight card on every role's dashboard (all 10 roles), built from the role's own data scope, labelled with its source (model, personal model or rules) and advisory only; guardians never see risk; aggregate cards suppress small groups. | M |
| REQ-ML07 | Personal models: each student gets an effort model fitted to their own reported hours, and each instructor an estimate-calibration model, partially pooled towards the population so sparse history never gives extreme answers; refitted nightly and on demand (rate-limited). | M |
| REQ-ML08 | Support-ticket triage model (category and priority from the ticket text) suggesting corrections to helpdesk; rule-based when no validated model is active. | S |
| REQ-ML09 | A dedicated, separately trained and validated model for every role: grading time (TA), extension demand (coordinator), week pressure from guardian-visible fields only (guardian), exam-slot conflict (registrar), unusual sign-in activity (administrator), alongside models 1–5 and personal models; each must beat a documented rule baseline to be activated. | M |

## 4. Non-functional requirements

| ID | Requirement |
|---|---|
| REQ-NF-SEC01 | Passwords hashed with Argon2id; breached/common and email-derived passwords refused. |
| REQ-NF-SEC02 | Access tokens 15 min; refresh 7 days, rotated, reuse revokes the session family; refresh cookie HttpOnly, Secure, SameSite, path-scoped; CSRF header for cookie refresh; strict Origin check on state-changing requests; CORS allow-list. |
| REQ-NF-SEC03 | Failure-based throttling (progressive delay, lockout) and request-volume rate limiting (per token, per IP, per email address for email-sending endpoints). |
| REQ-NF-SEC04 | Default-deny authorization on every route; IDOR returns 404; scope applied inside SQL for lists and aggregates. |
| REQ-NF-SEC05 | No secrets, passwords, OTPs, tokens or full Authorization headers in logs or audit metadata; generic auth errors (no account enumeration). |
| REQ-NF-SEC06 | Security headers (CSP, HSTS in production, frame denial, nosniff, referrer policy); request size limit; upload type/size validation; injection-safe search and sort. |
| REQ-NF-SEC07 | Production refuses to start with weak or placeholder secrets, insecure cookies or wildcard origins. |
| REQ-NF-ASYNC | Notifications, reminders, exports, ML training and scoring run in background workers; periodic jobs are idempotent. |
| REQ-NF-RT | In-app notifications pushed in real time over an authenticated, origin-checked WebSocket. |
| REQ-NF-A11Y | WCAG 2.2 AA automated checks (axe) pass on every role dashboard; keyboard operable; text contrast ≥ 4.5:1. |
| REQ-NF-RESP | No horizontal page scroll at 390 px; layouts adapt from phone to desktop. |
| REQ-NF-DATA | PostgreSQL with UUID keys, foreign keys, indexes, UTC timestamps, Alembic migrations (upgrade and downgrade), transactions and row locks for conflicting decisions. |
| REQ-NF-OPS | Docker Compose runs the whole application; CI runs lint, types, security scans, unit, integration, migration and E2E tests. |
| REQ-NF-PERF | p95 below 1 s for dashboard reads at 50 concurrent users on 2 vCPU (see Assumption A-19). |
| REQ-NF-HONEST | Simulated integrations and synthetic ML data are labelled in UI, API and docs. |

## 5. External interfaces
REST JSON API under `/api/v1` (OpenAPI 3.1: `openapi.json`, summary in `api.md`); WebSocket `/api/v1/ws`;
email/SMS, SSO and calendar provider adapters; iCalendar export; CSV import; PDF and XLSX export.

## 6. Acceptance
A requirement is **Accepted** only when its Definition of Done holds (backend, persistence, validation,
authorization, frontend interaction, passing tests, docs) and its test cases pass. Interfaces alone never count.
