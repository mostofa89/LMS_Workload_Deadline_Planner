# Backend refactoring report

Scope: every Python file in `backend/app/` (22 files, 7,464 lines, 385 functions), read in full before any change.
`controls` means `controllers/controls.py`.

Goal: cleaner code with the same behaviour. URLs, answers, status codes, checks, audit records, emails, saved data and
the database schema stay as they are.

## Result

All planned fixes below are done, except the ones listed under "Kept as it is". No commit had to be reverted, and no
existing test or snapshot was changed.

| Measure | Before | After |
| --- | --- | --- |
| Lines | 7,464 | 7,500 |
| Functions | 385 | 448 |
| Functions over 30 lines | 22 | 3 |
| Functions with more than 4 parameters (not counting `db`) | 25 (3 routes) | 11 (3 routes) |
| Functions nested more than 2 levels deep | 14 | 3 |
| Duplicate groups (section A) | 29 | 1 |
| Functions with missing type hints | 83 | 25 (23 are routes, see H3) |
| Type errors (mypy, run outside the project) | 28 | 2 |
| Lines over 120 characters | 23 | 0 |

The number of lines hardly changed: the space that unused and repeated code took up went to new function headers, type
hints and short descriptions.

### How it was checked

- Before the first change, 215 tests passed, and `/openapi.json` was saved. 59 new tests then recorded code that no test
  covered: sign-in, sign-up and token paths, email delivery, workload, boards, warnings and the worker.
- After every commit, all 274 tests ran and `/openapi.json` was compared with the saved copy. To save time, these runs
  used a cheaper password hash and a quicker way to empty the test database. The last code
  change was also tested without these shortcuts: 273 of 274 tests passed.
- **One new test fails with the real password hash:** `test_an_old_password_hash_is_renewed_at_sign_in`. Its set-up is
  wrong: Argon2 refuses 8 KiB of memory unless `parallelism=1` is given. It fails the same way on the code from before
  the refactoring, and the cheaper hash hid it. With the set-up corrected in a scratch copy, it passes on the old and
  the new code, and fails when the renewal is switched off. The test itself has not been changed yet.
- The tests cover 97.5% of the code, up from 93.8%.
- Old and new code answered the same generated requests for two institutions, about 5,600 in all. The answers and the
  saved rows were identical. About 3,500 of them were also searched for the other institution's name, and it
  never appeared.
- The tests use temporary databases. `.env` and the real database were not used.

### Removed

| What | Commit |
| --- | --- |
| Deadline reminders: `run_deadline_reminders`, four helpers and the email template. Nothing called them (see bug 8) | `66ab937` |
| `send_test_email`, `email_configuration_status` and the `email_test` template | `0f2b879` |
| `_deliver` and the `workload_alert` template | `4be1b2d`, `d9b82f8` |
| `MFAResetIn` and `TokenPair.session_id` | `4415cb0`, `6981d74` |
| Parameters, options and a return value nobody used | `a265149` to `2dd7d2a` |

To bring one back, run `git revert` with its commit.

### Split

| Before | After |
| --- | --- |
| `import_workload` | `_import_course`, `_enroll`, `_requested_sections` |
| `_cells` | `_spread_effort`, `_add_cards`, `_day_summary`, sharing a `Cohort` and a `DailyEffort` |
| `_deadline_analysis` | `_overload_alerts`, `_add_suggestions` |
| `_date_score` | `_clash_count`, `_peak_ratios` |
| `_student_warning` | `_count_signals`, `_explanations`, `_score_signals` |
| `early_warnings` | `_roster_observations` |
| `sso_sign_in` | `_provider_identity`, `_offer_signup` |
| `save_card` | `create_card`, `update_card` |
| `personal_warnings` | `personal_warnings`, `save_personal_warning` |
| `warning_shares` | `list_warning_shares`, `share_warning`, `revoke_warning_share` |
| `update_permission_override` | the same, and `reset_permission_override` |
| `_boards`, `_board`, `_board_and_card` | one function for reading and one for editing |

