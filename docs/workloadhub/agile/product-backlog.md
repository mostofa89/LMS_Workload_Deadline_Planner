# Product backlog

Format: *As a [role], I want [functionality], so that [benefit].* Priority: M (must) / S (should).
Points are relative (Fibonacci). Status reflects the code and tests in this repository; "Simulated" means the
story works end-to-end against a labelled local stand-in. Acceptance criteria are verified by the listed tests
(`../test-catalogue.md`).

## Epic E1: Accounts and access (REQ-F01…F03)

| ID | User story | P | Pts | Acceptance criteria | Tests | Sprint | Status |
|---|---|---|---|---|---|---|---|
| US-01 | As any user, I want to sign in with email and password, so that I reach my own workspace. | M | 5 | Argon2id verify; identical error for wrong password and unknown email; access token in memory only; refresh in HttpOnly cookie | AUTH-01, AUTH-02, E2E-SEC-003/004 | 2 | Done |
| US-02 | As a user, I want my session to refresh silently and to sign out everywhere, so that I stay safe without re-typing my password. | M | 5 | Refresh rotates; reuse revokes family; CSRF + Origin checked; session list and revoke | AUTH-04…07 | 2 | Done |
| US-03 | As a security-conscious user, I want optional 2FA (authenticator, email code, recovery codes), so that a stolen password is not enough. | M | 8 | Optional by default, mandatory per role by config; codes not replayable; safe admin reset | AUTH-08, AUTH-09, AUTH-TEST-004 | 2 | Done |
| US-04 | As an administrator, I want new accounts to confirm their email through a single-use link that also sets the first password, so that accounts belong to real addresses. | M | 5 | Hashed, expiring, single-use token; link in URL fragment; login blocked until verified; resend non-enumerating | AUTH-TEST-001…003 | 2 | Done |
| US-05 | As the institution, I want brute force and email flooding stopped, so that accounts and inboxes are protected. | M | 5 | Progressive delay + lockout; rate limits per token/IP/address; 429 with Retry-After | AUTH-03, SEC-TEST-RL | 2, 12 | Done |
| US-06 | As an administrator, I want roles with scoped capabilities and custom roles without escalation, so that everyone sees exactly what they should. | M | 13 | 10 roles, 45 capabilities, 5 scopes; IDOR 404; no self-grant; TA narrowing | RBAC-01…13 | 2 | Done |
| US-07 | As a user, I want to sign in with my university account (SSO). | S | 5 | Adapter for Google/Microsoft/SAML; honest status | AUTH-11 | 2 | Done (Simulated) |
| US-08 | As a student, I want to set my channels, quiet hours, study window and who sees my detail, so that the system fits my life. | M | 3 | Preferences persisted and honoured by reminders, planner, advisor view | NOTIF-01, NOTIF-02, RBAC-07 | 6, 7 | Done |

## Epic E2: Academic structure and assessments (REQ-F04…F09, F27)

| ID | User story | P | Pts | Acceptance criteria | Tests | Sprint | Status |
|---|---|---|---|---|---|---|---|
| US-10 | As a registrar, I want to manage terms and holidays, so that schedules respect the calendar. | M | 3 | `term.manage` only; audited | EXAM-TEST-002 | 3 | Done |
| US-11 | As an administrator, I want courses, sections, enrolments and staff assignments, so that access follows teaching duties. | M | 8 | Assignment tables in step with grants; CSV import all-or-nothing | RBAC-TEST-001/002, ACAD-06 | 3 | Done |
| US-12 | As an instructor, I want to create and publish assessments and be warned about clashes and overloaded weeks, so that I don't overload my students. | M | 13 | Warnings with ranked alternatives; confirmation required; scheduled publication; students notified | ACAD-05, RBAC-02 | 4 | Done |
| US-13 | As a student, I want to submit my work once per assessment, so that there are no duplicates. | M | 3 | Unique (assessment, student); late flag by effective due | ASMT-TEST-001, ACAD-02 | 4 | Done |
| US-14 | As a TA, I want to grade with feedback within my granted rights, so that students get results quickly. | M | 5 | Grades table, versioned regrade, row lock; TA without grade right refused | ASMT-TEST-001/002 | 4 | Done |
| US-15 | As an instructor, I want late policies and waivers, so that penalties are fair and consistent. | M | 5 | No late / grace / per day with cap and cut-off; waiver needs reason and authority | ACAD-01, ACAD-04 | 4 | Done |
| US-16 | As a project student, I want milestones with dependencies, so that big projects are broken down. | M | 3 | Cycles rejected | ACAD-06 | 4 | Done |
| US-17 | As a registrar, I want to schedule exams and publish a clash-free timetable, so that students don't sit two exams at once. | M | 8 | Overlap and same-day clashes found; publish refused on overlaps unless confirmed; students notified | EXAM-TEST-001 | 11 | Done |

