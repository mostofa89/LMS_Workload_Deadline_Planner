# Sprint reports (Sprints 0–14)

**How to read this.** The brief asks for two-week Scrum sprints. This codebase was built in an AI-assisted,
compressed process, so the sprints below are **iterations of scope**, not calendar fortnights with a team;
there were no stand-ups or story-point velocity measurements to report, and none are invented here. Each
iteration followed the brief's workflow: backlog → plan → task breakdown → implement → review → unit and
integration tests → review against acceptance criteria → retrospective → docs. "Review" outcomes are the
test results recorded in `../evidence/`; defects are in `bug-log.md`; stories in `product-backlog.md`.

## Definition of Done (applies to every story)

Backend implementation exists · database persistence works · API validation works · authorization works ·
frontend interaction works · unit tests pass · integration tests pass where applicable · documentation updated ·
no critical bugs open.

---

### Sprint 0: Planning and architecture
**Goal:** approved architecture and backlog. **Scope:** requirement analysis of `Document1.docx` and
`LMSFULLSTACK.md` (25 features, 10 roles, 30 table groups, 4 ML models); SRS; UML; MVC design; ER model;
API plan; V-model test plan; design system (navy/slate/teal tokens); repository layout.
**V-model artefacts:** `srs.md`, `architecture.md`, `mvc-architecture.md`, `uml.md`, `database.md`,
`testing.md`, `design-tokens.json`, ADRs 0001–0009, `assumptions.md`.
**Review:** every brief requirement has an SRS ID and a planned test ID (`traceability.md`).
**Retrospective:** *Keep* writing requirement IDs before code. *Improve* record assumptions as soon as the
brief is ambiguous (21 recorded).

### Sprint 1: Project foundation
**Goal:** running skeleton. **Scope:** FastAPI app factory, settings with production refusal, SQLAlchemy 2
session, Alembic, Docker Compose, React + Vite + Tailwind shell, shared layouts, module scaffolding
(`models/views/controllers/schemas`). **Stories:** US-67 (part).
**Tests added:** health/readiness, OpenAPI contract, migration up/down. **Review:** app boots; CI green.
**Bugs:** BUG-08 (restructure rewrote a string literal; caught by AST comparison).
**Retrospective:** *Keep* the AST diff for mechanical refactors. *Improve* never let auto-fixers remove
"unused" imports that register models.

### Sprint 2: Authentication and RBAC
**Goal:** secure multi-role sign-in. **Stories:** US-01…07. **Scope:** Argon2id, JWT access + rotating
refresh, CSRF and Origin checks, TOTP/email OTP/recovery codes, email verification links, throttling and
lockout, 10 roles × 45 capabilities × 5 scopes, protected routes, user management, SSO adapter (Simulated).
**Tests added:** AUTH-01…11, AUTH-TEST-001…004, RBAC-01…13, RBAC-TEST-001/002.
**Review:** all pass; anonymous sweep confirms default deny on every operation. **Bugs:** BUG-01, BUG-02.
**Retrospective:** *Keep* testing authorization in SQL, not just in views. *Improve* add a scope test for
every new aggregate endpoint.

### Sprint 3: Academic management
**Goal:** working academic structure. **Stories:** US-10, US-11. **Scope:** departments, programs, cohorts,
terms, holidays, courses, sections, enrolments (CSV import), instructor and TA assignment tables kept in step
with section-scoped grants. **Tests added:** RBAC-TEST-001, EXAM-TEST-002, ACAD-06 (import).
**Review:** pass. **Retrospective:** *Keep* one source of truth (grants) with synced assignment tables.

### Sprint 4: Assessment and submission
**Goal:** assessment lifecycle. **Stories:** US-12…16. **Scope:** six assessment kinds, scheduled
publication, clash/overload warnings with alternatives, submissions (unique), grades table with versioned
regrades and feedback, late policies and waivers, milestones with cycle detection, optimistic locking.
**Tests added:** ACAD-01…06, ASMT-TEST-001/002. **Bugs:** BUG-03. **Review:** pass.
**Retrospective:** *Improve* keep the late-policy rules pure so the boundary table stays a unit test.