Smaller parts also came out of `signup`, `login`, `refresh`, `grant_role`, `confirm_email_verification_code`,
`_check_settings`, `_visible_sections`, `_find_clashes`, `deliver_email`, the worker and the risk model.

### Renamed

| Before | After |
| --- | --- |
| `p` (the caller) in `controls` | `actor` |
| `t`, `f`, `k`, `s`, `c`, `n`, `rt`, `ch`, `rc`, `sess`, `tpl`, `ctx` and similar | full words |
| `_team_sections` | `_enrolled_sections` |
| `_warning_admin` | `_require_admin` |

### Kept as it is

| What | Why |
| --- | --- |
| `issue_registration_key`, `create_session`, `grant_role`, `_deadline_analysis`, `risk_model.train` (parameters) | Tests or the key script call them this way |
| `issue_registration_key`, `grant_role` and `signup` are still over 30 lines | One straight list of steps; much of it is the parameter list and the row they save |
| "The account exists and is active" (A24) | Each place raises its own error, and the type checker needs the check for a missing user in place |
| `_visible_sections` and `_monitor_sections` | They look alike but use different grants and queries. Merging them could widen access |
| `_key_scope_id` and `_grant_scope_id` | Different scopes and messages |
| `refresh` and `logout` look up the token separately | Only `refresh` locks the row |
| Courses in the import, and the nightly scan's row | An update leaves a course's institution alone, and sets the scan's time by hand |
| The default of `workload.daily_threshold_hours` | It is "none" in the settings but "no limit" in the clash check |
| Audit records of sign-out, a reused token, a failed sign-in and feature 22 | Their fields differ from the shared ones (bugs 9 and 10) |
| Consent URLs of Google and Apple | Different parameters, and their order is part of the URL |
| `_HTML_STYLE` | Unused, but it is the styling that is missing from the emails (bug 7) |
| Three functions nested three levels deep | A student, a day and a task each need their own loop |
| Route names, parameters and return types; file names; stored texts such as `"active"` | See B17, D4, H3, F4 and F5 |

Two queries got smaller without changing an answer: the heatmap no longer reads user rows it did not use, and saving a
personal workload no longer reads the other saved ones.

# Findings

The lists as written before the first change, with the planned fixes. Line numbers refer to `89d7d46`.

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
| A17 | `controls` 1949, 2227 | Same joins for active enrollments | `_section_members` | medium |
| A18 | `controls` 2483, 2496, 2553, 2589 | "Find, create or update" written five times in the import | `_upsert` | medium |
| A19 | `controls` 2484–2636 (7 places) | `code.strip().upper()` | `_academic_code` | low |
| A20 | `controls` 2407–2424 | The daily and weekly overload loops | `_overloaded_students` | medium |
| A21 | `controls` 1998, 2288, 2341, 2346 | Counting study days back from a deadline, four times | `_study_days` | medium |
| A22 | `controls` 2052–2055 | Start of a day in UTC, three times | `_day_start` | low |
| A23 | `controls` 2041, 2097 | Loading the caller's user row | `_caller` | low |
| A24 | `controls` 596, 685, 744, 1008, 1086, `helpers` 57 | "The account exists and is active" | **kept**, see above | – |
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

# Commits

In order, on branch `joy`, after `89d7d46`.

