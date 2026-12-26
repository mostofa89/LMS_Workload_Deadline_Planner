# Backend refactoring report

Scope: every Python file in `backend/app/` (22 files, 7,464 lines, 385 functions), read in full before any change.
Line numbers refer to the starting commit, `89d7d46`. `controls` means `controllers/controls.py`.

Goal: cleaner code with the same behaviour. URLs, answers, status codes, checks, audit records, emails, saved data and
the database schema stay as they are.

## Starting point

| Check | Result |
| --- | --- |
| Tests | 215 passed (real password-hash settings) |
| `/openapi.json` | saved, to compare after every commit |
| `git status` | only the uncommitted `workloadhub/` deletions, which stay out of every commit |

| Measure | Before |
| --- | --- |
| Lines | 7,464 |
| Functions over 30 lines | 22 |
| Functions with more than 4 parameters (not counting `db`) | 25, of which 3 are routes |
| Functions nested more than 2 levels deep | 14 |
| Functions with missing type hints | 83 |
| Duplicate groups (section A) | 29 |
| Type errors (mypy, run outside the project) | 28 |
| Lines over 120 characters | 23 |

## A. Duplicate code

| ID | Where | Problem | Planned fix | Risk |
| --- | --- | --- | --- | --- |
| A1 | `controls` 266, 683, 1007, 1042, 1085, 1187, 1644 | "Find a user by email" written seven times | `_user_by_email` | low |
| A2 | `controls` 535–953, 1017–1273 (14 places) | The same audit fields for something a person did to their own account | `_record_security` | low |
| A3 | `controls` 1342–1366, 1442–1591, 1618, 1671, 1707, 1837 (12 places) | The same audit fields for something an administrator did | `_record_admin` | low |
| A4 | `controls` 546, 603 | Building the token pair | `_token_pair` | low |
| A5 | `controls` 880, 908 | Same query for the authenticator row | `_authenticator_row` | low |
| A6 | `controls` 1004–1007, 1082–1085 | Limiting how often an email can be asked for, copied with renamed text | `_limit_email_requests` | low |
| A7 | `controls` 978, 1112 | "Older links stop working", once per token table | `_use_up_tokens` | low |
| A8 | `controls` 1026–1029, 1104–1107 | Finding and checking an emailed link, once per token table | `_open_link` | medium |
| A9 | `controls` 1115, 1130, 426 | Setting a password and its date | `_set_password` | low |
| A10 | `controls` 1282, 1459, 1700 | "Find it in my institution or 404" | `_institution_row` | medium |
| A11 | `controls` 638, 1265 | "Find it among my own or 404" | `_own_row` | medium |
| A12 | `controls` 1284, 1316, `roles` 204; `controls` 2124, 2458 | Two errors defined several times with the same text | shared factories in `exceptions.py` | low |
| A13 | `controls` 1902, 2620, 2989, `routes` 81 | The "is an administrator" check | `is_admin` in `roles.py` | medium |
| A14 | `controls` 2046, 2396, `roles` 121 | Reading an institution's settings | `institution_settings` in `roles.py` | low |
| A15 | `controls` 1924–1940, 2183–2189, 1863 | Default settings typed again next to `INSTITUTION_SETTING_DEFAULTS` | read the defaults from there | low |
| A16 | `controls` 2057, 2213 | Same joins for published assessments | `_published_assessments` | medium |
| A17 | `controls` 1949, 2227 | Same joins for active enrollments | `_active_enrollments` | medium |
| A18 | `controls` 2483, 2496, 2553, 2589 | "Find, create or update" written five times in the import | `_upsert` | medium |
| A19 | `controls` 2484–2636 (7 places) | `code.strip().upper()` | `_academic_code` | low |
| A20 | `controls` 2407–2424 | The daily and weekly overload loops | `_overloaded_students` | medium |
| A21 | `controls` 1998, 2288, 2341, 2346 | Counting study days back from a deadline, four times | `_study_days` | medium |
| A22 | `controls` 2052–2055 | Start of a day in UTC, three times | `_day_start` | low |
| A23 | `controls` 2041, 2097 | Loading the caller's user row | `_caller` | low |
| A24 | `controls` 596, 685, 744, 1008, 1086, `helpers` 57 | "The account exists and is active" | `is_active_user` | medium |
| A25 | `roles` 157, 191, `routes` 676 | A role's stored and built-in capabilities | `role_capabilities` | medium |
| A26 | `routes` 669, 683 | Building `RoleOut` twice | one `_role_out` | low |
| A27 | `sso` 125, 184 | Google and Apple exchange a code the same way | shared base class (Pull Up Method) | medium |
| A28 | `routes` 886–944 (7 places) | The `Cache-Control: private, no-store` header | `_keep_private` | low |
| A29 | `exceptions` 31–63 | Six error classes with the same constructor | class attributes for the defaults | medium |

