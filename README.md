# DeadlineX

An academic workload and deadline planner: a FastAPI + PostgreSQL API in `backend/` and a Next.js website in `frontend/`.

[Watch the 20-second DeadlineX tour](media/deadlinex-tour.mp4) · [Download MP4](https://raw.githubusercontent.com/mostofa89/LMS_Workload_Deadline_Planner/main/media/deadlinex-tour.mp4)

## Screenshots

### Login portal and registration

| Login portal | Register an account |
| --- | --- |
| [![DeadlineX login portal with passkey and email sign-in](screenshots/public/login-1440.webp)](screenshots/public/login-1440.webp) | [![DeadlineX registration form for students, parents or guardians, and staff](screenshots/public/signup-1440.webp)](screenshots/public/signup-1440.webp) |

### Student dashboard

![DeadlineX student dashboard showing upcoming deadlines, risk estimates and weekly workload](screenshots/student/dashboard-1440.webp)

| Study planner | Workload |
| --- | --- |
| [![Study planner](screenshots/student/planner-1440.webp)](screenshots/student/planner-1440.webp) | [![Student workload](screenshots/student/workload-1440.webp)](screenshots/student/workload-1440.webp) |
| **Instructor dashboard** | **Administrator dashboard** |
| [![Instructor dashboard](screenshots/instructor/instructor-1440.webp)](screenshots/instructor/instructor-1440.webp) | [![Administrator dashboard](screenshots/admin/admin-1440.webp)](screenshots/admin/admin-1440.webp) |

### Mobile views

| Dashboard | Calendar | Study planner |
| --- | --- | --- |
| ![Mobile dashboard](screenshots/student/dashboard-360.webp) | ![Mobile calendar](screenshots/student/calendar-360.webp) | ![Mobile study planner](screenshots/student/planner-360.webp) |

[Browse all 320 screenshots across 12 roles and public pages](screenshots/README.md). All screenshots use demo data.

## Layout

| Path in `backend/` | What it holds |
| --- | --- |
| `app/main.py`, `config.py`, `database.py` | The application, its settings and the database connection |
| `app/models/models.py` | Every SQLAlchemy model |
| `app/controllers/controls.py` | Sign-up, sign-in, workload imports, heatmaps, deadline checks and early warnings |
| `app/controllers/security.py` | Errors, passwords and tokens, roles and permissions, settings, emails, audit records |
| `app/controllers/*.py` | One file per area: assessments, courses, calendar, dashboard, balancing, community, analytics, predictions, administration |
| `app/views/routes.py`, `views.py`, `schemas.py` | The addresses, the functions behind them, and the request and response bodies |
| `app/worker.py`, `jobs.py` | Nightly scans, reminders and other background jobs |
| `migrations/`, `scripts/`, `tests/` | Database changes, sample data and training scripts, tests |

In `frontend/`, `src/app/` holds the pages, `src/components/` their parts, `src/lib/` the API client and `tests/` the browser tests.

## Run it

You need Python 3.12 or newer, Node.js 20 or newer, and Docker.

```bash
# 1. Settings, the first time only: copy the template and fill in the secrets (see "Environment variables" below).
#    -n keeps an .env that you already have
cp -n .env.example .env

# 2. PostgreSQL and Redis
docker compose up -d db redis

# 3. Python packages
python -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements-dev.txt

# 4. Tables
alembic upgrade head

# 5. The API, on port 8080
cd backend && uvicorn app.main:app --reload --port 8080
```

In a second terminal, start the website and open <http://localhost:3000>:

```bash
cd frontend && npm install && npm run dev
```

Swagger UI is at <http://localhost:8080/docs>. `GET /api/health` says whether the API runs, and `GET /api/ready` whether it reaches its database. For the background jobs, run `python -m app.worker` from `backend/`.

**With Docker:** after step 4, `docker compose up -d --build` starts the API and the worker too.

### Try it with sample data

This uses its own database, so your data isn't touched. Run it from the repository root with the virtual environment active:

```bash
docker compose exec db createdb -U postgres deadlinex_demo
export DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5433/deadlinex_demo DEMO_MODE=true
alembic upgrade head
python backend/scripts/seed_demo.py     # prints the password of every sample account
cd backend && uvicorn app.main:app --port 8080
```

Start the website as above. The sign-in page now has a button for each role. You can also sign in with an email such as `student1@example.com`, `instructor1@example.com` or `admin1@example.com` and the printed password; staff other than administrators, registrars and teaching assistants set up an authenticator app first. `DEMO_MODE` works only in development.

### Tests

```bash
cd backend && pytest                                     # API, with a temporary PostgreSQL
cd frontend && npm test && npm run typecheck && npm run build
```

### Browser tests

`cd frontend && npm install && npm run test:e2e` signs in as each role in Google Chrome and uses the site like a person would. In VS Code, the Playwright Test extension runs the same tests. Every run starts its own API, site and temporary PostgreSQL with sample data, so your data is never touched. It needs the virtualenv above and PostgreSQL's `initdb` and `postgres` on the path. The tests build the site for their own API, so run `npm run build` again before `npm start`.

### Environment variables

Put these in `.env` at the repo root. The app doesn't start while a required secret is missing, too short or the old default.

| Variable | Example |
| --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://postgres:postgres@localhost:5433/lms_workload_planner` |
| `JWT_SECRET` | **required:** your own random string of at least 32 characters |
| `ENCRYPTION_KEY` | **required:** another random string of at least 32 characters. **If you change it, every authenticator app stops working.** |
| `JWT_AUDIENCE` | `lms-workload-planner` |
| `JWT_ISSUER` | `lms-api` |
| `TOKEN_PEPPER` | a random secret. **If you change it, every existing registration key stops working.** |
| `PASSWORD_MIN_LENGTH` | `8` |
| `ACCESS_TOKEN_MINUTES` | `15` |
| `REFRESH_TOKEN_DAYS` | `7` |
| `PUBLIC_APP_URL` | `http://localhost:3000` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM` | your mail server. While `SMTP_HOST` is empty, emails are only written to the log |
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
| `exam_controller` | `EXAM` | `staff` |
| `registrar` | `REG` | `staff` |
| `admin` | `ADM` | `staff` |
| `superadmin` | `SADM` | `staff` |
| `support` | `SUP` | `staff` |
| parent / guardian | none | `parent`. Uses a `guardian_code` from a student invite, not a registration key. |

These are defined in `ROLE_KEY_PREFIX` and `SIGNUP_KEY_ROLES` in [backend/app/controllers/security.py](backend/app/controllers/security.py).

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

### Getting a registration key

Keys aren't listed here, because this repository is public. Make your own:

1. Sign in as an administrator and open **Registration keys**.
2. Choose the role and press **Generate key**.
3. Copy the key at once: it is shown one time. It works for 14 days, for as many signups as the **Limit** box says (100 unless you change it). Use 1 for an administrator key.

On the sign-up form, the account type and role must match the key; otherwise it says "That signup key is for a different role". For a site on Render or Vercel, see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

Earlier versions of this file listed keys for a local demo database. They are still in the Git history, so revoke them there and never add them to another database.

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

An institution can let anyone join as a student: set `signup.student_key_required` to `false` with `PUT /api/v1/admin/settings/signup.student_key_required` and `{"value": false}`. Students then send `institution_id` instead of `registration_key`. Staff always need a key. These signups are limited to 5 for each address in 15 minutes, and stop for a while when an institution gets 100 new accounts in an hour.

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
| `REGISTRATION_KEY_REQUIRED` | No `registration_key` was sent for a staff signup, or for a student signup at an institution that requires one |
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
| `POST /email-verification/resend` | Send a new code and link (up to 5 in 15 minutes, then `429`) |
| `POST /login`, `/refresh`, `/logout`, `/logout-all` | Sign in and out |
| `GET /me` | The signed-in user, with roles |
| `GET /sessions`, `DELETE /sessions/{id}` | See and sign out your devices |
| `POST /mfa/verify`, `/mfa/send-code` | Second sign-in step |
| `POST /mfa/enrollment/start`, `/mfa/enrollment/confirm` | Required 2FA setup during sign-in |
| `GET /mfa`, `POST /mfa/totp/start`, `/mfa/totp/confirm`, `/mfa/totp/remove`, `/mfa/recovery-codes` | Manage your authenticator app and recovery codes |
| `POST /password-reset/request`, `/password-reset/confirm` | Forgotten password (signs out every session). Requests are limited like `resend` |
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

A provider is offered only once its credentials are set (see the settings below). Register these redirect URIs with the provider: Google `{PUBLIC_APP_URL}/sso/callback/google`, Apple `{API_PUBLIC_URL}/api/v1/auth/sso/apple/return`. In demo mode (`DEMO_MODE=true`, only with `ENV` `development` or `test`) a `simulated` provider is available instead. It signs in any email address without a check. Its `code` is `email|full name|subject`.

### Account recovery by administrators

Administrators (`admin`, `superadmin`) can look up an account, unlock it after too many failed sign-ins, reset two-step verification for someone who lost their phone, and sign someone out everywhere. They can't act on their own account, and only a super administrator can act on a super administrator. Each action needs a reason and is recorded in the audit log.

### Emails in development

While `SMTP_HOST` is empty, emails (confirmation codes, sign-in codes, reset links) are printed in the API log instead of being sent. Look for `simulated email` in the uvicorn output.

### Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `REQUIRE_EMAIL_VERIFICATION` | `true` | Users must confirm their email before signing in |
| `MFA_REQUIRED_ROLES` | `["admin","superadmin"]` | Roles that must set up an authenticator app |
| `MFA_EMAIL_OTP_ENABLED` | `true` | Email a sign-in code to people without an authenticator app, and offer it to the others as a backup. Set to `false` to insist on the app |
| `LOGIN_FREE_ATTEMPTS`, `LOGIN_LOCKOUT_THRESHOLD`, `LOGIN_LOCKOUT_MINUTES`, `LOGIN_MAX_DELAY_SECONDS` | `3`, `10`, `15`, `30` | Throttling |
| `EMAIL_VERIFICATION_HOURS`, `PASSWORD_RESET_MINUTES`, `MFA_TOKEN_MINUTES` | `48`, `30`, `5` | Link and code lifetimes |
| `ENV` | `development` | Set to `production` in production (stops printing emails, turns demo mode off) |
| `DEMO_MODE` | `false` | Sign in without a password, with the role buttons or the simulated provider. Only with `ENV` `development` or `test` |
| `API_PUBLIC_URL` | `http://localhost:8080` | This API's address as browsers reach it (for Apple's return URL) |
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

Use `GET /workload/clashes` to see current alerts. Students see their own workload. Instructors and coordinators see the sections or programs covered by their grants. Exam Controllers have read access across their institution by default.

### Endpoints

All paths below are relative to `/api/v1`. Send an `Authorization: Bearer <access_token>` header with each request.

| Method | Path | Access | Result |
| --- | --- | --- | --- |
| GET | `/workload/clashes` | Students and staff with workload access | Computes alerts for active and upcoming terms. Pass `?term_id=<uuid>` to select one term. |
| POST | `/workload/import` | Admin or superadmin with `courses.write` | Creates or updates deadlines and returns the full term’s findings in `deadline_checks`. See the [import example](#weekly-workload-heatmap-feature-12). |
| POST | `/workload/clashes/scan` | Admin or superadmin | Scans and saves results for all active and upcoming terms in the institution. No request body is needed. |
| PATCH | `/auth/admin/institution/settings` | Users with `institution.manage` | Updates the supplied rules for the institution. |

### Retrieve and interpret alerts

Set `ACCESS_TOKEN` to your access token.

```bash
API_BASE=http://localhost:8080/api/v1
curl -H "Authorization: Bearer $ACCESS_TOKEN" "$API_BASE/workload/clashes"
```

Each entry in `terms` contains an `id`, a term `code` and an `alerts` array. Use the `term_id` from an import response to request a single term. A term with no findings returns `"alerts": []`. If no term matches, the API returns HTTP 404 with `TERM_NOT_FOUND`.

| Alert type | Trigger | Fields to inspect |
| --- | --- | --- |
| `deadline_clash` | Two major deadlines share at least one actively enrolled student and fall on the same local day or within the configured window (24 hours by default). | `titles`, `course_codes`, `due_at`, `within_hours` |
| `daily_overload` | A student’s estimated effort exceeds their daily limit. | `date`, `hours`, `threshold_hours` |
| `weekly_overload` | A student’s estimated effort exceeds their limit for a week starting Monday. | `week_start`, `hours`, `threshold_hours` |

Each alert includes `affected_students`, `assessment_ids` and `assessments` (each one's `id`, `title`, `course_code` and `due_at`). For group overloads, `hours` and `threshold_hours` are totals across the affected students. The `suggestions` object maps each assessment ID to a proposed due timestamp or `null` when no better date was found. Suggestions never change a deadline automatically.

### Configure the rules

Send this example body to `PATCH /api/v1/auth/admin/institution/settings`. You can omit any keys you want to leave unchanged.

```json
{
  "settings": {
    "timezone": "Asia/Dhaka",
    "clash.window_hours": 24,
    "clash.major_types": ["exam", "project", "presentation"],
    "clash.suggestion_days": 7,
    "workload.spread_days": 7,
    "workload.daily_threshold_hours": 6,
    "workload.weekly_threshold_hours": 30
  }
}
```

The institution time zone defaults to UTC. By default, the detector treats exams, projects and presentations as major deadlines and searches up to seven days on either side of a deadline for a better date within the term.

The detector spreads estimated effort evenly across seven days by default, including the due date. It compares each student’s daily effort against their daily availability multiplied by `workload.daily_thresholds.heavy_max` (default 1.0). The optional daily cap can lower that limit. Weekly effort uses the lower of personal weekly availability and the institution cap (default 20 hours). For example, a student with four available hours per day still has a four-hour limit under the six-hour cap above.

### Nightly scans

The worker scans on startup and checks hourly for a new UTC date. Manual and scheduled scans update the same `deadline_scans` record for each term and UTC date. To inspect recent runs, use `docker compose logs --tail 20 deadline-worker`.

## Group project task boards (Feature 19)

Use the authenticated routes below with the prefix `/api/v1/workload`. Apply `alembic upgrade head` before starting the updated API. Students create a team within one section. Active student members can edit the board. Instructors and teaching assistants can monitor boards within their teaching grants, including comments, files and activity.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/boards/sections` | Find the signed-in student's section IDs. |
| POST | `/boards` | Create a board. The creator joins automatically. Supply other enrolled students' emails in `member_emails`. |
| GET | `/boards` | List accessible boards. |
| GET | `/boards/{board_id}` | Read members, ordered columns, cards, comments and attachment metadata. |
| PUT | `/boards/{board_id}/columns` | Replace the ordered layout. Preserve existing IDs when renaming or reordering. Omit the ID for a new column. Only empty columns can be removed. |
| POST | `/boards/{board_id}/cards` | Create a card in the first column or specify `column_id`. |
| PATCH, DELETE | `/boards/{board_id}/cards/{card_id}` | Change supplied fields, move a card by changing `column_id`, or delete it. |
| POST | `/boards/{board_id}/cards/{card_id}/comments` | Add a comment with `{"text":"Ready for review"}`. |
| POST | `/boards/{board_id}/cards/{card_id}/attachments` | Upload a multipart `file` of up to 5 MiB. |
| GET, DELETE | `/boards/{board_id}/cards/{card_id}/attachments/{attachment_id}` | Download or remove a file. |
| GET | `/boards/{board_id}/activity?offset=0&limit=50` | Read the newest actions first, including actor, timestamp and change details. |
| GET | `/calendar` | List dated project cards. Optional timezone-aware `start` (inclusive) and `end` (exclusive) filter deadlines. |

### Create a board and add a card

Send this body to `POST /boards` using a section ID from `GET /boards/sections` and your teammates' account emails.

```json
{
  "section_id": "11111111-1111-4111-8111-111111111111",
  "title": "Research project",
  "member_emails": ["teammate@example.edu"]
}
```

Use the returned board ID in `POST /boards/{board_id}/cards` and a member ID from the board response as the assignee.

```json
{
  "title": "Draft the methods section",
  "assignee_id": "22222222-2222-4222-8222-222222222222",
  "due_at": "2027-02-10T16:00:00+06:00",
  "estimated_hours": 3,
  "labels": ["Writing"],
  "checklist": [{"text": "Describe the sample", "done": false}]
}
```

New boards start with **To Do**, **In Progress**, **Review** and **Done**. Send a `columns` array of objects containing `id`, `name` and `done` to customize the layout. Set `done` to `true` for completed stages.

Dated cards appear on the team's calendar. Open cards appear on each member's heatmap on the local due date. Only the assignee receives the estimated hours. Completed cards stay on the calendar with `done: true` and leave the heatmap. Set `due_at` or `assignee_id` to `null` to clear that field. Editing a checklist or labels replaces the supplied list.

## Personal workload and student early warning (Feature 22)

Apply `alembic upgrade head` and use the bearer-authenticated routes under `/api/v1/workload/early-warning`. Start with the [workload import](#weekly-workload-heatmap-feature-12) to create the term, active enrollments and published assessments. Risk scores are computed when requested. No scheduled job is needed.

| Method and path | Purpose | Access |
| --- | --- | --- |
| `PUT /assignments` | Assign or revoke an advisor using `advisor_id`, `student_id` and the boolean `active`. | Admin or superadmin with `roles.write` |
| `POST /import` | Save up to 1,000 complete LMS observations for a term. | Admin or superadmin with `courses.write` |
| `GET /me` | Read one personal workload summary per assigned role. | Every signed-in user |
| `PUT /me/{role_key}` | Update your own weekly workload and return the new score. | Holders of the specified role |
| `GET /shares`, `PUT /shares` | View, create or renew temporary staff access to your academic summary. | Student |
| `DELETE /shares/{grant_id}` | Revoke a temporary share using its grant ID. | Student who created it |
| `GET /students` | List students by descending score with reasons and suggested actions. Filter by `level=High`, `Medium`, `Low` or `Unscored`. Use `offset` and `limit` (default 50, maximum 200). | See privacy rules below |
| `GET /students/{student_id}` | Retrieve one student's score and supporting reasons. | Same visibility as the list |

### Personal workload for every role

Use `GET /me` to find your assigned role keys and examples of relevant duties. Each role has a separate private snapshot. For example, an instructor could report grading work to `PUT /me/instructor` and use `PUT /me/advisor` for advising duties if they also have that role.

```json
{
  "overdue": 2,
  "completed": 10,
  "completed_late": 3,
  "planned_hours": 30,
  "available_hours": 20,
  "blocked": 1,
  "due_in_48h": 4
}
```

Report completions for the last seven days, open overdue and blocked tasks as of now, and planned hours and capacity for the next seven days. Missing or week-old snapshots return an unscored result. The latest snapshot replaces the previous one. Personal scores are visible only to the account holder.

All roles use the same workload scale. The separate `workload_policy.ubj` model approximates a policy of up to 30 points for overdue tasks, 20 for late completion frequency, 25 for excess hours, 15 for blocked work and 10 for imminent deadlines. It was trained on 52,416 generated examples. Rebuild it with `python backend/scripts/train_risk_policy.py --workload`. This index has no validation against real outcomes.

### Academic warnings

Both student reads accept an optional `term_id` and `days` (1–366, default 42). Without a term filter the window covers all accessible terms. The score considers published assessments whose effective deadline falls in that window. An approved `extended_due_at` moves the deadline used for the calculation.

### Sync progress from the LMS

Replace the sample term ID with the ID returned by the workload import. Match the student email, course code and assessment external ID to that import. Send timestamps with timezone offsets.

```json
{
  "term_id": "11111111-1111-4111-8111-111111111111",
  "observations": [
    {
      "student_email": "student@example.edu",
      "course_code": "CS101",
      "external_id": "cs101-a1",
      "observed_at": "2026-12-20T12:00:00+06:00",
      "submission_status": "submitted",
      "submitted_at": "2026-12-19T14:30:00+06:00",
      "tracked_hours": 1.5,
      "grade_percent": 74,
      "extension_requests": 1
    }
  ]
}
```

Each observation replaces the previous snapshot for that student and assessment. Send cumulative hours and request counts. Omitted measurements become unknown. An older observation returns HTTP 409. Use `submitted` with a submission timestamp, `not_submitted` for confirmed absence or `unknown` when submission data is unavailable. A pre-deadline observation alone never proves a missed deadline.

### XGBoost scoring

[train_risk_policy.py](backend/scripts/train_risk_policy.py) trains the XGBoost models and [controls.py](backend/app/controllers/controls.py) loads them. The controller first restricts observations to the caller's scope. Only five numeric features enter the model. Both student endpoints report `scoring_method` on each result.

| Method | Meaning |
| --- | --- |
| `xgboost_policy` | The bundled regression model approximates the scoring rules below using 6,464 generated examples. Its 0–100 index has no validation against real student outcomes. |
| `xgboost_outcomes` | An institution-specific classifier estimates whether the student will miss a deadline in the next 14 days. Its output is multiplied by 100 and rounded. It requires all five signals and a 42-day observation window. |
| `rules` | The selected model could not load. The API uses the deterministic rules and logs the error. |
| `unscored` | There are no usable measurements. Both score and level are null. |

The policy model runs by default, including when coverage is partial. Unavailable signals contribute no observed adverse evidence. Check `available_signals` and `last_observed_at` before interpreting a low score. Each explanation's `points` shows how much the rounded score drops when that signal alone is reset to zero. Interactions and the model baseline mean these values may not sum to the score.

### Train a model

Install `backend/requirements-dev.txt` locally. On macOS, XGBoost also needs the OpenMP runtime (`brew install libomp`). From the repository root, run `python backend/scripts/train_risk_policy.py` to regenerate the bundled policy model.

For outcome training, prepare a CSV with the following header and one row per historical 42-day snapshot. Keep identifiers out of the file.

```csv
missed_deadlines,late_frequency,low_tracking,grade_decline,extension_requests,missed_next_14d
```

Use confirmed miss counts, the late fraction from 0 to 1, two binary indicators based on the tracking and grade rules below, and the extension request count. Include only complete snapshots using data available at the cutoff. Label a confirmed missed deadline in the following 14 days as 1. Use 0 only with complete follow-up and a deadline to observe. The current LMS import overwrites earlier observations, so use historical exports to reconstruct snapshots. Keep later snapshots separate to evaluate performance and calibration before deploying.

```bash
python backend/scripts/train_risk_policy.py --csv /path/to/training.csv --output /tmp/candidate.ubj
```

After review, place the candidate in `risk-models/<institution-uuid>.ubj` and restart the API. Compose mounts this directory read-only. For local Uvicorn, set `RISK_MODEL_DIR` to its absolute path. Without an eligible institution model the API uses the bundled policy model.

### Interpret a warning

| Signal | Points |
| --- | --- |
| Missed deadlines | 15 per confirmed miss, capped at 30 |
| Late frequency | 20 times the fraction of recorded submissions that were late, rounded to the nearest integer with a minimum of 1 if any were late |
| Low tracking | 15 if logged hours total less than 25% of estimated hours for at least two assessments with positive estimates and tracking observed at or after the deadline |
| Declining grades | 20 if the later average falls by at least 10 percentage points in any course. Compare equal halves of distinct deadline averages, skipping the middle value when the count is odd. |
| Repeated extensions | 15 for two or more requests |

Scores map to **Low** for 0–29, **Medium** for 30–59 and **High** for 60–100. Suggested actions include a private meeting, a workload review and a support referral. The API never initiates these actions.

### Privacy and access

Academic summary access depends on the viewer's role, permissions and relationship to the student. For multiple roles the API combines authorized enrollments.

| Role | Academic summary access |
| --- | --- |
| Student | Own enrolled records with `workload.self`. |
| Parent or guardian | Active, verified and consented guardian link with `early_warning` in `permitted_fields` and `guardian.read`. |
| Instructor, teaching assistant | Assigned section with `courses.read`. Instructors also need `users.read`. |
| Coordinator, department head | Assigned program or department with `courses.read` and `users.read`. |
| Advisor | Active assignment, institution advisor grant, `advising.read` and student visibility of `aggregate` or `full`. |
| Exam controller, registrar, support, admin, superadmin | An explicit student share tied to the recipient's institution role grant. Exam controllers need `courses.read`. Others need `users.read`. |

To share your academic summary across enrolled courses, send `{"viewer_email":"staff@example.edu","role":"registrar","days":30}` to `PUT /shares`. Shares last 1–90 days and default to 30. Revoking a share removes that grant's access. Other valid grants remain independent. Shares never include the private weekly workload snapshot.

Responses contain summary reasons and omit raw grades, time logs and submission timestamps. Reads and administrative writes are audited. The endpoints do not send notifications.

## TODO: what still needs to be added or fixed

- [x] **Assign the role at signup.** Done in [backend/app/controllers/controls.py](backend/app/controllers/controls.py).
- [x] **Add an endpoint for issuing keys.** Administrators and registrars make them on the Registration keys page.
- [x] **Fix `KEY_ALPHABET`.** `"LMS-F26-9XK72"` has only 11 distinct characters and includes `-`, which makes keys weak and hard to read. Use something like `"ABCDEFGHJKLMNPQRSTUVWXYZ23456789"`.
- [x] **Remove the `register` role,** which duplicates `registrar` and shares the `REG` prefix.
- [ ] **Decide whether `admin` and `superadmin` can self-sign up.** Right now anyone holding one of those keys can create an admin account.
- [x] **Stop logging raw codes.** The signup audit record stores the full `registration_key` and `guardian_code` in `meta`. Store only a hint instead.
- [x] **Staff `role_key`:** now taken from the key; sending it is optional.
- [x] **Import `Any`** (the code moved to [backend/app/controllers/security.py](backend/app/controllers/security.py)).
- [x] **Implement throttling.** `check_throttle` and `register_failure` are empty stubs, so codes can be guessed without limit.
- [x] **Store institution settings.** `institution_setting(db, inst_id, key)` reads `Institution.settings`, with defaults.
- [x] **Add tests** for signup, sign-in, sessions, two-step verification and passwords: [backend/tests/test_auth.py](backend/tests/test_auth.py).
- [x] **Connect a real email provider.** Set the `SMTP_*` variables.
- [x] **Let an administrator reset someone's two-step verification** (plus unlock and sign-out).
- [x] **Sign in with Google or Apple.** Built. It needs real credentials to try against Google and Apple.
