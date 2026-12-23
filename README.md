# LMS Workload & Deadline Planner

FastAPI + PostgreSQL backend for the LMS Workload & Deadline Planner.

## Backend layout

The application code is organized into three layers under `backend/app/`. `main.py`, `config.py` and `database.py` sit directly under it.

| Path | What it holds |
| --- | --- |
| `models/model.py` | Every SQLAlchemy model |
| `controllers/controls.py` | **All business logic**, one section per feature: sign-up (F31) and authentication (F1: sign-in, sessions, two-step verification, email verification, passwords, Google/Apple sign-in, account recovery) |
| `views/routes.py` | HTTP routes for authentication and workload heatmaps |
| `views/schemas.py` | Request and response bodies |
| `views/helpers.py` | View helpers: the signed-in caller (`get_principal`), client IP, session and CSRF cookies |
| `controllers/sso.py` | Helper: Google / Apple sign-in protocol (consent URL, code exchange, ID-token checks) |
| `controllers/roles.py` | Helper: roles, capabilities, signup roles and key prefixes, per-institution settings |
| `controllers/throttle.py` | Helper: failure throttling and lockout |
| `controllers/security.py` | Helper: password hashing, token digests, JWTs, encryption (no database access) |
| `controllers/notifications.py` | Helper: transactional email (simulated until a provider is added) |
| `controllers/audit.py` | Helper: audit records |
| `controllers/exceptions.py` | Helper: error classes and shared error responses |
| `controllers/formatting.py` | Helper: text (normalising emails and codes) |
| `backend/tests/` | Tests (run with `cd backend && pytest`) |

## Quick start

```bash
# 1. Start Postgres and Redis
docker compose up -d db redis

# 2. Create a virtualenv and install dependencies
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements-dev.txt

# 3. Create .env in the repo root (see "Environment variables" below)

# 4. Run migrations (from the repo root)
alembic upgrade head

# 5. Start the API
cd backend && uvicorn app.main:app --reload --port 3030
```

Run the whole stack in Docker instead with `docker compose up --build`. The API listens on `http://localhost:3030`; authentication routes are under `/api/v1/auth/...` and workload routes under `/api/v1/workload/...`.

### Environment variables

Put these in `.env` at the repo root. Run commands from the repo root, or the app won't find `.env` and will use the defaults.

| Variable | Example |
| --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://postgres:postgres@localhost:5433/lms_workload_planner` |
| `JWT_SECRET` | a random string of at least 32 bytes |
| `JWT_AUDIENCE` | `lms-workload-planner` |
| `JWT_ISSUER` | `lms-api` |
| `TOKEN_PEPPER` | a random secret. **If you change it, every existing registration key stops working.** |
| `PASSWORD_MIN_LENGTH` | `8` |
| `ACCESS_TOKEN_MINUTES` | `15` |
| `REFRESH_TOKEN_DAYS` | `7` |
| `PUBLIC_APP_URL` | `http://localhost:3000` |
| `COOKIE_SECURE` | `false` (local), `true` (production) |
| `COOKIE_DOMAIN` | leave empty for localhost |

## Roles and registration keys

Students and staff sign up with a **registration key**. Each key belongs to one institution and one role. The key starts with that role's prefix, followed by random characters, for example `STU-XXXX-XXXX-...`.

| Role key (`role_key`) | Key prefix | `account_type` at signup |
| --- | --- | --- |
| `student` | `STU` | `student` |
| `instructor` | `INST` | `staff` |
| `teaching_assistant` | `TA` | `staff` |
| `coordinator` | `CORD` | `staff` |
| `department_head` | `DHOD` | `staff` |
| `advisor` | `ADV` | `staff` |
| `registrar` | `REG` | `staff` |
| `admin` | `ADM` | `staff` |
| `superadmin` | `SADM` | `staff` |
| `support` | `SUP` | `staff` |
| parent / guardian | none | `parent`. Uses a `guardian_code` from a student invite, not a registration key. |

These are defined in `ROLE_KEY_PREFIX` and `SIGNUP_KEY_ROLES` in [backend/app/controllers/roles.py](backend/app/controllers/roles.py).