## Epic E3: Workload planning (REQ-F10…F16)

| ID | User story | P | Pts | Acceptance criteria | Tests | Sprint | Status |
|---|---|---|---|---|---|---|---|
| US-20 | As a student, I want to see my weekly workload heatmap, so that I can identify overloaded weeks before deadlines arrive. | M | 8 | Hours per day in my zone (DST-exact); levels with text labels; keyboard and table alternative | WL-01, WL-02, WL-04, FE-UNIT heatmap | 5 | Done |
| US-21 | As a student, I want to report how long work really took, so that estimates improve. | M | 3 | One effort log per (student, assessment), upserted | WORK-TEST-001 | 5 | Done |
| US-22 | As a coordinator, I want cohort heatmaps and deadline-swap requests, so that load is balanced across courses. | M | 8 | Small groups suppressed; swaps decided only by authorised staff | WL-05, WL-09, RBAC-06 | 5 | Done |
| US-23 | As a student, I want a study plan generated around my classes and preferences, so that I start work early enough. | M | 13 | Backward scheduling with buffer; respects quiet hours, days, window, classes; unscheduled hours reported; plan history | WL-06, WL-07, PLAN-TEST-001 | 6 | Done |
| US-24 | As a student, I want a timer and manual time entries, so that I know where my time goes. | M | 3 | One active timer | WL-08 | 6 | Done |
| US-25 | As a student, I want a unified calendar and ICS export, so that deadlines show up in my own calendar. | M | 5 | Month/week/agenda; ICS escaped and folded | INT-02 | 5 | Done |
| US-26 | As a student, I want my calendar synced with Google/Microsoft. | S | 5 | No duplicates on update/cancel | INT-02 | 11 | Done (Simulated) |

## Epic E4: Extensions and notifications (REQ-F07, F17, F18)

| ID | User story | P | Pts | Acceptance criteria | Tests | Sprint | Status |
|---|---|---|---|---|---|---|---|
| US-30 | As a student, I want to request an extension with a reason, so that genuine problems are handled fairly. | M | 5 | One open request; withdraw; counter-offer accept/decline | ACAD-03 | 7 | Done |
| US-31 | As an instructor (and coordinator for long ones), I want to decide extensions safely, so that two staff can't make conflicting decisions. | M | 5 | Row lock; second decision 409; coordinator routing above threshold | EXT-TEST-001, ACAD-03 | 7 | Done |
| US-32 | As a student, I want reminders at 7d/3d/24h/2h by my channels, respecting quiet hours, so that I never miss a deadline. | M | 8 | Extension-aware; once each; deferred in quiet hours; retries with backoff | NOTIF-01…03 | 7 | Done (email/SMS Simulated) |
| US-33 | As the institution, I want notifications delivered by background workers, so that requests stay fast and delivery is reliable. | M | 5 | Celery + Redis; post-commit wake-up; Beat safety sweep; real worker test | JOB-01/02, NOTIF-TEST-ASYNC(-2), SMOKE-ASYNC | 7, 12 | Done |
| US-34 | As an advisor, I want escalation alerts for repeatedly missed work with reasons, so that I can step in early. | M | 5 | Rule-based; visible only to recipients | NOTIF-04 | 7 | Done |

## Epic E5: Machine learning (REQ-ML01…05)

