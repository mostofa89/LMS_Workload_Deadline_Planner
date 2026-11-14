#!/usr/bin/env bash
# Boots the E2E stack on a throwaway database: FastAPI in development demo mode on :8000 and the
# built Next.js standalone server on :3000 (which proxies /api/* to FastAPI). Then run
#   cd frontend && npm run test:e2e
# Never point this at a real database (ops/e2e_reset.sh refuses names without "e2e").
set -euo pipefail
: "${E2E_DATABASE_URL:?set E2E_DATABASE_URL (database name must contain e2e)}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export LMS_DATABASE_URL="$E2E_DATABASE_URL" LMS_REDIS_URL="${E2E_REDIS_URL:-redis://localhost:6379/3}"
export LMS_ENV=development LMS_DEMO_MODE=true LMS_COOKIE_SECURE=false LMS_RATE_LIMIT_ENABLED=false
export LMS_ALLOWED_ORIGINS='["http://127.0.0.1:3000","http://localhost:3000"]'
export LMS_MODEL_DIR="${TMPDIR:-/tmp}/wh-e2e/models" LMS_UPLOAD_DIR="${TMPDIR:-/tmp}/wh-e2e/uploads" LMS_REPORT_DIR="${TMPDIR:-/tmp}/wh-e2e/reports"
mkdir -p "$LMS_MODEL_DIR" "$LMS_UPLOAD_DIR" "$LMS_REPORT_DIR"
"$ROOT/ops/e2e_reset.sh"
cd "$ROOT/backend" && nohup "${E2E_PYTHON:-python}" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 > "${TMPDIR:-/tmp}/wh-e2e/api.log" 2>&1 &
cd "$ROOT/frontend" && PORT=3000 HOSTNAME=127.0.0.1 nohup node .next/standalone/server.js > "${TMPDIR:-/tmp}/wh-e2e/web.log" 2>&1 &
for _ in $(seq 1 60); do
  curl -sf http://127.0.0.1:3000/api/v1/auth/demo-mode | grep -q '"enabled":true' && echo "E2E stack ready" && exit 0
  sleep 1
done
echo "E2E stack did not start"; tail -20 "${TMPDIR:-/tmp}/wh-e2e/"*.log; exit 1
