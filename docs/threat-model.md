# Threat model and security configuration

Method: STRIDE over the data flows in `architecture.md`. Assets ranked by harm. Updated 2026-11-05 for self
sign-up, per-role ML insights and personal models (earlier: Celery, WebSocket, ML, email verification, rate
limiting).

> **Backend rebuild, 2026-11-15.** Celery, Redis and the WebSocket are gone (ADR-0013); rate limits are in
> memory per API process; background work runs in `python -m app.worker`. Rows below were updated for that.
> Test IDs in the "Verified by" column name the previous test suite. The current tests that cover the same
> controls are listed in `testing.md`.

## Assets

1. Credentials and second factors (password hashes, TOTP secrets, recovery codes, refresh, reset and
   verification tokens).
2. Student academic records (submissions, grades, penalties, waivers, extension reasons that may contain
   health or family information).
3. Student analytics, risk scores and ML predictions (sensitive inferences).
4. Authorization state (roles, grants, staff assignments, guardian links, advisor assignments).
5. Audit trail integrity.
6. Configuration and ML model artifacts (policies and models that influence academic outcomes).

## Trust boundaries

Browser ↔ Caddy (edge) ↔ Next.js ↔ API; API and worker ↔ PostgreSQL (private network); API and worker ↔
model volume; API/worker ↔ external providers (email, calendar, SSO, Ollama chat) through adapters in
`controllers/providers.py`.

## STRIDE

| Threat | Example | Mitigation (where) | Verified by |
|---|---|---|---|
| **S**poofing | Password guessing, credential stuffing | Argon2id; progressive delay then lockout per account key and per IP; identical errors; dummy hash for unknown users (identity section of `controllers.py`) | AUTH-02, AUTH-03 |
| Spoofing | Request floods, inbox spamming via reset/verification/OTP | In-memory rate limits per API process: per token, per IP ceiling, auth burst per IP, 3 emails per address and 30 per IP per 15 min; same 429 for known and unknown addresses (`app/middleware.py`) | SEC-TEST-RL |
| Spoofing | Forged client IP via `X-Forwarded-For` to dodge throttles or falsify audit IPs | Nginx overwrites XFF with `$remote_addr`; API port never published; documented LB setup | BUG-22 review, `deployment.md` |
| Spoofing | Stolen password | Optional TOTP (mandatory per role via `LMS_MFA_REQUIRED_ROLES`), once enrolled always enforced; replay-protected; single-use recovery codes; email OTP with attempt cap | AUTH-08, AUTH-TEST-004 |
| Spoofing | Self sign-up used to obtain a staff or guardian role | Students need an administrator-issued student key and get only the student role; staff need an administrator-issued registration key that fixes role and scope (stored as a digest, single/limited use, expiring, revocable); guardians need a student-issued single-use code and are linked only to that student | SIGNUP-TEST-004…007, E2E-SIGNUP-002/003 |
| Spoofing | Guessing registration keys or guardian codes | ~150-bit keys, no ambiguous characters; failed attempts throttled per IP like logins | SIGNUP-TEST-008 |
| Information disclosure | Sign-up used to discover registered emails | Same response for new and existing emails; the real owner gets a notice instead of a second account | SIGNUP-TEST-002 |
| Spoofing | Account created for someone else's address | Email verification: hashed, expiring, single-use token in the URL fragment (not sent to servers or logs); sign-in blocked until verified, revealed only after a correct password | AUTH-TEST-001…003 |
| Spoofing | Forged/altered JWT, `alg=none` | HS256 pinned; `iss/aud/exp/typ` required; purpose-typed tokens (MFA token ≠ access token) | AUTH-11, AUTH-08 |
| Spoofing | Stolen refresh token replayed | Rotation + reuse detection revokes the family; HttpOnly, Secure, SameSite=Strict, path-scoped cookie | AUTH-04 |
| **T**ampering | CSRF on cookie endpoints | Double-submit CSRF header, strict Origin/Referer check, SameSite=Strict, CORS allow-list | AUTH-05, AUTH-06, SEC-01, SMOKE-SEC |
| Tampering | SQL injection / wildcard abuse | ORM parameters only; escaped `ILIKE`; sort allow-lists | SEC-01, SRCH-TEST-001 |
| Tampering | Stored XSS | Plain text only, React text nodes, no `dangerouslySetInnerHTML` (lint), CSP `script-src 'self'` | SEC-01 |
| Tampering | Malicious upload | Extension allow-list, magic bytes, server content type, size limit, random keys, attachment disposition, `nosniff` | INT-01 |
| Tampering | Conflicting grading/extension decisions, lost updates | `SELECT … FOR UPDATE` on decisions and grading; optimistic `version`; unique constraints (one submission, one grade, one open request) | EXT-TEST-001, ASMT-TEST-001 |
| Tampering | Swapped or modified ML artifact (joblib can execute code on load) | SHA-256 stored with the version and verified before load; path confined to `LMS_MODEL_DIR`; volume writable only by the service; tampered artifacts refused → rule fallback | ML-TEST-007 |
| Tampering | Malicious job payloads | No task queue: queued jobs are `job_runs` rows written only by the API (task name and actor id, JSON) | `test_retrain_queues_jobs` |
| **R**epudiation | "I didn't change that penalty / approve that" | Audit events for auth, access changes, academic edits, waivers, extension decisions, exports, config, ML lifecycle; written in the same transaction | AUD-01, many tests assert events |
| **I**nformation disclosure | IDOR across students/sections | Capability × scope on every route; scope inside SQL; 404 out of scope; default deny | RBAC-04, RBAC-12, RBAC-13, E2E-SEC-002 |
| Information disclosure | Account enumeration | Identical login, reset and resend responses; rate limits identical for unknown addresses | AUTH-02, AUTH-TEST-002, SEC-TEST-RL |
| Information disclosure | Secrets in logs/audit | Key- and pattern-based redaction; path templates only; tokens never in URLs | AUD-01, SMOKE log scan |
| Information disclosure | Tokens stolen via XSS from storage | Access token in memory only; refresh in HttpOnly cookie | E2E-SEC-003 |
| Information disclosure | Per-role ML cards leak another person's or a small group's data | Each card is computed only from the caller's scope; guardians never get risk; aggregate cards suppress small groups; personal models are visible only to their owner | ML-TEST-013, 014 |
| Information disclosure | Sensitive inferences (risk) shown too widely | Guardians never see risk; department heads aggregates only; advisor detail only for assigned students who allow it; small groups suppressed | DASH-TEST-003, RBAC-05/07/08 |
| Information disclosure | Model chat data leakage | The chat sends only the caller's own card data, to a local Ollama server (no external AI service); without it, built-in answers | `test_model_chat_falls_back_to_rules_and_uses_engine` |
| Information disclosure | Secrets at rest | TOTP secrets and calendar tokens Fernet-encrypted; tokens/codes stored as peppered HMAC digests | code review |
| **D**enial of service | Large bodies, exports, floods | 12 MB body limit, upload limit, pagination caps, range and row caps, background exports, rate limits | SEC-01, SEC-TEST-RL |
| DoS | Training delays notifications | Training jobs run one at a time in the worker (about 100 s for all 10); run a second worker if that matters | `test_worker_trains_queued_models` |
| DoS | DB connection exhaustion | Pool budget per process documented | BUG-07 |
| **E**levation of privilege | Admin creates a super-role or grants self | Custom roles ⊆ creator's capabilities; no self-grant; audited | RBAC-11 |
| Elevation | Delegated user manager mints an administrator (grant or registration key) | Granting a role or issuing a key requires holding every administrator-only capability the role carries (`ESCALATION_DENIED`); found and fixed in this iteration | RBAC-14 |
| Elevation | TA exceeds grant; instructor assigns instructors | Effective caps = role ∩ allow-list; only admins assign instructors | RBAC-03, RBAC-TEST-002 |
| Information disclosure | Administrator's sign-in anomaly card exposes account activity | Shown only on the system administrator dashboard (administrators can already read the audit log); uses audit data the institution already keeps; lists accounts to review, never passwords or tokens | ML-TEST-023 |
| Denial of service / unfairness | Anomaly model locks out legitimate users | Advisory only: nothing is locked or changed automatically; humans review in the audit log | ML-TEST-023 |
| Elevation | ML makes a consequential decision | Outputs advisory only; activation needs human acknowledgement and passing gate | ML-TEST-002 |
| Elevation | Container breakout impact | Non-root, read-only root FS, `no-new-privileges`, all capabilities dropped | Compose review |

