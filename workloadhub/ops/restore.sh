#!/usr/bin/env bash
# Restore a backup into an EMPTY database, verify the checksum first, then
# check the Alembic revision and row counts of key tables.
# Usage: TARGET_URL=postgresql://user:pass@host:5432/lms_restore ./restore.sh backup.dump
set -euo pipefail
FILE="${1:?backup file}"
sha256sum --check "$FILE.sha256"
pg_restore --no-owner --no-privileges --exit-on-error --dbname="${TARGET_URL:?set TARGET_URL}" "$FILE"
psql "$TARGET_URL" -Atc "SELECT 'alembic', version_num FROM alembic_version"
for t in users assessments submissions extension_requests audit_events; do
  psql "$TARGET_URL" -Atc "SELECT '$t', count(*) FROM $t"
done