### How keys work

- The database stores only an HMAC hash of each key (`TOKEN_PEPPER` is the secret), so a key **can't be recovered after it's issued**. Save it when it's printed.
- Case, spaces and dashes are ignored when a key is checked. `STU-AB12-...` and `stu ab12...` are the same key.
- A key is rejected with `SIGNUP_REJECTED` if it doesn't exist in **your** database, is expired, is revoked, or has reached `max_uses`.
- Keys only work on the database that issued them. Keys from someone else's database won't work on yours.

### Generating keys for local development

`backend/scripts/seed_keys.py` creates a "Dev Institution" if there isn't one, then issues one key per role (30 days, 50 uses each):

```bash
PYTHONPATH=backend python backend/scripts/seed_keys.py
```

Each run issues a new set of keys, and older keys stay valid. The script is in `.gitignore`, so each developer keeps their own copy.

### Current local dev keys

These were issued on 2026-11-07 against the maintainer's local database and expire on 2026-12-07. **They won't work on any other database.** Run the seed script to get your own.

| Role | Key |
| --- | --- |
| student | `STU-2K27-M7ML-97X7-2-S2-SF9--X2M6` |
| instructor | `INST-X9XS-92L2-6XF2-LL9M-6FLX-2K62` |
| teaching_assistant | `TA-7-79-9-7K-K9FM-XX7--F9-M-2X--` |
| advisor | `ADV-F62--M9---S-7S-796M-FMF6-KFSF` |
| admin | `ADM-X97S--LM7-22KL--KS7-9-6X--FF9` |
| superadmin | `SADM-XK9X-S2-X-696--6--S-L-2L-XFL-` |
| coordinator | `CORD-772S-76KX---97-2K-S-2MS2-M2K-` |
| registrar | `REG-LM-7-26-7-ML2X-2622-69M2-9S--` |
| department_head | `DHOD--9F--67----S6--M6-S-7F2F-MF22` |
| support | `SUP-2-XX-MLKX--FL---9-2--FL--F26L` |

### Signup examples

`POST /api/v1/auth/signup`

Student:

```json
{
  "account_type": "student",
  "full_name": "Test Student",
  "email": "student@example.com",
  "password": "Str0ng!Passw0rd",
  "registration_key": "STU-...."
}
```

Staff (`role_key` is optional: the role comes from the key. If you send it, it must match, or you get `ROLE_KEY_MISMATCH`):

```json
{
  "account_type": "staff",
  "role_key": "instructor",
  "full_name": "Test Instructor",
  "email": "instructor@example.com",
  "password": "Str0ng!Passw0rd",
  "registration_key": "INST-...."
}
```

Parent:

```json
{
  "account_type": "parent",
  "full_name": "Test Parent",
  "email": "parent@example.com",
  "password": "Str0ng!Passw0rd",
  "guardian_code": "...."
}
```

