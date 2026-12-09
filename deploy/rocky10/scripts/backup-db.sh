#!/usr/bin/env bash
set -euo pipefail

BACKUP_DIR="/var/lib/servicedelivery/backups"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
OUT_FILE="${BACKUP_DIR}/servicedesk_${TIMESTAMP}.dump"

mkdir -p "$BACKUP_DIR"
set -a
# shellcheck disable=SC1091
source /etc/servicedelivery/servicedelivery.env
set +a

PG_URL="${DATABASE_URL/postgresql+psycopg:/postgresql:}"
if ! pg_dump -Fc "$PG_URL" -f "$OUT_FILE" 2>/dev/null; then
  # Fallback local vía usuario postgres si pg_dump TCP no está disponible
  su - postgres -c "pg_dump -Fc servicedesk" > "$OUT_FILE"
fi
chmod 600 "$OUT_FILE"
echo "Backup creado: $OUT_FILE ($(du -h "$OUT_FILE" | awk '{print $1}'))"

# Retener últimos 14 días
find "$BACKUP_DIR" -name "servicedesk_*.dump" -mtime +14 -delete
