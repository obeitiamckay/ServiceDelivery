#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# ServiceDelivery ITSM — Actualizador Autosuficiente para Rocky Linux 10
# Actualiza código, Node/npm, dependencias Python (backend+sidecar+crypto),
# scripts, unidades systemd, sudoers, migraciones Alembic, manuales KB y
# verifica salud con respaldo preventivo y rollback automático.
# ==============================================================================

export PATH="/usr/local/bin:/usr/local/node22/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"
APP_DIR="/opt/servicedelivery"
NODE_FALLBACK_VER="22.14.0"

git config --global --add safe.directory "$APP_DIR" || true

echo "[1/8] Respaldando base de datos antes de actualizar..."
/opt/servicedelivery/scripts/backup-db.sh

PREV_COMMIT=$(git -C "$APP_DIR" rev-parse HEAD 2>/dev/null || echo "none")
rollback() {
  echo "ERROR detectado durante la actualización. Ejecutando rollback..." >&2
  if [[ "$PREV_COMMIT" != "none" ]]; then
    git -C "$APP_DIR" reset --hard "$PREV_COMMIT" || true
  fi
  systemctl daemon-reload || true
  systemctl restart servicedelivery-api.service servicedelivery-scheduler.timer servicedelivery-sidecar.service || true
  exit 1
}
trap rollback ERR

echo "[2/8] Descargando última versión desde Git..."
git -C "$APP_DIR" fetch --all --prune
git -C "$APP_DIR" pull --ff-only

echo "[3/8] Verificando Node.js (>= 20) para compilación del frontend..."
NEED_NODE=0
if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
  NEED_NODE=1
else
  NODE_MAJOR="$(node -v | sed 's/^v//' | cut -d. -f1)"
  [[ "${NODE_MAJOR:-0}" -ge 20 ]] || NEED_NODE=1
fi
if [[ "$NEED_NODE" -eq 1 ]]; then
  echo "  Instalando Node.js v${NODE_FALLBACK_VER} en /usr/local/node22..."
  ARCH="$(uname -m)"
  NODE_ARCH="x64"
  [[ "$ARCH" == "aarch64" ]] && NODE_ARCH="arm64"
  curl -fsSL "https://nodejs.org/dist/v${NODE_FALLBACK_VER}/node-v${NODE_FALLBACK_VER}-linux-${NODE_ARCH}.tar.xz" -o /tmp/node22.tar.xz
  rm -rf /usr/local/node22
  mkdir -p /usr/local/node22
  tar -xJf /tmp/node22.tar.xz -C /usr/local/node22 --strip-components=1
  rm -f /tmp/node22.tar.xz
  export PATH="/usr/local/node22/bin:$PATH"
fi
echo "  Node $(node -v) / npm $(npm -v) OK."

