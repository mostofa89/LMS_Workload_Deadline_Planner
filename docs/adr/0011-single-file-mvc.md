# ADR-0011: One file per MVC layer

Status: Accepted (2026-11-05). Supersedes the per-module folder layout described in earlier documents.
Amended (2026-11-08): the backend files named below now live in `backend/app/models/`, `controllers/` and `views/` folders; see `mvc-architecture.md`.
Amended (2026-11-12): inside each layer file the code is now ordered by feature, not by domain: a SHARED section, then one
banner per feature F1 … F25, then the extra features (F26–F31, ML), and in `views.py` the `ROUTERS` list last. Every route
carries a `# Feature Fx` comment. The move kept behaviour unchanged: identical OpenAPI document, same route order wherever
two paths could match the same URL, all tests passing.

**Context.** The project owner asked for all models in one `models.py`, all views in one `views.py`, all
controllers in one `controllers.py` and all schemas in one `schemas.py`, for both backend and frontend.

**Decision.** The 19 backend modules were merged into single layer files, each divided into banner-marked
domain sections in the same order (admin … workload), with a note of the file each section came from. Former
support packages became single files too (`permissions.py`, `ml.py`, `services.py`, `tasks.py`,
`middleware.py`, `security.py`, `utils.py`, `config.py`, `database.py`, `seed.py`). The frontend follows the
same pattern (`models.ts`, `services.ts`, `controllers.tsx`, `views.tsx`, `components.tsx`, `schemas.ts`).
Behaviour and the public API are unchanged: every operation of the previous build still exists (verified by
diffing the OpenAPI documents), the database schema is unchanged by the move, and all tests pass.

**Consequences.** Fewer files to navigate for a course project and a single place per layer. The files are
large (`controllers.py` ≈ 9,500 lines, `views.py` ≈ 4,100), so editors' outline/symbol search is the way to
navigate; merge conflicts are more likely if several people edit the same layer at once. Layer rules
(`mvc-architecture.md`) are unchanged and still enforced in review.
