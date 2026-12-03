#!/usr/bin/env bash
set -euo pipefail

# Instalador para Rocky Linux 10 (Online u Offline)
# Uso: sudo ./install-rocky10.sh [--offline-wheels /ruta/wheels]

OFFLINE_WHEELS=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --offline-wheels) OFFLINE_WHEELS="$2"; shift 2 ;;
    *) echo "Opción desconocida: $1"; exit 1 ;;
  esac
done

echo "[1/7] Creando usuario y directorios..."
id -u servicedelivery &>/dev/null || useradd -r -m -d /opt/servicedelivery -s /sbin/nologin servicedelivery
mkdir -p /opt/servicedelivery/{backend,frontend,scripts} /etc/servicedelivery/ssl /var/lib/servicedelivery/backups /var/log/servicedelivery

if [[ -z "$OFFLINE_WHEELS" ]]; then
  echo "[2/7] Instalando paquetes base en Rocky Linux 10 (PostgreSQL 17, Nginx, Python 3.12)..."
  dnf install -y python3.12 python3.12-pip nginx postgresql17-server policycoreutils-python-utils git openssl || true
fi

echo "[3/7] Configurando Python virtualenv..."
python3.12 -m venv /opt/servicedelivery/venv
if [[ -n "$OFFLINE_WHEELS" ]]; then
  /opt/servicedelivery/venv/bin/pip install --no-index --find-links="$OFFLINE_WHEELS" /opt/servicedelivery/backend
else
  /opt/servicedelivery/venv/bin/pip install /opt/servicedelivery/backend
fi

echo "[4/7] Generando certificado TLS inicial si no existe..."
if [[ ! -f /etc/servicedelivery/ssl/servicedelivery.crt ]]; then
  openssl req -x509 -nodes -days 825 -newkey rsa:2048 \
    -keyout /etc/servicedelivery/ssl/servicedelivery.key \
    -out /etc/servicedelivery/ssl/servicedelivery.crt \
    -subj "/CN=servicedelivery.local"
fi

echo "[5/7] Creando archivo de entorno /etc/servicedelivery/servicedelivery.env..."
if [[ ! -f /etc/servicedelivery/servicedelivery.env ]]; then
  JWT_SECRET=$(openssl rand -hex 32)
  cat > /etc/servicedelivery/servicedelivery.env <<EOF
ENVIRONMENT=production
DATABASE_URL=postgresql+psycopg://servicedesk:servicedesk_prod@127.0.0.1:5432/servicedesk
JWT_SECRET_KEY=${JWT_SECRET}
EOF
  chmod 600 /etc/servicedelivery/servicedelivery.env
fi

echo "[6/7] Ejecutando migraciones Alembic..."
cd /opt/servicedelivery/backend
set -a; source /etc/servicedelivery/servicedelivery.env; set +a
/opt/servicedelivery/venv/bin/alembic upgrade head

echo "[7/7] Configurando SELinux, firewalld (puertos 80/443) y systemd..."
setsebool -P httpd_can_network_connect 1 || true
firewall-cmd --permanent --add-service=http --add-service=https || true
firewall-cmd --reload || true
chown -R servicedelivery:servicedelivery /opt/servicedelivery /var/lib/servicedelivery /var/log/servicedelivery

systemctl daemon-reload
systemctl enable --now servicedelivery-api.service servicedelivery-scheduler.timer nginx
echo "Instalación completada. Accede por HTTPS (puerto 443)."