## B. Long parameter lists and flags

| ID | Where | Problem | Planned fix | Risk |
| --- | --- | --- | --- | --- |
| B1 | `controls` 245 `signup`, 416 `_create_account`, 1181 `_user_for_identity` | Provider and identity always travel together | the identity carries its provider | medium |
| B2 | `controls` 1200 `sso_sign_in` | provider, code, state and binder travel together | `OAuthReturn` | low |
| B3 | `controls` 1124 `change_password` | session ID and IP both come from the caller | pass the caller | low |
| B4 | `controls` 1632 `create_user`, 1414 `create_custom_role`, 1722 `issue_guardian_invite` | Request fields unpacked one by one | pass the request body, as other functions do | low |
| B5 | `controls` 3306 `early_warnings` | 7 parameters | `WarningFilter` | low |
| B6 | `controls` 3262 `_student_warning` | `since` and `now` travel together | `WarningPeriod` | low |
| B7 | `controls` 3129 `_access_rule` | Four fields of one grant | pass the grant | medium |
| B8 | `controls` 1943 `_active_students`, 1968 `_spread_effort`, 2007 `_day_summary` | Students, sections and settings travel together | `Cohort` | medium |
| B9 | `controls` 2297 `_overload_alert` | `kind` decides `day_field` | look the field up | low |
| B10 | `controls` 2877 `_apply_card_changes` | Changes the card and writes the activity | split the two jobs | low |
| B11 | `controls` 803 `_check_second_factor` | Checks a code and writes the audit record | split the two jobs | medium |
| B12 | `controls` 2714 `_boards`, 2728 `_board`, 2908 `_board_and_card` | `edit` flag switches the access rule | separate functions for reading and editing | medium |
| B13 | `controls` 1536 `update_permission_override` | `reset` flag | `reset_permission_override` | low |
| B14 | `controls` 3443 `warning_shares`, 3398 `personal_warnings`, 2894 `save_card` | An optional argument switches between two or three jobs | one function per job | medium |
| B15 | `controls` 191 `issue_registration_key`, 517 `create_session`, `roles` 194 `grant_role`, `risk_model` 56 `train` | Long lists or a flag | **keep**: tests call these signatures | – |
| B16 | `audit` 13 `record`, `notifications` 189 `send_app_email`, `exceptions` 9 | Long lists | **keep**: keyword-only fields that map to one row or message | – |
| B17 | `routes` 401, 875, 893 | Long lists | **keep**: they are the API | – |

## C. Long, complex or deeply nested functions

| ID | Where | Problem | Planned fix | Risk |
| --- | --- | --- | --- | --- |
| C1 | `controls` 245 `signup` (62 lines) | Checks, account and audit record together | extract the audit record | low |
| C2 | `controls` 2615 `import_workload` (61) | Import loop and totals together | extract one course's import | medium |
| C3 | `controls` 2038 `_cells` (53) | Two queries, two kinds of work, the summary | extract the assessment and card parts | medium |
| C4 | `controls` 2388 `_deadline_analysis` (52) | Five steps in one function | extract overloads and suggestions | medium |
| C5 | `controls` 191 `issue_registration_key` (52), `roles` 194 `grant_role` (50) | Checks, row and audit record together | extract the limits check and the lookup | low |
| C6 | `controls` 2204 `_load_tasks` (48), 1876 `_visible_sections` (46) | Several queries in one function | extract one function per query | medium |
| C7 | `controls` 3262 `_student_warning` (42), 2325 `_date_score` (42) | Scoring steps mixed together | extract the steps | medium |
| C8 | `controls` 1035 `confirm_email_verification_code` (37), 570 `refresh` (34), 678 `login` (33), 1200 `sso_sign_in` (32) | Failure handling hides the main path | extract the failure or lookup part | medium |
| C9 | `controls` 1794 `_check_settings` (31) | One block per setting | one check per setting, same order | medium |
| C10 | `controls` 749, 1181, 2259, 2278, 2545, 2877; `routes` 378; `notifications` 126; `risk_model` 28; `worker` 35 | Nested more than two levels | early return, `continue` or extract | medium |

## D. Naming

| ID | Where | Problem | Planned fix | Risk |
| --- | --- | --- | --- | --- |
| D1 | `controls` 1876–3460 | The caller is `p` in half the file and `actor` in the other half | `actor` everywhere in `controls` | low |
| D2 | `controls` 191–1121 | `t`, `f`, `k`, `s`, `c`, `n`, `rt`, `ch`, `rc` | full words | low |
| D3 | `throttle`, `sso`, `notifications`, `roles`, `helpers`, `config`, `security` | `s`, `r`, `tpl`, `ctx`, `ur`, `ov`, `val`, `sess` | full words | low |
| D4 | `routes` | `p` for the caller | **keep**: it is a FastAPI route parameter | – |

## E. Comments and F. Other smells