echo "[4/8] Sincronizando scripts, unidades systemd, sudoers y Sidecar..."
mkdir -p /opt/servicedelivery/scripts
cp -rf "$APP_DIR/deploy/rocky10/scripts/"* /opt/servicedelivery/scripts/
chmod +x /opt/servicedelivery/scripts/*.sh

if [[ -d "$APP_DIR/deploy/rocky10/systemd" ]]; then
  cp -f "$APP_DIR/deploy/rocky10/systemd/"*.service /etc/systemd/system/ 2>/dev/null || true
  cp -f "$APP_DIR/deploy/rocky10/systemd/"*.timer /etc/systemd/system/ 2>/dev/null || true
  systemctl daemon-reload
fi

if [[ -d "$APP_DIR/deploy/rocky10/sudoers" ]]; then
  for sf in "$APP_DIR/deploy/rocky10/sudoers/"*; do
    [[ -f "$sf" ]] || continue
    base="$(basename "$sf")"
    if visudo -cf "$sf" >/dev/null 2>&1; then
      install -m 0440 "$sf" "/etc/sudoers.d/$base"
    fi
  done
fi

if [[ -d "$APP_DIR/sidecar" && -d "/opt/servicedelivery-sidecar" ]]; then
  cp -rf "$APP_DIR/sidecar/." /opt/servicedelivery-sidecar/
fi

echo "[5/8] Actualizando dependencias Python (Backend + Sidecar) y verificando imports..."
/opt/servicedelivery/venv/bin/pip install --quiet --upgrade pip setuptools wheel || true
/opt/servicedelivery/venv/bin/pip install --upgrade "$APP_DIR/backend"
/opt/servicedelivery/venv/bin/python -c \
  "import fastapi, uvicorn, sqlalchemy, psycopg, alembic, openpyxl, reportlab, ldap3, httpx, jwt, cryptography, bcrypt, oracledb; print('  Python deps OK (cryptography ' + cryptography.__version__ + ', oracledb ' + oracledb.__version__ + ')')"
if [[ -x "/opt/servicedelivery-sidecar/venv/bin/pip" ]]; then
  /opt/servicedelivery-sidecar/venv/bin/pip install --upgrade /opt/servicedelivery-sidecar
fi

# Asegurar Oracle Instant Client 19c Basic Light (solo si no existe aún, para Oracle 11g+ Thick Mode)
if [[ "$(uname -m)" == "x86_64" && ! -f /opt/oracle/instantclient_19/libclntsh.so.19.1 ]]; then
  echo "  Verificando Oracle Instant Client 19c (soporte CMDB Oracle 11g+)..."
  dnf install -y libaio libnsl unzip >/dev/null 2>&1 || true
  mkdir -p /opt/oracle
  for IC_VER in "1925000:19.25.0.0.0" "1924000:19.24.0.0.0"; do
    IC_DIR_VER="${IC_VER%%:*}"
    IC_FILE_VER="${IC_VER##*:}"
    IC_URL="https://download.oracle.com/otn_software/linux/instantclient/${IC_DIR_VER}/instantclient-basiclite-linux.x64-${IC_FILE_VER}dbru.zip"
    if curl -fsSL --connect-timeout 15 --max-time 120 "$IC_URL" -o /tmp/oracle-ic19.zip 2>/dev/null; then
      rm -rf /opt/oracle/instantclient_19_* /opt/oracle/instantclient_19
      unzip -qo /tmp/oracle-ic19.zip -d /opt/oracle
      rm -f /tmp/oracle-ic19.zip
      IC_EXTRACTED="$(ls -d /opt/oracle/instantclient_19_* 2>/dev/null | head -n 1 || true)"
      if [[ -n "$IC_EXTRACTED" ]]; then
        ln -sfn "$IC_EXTRACTED" /opt/oracle/instantclient_19
        echo "/opt/oracle/instantclient_19" > /etc/ld.so.conf.d/oracle-instantclient.conf
        ldconfig || true
        echo "  Oracle Instant Client 19c instalado en /opt/oracle/instantclient_19."
        break
      fi
    fi
  done
fi

echo "[6/8] Actualizando dependencias Frontend y compilando dist..."
if [[ -d "$APP_DIR/frontend" ]]; then
  cd "$APP_DIR/frontend"
  (npm ci --no-audit --no-fund || npm install --no-audit --no-fund)
  npm run build
  chmod -R a+rX "$APP_DIR/frontend/dist"
  restorecon -Rv "$APP_DIR/frontend/dist" >/dev/null 2>&1 || chcon -R -t httpd_sys_content_t "$APP_DIR/frontend/dist" 2>/dev/null || true
fi

echo "[7/8] Ejecutando migraciones Alembic y asegurando manuales KB nuevos..."
cd "$APP_DIR/backend"
set -a
# shellcheck disable=SC1091
source /etc/servicedelivery/servicedelivery.env
set +a
/opt/servicedelivery/venv/bin/alembic upgrade head
ALEMBIC_REV="$(/opt/servicedelivery/venv/bin/alembic current | head -n 1)"
echo "  Esquema Alembic: ${ALEMBIC_REV}"

# Sembrar solo manuales KB nuevos sin sobreescribir personalizaciones del administrador
/opt/servicedelivery/venv/bin/python - <<'PYEOF' || true
from sqlalchemy import select
from app.db.session import SessionLocal
from app.db.models import ServiceCatalog
from app.services.kb_manuals_seeder import seed_or_regenerate_kb_manuals

db = SessionLocal()
try:
    total_new = 0
    for cat in db.scalars(select(ServiceCatalog).where(ServiceCatalog.is_active.is_(True))):
        res = seed_or_regenerate_kb_manuals(db, cat.id, overwrite=False)
        total_new += res.get("created", 0)
    db.commit()
    print(f"  Manuales KB nuevos agregados: {total_new}")
finally:
    db.close()
PYEOF

echo "[8/8] Reiniciando servicios y verificando salud..."
chown -R servicedelivery:servicedelivery /opt/servicedelivery /var/lib/servicedelivery /var/log/servicedelivery
chmod 2775 /var/log/servicedelivery
mkdir -p /var/lib/servicedelivery-sidecar
chown -R servicedelivery-sidecar:servicedelivery-sidecar /var/lib/servicedelivery-sidecar
chmod 750 /var/lib/servicedelivery-sidecar
chmod 755 /opt/servicedelivery /opt/servicedelivery/frontend
chmod -R a+rX "$APP_DIR/frontend/dist"
systemctl enable --now servicedelivery-scheduler.timer >/dev/null 2>&1 || true
systemctl restart servicedelivery-api.service servicedelivery-scheduler.timer
if [[ "${SUDO_USER:-}" == "servicedelivery-sidecar" ]]; then
  # Evitar matar la propia petición HTTP del Sidecar: reiniciar en 3 segundos en segundo plano
  systemd-run --on-active=3s --unit=servicedelivery-sidecar-delayed-restart /usr/bin/systemctl restart servicedelivery-sidecar.service >/dev/null 2>&1 || \
    (nohup bash -c 'sleep 3 && systemctl restart servicedelivery-sidecar.service' >/dev/null 2>&1 &)
else
  systemctl restart servicedelivery-sidecar.service
fi
systemctl reload nginx || systemctl restart nginx

for i in $(seq 1 20); do
  if curl -fsS http://127.0.0.1:8000/api/v1/health >/dev/null 2>&1; then
    break
  fi
  sleep 1
  [[ "$i" -lt 20 ]] || { echo "API no respondió tras reiniciar" >&2; exit 1; }
done
curl -skf https://127.0.0.1/api/v1/health >/dev/null
echo "Actualización autosuficiente completada exitosamente ($(git -C "$APP_DIR" rev-parse --short HEAD) · ${ALEMBIC_REV})."
