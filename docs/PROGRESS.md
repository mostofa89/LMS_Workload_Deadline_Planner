# Progress

**Rule 1: never push until told "push now". Rule 2: everyone's work goes in. Rule 3: Asif's frontend decides the look.**

| Now | |
|---|---|
| Part | 1, merge everyone's work |
| Stage | 3, move WorkloadHub into `backend/app/`: approved 2026-12-26, started |
| Branch | `merge/joy-main` |

## Finished before this plan
Admin sign-in without two-step (`df3a228`), fixes B1 to B6 (`dccfd3b` to `2c014e4`), 33 browser tests (`0767755`), email settings in Docker (`a376e08`).

## Stage 2
| Commit | What | Tests after it |
|---|---|---|
| `94854b2` | The plan files | - |
| `6413d56` | `asif/workloadhub-integration`: no file changes | - |
| `ab3fea6` | `asif/backend-features` into `workloadhub/` | backend 314, WorkloadHub 147 and 79 |
| `b40e1e7` | `feature/fahim` | backend 401, browser 25 of 33 |
| `d873531` | Fahim's addresses under `/api/v1` | backend 401 |
| `8e2038d` | `asif/fullstack-feature-migration` | backend 490, frontend 92, browser 25 of 33 |
| `603faa0` | Joy's status codes in Asif's features | backend 490 |

Eight browser tests fail. They failed before the merge too, and wait for Part 3.

The real database is still at `a8b9c0d1e2f3`. The merged backend needs `c0d1e2f3a4b5`. Both migrations were tried on a temporary copy of the real data: nothing stored changed, and going back works.

## Fixes before Stage 3
Eleven commits, `819ee1d` to `d815565`, for the gaps in Fahim's features (table in `TEAM_MERGE.md`), and `b807ee3` for the password test. Afterwards: 525 backend tests pass, none fail, and the API has the same 154 addresses.

## Decisions
All nine questions are answered. See section 10 of `MERGE_PLAN.md`.

## Open questions
- Migrate the real database? Not yet. Ask again after Stage 3, with a backup first and the steps to restore it.

## Still open from before
- Sign-in slowdown: everyone behind the website shares one address
- `TOKEN_PEPPER` still has its public default (leave it for now)
- Email: the sender address in `.env` differs from the one in Part 4 of the prompt
