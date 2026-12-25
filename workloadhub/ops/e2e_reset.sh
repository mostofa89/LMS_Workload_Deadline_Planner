#!/usr/bin/env bash
# Recreate the E2E database, migrate, sync roles and load demo data.
# Used by Playwright's global setup. Never point this at a real database.
set -euo pipefail
: "${LMS_DATABASE_URL:?set LMS_DATABASE_URL to the e2e database}"
case "$LMS_DATABASE_URL" in *e2e*) ;; *) echo "Refusing: database name must contain 'e2e'"; exit 2;; esac
DB_NAME="${LMS_DATABASE_URL##*/}"
ADMIN_URL="${LMS_DATABASE_URL%/*}/postgres"
ADMIN_URL="${ADMIN_URL/+psycopg/}"
psql "$ADMIN_URL" -qc "DROP DATABASE IF EXISTS \"$DB_NAME\" WITH (FORCE)" -c "CREATE DATABASE \"$DB_NAME\""
cd "$(dirname "$0")/../backend"
alembic upgrade head >/dev/null
python -m app.seed roles
python -m app.seed demo