Every successful signup answers `202` with the same message, including when the email already has an account (that account's owner gets an email instead). This stops anyone from using signup to find out who has an account. The new user gets the key's role and must confirm their email before they can sign in.

### Signup error codes

| Code | Meaning |
| --- | --- |
| `SIGNUP_REJECTED` | The key isn't in this database, or it's expired, revoked or used up |
| `REGISTRATION_KEY_REQUIRED` | No `registration_key` was sent for a student or staff signup |
| `ROLE_KEY_MISMATCH` | `role_key` doesn't match the key's role, or `role_key` is missing for staff |
| `WEAK_PASSWORD` | The password doesn't meet the strength rules |
| `INSTITUTION_MISMATCH` | `institution_id` was sent and doesn't match the key's institution |
| `EMAIL_DOMAIN_NOT_ALLOWED` | The student's email isn't on the institution's allowed domains |
| `INVALID_ACCOUNT_TYPE` | `account_type` isn't `student`, `staff` or `parent` |
| `STUDENT_SIGNUP_CLOSED` / `PARENT_SIGNUP_CLOSED` | The institution turned that kind of signup off |
| `TOO_MANY_REQUESTS` (429) | Too many wrong keys or codes from this address |

## Authentication (Feature 1)

All routes are under `/api/v1/auth`. Errors look like `{"error": "...", "code": "..."}`.

### Signing in

1. `POST /login` with `{email, password}`. The answer's `status` is one of:
   - `authenticated`: you get `access_token` (15 minutes) in the body and the refresh token as an HttpOnly cookie.
   - `mfa_required`: send `mfa_token` and a code to `POST /mfa/verify` with `method` `totp`, `email` (ask for one with `POST /mfa/send-code`) or `recovery_code`.
   - `mfa_enrollment_required`: the account's role must use two-step verification (`MFA_REQUIRED_ROLES`, default `admin` and `superadmin`). Call `POST /mfa/enrollment/start`, show the QR code for `otpauth_uri`, then `POST /mfa/enrollment/confirm` with a code from the app. That signs the user in and returns 10 recovery codes.
2. Send `Authorization: Bearer <access_token>` on API calls. When it expires, call `POST /refresh` with the `X-CSRF-Token` header set to the `lms_csrf` cookie's value.
3. `POST /logout` (same CSRF header) ends this session. `POST /logout-all` ends every session.

A wrong email, a wrong password and a disabled account all get the same `INVALID_CREDENTIALS` answer. After 3 failures each attempt waits longer, and 10 failures lock the account for 15 minutes (`ACCOUNT_TEMPORARILY_LOCKED`, `429`, with `Retry-After`).

Signing out, revoking a session, disabling an account and changing or resetting a password all take effect on the next request, because every request re-checks the session. Refresh tokens are single-use. If an old one is presented again, it was probably copied, so the whole session is ended.

### Routes

| Route | Purpose |
| --- | --- |
| `POST /signup` | Create an account (see above) |
| `POST /email-verification/confirm-code` | Confirm the email with `{email, code}` (the 6-digit code from the email) |
| `POST /email-verification/confirm` | Confirm the email with the link's `token` |
| `POST /email-verification/resend` | Send a new code and link |
| `POST /login`, `/refresh`, `/logout`, `/logout-all` | Sign in and out |
| `GET /me` | The signed-in user, with roles |
| `GET /sessions`, `DELETE /sessions/{id}` | See and sign out your devices |
| `POST /mfa/verify`, `/mfa/send-code` | Second sign-in step |
| `POST /mfa/enrollment/start`, `/mfa/enrollment/confirm` | Required 2FA setup during sign-in |
| `GET /mfa`, `POST /mfa/totp/start`, `/mfa/totp/confirm`, `/mfa/totp/remove`, `/mfa/recovery-codes` | Manage your authenticator app and recovery codes |
| `POST /password-reset/request`, `/password-reset/confirm` | Forgotten password (signs out every session) |
| `POST /password/change` | Change password (signs out your other sessions) |
| `GET /sso/providers` | Which of Google / Apple are set up |
| `GET /sso/{provider}/start` | Where to send the browser to sign in with Google or Apple |
| `POST /sso/{provider}/callback?code=&state=` | Finish provider sign-in (called by the web app's `/sso/callback/{provider}` page) |
| `POST /signup/sso` | Create the account for a new Google/Apple identity (`signup_token` + registration key or guardian code) |
| `GET /sso/identities`, `DELETE /sso/identities/{id}` | See and unlink your Google/Apple accounts |
| `GET /admin/accounts?email=` | Administrators: an account's sign-in status (locked, 2FA, sessions, linked providers) |
| `POST /admin/accounts/{id}/unlock`, `/mfa-reset`, `/sign-out` | Administrators: unlock, reset lost 2FA, sign out everywhere (each needs a `reason`) |

### Sign in with Google or Apple

1. `GET /sso/{provider}/start` returns `url`. Send the browser there. A short-lived cookie ties the attempt to this browser.
2. The provider sends the user back to the web app's `/sso/callback/{provider}` page with `code` and `state`. Apple posts to the API first (`/sso/apple/return`), which redirects to that page.
3. The page calls `POST /sso/{provider}/callback`. The answer has the same `status` values as `/login`, plus `signup_required`. A Google or Apple account the app hasn't seen before is linked to an existing account with the same confirmed email. If there is none, the page shows the signup form and sends it to `POST /signup/sso` with the `signup_token`. A registration key or guardian code is still required. Two-step verification applies as it does for passwords.

A provider is offered only once its credentials are set (see the settings below). Register these redirect URIs with the provider: Google `{PUBLIC_APP_URL}/sso/callback/google`, Apple `{API_PUBLIC_URL}/api/v1/auth/sso/apple/return`. In development a `simulated` provider is available instead. Its `code` is `email|full name|subject`.

### Account recovery by administrators

Administrators (`admin`, `superadmin`) can look up an account, unlock it after too many failed sign-ins, reset two-step verification for someone who lost their phone, and sign someone out everywhere. They can't act on their own account, and only a super administrator can act on a super administrator. Each action needs a reason and is recorded in the audit log.

### Emails in development

No email provider is connected yet. Outside production, emails (confirmation codes, sign-in codes, reset links) are printed in the API log instead of being sent. Look for `simulated email` in the uvicorn output.

### Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `REQUIRE_EMAIL_VERIFICATION` | `true` | Users must confirm their email before signing in |
| `MFA_REQUIRED_ROLES` | `["admin","superadmin"]` | Roles that must set up an authenticator app |
| `MFA_EMAIL_OTP_ENABLED` | `true` | Offer emailed codes as a backup second factor |
| `LOGIN_FREE_ATTEMPTS`, `LOGIN_LOCKOUT_THRESHOLD`, `LOGIN_LOCKOUT_MINUTES`, `LOGIN_MAX_DELAY_SECONDS` | `3`, `10`, `15`, `30` | Throttling |
| `EMAIL_VERIFICATION_HOURS`, `PASSWORD_RESET_MINUTES`, `MFA_TOKEN_MINUTES` | `48`, `30`, `5` | Link and code lifetimes |
| `ENV` | `development` | Set to `production` in production (stops printing emails, hides the simulated provider) |
| `API_PUBLIC_URL` | `http://localhost:3030` | This API's address as browsers reach it (for Apple's return URL) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | empty | Google sign-in credentials |
| `APPLE_CLIENT_ID`, `APPLE_TEAM_ID`, `APPLE_KEY_ID`, `APPLE_PRIVATE_KEY` | empty | Apple sign-in: Services ID, team, key id, and the `.p8` key's contents |

## Weekly workload heatmap (Feature 12)

The authenticated heatmap API provides daily workload cells and current-term weekly totals:

| Route | Purpose |
| --- | --- |
| `GET /api/v1/workload/heatmap?weeks=4&start=YYYY-MM-DD` | Daily estimated hours, intensity, load level, deadlines and contributing tasks for 1–16 weeks. `start` defaults to this week’s Monday. |
| `GET /api/v1/workload/term` | Weekly combined load for the active or next term, including the peak week. |
| `POST /api/v1/workload/import` | Admin/superadmin LMS sync: idempotently upsert one term/program snapshot, its courses, sections, enrolled students and published assessments. |

Students see their own enrolled sections. Staff results are scoped by section, program, department or institution role grants, and include combined cohort hours. Assessment effort is spread over the configured `workload.spread_days` (default 7); `workload.daily_thresholds` controls the returned load levels. The tables required for academic workload data are created by the latest Alembic migration.

An LMS sync should post its term, department, program, courses, sections (student emails) and assessments (stable `external_id`, due date, estimated hours and section codes) to `/api/v1/workload/import` using an admin or superadmin bearer token. Repeating the same snapshot updates existing records rather than duplicating assessments. The returned heatmap data is intended for the frontend UI.

Example import body:

```json
{
  "term": {"code": "2027S", "name": "Spring 2027", "start_date": "2027-01-11", "end_date": "2027-05-14"},
  "department_code": "CS",
  "department_name": "Computer Science",
  "program_code": "BSCS",
  "program_name": "BSc Computer Science",
  "courses": [{
    "code": "CS101",
    "title": "Introduction to Computing",
    "sections": [{"code": "A", "cohort_code": "2027", "student_emails": ["student@example.edu"]}],
    "assessments": [{"external_id": "cs101-a1", "title": "Assignment 1", "type": "assignment", "due_at": "2027-02-08T23:59:00+06:00", "estimated_hours": 5, "section_codes": ["A"]}]
  }]
}
```

## Deadline clashes and overload detection (Feature 13)

| Route / process | Purpose |
| --- | --- |
| `GET /api/v1/workload/clashes?term_id=<uuid>` | Return deadline clashes and daily/weekly overloads for the caller's visible student groups. Omitting `term_id` checks active and upcoming terms. |
| `POST /api/v1/workload/import` | Rechecks the term after imported deadlines are created or changed and returns findings in `deadline_checks`. |
| `POST /api/v1/workload/clashes/scan` | Admin/superadmin full institution scan; saves an idempotent result for the current UTC date. |
| Docker `deadline-worker` | Runs the same full institution scan once per UTC day and stores each term result in `deadline_scans`. |

Major deadline clashes use shared active enrollments and default to exams, projects and presentations on the same institution calendar day or within 24 hours. Workload is estimated hours spread across the configured `workload.spread_days`; daily overload compares that load with each student's daily availability and `workload.daily_thresholds.heavy_max`, while weekly overload compares with their weekly availability. Admins can use `PATCH /api/v1/auth/admin/institution/settings` with a `settings` object to set `timezone` (default UTC), `workload.daily_threshold_hours`, `clash.window_hours`, `clash.major_types`, `clash.suggestion_days`, and `workload.weekly_threshold_hours` (default 20). The lower of the institution cap and personal availability applies. Findings include affected student counts and lower-load date suggestions when a better date exists inside the term and suggestion window. The Exam Controller role (`exam_controller`) has read access and defaults to institution scope. Students retrieve their personal alerts through the API. The `/clashes` response is scoped to the student's own sections or the staff member's authorized sections/program/department.

## TODO: what still needs to be added or fixed

- [x] **Assign the role at signup.** Done in [backend/app/controllers/controls.py](backend/app/controllers/controls.py).
- [ ] **Add an endpoint for issuing keys.** Nothing in the API calls `issue_registration_key` yet. Add an admin-only route such as `POST /api/v1/admin/registration-keys`, plus routes to list and revoke keys.
- [x] **Fix `KEY_ALPHABET`.** `"LMS-F26-9XK72"` has only 11 distinct characters and includes `-`, which makes keys weak and hard to read. Use something like `"ABCDEFGHJKLMNPQRSTUVWXYZ23456789"`.
- [x] **Remove the `register` role,** which duplicates `registrar` and shares the `REG` prefix.
- [ ] **Decide whether `admin` and `superadmin` can self-sign up.** Right now anyone holding one of those keys can create an admin account.
- [x] **Stop logging raw codes.** The signup audit record stores the full `registration_key` and `guardian_code` in `meta`. Store only a hint instead.
- [x] **Staff `role_key`:** now taken from the key; sending it is optional.
- [x] **Import `Any`** (the code moved to [backend/app/controllers/roles.py](backend/app/controllers/roles.py)).
- [x] **Implement throttling.** `check_throttle` and `register_failure` are empty stubs, so codes can be guessed without limit.
- [x] **Store institution settings.** `institution_setting(db, inst_id, key)` reads `Institution.settings`, with defaults.
- [x] **Add tests** for signup, sign-in, sessions, two-step verification and passwords: [backend/tests/test_auth.py](backend/tests/test_auth.py).
- [ ] **Connect a real email provider** in `_deliver` in [backend/app/controllers/notifications.py](backend/app/controllers/notifications.py). This belongs to the notifications feature, not Feature 1. Until then nobody outside development receives codes.
- [x] **Let an administrator reset someone's two-step verification** (plus unlock and sign-out).
- [x] **Sign in with Google or Apple.** Built. It needs real credentials to try against Google and Apple.