| ID | User story | P | Pts | Acceptance criteria | Tests | Sprint | Status |
|---|---|---|---|---|---|---|---|
| US-40 | As an advisor, I want an explained risk level for my advisees, so that I know who to talk to and why. | M | 13 | Reasons shown; rule fallback labelled; never shown to guardians | ML-TEST-001, 003, DASH-TEST-003 | 8 | Done (synthetic data) |
| US-41 | As an instructor, I want a predicted effort beside my estimate, so that I can sanity-check it. | M | 8 | Advisory; recorded with estimate history | ML-TEST-004 | 8 | Done (synthetic data) |
| US-42 | As a student, I want a forecast of high-pressure weeks, so that I can plan ahead. | M | 8 | Weekly hours + overload probability | ML-TEST-005 | 8 | Done (synthetic data) |
| US-43 | As a department head, I want to see where estimates are systematically wrong, so that guidance improves. | M | 5 | By kind, with suppression | ML-TEST-006 | 8 | Done (synthetic data) |
| US-44 | As an administrator, I want to train, review, activate and retire model versions safely, so that only validated models are used. | M | 13 | Gate + synthetic acknowledgement; integrity check; drift; audit | ML-TEST-002, 007, 008, SMOKE-ML | 8 | Done |

## Epic E6: Collaboration (REQ-F19, F20, NF-RT)

| ID | User story | P | Pts | Acceptance criteria | Tests | Sprint | Status |
|---|---|---|---|---|---|---|---|
| US-50 | As a project team member, I want a Kanban board (drag or "Move to"), so that we coordinate group work. | M | 8 | Non-drag alternative; activity history; cards feed workload | COL-01 | 9 | Done |
| US-51 | As an instructor, I want announcements and discussion threads, so that course communication is in one place. | M | 5 | Scoped, pinned, scheduled; mentions; accepted answers; moderation | COL-01 | 9 | Done |
| US-52 | As any user, I want new notifications to appear instantly, so that I don't need to refresh. | M | 5 | Authenticated WebSocket; origin check; events only after commit | RT-TEST-001/002 | 9 | Done |

## Epic E7: Dashboards, analytics, support, platform (REQ-F21…F30)

| ID | User story | P | Pts | Acceptance criteria | Tests | Sprint | Status |
|---|---|---|---|---|---|---|---|
| US-60 | As each of the ten roles, I want a dashboard built for my job from live data, so that I see what matters first. | M | 21 | §9.3–9.12 content; no hard-coded numbers; skeletons/empty states; axe clean; 390 px | DASH-TEST-001…003, E2E-ROLE-* | 10 | Done |
| US-61 | As a department head, I want submission and progress analytics with clear formulas, so that I can trust them. | M | 8 | Numerator/denominator/cohort; suppression | ANA-01 | 11 | Done |
| US-62 | As staff, I want PDF and Excel exports identical to the screen, so that reports are consistent. | M | 5 | Same metric functions; audited; schedulable | ANA-02 | 11 | Done |
| US-63 | As an auditor/administrator, I want an audit log of important actions without secrets, so that the system is accountable. | M | 5 | Redaction; before/after config | AUD-01 | 11 | Done |
| US-64 | As a student, I want to raise support tickets, and as helpdesk I want to work them with internal notes. | M | 5 | Requester isolation; internal notes hidden; open cap | SUP-TEST-001 | 10 | Done |
| US-65 | As an advisor, I want to record interventions, so that follow-up is tracked. | M | 3 | Assigned students only; visibility choice honoured | ADV-TEST-001 | 10 | Done |
| US-66 | As any user, I want global search, so that I can jump to a course or assessment. | S | 3 | Scoped; LIKE-escaped | SRCH-TEST-001 | 10 | Done |
| US-67 | As an operator, I want one-command deployment and CI, so that releases are repeatable. | M | 8 | Compose with workers, beat, migrate; CI with unit, integration, E2E, compose boot | SMOKE-STACK, CI | 1, 12 | Done (images built in CI, not in the build environment) |
| US-68 | As the institution, I want dashboards fast under load. | S | 8 | p95 < 1 s at 50 users / 2 vCPU | LOAD-01 | 12 | In progress |

## Epic E8: Self sign-up (REQ-F31), Sprint 13

