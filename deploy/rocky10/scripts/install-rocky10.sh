#!/usr/bin/env bash
set -euo pipefail

# Instalador completo para Rocky Linux 10 (Online u Offline)
# Uso: sudo ./install-rocky10.sh [--offline-wheels /ruta/wheels]

OFFLINE_WHEELS=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --offline-wheels) OFFLINE_WHEELS="$2"; shift 2 ;;
    *) echo "Opción desconocida: $1"; exit 1 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
if [[ -d "/opt/servicedelivery/backend" ]]; then
  APP_ROOT="/opt/servicedelivery"
else
  APP_ROOT="$REPO_ROOT"
fi

echo "[1/9] Creando usuarios y directorios..."
id -u servicedelivery &>/dev/null || useradd -r -m -d /opt/servicedelivery -s /sbin/nologin servicedelivery
id -u servicedelivery-sidecar &>/dev/null || useradd -r -m -d /opt/servicedelivery-sidecar -s /sbin/nologin servicedelivery-sidecar
usermod -aG servicedelivery servicedelivery-sidecar

mkdir -p /opt/servicedelivery/{backend,frontend,scripts} /opt/servicedelivery-sidecar \
  /etc/servicedelivery/ssl /var/lib/servicedelivery/backups /var/log/servicedelivery
chmod 755 /opt/servicedelivery /opt/servicedelivery-sidecar

