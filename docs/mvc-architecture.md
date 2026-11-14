# MVC architecture

V-model level 4 (module design). The backend has **one folder per layer**: `models/`, `controllers/` and
`views/`, each holding that layer's main file and its supporting code. Project infrastructure stays directly
in `backend/app/`. The frontend uses one file per layer (ADR-0011). Inside each main file, code is grouped into
clearly marked sections per domain, in the same order in every file, so "the controller for X" is always the
section named X.

## Backend (`backend/app/`)

| File | Layer | Contents |
|---|---|---|
| `models/models.py` | **Model** | All 74 SQLAlchemy 2 entities with relationships, constraints and indexes, grouped by domain |
| `views/views.py` | **View** | All FastAPI routes: one `APIRouter` per domain (`identity_router`, `courses_router`, …); HTTP in/out, capability check, commit, response schema. Holds only routers and route functions |
| `views/helpers/view_helpers.py` | View helpers | Non-endpoint code used by `views.py`: response serializers (`_*_out`), fetch-and-authorize guards, auth-cookie and WebSocket plumbing, shared `Depends`/type aliases (`P`, `DB`, `J`, `L`) |
| `views/schemas.py` | **View** (schema) | All Pydantic v2 request/response models (the API contract) |
| `controllers/controllers.py` | **Controller** | All business logic and use cases: validation beyond types, resource authorization, state transitions, notifications, audit, ML insight builders, personal models |
| `controllers/helpers/` | Controller helpers | Supporting functions split out of `controllers.py` so it keeps only the main use cases: `formatting.py` (pure formatters and small calculations), `errors.py` (error factories), `access.py` (permission checks such as `can_view`, `require_staff`), `queries.py` (read-only lookups, statement builders such as `assessments_list_stmt`, fetch-or-404 getters), `actions.py` (one-step audited actions such as `sign_out_everywhere`) |
| `controllers/permissions.py` | authorization | capability catalogue, 10 built-in roles, `Principal`, grants and scope SQL (`section_ids_stmt`, `can_on_section`, `advisor_level`, `guardian_fields`), dependency `require(cap)` |
| `controllers/ml.py` | ML framework | feature catalogues, labelled synthetic data, pipelines, gates, registry (SHA-256), explanations, drift, plain-language risk reasons |
| `controllers/services.py` | engines and adapters | pure workload/planner engines; email/SMS, SSO, calendar, storage and AI adapters (Simulated stand-ins); real-time event bus |
| `controllers/tasks.py` | background work | Celery app + Beat schedule, task bodies, post-commit enqueue |
| `middleware.py` | HTTP pipeline | request IDs/logging/metrics, security headers, body limit, Origin check, rate limiting |
| `security.py` | primitives | Argon2id, JWT, token digests, TOTP helpers, password policy |
| `config.py` · `database.py` · `utils.py` | infrastructure | settings with production refusal; engine/session; clock, errors, logging, pagination |
| `seed.py` | CLI | `python -m app.seed roles` · `bootstrap --slug S --name N` · `demo` |
| `main.py` | app factory | middleware order, router registration, health/readiness |

Domain sections, in the same order in `models.py`, `views.py`, `controllers.py` and `schemas.py`: admin,
advising, analytics, assessments, audit, collaboration, courses, dashboards, exams, extensions, identity
(incl. **signup**), integrations, ml (incl. **per-role insights and personal models**), notifications, planner,
search, support, users, workload.

## Rules

1. Views never contain business rules: parse, check the capability (`Depends(require("cap"))`), call one
   controller function, commit, map to a schema.
2. Controllers never import FastAPI request/response types; they raise typed errors (`utils.py`) that become
   the standard error envelope.
3. Models hold structure and invariants the database can enforce (unique, check, partial unique indexes,
   foreign keys with explicit `ondelete`).
4. Schemas are the only shapes that cross the API boundary; ORM objects never leak.
5. Pure rules (late policy, effort distribution, levels, planner, risk-reason wording) have no DB access and
   are unit-tested.
