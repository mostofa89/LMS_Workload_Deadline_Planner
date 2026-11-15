# Database documentation

PostgreSQL 16. 86 tables, 160 foreign-key relationships, and indexes on every foreign key used for lookups. Full diagram: `er-diagram.svg` (source `er-diagram.mmd`, regenerated from the SQLAlchemy metadata
with `cd backend && PYTHONPATH=. python ../ops/gen_er.py`). Schema changes only through Alembic.

## Conventions

- Primary keys: UUID v4 (`id`), except natural keys for ledgers and throttles.
- Timestamps: `timestamptz` in UTC (`created_at`, `updated_at` server defaults); the API rejects naive datetimes.
- Foreign keys always declared; `ondelete` chosen per relationship: child records owned by a parent cascade
  (sections → assessments → submissions → grades); references that must survive deletion of the referrer use
  `SET NULL` (e.g. audit actor); everything else restricts.
- Tenancy column `institution_id` on top-level entities; every query is scoped by it (ADR-0001).
- Optimistic locking: `version` on assessments and support tickets (`VERSION_CONFLICT` on mismatch).
- Pessimistic locking for decisions: `SELECT … FOR UPDATE` on extension decide/withdraw/counter-response,
  grading, ticket updates; `FOR UPDATE SKIP LOCKED` for delivery and publication workers.

## The 30 required table groups

| # | Group (brief §5) | Table(s) | Key rules |
|---|---|---|---|
| 1 | User management | users, user_preferences | `users.email` unique; `email_verified_at`; `disabled_at` |
| 2 | Roles and permissions | roles, role_capabilities, user_roles, registration_keys | grant unique per (user, role, scope_type, scope_id); registration keys stored as digests with role, scope, uses and expiry |
| 3 | Departments | institutions, departments, programs, cohorts | codes unique within parent |
| 4 | Academic terms | terms, holidays | term code unique per institution; one holiday per day; `timetable_published_at` |
| 5 | Courses | courses | code unique per term |
| 6 | Course sections | sections | code unique per course |
| 7 | Student enrolments | enrollments | unique (section, student) |
| 8 | Instructor assignments | instructor_assignments | unique (section, instructor); kept in step with section-scoped grants |
| 9 | TA assignments | ta_assignments | unique (section, ta); `granted_capabilities` narrowing on the grant |
| 10 | Assessments | assessments, exam_sessions | weight 0–100, effort ≥ 0, difficulty 1–5; one exam session per assessment |
| 11 | Submissions | submissions | **unique (assessment, student)**: no duplicate submissions |
| 12 | Grades | grades | **one per submission**, `version` incremented on regrade, raw ≥ 0 |
| 13 | Extension requests | extension_requests, extension_events | state machine; decisions under row lock; full event history |
| 14 | Late policies | late_policies, due_date_overrides | percentages 0–100; one override per (assessment, student) |
| 15 | Project milestones | milestones, milestone_dependencies | cycle detection in the controller |
| 16 | Workload estimates | workload_estimates | history rows (source: instructor / ml / rule) |
| 17 | Actual effort logs | effort_logs | unique (student, assessment); hours 0–500 |
| 18 | Study plans | study_plans | one row per planner run; previous plan marked superseded |
| 19 | Study blocks | study_blocks | `end_at > start_at`; `plan_id` links to the run that suggested it |
| 20 | Time tracking | time_entries | **one running/paused timer per student** (partial unique index) |
| 21 | Notifications | notifications, notification_deliveries, escalation_alerts | idempotency keys unique; delivery status machine |
| 22 | Announcements | announcements | scope + scheduled publish |
| 23 | Discussion threads | discussion_threads, discussion_posts | accepted answer, moderation flags |
| 24 | Kanban boards | boards, board_columns, board_members, cards, card_activity, card_comments | ordered positions |
| 25 | Student risk scores | student_risk_scores | level, probability, source (ml/rule), explanation JSON |
| 26 | ML predictions | ml_predictions, personal_models | task, model version (nullable for rule fallback), features, output, latency |
| 27 | Model versions | model_versions | unique (task, version); **one active per task** (partial unique index); artifact SHA-256 |
| 28 | Reports | report_exports, report_schedules | export status machine; storage key |
| 29 | Audit logs | audit_events | category, actor, target, redacted metadata, IP; append-only by convention |
| 30 | System configurations | institution_settings, job_runs | unique (institution, key); job ledger unique (job, run_key) |

