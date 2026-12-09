#!/usr/bin/env bash
set -euo pipefail

export PATH="/usr/local/bin:/usr/local/node22/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"
APP_DIR="/opt/servicedelivery"

git config --global --add safe.directory "$APP_DIR" || true

echo "[1/6] Respaldando base de datos antes de actualizar..."
/opt/servicedelivery/scripts/backup-db.sh

PREV_COMMIT=$(git -C "$APP_DIR" rev-parse HEAD 2>/dev/null || echo "none")
rollback() {
  echo "ERROR detectado durante la actualización. Ejecutando rollback..." >&2
  if [[ "$PREV_COMMIT" != "none" ]]; then
    git -C "$APP_DIR" reset --hard "$PREV_COMMIT" || true
  fi
  systemctl restart servicedelivery-api.service servicedelivery-scheduler.timer servicedelivery-sidecar.service || true
  exit 1
}
trap rollback ERR

echo "[2/6] Actualizando código desde Git..."
git -C "$APP_DIR" fetch --all
git -C "$APP_DIR" pull --ff-only

echo "[3/6] Sincronizando scripts y Sidecar..."
cp -rf "$APP_DIR/deploy/rocky10/scripts/"* /opt/servicedelivery/scripts/
chmod +x /opt/servicedelivery/scripts/*.sh
if [[ -d "$APP_DIR/sidecar" && -d "/opt/servicedelivery-sidecar" ]]; then
  cp -rf "$APP_DIR/sidecar/." /opt/servicedelivery-sidecar/
fi

echo "[4/6] Actualizando dependencias Python y compilando frontend..."
/opt/servicedelivery/venv/bin/pip install --upgrade /opt/servicedelivery/backend
if [[ -x "/opt/servicedelivery-sidecar/venv/bin/pip" ]]; then
  /opt/servicedelivery-sidecar/venv/bin/pip install --upgrade /opt/servicedelivery-sidecar
fi
if [[ -d "$APP_DIR/frontend" ]] && command -v npm >/dev/null 2>&1; then
  cd "$APP_DIR/frontend" && npm ci --no-audit --no-fund && npm run build
  chmod -R a+rX "$APP_DIR/frontend/dist"
  restorecon -Rv "$APP_DIR/frontend/dist" >/dev/null 2>&1 || chcon -R -t httpd_sys_content_t "$APP_DIR/frontend/dist" 2>/dev/null || true
fi

echo "[5/6] Ejecutando migraciones de base de datos..."
cd "$APP_DIR/backend"
set -a
# shellcheck disable=SC1091
source /etc/servicedelivery/servicedelivery.env
set +a
/opt/servicedelivery/venv/bin/alembic upgrade head

echo "[6/6] Reiniciando servicios y verificando salud..."
chown -R servicedelivery:servicedelivery /opt/servicedelivery /var/lib/servicedelivery /var/log/servicedelivery
chmod 755 /opt/servicedelivery /opt/servicedelivery/frontend
chmod -R a+rX "$APP_DIR/frontend/dist"
systemctl restart servicedelivery-api.service servicedelivery-scheduler.timer servicedelivery-sidecar.service

for i in $(seq 1 15); do
  if curl -fsS http://127.0.0.1:8000/api/v1/health >/dev/null 2>&1; then
    break
  fi
  sleep 1
  [[ "$i" -lt 15 ]] || { echo "API no respondió tras reiniciar" >&2; exit 1; }
done
curl -skf https://127.0.0.1/api/v1/health >/dev/null
echo "Actualización completada exitosamente ($(git -C "$APP_DIR" rev-parse --short HEAD))."