6. Imports point one way: `views → controllers → helpers → models/ml/services` (views may also call a helper
   directly, e.g. `actions.sign_out_everywhere`); `schemas` and `models` import nothing from the layers above
   them. Inside `controllers/helpers/` the order is `formatting`, `errors` → `access` → `queries` → `actions`;
   `view_helpers` belongs to the view layer (it may import `controllers`) and only `views.py` imports it. When a
   helper needs a controller function (for example `record` for audit), it imports it inside the function
   body to avoid a circular import.

## Layering check (2026-11-07)

A clean-up moved every remaining query, write and audit call out of `views.py` into `controllers.py`
(about 60 routes, among them the calendar, assessment and audit lists, SSO sign-in, rosters, reports,
course and section creation, guardian views and alerts). Behaviour and the API are unchanged; the full
backend suite passed after each step (272 tests, including a regression test for a
project-board listing bug found during the clean-up: `SELECT DISTINCT` over a JSON column had made
`GET /boards` return 500 since migration 0009).

Current state of the 328 routes in `views.py`:

- none build a query (`select`, `where`, `execute`, `scalars`), add or delete rows, or write audit events;
- 27 still load one record by id from the URL (`db.get`) and pass it to a controller, which is the
  documented way to resolve a path parameter;
- paging (`PageParams`, `paginate`, `apply_sort`) stays in the views because it's an HTTP concern; the
  helpers supply the scoped, filtered query (for example `queries.assessments_list_stmt`, `queries.audit_events_stmt`).

To re-check, look for `select(`, `.where(`, `db.add(`, `db.delete(` or `controllers.record(` inside
any route function in `views.py`; there should be none.

## Worked example: create a support ticket

```python
# schemas.py
class TicketIn(BaseModel):
    subject: str = Field(min_length=5, max_length=200)
    description: str = Field(min_length=10, max_length=5000)
    category: Category = "other"
    priority: Priority = "normal"
    extension_id: uuid.UUID | None = None

# views.py  (SUPPORT section)
@support_router.post("/tickets", response_model=schemas.TicketOut, status_code=201)
def create_ticket(body: schemas.TicketIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    t = controllers.support_create(db, p, body)
    db.commit()
    return _support_out(db, p, t)

# controllers.py  (SUPPORT section)
def support_create(db, p, body):
    if open_tickets(p) >= MAX_OPEN_PER_USER: raise TooManyRequests(...)
    if body.extension_id and not own_extension(p, body.extension_id): raise ValidationFailed(...)
    t = SupportTicket(...); t.events.append(TicketEvent(kind="created", ...)); db.add(t); db.flush()
    return t

# models.py  (SUPPORT section)
class SupportTicket(UUIDPk, Timestamps, Base): ...   # FK requester, status index, version column
```

## Frontend (`frontend/src/`)

| File | Layer | Contents |
|---|---|---|
| `models.ts` | Model | TypeScript types mirroring the API schemas |
| `services.ts` | Model access | Axios client (in-memory token, single-flight refresh, CSRF header) and every typed API function |
| `controllers.tsx` | Controller | auth session store, UI store, hooks (`useRealtime`, `useDashboard`, `useDebounce`, `useDocumentTitle`), query client |
| `views.tsx` | View | every page: sign-in, **sign-up**, the ten dashboards, feature pages, administration (incl. registration keys) |
| `components.tsx` | Reusable UI | design-system primitives, charts with table views, heatmap, **MLInsightCard** |
| `schemas.ts` | Validation | Zod form schemas (mirroring server limits) |
| `routes.tsx` · `permissions.ts` | Navigation | router with lazy pages and `RequireCap`; role-aware sidebar |
| `utils.ts` · `app.tsx` · `main.tsx` | Support | formatting/date helpers; providers; entry point |
| `test/` | Tests | Vitest unit tests |

TanStack Query hooks are the controller layer for server state; pages call them and render. Forms use React
Hook Form + Zod, while the server stays authoritative.