Supporting tables: identity (auth_sessions, refresh_tokens, mfa_factors, otp_challenges, recovery_codes,
password_reset_tokens, email_verification_tokens, login_throttles, sso_identities), users (advisor_assignments,
guardian_links, guardian_invites), workload (clash_records, deadline_change_requests), advising (advisor_interventions),
support (support_tickets, ticket_events), integrations (stored_files, calendar_connections,
calendar_sync_records, ai_usage_logs).

## Integrity rules enforced by the database

Unique constraints and indexes, including the two partial unique indexes:

```
model_versions(task) WHERE status = 'active'          -- one active model per task
time_entries(student_id) WHERE state IN ('running','paused')   -- one active timer per student
```

Check constraints (11): assessment weight/effort/difficulty ranges, effort-log hours, exam duration, grade
score ≥ 0, late-policy percentages, study block ordering, time-entry seconds, estimate hours.

Secrets are never stored in clear: refresh, reset and verification tokens are stored as HMAC-SHA256 digests
(peppered); TOTP secrets are Fernet-encrypted; passwords are Argon2id hashes.

## Migrations

| Revision | Content |
|---|---|
| 0001 initial schema | Core academic, identity, notification, collaboration, analytics, audit tables |
| 0002 opt-in flags | Leaderboard and AI-suggestion opt-in flags on preferences |
| 0003 lms_fullstack | Instructor/TA assignment tables, grades table, workload estimates, effort logs, study plans, exam sessions, support tickets, advisor interventions, email verification tokens, ML tables; **data backfill** (grades and effort from submissions, staff assignments from grants, `email_verified_at` for existing users); downgrade copies data back |
| 0004 self_signup | `registration_keys` (staff sign-up) and `guardian_invites` (student-issued parent codes) |
| 0005 personal_models | `personal_models` (one fitted model per user and kind, pooled to the population) |
| 0006 role_models | widens `model_versions.task` and `ml_predictions.task` to 30 characters for the role models; downgrade removes role-model rows first |
| 0007 workloadhub_identity | Built-in role keys renamed to the UI's names, profile fields, per-role permission overrides |
| 0008 workloadhub_ui_domain | Course content (modules, lessons, progress), attendance, discussion likes, direct messages, presentation fields |
| 0009 group_project_chat | Project roles and project-group conversations |
| 0010 email_verification_code | Hashed 6-digit verification code and wrong-attempt counter on verification tokens |
| 0011 student_estimates | Student effort estimates with revision history (F10) |
| 0012 calendar_live_tokens | Encrypted refresh token and app calendar id for live calendar providers (F24) |
| 0013 passkeys | `passkey_credentials` (public key, sign counter, transports per passkey) and `webauthn_challenges` (single-use, 5 minutes); adds tables only |

The backend rebuild (2026-11-15) changed no tables; passkeys then added two (0013). `models/models.py` matches head `0013` exactly
(`alembic check` on `lms_dev`: "No new upgrade operations detected"). The test suite builds its database with
`alembic upgrade head` on every run, and CI also runs upgrade, check and downgrade to base on an empty database.
No existing rows were changed or removed.

## Transactions

One transaction per request: controllers only flush and the view commits, so audit records are written in
the same transaction as the change they describe. The only early commits record failures that must survive
the error response (failed sign-ins, throttling). Background work (deliveries, exports, training) runs in the
worker or in FastAPI background tasks, each with its own session.

`job_runs` is the background-job ledger: a unique `(job_name, run_key)` makes each periodic job run once per
period, and training jobs are queued rows (`status = 'queued'`) that the worker claims with
`FOR UPDATE SKIP LOCKED`.

## Backup and restore

`ops/backup.sh` (pg_dump custom format + checksum) and `ops/restore.sh` (restore into a fresh database,
verify revision and row counts). See `deployment.md`.
