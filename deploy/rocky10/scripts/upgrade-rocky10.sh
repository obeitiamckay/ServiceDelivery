#!/usr/bin/env bash
set -euo pipefail

APP_DIR="/opt/servicedelivery"
echo "[1/5] Respaldando base de datos antes de actualizar..."
/opt/servicedelivery/scripts/backup-db.sh

PREV_COMMIT=$(git -C "$APP_DIR" rev-parse HEAD || echo "none")
rollback() {
  echo "ERROR detectado durante la actualización. Ejecutando rollback..."
  if [[ "$PREV_COMMIT" != "none" ]]; then
    git -C "$APP_DIR" reset --hard "$PREV_COMMIT"
  fi
  systemctl restart servicedelivery-api.service servicedelivery-scheduler.timer
  exit 1
}
trap rollback ERR

echo "[2/5] Actualizando código desde Git..."
git -C "$APP_DIR" fetch --all
git -C "$APP_DIR" pull --ff-only

echo "[3/5] Actualizando dependencias Python y frontend..."
/opt/servicedelivery/venv/bin/pip install --upgrade /opt/servicedelivery/backend
if [[ -d "$APP_DIR/frontend" ]] && command -v npm >/dev/null 2>&1; then
  cd "$APP_DIR/frontend" && npm ci && npm run build
fi

echo "[4/5] Ejecutando migraciones de base de datos..."
cd "$APP_DIR/backend"
set -a; source /etc/servicedelivery/servicedelivery.env; set +a
/opt/servicedelivery/venv/bin/alembic upgrade head

echo "[5/5] Reiniciando servicios y verificando salud..."
systemctl restart servicedelivery-api.service servicedelivery-scheduler.timer
sleep 2
curl -fsS http://127.0.0.1:8000/api/v1/health >/dev/null
echo "Actualización completada exitosamente."
