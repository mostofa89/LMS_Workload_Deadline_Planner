# Backend rebuild: final report

Date: 2026-11-15. Branch `rebuild/fastapi` (local commits only). The FastAPI backend was rewritten from
scratch, frontend first, inside one package organised by numbered FEATURE sections. The frontend source, the
database schema and the existing data were not changed.

Recovery points made before anything was deleted: git tag `pre-rebuild` (3076272), branch
`wip/consolidation` (9a72498), and a `pg_dump` of the development database at
`backups/lms_dev-pre-rebuild-2026-11-15.dump`.

## 1. Frontend audit

- `frontend/src/lib/api-remote.ts` is the frontend's only data layer: 194 client methods. Every one maps to
  a served route (`contract-inventory.md`), and `tests/test_api.py` fails the build if the frontend calls a
  path the API doesn't serve.
- The screen routes under `/api/v1/app/*` return the camelCase shapes the components render. Other routes
  keep snake_case, as the client expects.
- Findings:
  - There is no `/reset-password` page, although the API sends reset links that point to it. The confirm
    endpoint is kept, so adding the page is a frontend-only change.
  - There is no button to activate a trained model. The rebuild adds an operator command for it
    (`python -m app.seed activate-models`).
  - The frontend never opened the old WebSocket, so it was removed.
  - Global search (F30) is built in the frontend from data it already loads and needs no route.

## 2. Feature registry

F01–F32 are listed in `feature-registry.md` with their OpenAPI tag, route count, main users and tests. Every
feature the frontend uses is implemented. F30 is frontend-only.

## 3. Architecture

`architecture.md`. The foundation modules (config, database, security, middleware, exceptions, constants,
utils) never import controllers, and helper modules never import `controllers.py`, so there are no circular
imports. Views parse, call one controller and commit; controllers only flush. One background process
(`python -m app.worker`) replaces Celery, Beat and Redis (ADR-0013).

## 4. Database

`database.md`. 84 tables, migrations 0001–0012, **no schema change and no data change** in the rebuild:
`alembic check` against `lms_dev` reports no differences between the models and the migrations. The
`job_runs` table, which already existed, is now the job ledger.

## 5. API

`api.md` (generated from the OpenAPI snapshot), `openapi.json`, and Swagger UI at `/api/v1/docs`: 199
operations on 172 paths, each tagged with its feature.

## 6. Additional features and changes

No new user-facing features. Operational additions: the worker and job ledger, the model activation command,
the frontend contract test, and a `backend/.env.example` for development. Removed because nothing in the
frontend used them: the WebSocket, Microsoft Entra/SAML placeholder sign-in rows, nightly ML risk scoring,
per-user models and five unused models.

## 7. Dependencies

`dependencies.md`. Removed celery, kombu, redis and pyotp, plus the explicit starlette and scipy pins (they
still come in through FastAPI and scikit-learn). `pip-audit`: no known vulnerabilities.

## 8. Testing (actual results)

`testing.md`. **115 passed** against PostgreSQL, including a test of the full specified user journey. ruff,
mypy and bandit are clean. The frontend's own lint, typecheck and 28 unit tests pass. Not run: Playwright E2E
(browsers not installed), Docker image builds, the rewritten stack smoke scripts, and the load test.

## 9. Integration

- The API against the real development database: ready, Swagger served, student screens respond in 5–40 ms.
- Every parameterless GET for every demo persona on seeded data: 814 requests and 0 server errors. The 294
  403s are roles correctly refused.
- With all 10 models trained and activated, all 11 persona cards score with the models, and all 11 chats
  answer.
- Next.js dev server → FastAPI: demo sign-in, data screens, and cookie + CSRF refresh all work through the
  Next proxy.

## 10. Startup

`README.md` (development and Docker), `backend/README.md` (commands), `installation.md`,
`deployment.md`. Compose now runs `db`, `migrate`, `api`, `worker`, `web` and `proxy`.

## 11. Directory tree

```text
backend/
  app/
    main.py  config.py  database.py  security.py  middleware.py  exceptions.py  constants.py  utils.py
    worker.py  seed.py
    models/models.py
    controllers/  controllers.py  controller_helpers.py  permissions.py  queries.py
                  formatting.py  workload_math.py  providers.py  ml.py
    views/        views.py  view_helpers.py  schemas.py
  migrations/     env.py  versions/0001…0012
  tests/          conftest.py  test_auth.py  test_features.py  test_api.py
  requirements.txt  requirements-dev.txt  pyproject.toml  alembic.ini  Dockerfile  .env.example  README.md
```

About 22,000 lines in `app/`.

## Bugs found and fixed during the rebuild

- Coordinators couldn't approve a deadline swap without `assessment.update`. They now share the reschedule
  path.
- A blank `LMS_JWT_SECRET=` line in a `.env` file counted as "set", so development signed tokens with an
  empty key. Blank secrets are now treated as unset (generated in development, refused in production).
- The ticket status change incremented the version twice.
- `FOR UPDATE` on a query with an outer join failed in grading; the lock is now limited to the submission row.
- The contract inventory generator missed the three download methods; it now counts them (194 methods).

## After the rebuild (2026-11-15)

- **Passkeys**: sign in with a fingerprint, face or device PIN (WebAuthn). Backend: 6 routes under
  `/api/v1/auth/passkeys`, migration 0013 (two new tables), 4 tests driving a software authenticator. Frontend: the
  sign-in page's passkey button and a Passkeys card in Settings → Security. Applied to `lms_dev` after a backup
  (`backups/lms_dev-pre-0013-2026-11-15.dump`).
- **Role-specific chat suggestions** for all 11 roles, led by a question about the person's own top item.
- **Sign-in design**: split screen with the keyhole still, breathing light layers, role cards marquee and
  entrance timeline on sign-in, sign-up, two-step verification and email confirmation; the app-wide theme
  (Google Sans, ink actions, hairlines, 8px corners) everywhere else. The landing page keeps its own palette.

## Known limitations and decisions for you

1. **The original full-stack brief named Celery, Redis and WebSockets** (ADR-0010). You chose the single
   worker for this rebuild; ADR-0013 records it. Say if the brief's wording still has to be met literally.
2. **Rate limits are per API process** and reset on restart. Run one API process, or enforce limits at Caddy.
3. **The built-in advisor role has `risk.read` at institution scope**, so advisors see the institution-wide
   at-risk list, not only their advisees. Kept as it was; narrowing it is a one-line role change that
   affects existing users.
4. **No model is active in `lms_dev`** (all versions there are candidates), so cards use the rule fallbacks
   until someone runs `python -m app.seed activate-models`. On demo data, the department-head model forecast a
   30% course average for a course at 70%: synthetic training data doesn't transfer well.
5. Not verified against real services: SMTP, Google/Apple sign-in, Google Calendar (see `oauth-setup.md`).
6. Training all 10 models takes about 100 seconds in the worker, and deliveries wait during that time.