| Commit | Change |
| --- | --- |
| `b062c50` | docs: list the refactoring findings for backend/app |
| `2298edc` | test: record sign-in, sign-up and token paths no test covered |
| `9e7211f` | test: record how emails are delivered |
| `9454937` | test: record workload, board, warning and worker paths no test covered |
| `66ab937` | refactor: remove the unused deadline reminders |
| `0f2b879` | refactor: remove the unused test email and mail status |
| `4be1b2d` | refactor: remove the unused _deliver |
| `d9b82f8` | refactor: remove the unused workload_alert template |
| `4415cb0` | refactor: remove the unused MFAResetIn |
| `6981d74` | refactor: remove the unused session_id from TokenPair |
| `a265149` | refactor: remove the unused now parameter of _grant_signup_role |
| `f03f30c` | refactor: remove the unused return value of _link_from_invite |
| `5805ee8` | refactor: make the database a required argument of user_capabilities |
| `a99e282` | refactor: remove the unused size option of human_code |
| `34ebb3d` | refactor: remove the unused length option of new_numeric_code |
| `b5dc36f` | refactor: remove the unused secret handling from _smtp_connect |
| `2dd7d2a` | refactor: make the HTML text a required argument of deliver_email |
| `5ab800f` | refactor: call the caller actor in the heatmap, clash and import functions |
| `1165045` | refactor: call the caller actor in the board functions |
| `170da59` | refactor: call the caller actor in the warning functions |
| `6d15815` | refactor: wrap a line that became too long |
| `b102cc0` | refactor: name the row key_row in issue_registration_key |
| `bb62669` | refactor: use full names in the session and sign-in functions |
| `d219456` | refactor: use full names in the two-step verification functions |
| `d2e462b` | refactor: use full names in the email confirmation and password functions |
| `35b8ecb` | refactor: use identity instead of ident in the single sign-on functions |
| `5afd95f` | refactor: use count instead of n in the account recovery functions |
| `2b586fe` | refactor: use full names for ids in the workload and import functions |
| `495f3c6` | refactor: use full names in the smaller modules |
| `5d88ce1` | refactor: add _user_by_email for the seven lookups of an account by address |
| `f948541` | refactor: add _record_security for audit records of a user's own account |
| `e3bd49c` | refactor: add _token_pair for sign-in and refresh |
| `fc09132` | refactor: add _authenticator_row for the two setup steps |
| `617a42e` | refactor: add _limit_email_requests for the two public email forms |
| `fe10702` | refactor: add _use_up_tokens for confirmation and reset links |
| `9bc3f53` | refactor: add _open_link for confirmation and reset links |
| `bc99e6c` | refactor: add _set_password for sign-up, reset and change |
| `91ea034` | refactor: add _record_admin for audit records of administrators |
| `707acc5` | refactor: give create_custom_role the request body |
| `fee77c7` | refactor: give create_user the request body |
| `8e1067a` | refactor: give issue_guardian_invite the request body |
| `ae8d0c4` | refactor: split resetting from updating permission overrides |
| `1d308b3` | refactor: extract one check per setting from _check_settings |
| `f428883` | refactor: keep the provider with the identity it confirmed |
| `3b705de` | refactor: introduce OAuthReturn for the code, state and binder |
| `3fecf34` | refactor: extract _provider_identity and _offer_signup from sso_sign_in |
| `76e043d` | refactor: flatten _user_for_identity with early returns |
| `b4ab134` | refactor: extract _signup_details from signup |
| `2fcaa9f` | refactor: give change_password the request body and the caller |
| `4ff71e0` | refactor: make _check_second_factor only check the code |
| `c89108e` | refactor: flatten _verify_totp |
| `4f367ad` | refactor: name the wait between two emailed codes |
| `0df766e` | refactor: extract _end_reused_session from refresh |
| `0eb8918` | refactor: extract _record_failed_login from login |
| `10932e8` | refactor: name the lifetime of the two-step token in _finish_sign_in |
| `6485258` | refactor: extract _emailed_code and _code_accepted from confirm_email_verification_code |
| `8bea006` | refactor: name the limits for guessed codes and sign-ins |
| `7b01cee` | refactor: name the limits of registration keys and guardian invites |
| `b7a15cf` | refactor: add institution_settings for the stored settings |
| `64a3233` | refactor: read the default settings from INSTITUTION_SETTING_DEFAULTS |
| `57009b0` | refactor: add user_not_found and term_not_found to the shared errors |
| `317466b` | refactor: add _caller for the user behind a heatmap request |
| `4f2ee08` | refactor: use one query for the caller's own sections |
| `58ed4a0` | refactor: extract _granted_sections from _visible_sections |
| `106e83b` | refactor: add _published_assessments for the heatmap and the clash checks |
| `09b27e6` | refactor: add _section_members for the heatmap and the clash checks |
| `3060c9a` | refactor: add _study_days for spreading hours over the days before a deadline |
| `a30f5b0` | refactor: add _day_start for local midnight in UTC |
| `f16d1cf` | refactor: introduce Cohort and DailyEffort for the heatmap |
| `ec891ae` | refactor: name the limits and levels of the heatmap |
| `5ea61f2` | refactor: lay out the long expressions of the term heatmap and the clash checks |
| `32f57e9` | refactor: extract _clash_alert from _find_clashes |
| `c9145c9` | refactor: let _overload_alert look up its date field |
| `360cecc` | refactor: add _overloaded_students for the daily and the weekly check |
| `aabdbf5` | refactor: extract _overload_alerts and _add_suggestions from _deadline_analysis |
| `4c6dd5b` | refactor: extract _clash_count and _peak_ratios from _date_score |
| `7cc131a` | refactor: add _academic_code for the codes in an LMS import |
| `fda1fa7` | refactor: add _upsert for the rows of an LMS import |
| `22eda99` | refactor: extract _enroll from _upsert_sections |
| `e09e06d` | refactor: extract _import_course from import_workload |
| `8c854b4` | refactor: add _institution_row for lookups within the actor's institution |
| `1a76275` | refactor: add _own_row for a user's own sessions and linked accounts |
| `15190b4` | refactor: use one administrator check for the LMS imports and advisor links |
| `3cdf641` | refactor: split reading a board from editing it |
| `c32661e` | refactor: split save_card into create_card and update_card |
| `235bfde` | refactor: give _access_rule the whole grant |
| `a678a9d` | refactor: split _student_warning into counting, explaining and scoring |
| `3202419` | refactor: introduce WarningFilter and extract _roster_observations from early_warnings |
| `1da6e1b` | refactor: split personal_warnings into reading and saving |
| `520c897` | refactor: extract _workload_values from _personal_result |
| `93e412d` | refactor: split warning_shares into listing, sharing and revoking |
| `e1612de` | refactor: wrap the long line in _match_observations |
| `2b89ac1` | refactor: add role_capabilities and build every role answer in _role_out |
| `0aa2b24` | refactor: add is_admin for the administrator roles |
| `56969d7` | refactor: add _keep_private for the answers that must not be cached |
| `1e3a94b` | refactor: extract _apple_name from sso_apple_return |
| `84f8fd3` | refactor: pull the code exchange of Google and Apple up into OidcProvider |
| `b8e4527` | refactor: use full names in sso and security |
| `bd620ff` | refactor: give the error classes default values instead of constructors |
| `2a1b62e` | refactor: use html.escape for the body of an email |
| `e0a5338` | refactor: extract _send_by_smtp from deliver_email |
| `8886fe6` | refactor: name the numbers in notifications, security and the worker |
| `f7eb72b` | refactor: extract _scan_succeeded from the worker's main loop |
| `a126f1a` | refactor: extract _outcome_row from _training_data |
| `28ec766` | refactor: extract _workload_training_data from train |
| `b9605d3` | refactor: name the scoring methods and the 42 days of the risk model |
| `0ff6275` | refactor: add type hints to the functions that build queries |
| `01b1c98` | refactor: add type hints to the board functions |
| `096f6c8` | refactor: add type hints to the personal workload and share functions |
| `c325f89` | refactor: add type hints to the risk model, emails, start-up and as_utc |
| `1fb18bf` | refactor: make the remaining type hints agree with the code |
| `2c1684a` | refactor: correct and add comments where the code did not explain itself |
| `5681848` | refactor: sort the imports |
| `04fab5b` | refactor: flatten _add_suggestions and _peak_ratios |
| `ca3264e` | refactor: extract _find_grant from grant_role |
| `b26eb2f` | refactor: extract _requested_sections from _upsert_assessments |
| `8dc789c` | refactor: wrap long lines and even out blank lines |
