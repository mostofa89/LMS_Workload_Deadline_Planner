# Merge plan (Part 1, Stage 1)

Written 2026-12-26 on `merge/joy-main` at `14b6009`. Nothing was changed, merged or pushed. Every number comes from a scratch copy with temporary databases.

## 1. Branches

| Branch | Author | Last commit | Compared with `origin/main` | What it is |
|---|---|---|---|---|
| `merge/joy-main` = `joy` = `backup/joy-before-merge` | Mostofa Kamal | `14b6009` 26 Dec | 247 ahead, 0 behind | Backend for F01, F02, F12, F13, F19, F22, F31 and a Next.js frontend |
| `origin/joy` | Mostofa Kamal | `87978a7` 26 Dec | 246 ahead, 0 behind | The same without the last `.gitignore` commit |
| `origin/asif/fullstack-feature-migration` | GSAsif | `b153ee1` 26 Dec | 1 ahead, 0 behind | Asif's frontend moved to `frontend/`, and F03, F04, F06, F09, F10 added to `backend/` |
| `origin/feature/fahim` | FahimAbrar12 | `99fea32` 26 Dec | 6 ahead, 0 behind | F05, F07, F08, F11, F20, F23 added to `backend/` (no frontend) |
| `origin/asif/backend-features` | GSAsif, Mostofa Kamal | `020eaf9` 25 Dec | no shared history | The complete WorkloadHub app (F01 to F32), 4 commits newer than the copy in `main` |
| `origin/asif/workloadhub-integration` | GSAsif | `63cf370` 24 Dec | same files as `main` | Put WorkloadHub into `main` under `workloadhub/` |
| `origin/main` | GSAsif | `2a9324e` 24 Dec | - | Old shared backend and `workloadhub/` |
| `refactor/workloadhub` (local) | Mostofa Kamal | `8219ba7` 25 Dec | 12 ahead | Every commit is already in `joy` |
| `backup/before-rewrite` (local) | Mostofa Kamal | `397c505` 25 Dec | 12 ahead | Same files as `refactor/workloadhub` |
| `main`, `asifib`, `fahim`, `gsasif` (local) | Mostofa Kamal | old | 0 ahead | No work of their own. `asifib`, `fahim` and `gsasif` stop at the first commit |

`joy` already contains all of `origin/main`. There are also two old stashes: one is an early draft of the session model that `joy` now has, the other an early 17-line settings file from the first day. Both are left alone.

## 2. Folders, features, and whether they run

| Folder | Where | Features | Runs? | Routes | Tables |
|---|---|---|---|---|---|
| `backend/` | `joy` | F01, F02, F12, F13, F19, F22, F31 | yes | 86 | 38 |
| `backend/` | Fahim | F05, F07, F08, F11, F20, F23 on an older F01, F02, F31 | yes | 80 | 32 |
| `backend/` | Asif | F03, F04, F06, F09, F10 on an older F01, F31 | yes | 74 | 44 |
| `workloadhub/backend/` | `main`, `backend-features` | F01 to F32 | yes (own settings, Python 3.12) | 205 | 86 |
| `frontend/` | `joy` | Pages for its features | yes | - | - |
| `frontend/` | Asif | 42 app pages, dark mode, passkeys | yes, with the WorkloadHub backend | - | - |
| `workloadhub/frontend/` | `main` | Older copy of Asif's frontend | yes | - | - |

## 3. Tests