### Sprint 5: Workload engine
**Goal:** functional workload engine. **Stories:** US-20…22, US-25. **Scope:** DST-exact effort distribution,
levels, student and cohort heatmaps (suppression), clash detection + nightly pass, unified calendar + ICS,
workload estimates history, effort logs, deadline swaps.
**Tests added:** WL-01…05, WL-09, WORK-TEST-001, INT-02. **Bugs:** BUG-05. **Review:** pass.
**Retrospective:** *Keep* computing day boundaries in the user's zone with UTC arithmetic.

### Sprint 6: Smart planner
**Goal:** functional student planner. **Stories:** US-08 (study prefs), US-23, US-24. **Scope:** backward
scheduler, study plans recorded per run (previous superseded), accept/move/delete blocks, regenerate keeps
accepted and moved blocks, timer with one active per student, manual entries.
**Tests added:** WL-06…08, PLAN-TEST-001. **Review:** pass.
**Retrospective:** *Improve* report unscheduled hours explicitly instead of silently dropping work.

### Sprint 7: Extensions and notifications
**Goal:** notification and extension system. **Stories:** US-30…34. **Scope:** extension state machine with
coordinator routing, counter-offers, row locks; reminders (7d/3d/24h/2h, extension-aware), quiet hours,
digests, retries, escalations; Redis + Celery + Beat; email/SMS adapters (Simulated).
**Tests added:** ACAD-02/03, EXT-TEST-001, NOTIF-01…04, JOB-01, JOB-02 (real worker), NOTIF-TEST-ASYNC(-2).
**Bugs:** BUG-04, BUG-21. **Review:** pass; smoke confirms worker delivery within seconds.
**Retrospective:** *Keep* the idempotency ledger. *Improve* wake the worker after commit rather than relying
on the minute sweep.

### Sprint 8: Machine learning
**Goal:** evaluated ML subsystem. **Stories:** US-40…44. **Scope:** labelled synthetic datasets, feature
engineering with documented meanings, pipelines (impute/scale/one-hot), grid search, held-out evaluation,
gates, registry with SHA-256, explanations, drift (PSI), rule fallback, ML API and admin UI, `ml` queue.
**Tests added:** ML-TEST-001…009. **Bugs:** BUG-11, BUG-12.
**Review:** 4/4 gates pass on synthetic data (`ml-offline-evaluation.txt`); labelled as non-evidence of
real accuracy. **Retrospective:** *Keep* the synthetic acknowledgement on activation.

### Sprint 9: Collaboration
**Goal:** collaborative environment. **Stories:** US-50…52. **Scope:** Kanban with non-drag alternative,
announcements, discussions, WebSocket push (origin check, first-message auth, periodic re-validation, publish
after commit). **Tests added:** COL-01, RT-TEST-001/002. **Bugs:** BUG-14. **Review:** pass.
**Retrospective:** *Improve* test socket disconnects early, not only happy paths.

### Sprint 10: Role dashboards
**Goal:** ten operational role interfaces. **Stories:** US-60, US-64…66. **Scope:** dashboards for the ten
roles (§9.3–9.12) from live data with small-cohort suppression; support tickets; advising interventions;
global search; header (search, term, notifications, help, profile); role-aware sidebar.
**Tests added:** DASH-TEST-001…003, SUP-TEST-001, ADV-TEST-001, SRCH-TEST-001, E2E-ROLE-* (axe + 390 px),
FE-UNIT. **Bugs:** BUG-09, 10, 13, 15–20. **Review:** all 10 dashboards pass axe (serious/critical = 0) and
the phone-width check. **Retrospective:** *Keep* automated a11y in E2E. *Improve* add `min-w-0` to grid
children by default.

