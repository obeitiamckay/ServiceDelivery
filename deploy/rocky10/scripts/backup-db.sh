#!/usr/bin/env bash
set -euo pipefail

BACKUP_DIR="/var/lib/servicedelivery/backups"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
OUT_FILE="${BACKUP_DIR}/servicedesk_${TIMESTAMP}.dump"

mkdir -p "$BACKUP_DIR"
set -a
source /etc/servicedelivery/servicedelivery.env
set +a

PG_URL="${DATABASE_URL/postgresql+psycopg:/postgresql:}"
pg_dump -Fc "$PG_URL" -f "$OUT_FILE"
echo "Backup creado: $OUT_FILE"

# Retener últimos 14 días
find "$BACKUP_DIR" -name "servicedesk_*.dump" -mtime +14 -delete