if [[ "$APP_ROOT" != "/opt/servicedelivery" ]]; then
  cp -r "$APP_ROOT/backend"/* /opt/servicedelivery/backend/
  cp -r "$APP_ROOT/frontend"/* /opt/servicedelivery/frontend/
  cp -r "$APP_ROOT/deploy/rocky10/scripts"/* /opt/servicedelivery/scripts/
fi
cp -r "$APP_ROOT/sidecar"/* /opt/servicedelivery-sidecar/
chmod +x /opt/servicedelivery/scripts/*.sh

if [[ -z "$OFFLINE_WHEELS" ]]; then
  echo "[2/9] Instalando paquetes base en Rocky Linux 10 (PostgreSQL, Nginx, Python 3.12, Node)..."
  dnf install -y python3.12 python3.12-pip nginx policycoreutils-python-utils git openssl c-ares || true
  dnf upgrade -y c-ares || true
  if ! command -v psql >/dev/null 2>&1; then
    dnf install -y postgresql17-server postgresql17 || dnf install -y postgresql-server postgresql
  fi
  if [[ ! -d "/opt/servicedelivery/frontend/dist" ]]; then
    dnf install -y nodejs npm || true
  fi
fi

echo "[3/9] Configurando PostgreSQL y base de datos 'servicedesk'..."
if command -v postgresql-setup >/dev/null 2>&1 && [[ ! -f /var/lib/pgsql/data/PG_VERSION ]]; then
  postgresql-setup --initdb
fi
if [[ -f /var/lib/pgsql/data/pg_hba.conf ]]; then
  sed -i 's/127\.0\.0\.1\/32\s\+ident/127.0.0.1\/32            scram-sha-256/' /var/lib/pgsql/data/pg_hba.conf
  sed -i 's/::1\/128\s\+ident/::1\/128                 scram-sha-256/' /var/lib/pgsql/data/pg_hba.conf
fi
systemctl enable --now postgresql 2>/dev/null || systemctl enable --now postgresql-17 2>/dev/null || true

sudo -u postgres psql -tc "SELECT 1 FROM pg_roles WHERE rolname='servicedesk'" | grep -q 1 || \
  sudo -u postgres psql -c "CREATE USER servicedesk WITH PASSWORD 'servicedesk_prod';"
sudo -u postgres psql -tc "SELECT 1 FROM pg_database WHERE datname='servicedesk'" | grep -q 1 || \
  sudo -u postgres psql -c "CREATE DATABASE servicedesk OWNER servicedesk;"

echo "[4/9] Instalando entornos Python (App Principal + Sidecar)..."
python3.12 -m venv /opt/servicedelivery/venv
python3.12 -m venv /opt/servicedelivery-sidecar/venv
if [[ -n "$OFFLINE_WHEELS" ]]; then
  /opt/servicedelivery/venv/bin/pip install --no-index --find-links="$OFFLINE_WHEELS" /opt/servicedelivery/backend
  /opt/servicedelivery-sidecar/venv/bin/pip install --no-index --find-links="$OFFLINE_WHEELS" /opt/servicedelivery-sidecar
else
  /opt/servicedelivery/venv/bin/pip install /opt/servicedelivery/backend
  /opt/servicedelivery-sidecar/venv/bin/pip install /opt/servicedelivery-sidecar
fi

echo "[5/9] Compilando frontend React..."
if [[ ! -d "/opt/servicedelivery/frontend/dist" ]]; then
  NODE_BIN="node"
  NPM_BIN="npm"
  if ! node -v >/dev/null 2>&1; then
    echo "Node del sistema incompatible; descargando Node 22 oficial..."
    curl -fsSL https://nodejs.org/dist/v22.14.0/node-v22.14.0-linux-x64.tar.xz -o /tmp/node22.tar.xz
    mkdir -p /usr/local/node22
    tar -xJf /tmp/node22.tar.xz -C /usr/local/node22 --strip-components=1
    rm -f /tmp/node22.tar.xz
    export PATH="/usr/local/node22/bin:$PATH"
  fi
  cd /opt/servicedelivery/frontend
  "$NPM_BIN" ci
  "$NPM_BIN" run build
fi

echo "[6/9] Generando certificado TLS y archivos .env..."
if [[ ! -f /etc/servicedelivery/ssl/servicedelivery.crt ]]; then
  openssl req -x509 -nodes -days 825 -newkey rsa:2048 \
    -keyout /etc/servicedelivery/ssl/servicedelivery.key \
    -out /etc/servicedelivery/ssl/servicedelivery.crt \
    -subj "/CN=servicedelivery.local"
fi
chmod 640 /etc/servicedelivery/ssl/servicedelivery.key
chgrp servicedelivery /etc/servicedelivery/ssl/servicedelivery.key

if [[ ! -f /etc/servicedelivery/servicedelivery.env ]]; then
  JWT_SECRET=$(openssl rand -hex 32)
  cat > /etc/servicedelivery/servicedelivery.env <<EOF
ENVIRONMENT=production
DATABASE_URL=postgresql+psycopg://servicedesk:servicedesk_prod@127.0.0.1:5432/servicedesk
JWT_SECRET_KEY=${JWT_SECRET}
LOG_DIR=/var/log/servicedelivery
EOF
  chmod 600 /etc/servicedelivery/servicedelivery.env
  chown servicedelivery:servicedelivery /etc/servicedelivery/servicedelivery.env
fi

if [[ ! -f /etc/servicedelivery/sidecar.env ]]; then
  cp "$APP_ROOT/sidecar/.env.example" /etc/servicedelivery/sidecar.env
  SIDECAR_SECRET=$(openssl rand -hex 32)
  sed -i "s|SIDECAR_JWT_SECRET=.*|SIDECAR_JWT_SECRET=${SIDECAR_SECRET}|" /etc/servicedelivery/sidecar.env
  chmod 600 /etc/servicedelivery/sidecar.env
  chown servicedelivery-sidecar:servicedelivery-sidecar /etc/servicedelivery/sidecar.env
fi

echo "[7/9] Ejecutando migraciones Alembic..."
cd /opt/servicedelivery/backend
set -a; source /etc/servicedelivery/servicedelivery.env; set +a
/opt/servicedelivery/venv/bin/alembic upgrade head

echo "[8/9] Instalando systemd, nginx (80->443), cron y sudoers..."
cp "$APP_ROOT/deploy/rocky10/systemd/servicedelivery-api.service" /etc/systemd/system/
cp "$APP_ROOT/deploy/rocky10/systemd/servicedelivery-scheduler.service" /etc/systemd/system/
cp "$APP_ROOT/deploy/rocky10/systemd/servicedelivery-scheduler.timer" /etc/systemd/system/
cp "$APP_ROOT/deploy/rocky10/systemd/servicedelivery-sidecar.service" /etc/systemd/system/
cp "$APP_ROOT/deploy/rocky10/nginx/servicedelivery.conf" /etc/nginx/conf.d/
cp "$APP_ROOT/deploy/rocky10/cron/servicedelivery-backup" /etc/cron.d/
cp "$APP_ROOT/deploy/rocky10/sudoers/servicedelivery-admin" /etc/sudoers.d/
cp "$APP_ROOT/deploy/rocky10/sudoers/servicedelivery-sidecar" /etc/sudoers.d/
chmod 440 /etc/sudoers.d/servicedelivery-admin /etc/sudoers.d/servicedelivery-sidecar

echo "[9/9] Permisos, SELinux, firewalld y arranque de servicios..."
chown -R servicedelivery:servicedelivery /opt/servicedelivery /var/lib/servicedelivery /var/log/servicedelivery
chown -R servicedelivery-sidecar:servicedelivery-sidecar /opt/servicedelivery-sidecar
chmod 755 /opt/servicedelivery /opt/servicedelivery-sidecar
chmod -R a+rX /opt/servicedelivery/frontend/dist
chcon -R -t httpd_sys_content_t /opt/servicedelivery/frontend/dist || true
setsebool -P httpd_can_network_connect 1 || true

firewall-cmd --permanent --add-service=http --add-service=https || true
firewall-cmd --permanent --add-port=5000/tcp || true
firewall-cmd --reload || true

nginx -t
systemctl daemon-reload
systemctl enable --now servicedelivery-api.service servicedelivery-scheduler.timer servicedelivery-sidecar.service nginx

echo "================================================================="
echo "Instalación completada exitosamente."
echo "App Principal: https://$(hostname -I | awk '{print $1}')/"
echo "Sidecar Ops:   https://$(hostname -I | awk '{print $1}'):5000/"
echo "================================================================="
