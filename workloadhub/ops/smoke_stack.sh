#!/usr/bin/env bash
# Run the docker-compose topology as native processes (useful where images can't be built):
# migrate -> api (:8002) + worker (python -m app.worker). Uses the repo-root .env like Compose's env_file.
#   SMOKE_DB_URL  database to use (must contain "smoke"; it is migrated, never dropped)
#   SMOKE_DIR     scratch dir for logs, models, uploads, reports (default /tmp/lms-smoke)
# Usage: ops/smoke_stack.sh migrate|seed|up|check|logscan|down
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
: "${SMOKE_DB_URL:?set SMOKE_DB_URL, e.g. postgresql+psycopg://postgres@localhost:5432/lms_smoke}"
case "$SMOKE_DB_URL" in *smoke*) ;; *) echo "Refusing: database name must contain 'smoke'"; exit 2;; esac
D="${SMOKE_DIR:-/tmp/lms-smoke}"
cd "$ROOT/backend"
while IFS= read -r line; do case "$line" in ""|\#*) ;; *) export "$line" ;; esac; done < "$ROOT/.env"
export LMS_DATABASE_URL="$SMOKE_DB_URL"
export LMS_MODEL_DIR="$D/models" LMS_UPLOAD_DIR="$D/uploads" LMS_REPORT_DIR="$D/reports"
export LMS_PUBLIC_APP_URL=http://localhost:8002 LMS_ALLOWED_ORIGINS='["http://localhost:8002"]'
mkdir -p "$D/logs" "$D/models" "$D/uploads" "$D/reports"
case "${1:-}" in
  migrate) LMS_ENV=production sh -c "alembic upgrade head && python -m app.seed roles" ;;
  seed)    LMS_ENV=development LMS_DEMO_SKIP_ML=1 python -m app.seed demo ;;  # demo data refuses production
  up)
    nohup uvicorn app.main:app --port 8002 --no-server-header > "$D/logs/api.log" 2>&1 &
    nohup python -m app.worker > "$D/logs/worker.log" 2>&1 &
    ;;
  check) SMOKE_PSQL_URL="${SMOKE_DB_URL/+psycopg/}" python "$ROOT/ops/smoke_async.py" ;;
  logscan) grep -hiE '"level": "(ERROR|CRITICAL)"|Traceback' "$D"/logs/*.log && exit 1 || echo "no errors in logs" ;;
  down) pkill -f "port 8002" || true; pkill -f "app.worker" || true ;;
  *) echo "usage: $0 migrate|seed|up|check|logscan|down"; exit 2 ;;
esac
