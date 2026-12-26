# Whose work is where

One row for every member, branch and feature. "Works" is filled in after it is merged and tested.

| Member | Branch | Work | Lives now | Goes to | Works |
|---|---|---|---|---|---|
| Mostofa Kamal | `joy`, `origin/joy` | F01 sign-in, F02 access control, F31 sign-up, F12 heatmap, F13 clashes, F19 boards, F22 early warning | `backend/app/` | stays | yes, 314 tests |
| Mostofa Kamal | `joy` | Frontend for those features, 33 browser tests | `frontend/app/` | `frontend/src/`, restyled | waiting for Stage 4 |
| Mostofa Kamal | `refactor/workloadhub`, `backup/before-rewrite` | Earlier version of the above | inside `joy` | nothing to do | yes |
| Fahim Abrar | `origin/feature/fahim` | F05 assessments | his branch | `backend/app/` | not merged |
| Fahim Abrar | `origin/feature/fahim` | F07 extensions, F08 late submissions | his branch | `backend/app/` | not merged |
| Fahim Abrar | `origin/feature/fahim` | F11 dashboard, F23 reports | his branch | `backend/app/` | not merged |
| Fahim Abrar | `origin/feature/fahim` | F20 announcements and discussions | his branch | `backend/app/` | not merged |
| Golam Sarwar Asif | `origin/asif/fullstack-feature-migration` | F03 profile, F04 courses, F06 calendar, F09 milestones, F10 estimates | his branch | `backend/app/` | not merged |
| Golam Sarwar Asif | `origin/asif/fullstack-feature-migration` | Frontend: design, 42 app pages | his branch | `frontend/src/` (the base) | not merged |
| Golam Sarwar Asif (with commits by Mostofa Kamal) | `origin/asif/backend-features` | WorkloadHub, F01 to F32, 4 commits newer than `main` | his branch | `backend/app/`, feature by feature | not merged |
| Golam Sarwar Asif | `origin/asif/workloadhub-integration`, `origin/main` | WorkloadHub in the shared repository | `workloadhub/` | `backend/app/`, feature by feature | waiting for Stage 3 |

The members are Mostofa Kamal (Joy), Golam Sarwar Asif and Fahim Abrar. The local branch `asifib` is empty and is left alone.

The state of each feature is in section 6 of `MERGE_PLAN.md`.
