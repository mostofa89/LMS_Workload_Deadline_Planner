#!/usr/bin/env bash
# Logical backup of the PostgreSQL system of record (custom format, compressed).
# Usage: DATABASE_URL=postgresql://user:pass@host:5432/lms ./backup.sh [/backups]
set -euo pipefail
OUT_DIR="${1:-./backups}"
mkdir -p "$OUT_DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
FILE="$OUT_DIR/lms-$STAMP.dump"
pg_dump --format=custom --no-owner --no-privileges --dbname="${DATABASE_URL:?set DATABASE_URL}" --file="$FILE"
sha256sum "$FILE" > "$FILE.sha256"
echo "$FILE"