| ID | User story | P | Pts | Acceptance criteria | Tests | Sprint | Status |
|---|---|---|---|---|---|---|---|
| US-70 | As a new student, I want to create my own account, so that I don't wait for an administrator. | M | 5 | Institution must be open; optional domain allow-list; email confirmed before first sign-in; same response for existing emails | SIGNUP-TEST-001…003, E2E-SIGNUP-001 | 13 | Done |
| US-71 | As a parent, I want to sign up with a code from my child, so that I see what they chose to share. | M | 5 | Single-use code, 7-day expiry, revocable; linked to that student only; field-limited; second child via another code | SIGNUP-TEST-006/007, E2E-SIGNUP-003 | 13 | Done |
| US-72 | As an administrator, I want to issue registration keys for staff roles, so that staff can onboard themselves safely. | M | 5 | Key fixes role and scope; shown once; uses and expiry; revocation; no administrator keys without holding admin capabilities | SIGNUP-TEST-004/005, RBAC-14, E2E-SIGNUP-002 | 13 | Done |
| US-73 | As an operator, I want a bootstrap command for the first administrator, so that no default account exists. | M | 2 | Creates institution + single-use admin key | SIGNUP-TEST-009 | 13 | Done |

## Epic E9: ML for every user (REQ-ML06…08), Sprint 13

| ID | User story | P | Pts | Acceptance criteria | Tests | Sprint | Status |
|---|---|---|---|---|---|---|---|
| US-80 | As any of the ten roles, I want an ML insight card on my dashboard, so that I get a prediction relevant to my job. | M | 13 | One card per role, only for roles held; source labelled; advisory disclaimer; privacy rules | ML-TEST-013…015, E2E-ROLE-* | 13 | Done (synthetic data) |
| US-81 | As a student, I want estimates personalised to how long I really take, so that my plan is realistic. | M | 8 | Pooled to the population; ≥ 3 observations to personalise; nightly + on-demand refit | ML-TEST-011, 016 | 13 | Done |
| US-82 | As an instructor, I want to know how my estimates compare with my students' reported hours. | M | 5 | Per assessment type, pooled | ML-TEST-012 | 13 | Done |
| US-83 | As helpdesk, I want suggested category/priority for tickets, so that urgent ones aren't missed. | S | 5 | Model 5 with gate; rule fallback | ML-TEST-010 | 13 | Done (synthetic data) |
| US-84 | As an advisor, I want risk reasons in plain words, so that I can open the conversation well. | M | 2 | Only factors that raise risk; short phrases | ML-TEST-017 | 13 | Done |

## Epic E10: Code organisation, Sprint 13

| ID | User story | P | Pts | Acceptance criteria | Tests | Sprint | Status |
|---|---|---|---|---|---|---|---|
| US-90 | As the project owner, I want all models in one `models.py`, all views in one `views.py`, all controllers in one `controllers.py`, all schemas in one `schemas.py` (backend and frontend), so that the MVC structure is easy to follow. | M | 8 | No API operation removed (OpenAPI diff), schema unchanged by the move, all suites green | full suites, OpenAPI diff | 13 | Done |

## Epic E11: A dedicated model for every role (REQ-ML09), Sprint 14

| ID | User story | P | Pts | Acceptance criteria | Tests | Sprint | Status |
|---|---|---|---|---|---|---|---|
| US-100 | As a TA, I want to know how much marking is waiting and how long it will take, so that I can plan my time. | M | 5 | Model 6 over ungraded submissions in my sections only; beats type-median baseline | ML-TEST-018, 019, 024 | 14 | Done (synthetic data) |
| US-101 | As a coordinator, I want to know which deadlines will draw the most extension requests, so that I can move them out of crowded weeks. | M | 5 | Model 7 for upcoming program deadlines; crowded weeks rank higher | ML-TEST-018, 020, 024 | 14 | Done (synthetic data) |
| US-102 | As a parent, I want to know which weeks will be busy for my child, without seeing grades or risk. | M | 5 | Model 8 uses guardian-visible fields only; nothing without the workload permission | ML-TEST-018, 021, 024 | 14 | Done (synthetic data) |
| US-103 | As a registrar, I want to know which exam dates will cause clashes and a better day nearby. | M | 8 | Model 9 per upcoming exam with alternatives (weekdays, no holidays) | ML-TEST-018, 022, 024 | 14 | Done (synthetic data) |
| US-104 | As an administrator, I want unusual sign-in activity flagged for review, so that account takeovers are noticed. | M | 8 | Model 10 (unsupervised) with reasons; nothing locked automatically | ML-TEST-018, 023, 024 | 14 | Done (synthetic data) |
