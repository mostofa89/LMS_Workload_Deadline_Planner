# Progress

**Rule 1: never push until told "push now". Rule 2: everyone's work goes in. Rule 3: Asif's frontend decides the look.**

| Now | |
|---|---|
| Part | 1, merge everyone's work |
| Stage | 2, merge the branches: started 2026-12-26 |
| Branch | `merge/joy-main` |

## Finished before this plan
Admin sign-in without two-step (`df3a228`), fixes B1 to B6 (`dccfd3b` to `2c014e4`), 33 browser tests (`0767755`), email settings in Docker (`a376e08`).

## Decisions
All nine questions are answered. See section 10 of `MERGE_PLAN.md`.

## Still open from before
- `test_an_old_password_hash_is_renewed_at_sign_in`: add `parallelism=1`?
- Sign-in slowdown: everyone behind the website shares one address
- `TOKEN_PEPPER` still has its public default (leave it for now)
- Email: the sender address in `.env` differs from the one in Part 4 of the prompt