| ID | Where | Problem | Planned fix | Risk |
| --- | --- | --- | --- | --- |
| E1 | `notifications` 11 | Names a page, `/api/v1/admin/email/status`, that does not exist | correct it | low |
| E2 | `roles` 43 | The comment describes a different constant | move it | low |
| E3 | `controls`, `main`, `model` | No module description | add one line each | low |
| F1 | `controls` 313–1040 | Attempt limits (50, 10, 5) and times (30 s) typed in place | named constants | low |
| F2 | `controls` 2017, 2195, 2265, 2366, 2411, 3240, 3272, 3355 | Unexplained numbers in the workload and warning rules | named constants | low |
| F3 | `controls` 2133 | The order of the load levels is written inside a `max(...)` call | named order | low |
| F4 | `controls` (3,460 lines) | Large module | **keep**: file names must not change | – |
| F5 | everywhere | `"active"`, `"published"`, `"student"` as plain text | **keep**: they are stored values, and constants would only repeat them | – |

## G. Unused code

Searched: `backend/` (app, tests, worker, seed script, migrations), `frontend/`, `README.md`, and names used as text.

| ID | Where | What | Risk |
| --- | --- | --- | --- |
| G1 | `notifications` 248–318 | `run_deadline_reminders`, its four helpers and its template. Nothing calls it, and the URL in its description does not exist | low |
| G2 | `notifications` 163, 224 | `send_test_email`, `email_configuration_status` and the `email_test` template | low |
| G3 | `notifications` 56, 158 | `workload_alert` template and `_deliver` | low |
| G4 | `schemas` 82 | `MFAResetIn` | low |
| G5 | `controls` 108 | `TokenPair.session_id` | low |
| G6 | `controls` 437, 452 | Unused `now` parameter; unused return value of `_link_from_invite` | low |
| G7 | `roles` 147, `formatting` 20, `security` 94, `notifications` 120, 126 | Options no caller uses | low |

## H. Hygiene

| ID | Where | Problem | Planned fix |
| --- | --- | --- | --- |
| H1 | `config`, `controls`, `models/__init__`, `model`, `schemas` | Unordered imports | sort them |
| H2 | `controls`, `risk_model`, `helpers`, `main` | Missing type hints | add them |
| H3 | `routes` 748–942 (23 routes) | Missing return types | **keep**: FastAPI would add them to `/openapi.json` |
| H4 | `database` 20 | `as_utc` always looks as if it could return nothing, which causes most of the type errors | describe both cases |
| H5 | 23 lines | Longer than 120 characters | wrap them |

## I. Report only, not fixed

Marked **confirmed** when I ran it against a temporary database, otherwise found by reading.

### Security

1. **Confirmed.** An administrator can make themselves a super administrator (`grant_role`) or issue a registration key
   for that role. Both roles hold the same capabilities, so the escalation check passes, although other checks protect
   super administrators from administrators.
2. **Confirmed.** Support staff can reset an administrator's two-step verification, and a registrar can disable an
   administrator. Only super administrators are protected (`_recovery_target`).
3. **Confirmed.** Wrong codes and passwords are not limited for signed-in users: setting up, removing or regenerating
   two-step verification, and changing the password.
4. The `simulated` sign-in provider accepts any email address and is on unless `ENV=production`. The default is
   `development`, so a server that forgets this setting lets anyone sign in as anyone (`sso.Simulated`).
5. `JWT_SECRET` and `TOKEN_PEPPER` have public default values that also work in production. `ENCRYPTION_KEY` gets a new
   random value at every start when it is not set, which makes saved authenticator secrets unreadable.

### Bugs

6. **Confirmed.** `signup.*` settings are not checked. A domain list sent as text is read letter by letter, so no
   student can sign up.
7. Emails are sent without their styling: `_HTML_STYLE` is defined but never put into the message.
8. The deadline reminders were never connected. They also crash when an assessment names no section, and would include
   drafts and students who dropped the section.
9. Signing out writes an audit record without the institution, unlike every other sign-in record.
10. Audit records of feature 22 (warnings viewed, shared, imported) do not store the IP address.
11. Someone who is both a student and a teacher sees only their own heatmap.
12. If one institution fails in the nightly scan, the results of all of them are lost.

Known from before and still there: workload limits accepted in the wrong order; the daily hour limit cannot be cleared
once set; a refused session refresh leaves the cookies; any text is accepted as a user's time zone, and some of it breaks
the heatmap; the term view uses UTC while the heatmap uses the user's day; a wrong password when removing two-step
verification looks like an ended session; an administrator without an institution gets a 401 for a new key; three error
formats.

### Unhandled errors and slow queries

13. Two requests at the same moment for the same email, key or import can break a unique rule in the database and
    answer 500.
14. The import runs one query per section, student and assessment (N+1). So do `set_advisor_link`, for its two checks,
    and the nightly scan, per term.
