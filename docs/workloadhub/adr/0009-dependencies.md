# ADR-0009: Dependency choices

Status: Accepted (revised 2026-11-04). Backend part superseded by `docs/dependencies.md` on 2026-11-15

**Backend** (pinned in `backend/requirements.txt`): FastAPI 0.162 + Starlette, Uvicorn 0.34, Pydantic 2.11 +
pydantic-settings, SQLAlchemy 2.0 + Alembic 1.15 + psycopg 3 (PostgreSQL), argon2-cffi (Argon2id), PyJWT 2.15,
pyotp, cryptography 50 (Fernet at rest), redis 8.1 + Celery 5.6 (broker, Beat), openpyxl and reportlab (exports),
httpx; ML: scikit-learn 1.9, NumPy 2.5, pandas 3.1, SciPy 1.18, joblib 1.6. `pip-audit`: no known
vulnerabilities (versions were raised earlier after advisories in cryptography, python-multipart and starlette).

**Frontend** (exact versions in `frontend/package.json`): React 18.3 + React Router 7.18, Vite 7, TypeScript 5.9,
Tailwind CSS 4.3, shadcn/ui-style components on Radix primitives, Lucide 1.60, TanStack Query 5.104, Axios 1.20,
React Hook Form 7.90 + Zod 4.6, Recharts 3.10, FullCalendar 6.1, Framer Motion 14.4, sonner 2.0, Inter
(self-hosted via @fontsource). Testing: Vitest + Testing Library (jsdom), Playwright 1.63 + axe-core.

**Supply-chain rule.** Every npm package is pinned to an exact version at least two weeks old at the time of
pinning (no ranges), so a freshly published compromised release can't enter a build. `npm audit --omit=dev`
reports 0; dev tooling has 1 moderate advisory (minimatch via ESLint) whose fix is a major version younger than
two weeks and unsupported by ESLint 9: accepted and re-checked at the next ESLint release.

`.npmrc` sets `legacy-peer-deps=true` to avoid an npm 10 resolver crash on optional peer dependencies.