## Security checks actually performed (this build)

- `bandit -r app -c pyproject.toml`: 0 issues. One justified `# nosec B311` (seeded RNG for demo data) and one
  `# nosec B301` (joblib load of an integrity-checked artifact). All 46 `assert` uses reviewed: type narrowing
  only; the one security-relevant one (token pepper) was replaced by a fail-closed check.
- `pip-audit -r requirements.txt`: no known vulnerabilities (2026-11-15, rebuilt requirements).
- `npm audit --omit=dev`: 0. Dev tooling: 1 moderate (minimatch via ESLint), not shipped; the fix needs a major
  version released < 2 weeks ago that ESLint 9 does not support; accepted and recorded.
- Automated security tests: 233 backend cases incl. auth, CSRF/Origin/CORS, JWT tampering, IDOR sweep over every
  OpenAPI operation, injection-safe search/sort, uploads, redaction, rate limits, production config refusal,
  WebSocket auth; Playwright security specs; production-mode smoke with a log scan for secrets.
- Manual review: security headers, cookie flags, proxy header trust (found BUG-22), email-sending endpoints
  (found BUG-23); grant and registration-key paths (found BUG-26, privilege escalation).
- **Not performed**: external penetration test, DAST scan, licence review, institution threat-modelling
  workshop. Recommended before production.

## Configuration guidance (production)

- `LMS_ENV=production`: refuses to start with weak/placeholder `LMS_JWT_SECRET`, `LMS_TOKEN_PEPPER`,
  `LMS_ENCRYPTION_KEY`, with `LMS_COOKIE_SECURE=false`, or with `*` origins (CFG-TEST-001).
- HTTPS only; TLS at the edge; `LMS_ALLOWED_ORIGINS` = the exact public origin.
- Consider `LMS_MFA_REQUIRED_ROLES=["system_admin","registrar","instructor"]` for staff.
- Keep PostgreSQL private.
- Never publish the API port; if a load balancer sits in front of Nginx, configure `set_real_ip_from`.
- Rotating `LMS_JWT_SECRET` forces new access tokens; rotating `LMS_TOKEN_PEPPER` invalidates refresh, reset
  and verification tokens and recovery codes; rotating `LMS_ENCRYPTION_KEY` needs re-encryption of TOTP secrets
  (MultiFernet migration, not implemented).
- Keep `LMS_EMAIL_PROVIDER=simulated` until SMTP is verified end-to-end.

## Residual risks

- SSO, SMTP email and Google Calendar are not verified against real services (Simulated / unverified).
- Rate limits are per API process and reset on restart; with several processes the effective limit
  multiplies (failure throttling for sign-in is in PostgreSQL and is not affected).
- No WAF or bot management; per-IP limits are coarse behind large NATs (tunable).
- Audit log is append-only by convention (no database-level immutability or hash chain).
- No key-rotation tooling for the Fernet key.
- ML trained on synthetic data only; real-world behaviour unknown.
