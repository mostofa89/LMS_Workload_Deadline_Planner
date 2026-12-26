# Bug log

Defects found during this build, with how each was found and fixed. Severity: S1 security/data loss,
S2 wrong result, S3 degraded UX, S4 cosmetic/tooling. All are closed; each fix is covered by the test named.

| ID | Sprint | Sev | Found by | Defect | Fix | Regression test |
|---|---|---|---|---|---|---|
| BUG-01 | 2 | S2 | AUTH-03 | Off-by-one in the throttle's progressive delay | Corrected delay index | AUTH-03 |
| BUG-02 | 2 | S1 | RBAC-05 | Department head could read an individual student's workload (scope bug) | Scope applied in SQL; aggregates only | RBAC-05 |
| BUG-03 | 4 | S2 | SEC-01 | Datetimes inside validation error details caused HTTP 500 | JSON-encode error details | SEC-01 |
| BUG-04 | 7 | S2 | integration test | `FOR UPDATE` on an outer join rejected by PostgreSQL | Lock the base table only (`of=`) | ACAD-03 |
| BUG-05 | 5 | S2 | WL-02 (DST day) | Wall-clock arithmetic lost/gained an hour on DST days | UTC arithmetic with zone-aware day boundaries | WL-02 |
| BUG-06 | 12 | S3 | load test | N+1 queries made dashboards ~4× slower | Batched queries | WL-04 |
| BUG-07 | 12 | S2 | load test | DB connection exhaustion under load | Pool budget per process (`LMS_DB_POOL_SIZE`) | operations note |
| BUG-08 | 1 | S4 | AST diff after restructure | Module move rewrote the string literal `"analytics.read"` to `"read"` | Restored; AST comparison of all modules | RBAC-13 |
| BUG-09 | 10 | S2 | DASH-TEST-002 | Workload score per student undercounted (hours not divided per enrolled student and week) | `_per_student_weekly_hours` | DASH-TEST-002 |
| BUG-10 | 10 | S2 | review | Department head's on-time rate read the wrong key | Use `rates.on_time_rate.value` | DASH-TEST-001 |
| BUG-11 | 8 | S2 | ML-TEST-008 | Drift report mixed in rows from the rule fallback | Filter by `model_version_id` | ML-TEST-008 |
| BUG-12 | 8 | S2 | review | Workload forecasts were not recorded | Record + commit forecast predictions | ML-TEST-005 |
| BUG-13 | 10 | S1 | manual check | After sign-out, the next user was redirected to the previous user's page | Keep the return path only when the session expired | E2E-SEC-001 |
| BUG-14 | 9 | S3 | server logs | WebSocket `RuntimeError` when clients disconnected early (StrictMode, navigation) | `_safe_close`, early return before auth, cancel and await reader task | RT-TEST-001 |
| BUG-15 | 10 | S3 | axe (E2E) | Text contrast below 4.5:1 for secondary text and warning badges | Darkened slate-400/500 and warning-700 tokens | E2E-ROLE-* |
| BUG-16 | 10 | S3 | axe (E2E) | Chart data key named `role` emitted an invalid ARIA attribute | Renamed key to `roleName` | E2E-ROLE-head |
| BUG-17 | 10 | S3 | axe (E2E) | Scrollable tables not keyboard reachable; tabs without panels; calendar icon fonts announced | Focusable table region; `Segmented` control; `aria-hidden` icons | E2E-ROLE-* |
| BUG-18 | 10 | S3 | Playwright 390 px | Cards with tables/charts widened the page on phones (grid `min-width:auto`) | `min-w-0` on cards | E2E-ROLE-* |
| BUG-19 | 10 | S3 | axe (E2E) | `aria-label` on plain `span`/`div` (unread dot, loading skeleton, legend, matrix marks) | Proper roles (`img`, `status`, `group`) | E2E-ROLE-student1 |
| BUG-20 | 10 | S4 | screenshot review | Line-chart dots white; legend sorted alphabetically; donut gap with one slice | Series-coloured dots; `itemSorter={null}`; no padding for single slice | visual check |
| BUG-21 | 7 | S3 | stack smoke | Email deliveries waited up to 60 s for the Beat sweep | Post-commit `lms.deliver_now` wake-up; sweep kept as safety net | NOTIF-TEST-ASYNC, SMOKE-ASYNC |
| BUG-22 | 12 | S1 | security review | Nginx appended to client `X-Forwarded-For`; uvicorn trusting `*` used the leftmost (spoofable) entry, so IP throttles and audit IPs could be forged | Nginx overwrites XFF with `$remote_addr`; API not published outside the Compose network | documented in deployment guide |
| BUG-23 | 12 | S1 | security review | No request-volume limits: password-reset/verification endpoints could be used to flood inboxes | Redis rate limiter (token, IP, per-address) | SEC-TEST-RL |
| BUG-24 | 12 | S3 | bandit review | Token pepper check used `assert` (stripped under `python -O`) | Explicit fail-closed check | AUTH-11 |
| BUG-25 | 11 | S2 | journey test | Planner history ordered by `created_at` (constant within a transaction) | Order by `horizon_start` | PLAN-TEST-001 |
| BUG-26 | 13 | S1 | security review | Privilege escalation: anyone with delegated `user.manage` + `role.manage` (custom role) could grant `system_admin`, and anyone with `user.manage` could issue a `system_admin` registration key and sign up as an administrator | Granting or issuing requires holding every administrator-only capability the role carries (`ESCALATION_DENIED`) | RBAC-14 (fails without the fix) |
| BUG-27 | 13 | S3 | screenshot review | Advisor ML card showed raw feature definitions and included factors that *lower* risk as "reasons" | Plain-language phrases; only risk-raising factors; risk badges | ML-TEST-017 |
| BUG-28 | 13 | S4 | smoke review | Stack smoke accepted `deferred` (quiet hours, set inline) as proof of worker delivery | Smoke clears quiet hours and requires `simulated/sent/delivered` | SMOKE-ASYNC |
| BUG-29 | 14 | S2 | ML-TEST-018 | `task` columns were `VARCHAR(12)`, too short for the new task names (insert failed) | Migration 0006 widens them to 30 | ML-TEST-018, MIG-01 |
| BUG-30 | 14 | S2 | ML-TEST-023 | Anomaly alerts compared the score with the model's raw offset instead of 0, so nothing was flagged once the model was active | Alert when `-decision_function > 0` | ML-TEST-023 |
| BUG-31 | 14 | S1 | mypy | A new helper named `_level` silently replaced the existing workload-level function in the single `controllers.py` | Renamed (`_band`); mypy `no-redef` keeps catching this | full suite |
| BUG-32 | 14 | S3 | offline evaluation | Two synthetic designs were unfit: exam-slot overlap too rare/noisy (AUC 0.71); sign-in anomalies built to match the rule exactly (rule AUC 1.0, circular) | Redesigned generators (realistic overlap; benign rule-tripping days and sub-threshold attacks); contamination chosen by flagged-F1 | ML-TEST-024 |
