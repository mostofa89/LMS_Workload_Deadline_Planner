# Whose work is where

One row for every member, branch and feature. "Works" is filled in after it is merged and tested.

| Member | Branch | Work | Lives now | Goes to | Works |
|---|---|---|---|---|---|
| Mostofa Kamal | `joy`, `origin/joy` | F01 sign-in, F02 access control, F31 sign-up, F12 heatmap, F13 clashes, F19 boards, F22 early warning | `backend/app/` | stays | yes |
| Mostofa Kamal | `joy` | Frontend for those features, 33 browser tests | `frontend/app/` | `frontend/src/`, restyled | waiting for Stage 4 |
| Mostofa Kamal | `refactor/workloadhub`, `backup/before-rewrite` | Earlier version of the above | inside `joy` | nothing to do | yes |
| Fahim Abrar | `origin/feature/fahim` | F05 assessments | `backend/app/` | stays, combined with WorkloadHub in Stage 3 | yes |
| Fahim Abrar | `origin/feature/fahim` | F07 extensions, F08 late submissions | `backend/app/` | stays, combined with WorkloadHub in Stage 3 | yes |
| Fahim Abrar | `origin/feature/fahim` | F11 dashboard, F23 reports | `backend/app/` | stays, combined with WorkloadHub in Stage 3 | yes |
| Fahim Abrar | `origin/feature/fahim` | F20 announcements and discussions | `backend/app/` | stays, combined with WorkloadHub in Stage 3 | yes |
| Golam Sarwar Asif | `origin/asif/fullstack-feature-migration` | F03 profile, F04 courses, F06 calendar, F09 milestones, F10 estimates | `backend/app/` | stays | yes, 88 tests |
| Golam Sarwar Asif | `origin/asif/fullstack-feature-migration` | Frontend: design, 42 app pages | `frontend/src/`, not shown yet | becomes the website in Stage 4 | builds, 92 tests |
| Golam Sarwar Asif (with commits by Mostofa Kamal) | `origin/asif/backend-features` | WorkloadHub, F01 to F32, 4 commits newer than `main` | `workloadhub/` | `backend/app/`, feature by feature | yes, 147 and 79 tests |
| Golam Sarwar Asif | `origin/asif/workloadhub-integration`, `origin/main` | WorkloadHub in the shared repository | `workloadhub/` | `backend/app/`, feature by feature | waiting for Stage 3 |

The members are Mostofa Kamal (Joy), Golam Sarwar Asif and Fahim Abrar. The local branch `asifib` is empty and is left alone.

The state of each feature is in section 6 of `MERGE_PLAN.md`.

## Where Asif's version replaces another one

| What | Before | Now |
|---|---|---|
| Assessments | Joy: belong to a course, linked to one or more sections | Belong to one section. Imported work for several sections gets one copy for each. Taking a section off hides its copy as a draft, and nothing is deleted |
| Counting | Joy: work for two sections counts once for staff | Counts once for each section |
| Course department | Joy: only through the program | Every course has one. A moved program takes its courses along |
| Term and department of a course | Fahim: any text | Must exist, by code or name. Otherwise 404 `TERM_NOT_FOUND` or `DEPARTMENT_NOT_FOUND` |
| Grades | Fahim: part of the submission | Their own table. His API answers are the same |
| Column names | Joy: `type`, `estimated_hours`. Fahim: others | `kind`, `estimated_effort_hours`, `release_at`, `max_marks`. API fields are the same |
| Colour of a new course | Joy: `#3b4fd8` | `#6366f1` |
| Links between tables | Joy, Fahim: by ID | Also check that both rows belong to the same institution |
| Addresses | Fahim: 21 without `/api/v1` | All start with `/api/v1` |
| Migrations | Fahim: 3, Asif: 5, with the same IDs | `b9c0d1e2f3a4` and `c0d1e2f3a4b5`. Both must recreate their local databases |
| Frontend commands | Joy: `npm test` runs the browser tests | `npm test` runs the unit tests, `npm run test:e2e` the browser tests, `npm start` the standalone server |

Kept from Joy: status codes and error format (Asif's features answered a broken rule with 422, now 400), the term status `closed`, terms of one day, longer codes, and program codes that are unique in the whole institution.

## To combine in Stage 3 and 4
- Courses, sections and enrollments can be managed in two ways: `/api/v1/academics/...` (Fahim) and `/api/v1/courses`, `/api/v1/sections` (Asif).
- A section's teacher is stored in two places: `instructor_id` (Fahim) and a role for the section (Joy, Asif).
- An approved extension moves the deadline in Asif's calendar and Fahim's dashboard, but not yet in Joy's heatmap and clash list.
- `exam_controller` (Joy) has no home page or menu in Asif's version.
- Asif's browser test (`frontend/e2e/`) needs WorkloadHub's demo sign-in.

## Gaps in Fahim's features, fixed

Each fix has its own commit. The tests are in `backend/tests/coursework/test_access.py`: 39 tests, all of which fail on the code from before the fixes.

| Commit | Who is refused now | Answer |
|---|---|---|
| `819ee1d` | Another institution: extensions, late policies, grades, waivers | 404 |
| `9fd86ac` | Another institution: discussions | 404 |
| `c2aa7c2` | Another institution: announcements, also posting into its courses, sections and programs | 404 |
| `c01026c` | Another institution: section reports | 404 |
| `97e435c` | Another institution: a student's dashboard and workload report (was 403) | 404 |
| `26118cc` | An instructor of another section: grading, waivers, late policies, extensions | 403 |
| `1585bc3` | An instructor or teaching assistant of another section: creating, changing and deleting assessments | 403 |
| `81ae1dc` | An instructor of another section: section reports | 403 |
| `8f3cda6` | A guardian, until the student agrees | 403 |
| `d815565` | Students, for work that is still a draft | 404 |

`eb5c859` does the opposite: the super admin was refused everywhere and is let in now.

A section that nobody teaches stays open to every instructor of the institution. Otherwise nobody could manage it.

### Noticed, not changed

These are all inside one institution. Stage 3 combines these features with WorkloadHub, which has a rule for each of them.

- Any instructor, coordinator or department head sees the dashboard of every student.
- Instructors and teaching assistants of other sections can read and moderate every discussion.
- Advisors can grade and approve extensions in every section.
- Students see the announcements of sections they aren't in.
- Enrolling a student who dropped the section answers "already enrolled".
