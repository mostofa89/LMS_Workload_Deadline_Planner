#!/usr/bin/env bash
# Run the docker-compose topology as native processes (useful where images can't be
# built): migrate -> api, worker (default queue), worker-ml (ml queue), beat.
# Uses the repo-root .env exactly like Compose's env_file (values taken literally).
#   SMOKE_DB_URL     database to use (must contain "smoke"; it is migrated, not dropped)
#   SMOKE_REDIS_URL  redis URL (default redis://localhost:6379/3)
#   SMOKE_DIR        scratch dir for logs, models, uploads (default /tmp/lms-smoke)
# Usage: ops/smoke_stack.sh migrate|seed|up|ping|train|logscan|down
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
: "${SMOKE_DB_URL:?set SMOKE_DB_URL, e.g. postgresql+psycopg://postgres@localhost:5432/lms_smoke}"
case "$SMOKE_DB_URL" in *smoke*) ;; *) echo "Refusing: database name must contain 'smoke'"; exit 2;; esac
D="${SMOKE_DIR:-/tmp/lms-smoke}"
cd "$ROOT/backend"
while IFS= read -r line; do case "$line" in ""|\#*) ;; *) export "$line" ;; esac; done < "$ROOT/.env"
export LMS_DATABASE_URL="$SMOKE_DB_URL" LMS_REDIS_URL="${SMOKE_REDIS_URL:-redis://localhost:6379/3}"
export LMS_MODEL_DIR="$D/models" LMS_UPLOAD_DIR="$D/uploads" LMS_REPORT_DIR="$D/reports"
export LMS_PUBLIC_APP_URL=http://localhost:8002 LMS_ALLOWED_ORIGINS='["http://localhost:8002"]'
mkdir -p "$D/logs"
case "${1:-}" in
  migrate) LMS_ENV=production sh -c "alembic upgrade head && python -m app.seed roles" ;;
  seed)    LMS_ENV=development LMS_DEMO_SKIP_ML=1 python -m app.seed demo ;;  # demo data refuses production
  up)
    nohup uvicorn app.main:app --port 8002 --no-server-header > "$D/logs/api.log" 2>&1 &
    nohup celery -A app.controllers.tasks worker -Q default --concurrency 2 -n default@smoke --loglevel INFO > "$D/logs/worker.log" 2>&1 &
    nohup celery -A app.controllers.tasks worker -Q ml --concurrency 1 -n ml@smoke --loglevel INFO > "$D/logs/worker-ml.log" 2>&1 &
    nohup celery -A app.controllers.tasks beat -s "$D/celerybeat-schedule" --loglevel INFO > "$D/logs/beat.log" 2>&1 &
    ;;
  ping) celery -A app.controllers.tasks inspect ping --timeout 5 ;;
  train)  # ML training must go to the ml queue and be consumed only by worker-ml
    python - <<'PY'
from app.controllers.tasks import celery_app
r = celery_app.send_task("lms.train_model", args=["risk", None, 1500, 7, True], queue="ml")
print("trained candidate version", r.get(timeout=300), "(not activated)")
PY
    grep -q "lms.train_model.*succeeded" "$D/logs/worker-ml.log" && echo "PASS consumed by worker-ml"
    if grep -q "lms.train_model.*received" "$D/logs/worker.log"; then echo "FAIL default worker took ml task"; exit 1; fi
    echo "PASS default worker did not take it" ;;
  logscan)  # no secrets in any service log
    if grep -iE "authorization: *bearer|\"password\": *\"|refresh_token=|Demo-password" "$D"/logs/*.log; then
      echo "FAIL secret-like content in logs"; exit 1; fi
    echo "PASS no passwords, tokens or Authorization headers in $(ls "$D"/logs | wc -l) service logs" ;;
  down) pkill -f "port 8002" || true; pkill -f "@smoke" || true; pkill -f "celerybeat-schedule" || true ;;
  *) echo "usage: $0 migrate|seed|up|ping|train|logscan|down"; exit 2 ;;
esac