| Where | Result |
|---|---|
| `joy` backend | 314 pass, 1 fails (known: `test_an_old_password_hash_is_renewed_at_sign_in`, a mistake in the test's set-up) |
| `joy` browser tests | 25 pass, 8 fail (expected until Part 3) |
| `main`, `backend/` | no tests |
| `main`, `workloadhub/` | 145 backend and 28 frontend tests pass |
| Fahim | no tests |
| Asif `fullstack-feature-migration` | 88 backend and 92 frontend tests pass; `tsc`, lint and build pass |
| Asif `backend-features` | 147 backend and 79 frontend tests pass |

## 4. Which backend does Asif's frontend call?

It makes 199 different API calls. **60 exist in one of the shared `backend/` folders. 139 exist only in `workloadhub/backend/`.** With 3 file and report downloads, 142 routes must be brought into `backend/app/` for his whole frontend to work.

- Until then `NEXT_PUBLIC_FULL_LMS` (off by default) hides or simplifies some pages. With it on, his new branch looks the same as the old one on 17 of the 18 screens compared. The sign-in page differs only because it was captured during its opening animation.
- **Errors:** `backend/` answers `{"error": "text", "code": "..."}`. His client expects `{"error": {"message": "...", "code": "..."}}`, so every message would become "Request failed (400)".
- **Missing page:** "Forgot password" sends the email, but there is no page for the link in it. `joy` has one.

## 5. Conflicts

`git merge-tree` and a trial merge in a scratch clone:

| Merge | Conflicts |
|---|---|
| `origin/main` | none (already contained) |
| `asif/workloadhub-integration` | none |
| `asif/backend-features` into `workloadhub/` | none, result identical to his branch |
| `feature/fahim` | `main.py` 2, `models/__init__.py` 2, `models/model.py` 5, `views/__init__.py` 1, `docker-compose.yml` 1 |
| `asif/fullstack-feature-migration` | `controls.py` 2, `main.py` 2, `models/__init__.py` 1, `routes.py` 1, `tests/conftest.py` 1, and 8 frontend set-up files (`package.json`, lock file, `tsconfig.json`, `next.config.ts`, ...) |
| Fahim with Asif | `main.py`, `views/academic_routes.py` (same file name, different content) |

### Clashes Git does not show
1. **Migrations:** Fahim and Asif both used the IDs `c3d4e5f6a7b8`, `d4e5f6a7b8c9` and `e5f6a7b8c9d0` for different tables. Alembic can't run both.
2. **Tables** defined differently: `courses`, `sections`, `assessments` and `enrollments` (all three), `terms`, `programs`, `departments` (Mostofa, Asif), `submissions`, `due_date_overrides` (Fahim, Asif).
3. **Assessments** belong to a course in `joy` (linked to one or more sections) and to exactly one section in Fahim's, Asif's and WorkloadHub's code.
4. **Permissions:** 12 names in `backend/`, 50 in WorkloadHub. `exam_controller` exists only in `joy`.
5. **Addresses:** Fahim's extension, dashboard, discussion and report routes have no `/api/v1`, so no website can reach them.
6. Fahim's `.gitignore` ignores every `tests/` folder. That line must not come in.
7. Next.js is 16.5.3 in `joy` and 16.4.6 in Asif's frontend.

## 6. Same feature, built more than once

| Feature | Versions | Main differences |
|---|---|---|
| F01 sign-in | `joy`, WorkloadHub | `joy`: two-step rules per role, admin exemption, B4 to B6 fixes. WorkloadHub: passkeys, demo sign-in, 12-character passwords (`joy`: 8) |
| F02 access | `joy`, WorkloadHub | 12 against 50 permissions. `joy`: B1 to B3 fixes, custom roles, `exam_controller`. WorkloadHub: menu from the backend |
| F03, F04, F06, F09, F10 | Asif, WorkloadHub | Asif's are ports of WorkloadHub's |
| F04 courses, F05 assessments | Fahim, Asif, WorkloadHub | Fahim: create, edit, delete. WorkloadHub: publish, cancel, clash warnings |
| F07 extensions | Fahim, WorkloadHub | Fahim: request and review. WorkloadHub adds counter-offers, coordinator approval, withdrawal, advisor input |
| F08 late work | Fahim, WorkloadHub | Both: grace period, percent per day, maximum, cut-off, waiver. WorkloadHub adds files, a grading queue and separate grades |
| F11 dashboard | Fahim, WorkloadHub | Fahim: one summary. WorkloadHub: hours by course |
| F12 heatmap | `joy`, WorkloadHub | Different calculations and answers. `joy`: average per student and level for every day, up to 16 weeks from any Monday. WorkloadHub: also hours by course for a week, a month and the current year |
| F13 clashes | `joy`, WorkloadHub | `joy`: major work is decided by type. WorkloadHub: by type or by weight (15% or more). Both scan the whole term daily |
| F19 boards | `joy`, WorkloadHub | `joy`: one assignee per card, editable columns. WorkloadHub: several assignees, group chat, team roles |
| F20 announcements | Fahim, WorkloadHub | Fahim: threads per assessment, moderation. WorkloadHub adds likes, views, direct messages |
| F22 early warning | `joy`, WorkloadHub | `joy`: trained model, sharing with staff. WorkloadHub: rules only |
| F23 reports | Fahim, WorkloadHub | Fahim: direct download. WorkloadHub: built in the background, with history |
| F14 to F18, F21, F24 to F30, F32 | WorkloadHub only | Not in `backend/` yet (F30 is frontend only) |

## 7. Where files go

Base: `backend/app/` from `joy` (decision 1). Each feature gets one file per layer, as Fahim and Asif already do.

| Old file | New place | Action |
|---|---|---|
| `backend/app/**` in `joy` | same place | keep |
| Fahim `controllers/extensions.py`, `discussions.py`, `dashboard.py`, `reports.py` | `controllers/` | move, combine with WorkloadHub F07, F08, F20, F11, F23 |
| Fahim `controllers/academics.py` | `controllers/courses.py`, `controllers/assessments.py` | combine with Asif's |
| Fahim `views/*_routes.py`, `*_schemas.py` | `views/` | move, add `/api/v1`; `academic_routes.py` becomes `assessment_routes.py` |
| Fahim tables in `models/model.py` | `models/academic.py`, `models/extensions.py`, `models/discussions.py` | combine |
| Fahim `controls.py`, `roles.py`, `routes.py`, `schemas.py` (older F01, F02) | - | keep `joy`'s, after checking each difference |
| Fahim's 3 migrations | new migrations after `a8b9c0d1e2f3` | combine |
| Asif `controllers/calendar.py`, `courses.py`, `course_access.py`, `course_queries.py`, `estimates.py`, `milestones.py`, `profile.py`, `profile_navigation.py` | `controllers/` | move |
| Asif `models/academic.py`, `calendar.py`, `course_results.py`, `effort.py` | `models/` | move, combine `academic.py` with `joy`'s and Fahim's tables |
| Asif `views/*` | `views/` | move |
| Asif's 5 migrations | new migrations after `a8b9c0d1e2f3` | combine |
| Asif `tests/*` | `backend/tests/` | move; one shared `conftest.py` |
| WorkloadHub `controllers.py` and `controller_helpers.py`, F05, F07, F08, F11 to F29, F32 | `controllers/<feature>.py` | combine or move, one feature per commit |
| WorkloadHub `views.py`, `schemas.py` | `views/<feature>_routes.py`, `views/<feature>_schemas.py` | same |
| WorkloadHub `models.py`, tables missing in `backend/` | `models/<feature>.py` | same |
| WorkloadHub `ml.py`, `providers.py`, `workload_math.py`, `queries.py`, `formatting.py` | `controllers/` | move what the features use |
| WorkloadHub `permissions.py` | `controllers/roles.py` | combine (decision 4) |
| WorkloadHub `worker.py` jobs | `backend/app/worker.py` | combine |
| WorkloadHub `security.py`, `config.py`, `database.py`, `exceptions.py`, `middleware.py`, `seed.py` | - | keep `joy`'s, take over what is missing (passkeys, security headers, request limits) |
| WorkloadHub `backend/tests/` | `backend/tests/` | move with each feature |
| Asif `frontend/src/**` | `frontend/src/**` | keep: this is the base |
| `joy` `frontend/app/(account)/reset-password`, `alerts`, `early-warning`, `registration-keys`, `roles-permissions`, `users`, `projects`, `workload`, `settings`, `two-factor`, `verify-email`, `sso` | the matching page or a new one in `frontend/src/app/` | combine, restyled with Asif's components |
| `joy` `account.css`, `planner.css`, `_components/`, fonts, keyhole | - | replaced by Asif's design |
| `joy` `frontend/tests/`, `playwright.config.ts` | `frontend/e2e/` | combine with Asif's test |
| `workloadhub/docs`, `ops`, `screenshots` | decide at the end of Stage 3 | nothing deleted without your approval |

## 8. Database

- Your real database is at migration `a8b9c0d1e2f3` (`joy`). New migrations continue from there; no applied migration is edited.
- It has 100 assessments, each in exactly one section, so moving them to "one section each" loses nothing.
- Everything is tried on a temporary copy first. **I won't run a migration on your real database.** You get the command and a backup command when you decide.
- Fahim and Asif must recreate their local databases, because their migration IDs change.

## 9. Order of work

1. **Stage 2, merges** (tests after each): `origin/main` (nothing to do) → `asif/workloadhub-integration` → `asif/backend-features` into `workloadhub/` (keeps his 4 newer commits and all history) → `feature/fahim` → `asif/fullstack-feature-migration`. The last two need the table and migration decisions. Then stop and report.
2. **Stage 3, backend**, one feature per commit: shared tables and permissions → F03, F04, F06, F09, F10 → F05, F07, F08 → F11, F12, F13 → F19, F20 → F22, F23 → F14 to F18, F21 → F24 to F29 → F32 → passkeys.
3. **Stage 4, frontend:** Asif's frontend with every page on, the error format, the pages only `joy` has, the DeadlineX name.
4. **Final check**, then stop. Nothing is pushed.

## 10. Decisions (approved 2026-12-26)

1. The base backend is `backend/` from `joy`.
2. The frontend is `asif/fullstack-feature-migration`, with all pages switched on.
3. Each assessment belongs to exactly one section.
4. Keep the 12 permissions. Add finer ones only where a feature needs them.
5. Status codes, error codes and error format come from `joy`. Code moved from WorkloadHub uses them too, and Asif's frontend is adapted to read them. Everything else follows Asif's version where two versions differ: addresses, fields, calculations and pages. Every extra ability is kept, and each place where Asif's version replaces `joy`'s is listed in `TEAM_MERGE.md`. The security fixes and the role fix always stay.
6. Fahim's routes get `/api/v1`. Tests for his features are added before they change.
7. `joy`'s forgot-password page is kept, restyled in Asif's style.
8. The members are Joy (Mostofa Kamal), Asif and Fahim. The local branch `asifib` is empty and is left alone.
9. The `.md` plan files are committed, after a check that they hold no secrets.

Also: back up the real database before any migration, and ask before running one on it. Nothing is pushed. Work stops after Stage 2.