### Sprint 11: Analytics and reporting
**Goal:** reporting and administration. **Stories:** US-17, US-26, US-61…63. **Scope:** submission/progress
analytics with formulas, risk analytics, PDF/Excel exports (audited, schedulable), audit log, calendar sync
(Simulated), exam timetable. **Tests added:** ANA-01/02, AUD-01, EXAM-TEST-001, INT-02. **Bugs:** BUG-25.
**Review:** exports match on-screen values. **Retrospective:** *Keep* one metric layer for screens and exports.

### Sprint 12: Final verification and deployment
**Goal:** fully tested application. **Scope:** V-model validation (traceability with results), integration and
E2E suites, the brief's journey (E2E-TEST-001 + Playwright), security testing (bandit, pip-audit, npm audit,
rate limiting, production config refusal, header spoofing review), Compose update (workers, Beat, migrate,
hardening), CI (E2E and compose jobs), documentation set.
**Tests added:** SEC-TEST-RL, CFG-TEST-001, E2E-JOURNEY-001, E2E-SEC-001…004, SMOKE-*.
**Bugs:** BUG-06, 07, 22, 23, 24.
**Review:** backend 200 passed, frontend 22 passed, Playwright 15 passed, smoke pass, scans clean.
**Not achieved:** load test not re-run (US-68 In progress); Docker images not built in the build environment
(Docker Hub blocked); CI job builds them.
**Retrospective:** *Keep* recording evidence files from real runs. *Improve* run the load test and the CI
compose job before release; add manual screen-reader and UAT sessions.

### Sprint 13: Single-file MVC, self sign-up, ML for every user
**Goal:** the project owner's change request: one file per MVC layer, sign-up options, ML for every user.
**Stories:** US-70…73, US-80…84, US-90. **Scope:** merged the backend into `models.py` / `views.py` /
`controllers.py` / `schemas.py` (+ single-file support modules) and the frontend likewise (ADR-0011); sign-up
for students, guardians (student codes) and staff (registration keys), bootstrap CLI, sign-up settings;
migrations 0004 (keys, invites) and 0005 (personal models); per-role ML insight cards for all 10 roles,
personal models (students, instructors), Model 5 ticket triage, plain-language risk reasons.
**Tests added:** SIGNUP-TEST-001…009, ML-TEST-010…017, RBAC-14, E2E-SIGNUP-001…003.
**Bugs:** BUG-26 (S1 privilege escalation, fixed), BUG-27, BUG-28.
**Review:** backend 218 passed, frontend 26, Playwright 18; OpenAPI diff shows no operation removed and 15
added; production-mode stack smoke passes; scans clean.
**Retrospective:** *Keep* diffing the API surface after large refactors. *Improve* review every new "who can
grant what" path against the governance capabilities before merging.

### Sprint 14: A dedicated ML model for every role
**Goal:** every one of the ten roles has its own trained and validated model (the TA, coordinator, guardian,
registrar and administrator cards previously shared the workload forecast or showed monitoring only).
**Stories:** US-100…104. **Scope:** models 6–10 (grading time, extension demand, guardian-safe week pressure,
exam-slot conflict, unsupervised sign-in anomaly) with synthetic generators, trainers, gates that require
beating a rule baseline, DB feature extraction, batched scoring with rule fallback, deduplicated prediction
recording for drift, five new role cards, ML page labels, demo data, migration 0006.
**Tests added:** ML-TEST-018…024 (15 cases). **Bugs:** BUG-29…32.
**Review:** backend 233 passed, frontend 26, Playwright 18 (all dashboards axe-clean at 390 px); 10/10 gates
pass; production-mode smoke passes. **Retrospective:** *Keep* gates that require beating a baseline: they
exposed two unfit synthetic designs. *Improve* name helpers uniquely in the single-file layout (mypy caught a
silent override).
