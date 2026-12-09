#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# ServiceDelivery ITSM — Instalador Limpio Todo-en-Uno para Rocky Linux 10
# ==============================================================================
# Soporta:
#   1) Un solo comando online desde servidor limpio:
#      curl -fsSL https://raw.githubusercontent.com/obeitiamckay/ServiceDelivery/main/deploy/rocky10/scripts/install-rocky10.sh | sudo bash
#   2) Ejecución local desde repo clonado:
#      sudo bash deploy/rocky10/scripts/install-rocky10.sh
#   3) Instalación 100% offline desde bundle generado con build-offline-bundle.sh:
#      sudo bash app/deploy/rocky10/scripts/install-rocky10.sh --offline-wheels ./wheels
#
# Opciones:
#   --offline-wheels <dir>   Ruta con wheels Python (modo sin internet)
#   --repo-url <url>         URL del repositorio Git (default: obeitiamckay/ServiceDelivery)
#   --branch <rama>          Rama Git a instalar (default: main)
#   --domain <host-o-ip>     Dominio o IP para el certificado TLS (SAN)
#   --db-password <clave>    Contraseña para rol PostgreSQL 'servicedesk'
#   --clean-db               Recrea la BD 'servicedesk' vacía (DESTRUCTIVO)
#   --skip-backup-test       Omite la prueba de backup al finalizar
# ==============================================================================

OFFLINE_WHEELS=""
REPO_URL="https://github.com/obeitiamckay/ServiceDelivery.git"
BRANCH="main"
TLS_DOMAIN=""
DB_PASSWORD=""
CLEAN_DB=0
SKIP_BACKUP_TEST=0
NODE_FALLBACK_VER="22.14.0"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --offline-wheels) OFFLINE_WHEELS="$2"; shift 2 ;;
    --repo-url)       REPO_URL="$2"; shift 2 ;;
    --branch)         BRANCH="$2"; shift 2 ;;
    --domain)         TLS_DOMAIN="$2"; shift 2 ;;
    --db-password)    DB_PASSWORD="$2"; shift 2 ;;
    --clean-db)       CLEAN_DB=1; shift ;;
    --skip-backup-test) SKIP_BACKUP_TEST=1; shift ;;
    -h|--help)
      sed -n '3,22p' "$0" 2>/dev/null || true
      exit 0
      ;;
    *) echo "ERROR: Opción desconocida: $1" >&2; exit 1 ;;
  esac
done

export PATH="/usr/local/bin:/usr/local/node22/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"

log()  { echo -e "\n[ServiceDelivery] $*"; }
ok()   { echo "  [OK] $*"; }
warn() { echo "  [AVISO] $*" >&2; }
fail() { echo "  [ERROR] $*" >&2; exit 1; }

# ------------------------------------------------------------------------------
# [0/10] Validaciones Previas (Preflight) y Bitácora de Instalación
# ------------------------------------------------------------------------------
if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  fail "Este instalador debe ejecutarse como root (usa: sudo bash ...)."
fi

mkdir -p /var/log/servicedelivery
INSTALL_LOG="/var/log/servicedelivery/install_$(date +%Y%m%d_%H%M%S).log"
exec > >(tee -a "$INSTALL_LOG") 2>&1

log "[0/10] Validaciones previas del servidor (log: $INSTALL_LOG)..."

if [[ -f /etc/os-release ]]; then
  # shellcheck disable=SC1091
  source /etc/os-release
  ok "Sistema detectado: ${PRETTY_NAME:-desconocido}"
  if [[ "${ID:-}" != "rocky" && "${ID_LIKE:-}" != *"rhel"* ]]; then
    warn "Este instalador está optimizado para Rocky Linux / RHEL 9-10 (detectado: ${ID:-otro})."
  fi
fi

# Espacio mínimo en disco (2 GB en / y /var)
AVAIL_OPT_MB=$(df -Pm /opt 2>/dev/null | awk 'NR==2 {print $4}' || echo 0)
AVAIL_VAR_MB=$(df -Pm /var 2>/dev/null | awk 'NR==2 {print $4}' || echo 0)
if [[ "${AVAIL_OPT_MB:-0}" -lt 2048 || "${AVAIL_VAR_MB:-0}" -lt 2048 ]]; then
  fail "Espacio insuficiente en disco (se requieren >= 2 GB libres en /opt y /var; actual: /opt=${AVAIL_OPT_MB}MB, /var=${AVAIL_VAR_MB}MB)."
fi
ok "Espacio en disco verificado (/opt=${AVAIL_OPT_MB}MB, /var=${AVAIL_VAR_MB}MB)."

MEM_MB=$(awk '/MemTotal/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 0)
if [[ "${MEM_MB:-0}" -lt 1500 ]]; then
  warn "Memoria RAM baja (${MEM_MB} MB). Se recomienda al menos 2048 MB para compilación de frontend y 4 workers."
else
  ok "Memoria RAM: ${MEM_MB} MB."
fi

# Verificar puertos ocupados por servicios ajenos (ej. Apache httpd)
if command -v ss >/dev/null 2>&1; then
  for port in 80 443; do
    CONFLICT=$(ss -tulpn "sport = :$port" 2>/dev/null | awk 'NR>1' | grep -vE 'nginx' || true)
    if [[ -n "$CONFLICT" ]]; then
      if systemctl is-active --quiet httpd 2>/dev/null; then
        warn "Apache (httpd) ocupa el puerto $port; deteniendo y deshabilitando httpd para dar paso a Nginx..."
        systemctl disable --now httpd || true
      else
        fail "El puerto $port ya está en uso por otro proceso:\n$CONFLICT\nDetén ese servicio antes de instalar."
      fi
    fi
  done
fi

if [[ -z "$OFFLINE_WHEELS" ]]; then
  if command -v curl >/dev/null 2>&1; then
    curl -fsSI --connect-timeout 8 https://pypi.org >/dev/null 2>&1 || \
      fail "Sin acceso a internet hacia https://pypi.org. Para entornos aislados usa --offline-wheels."
    ok "Conectividad HTTPS verificada."
  fi
else
  [[ -d "$OFFLINE_WHEELS" ]] || fail "La carpeta --offline-wheels no existe: $OFFLINE_WHEELS"
  ok "Modo OFFLINE activado (wheels: $OFFLINE_WHEELS)."
fi

# ------------------------------------------------------------------------------
# [1/10] Paquetes Base del Sistema y Detección de Python >= 3.12
# ------------------------------------------------------------------------------
log "[1/10] Instalando y validando paquetes base del sistema..."

if [[ -z "$OFFLINE_WHEELS" ]]; then
  dnf install -y \
    git curl tar xz openssl ca-certificates \
    nginx policycoreutils-python-utils firewalld cronie \
    c-ares gcc libpq-devel || true
  # Evitar error de símbolo c-ares con Node en Rocky 10
  dnf upgrade -y c-ares || true
  if ! command -v psql >/dev/null 2>&1; then
    dnf install -y postgresql-server postgresql || dnf install -y postgresql17-server postgresql17
  fi
fi

# Detectar Python >= 3.12 (compatible con futuras actualizaciones 3.12 / 3.13 / 3.14)
detect_python() {
  for candidate in python3.12 python3.13 python3.14 python3; do
    if command -v "$candidate" >/dev/null 2>&1; then
      if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
        command -v "$candidate"
        return 0
      fi
    fi
  done
  return 1
}

PYTHON_BIN="$(detect_python || true)"
if [[ -z "$PYTHON_BIN" && -z "$OFFLINE_WHEELS" ]]; then
  dnf install -y python3.12 python3.12-pip python3.12-devel || dnf install -y python3 python3-pip python3-devel
  PYTHON_BIN="$(detect_python || true)"
fi
[[ -n "$PYTHON_BIN" ]] || fail "Se requiere Python 3.12 o superior."
PY_VER="$("$PYTHON_BIN" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
if [[ -z "$OFFLINE_WHEELS" ]]; then
  dnf install -y "python${PY_VER}-pip" "python${PY_VER}-devel" 2>/dev/null || dnf install -y python3-pip python3-devel || true
fi
ok "Python verificado: $PYTHON_BIN (v${PY_VER})"

# ------------------------------------------------------------------------------
# [2/10] Usuarios, Directorios y Código Fuente (Preservando .git)
# ------------------------------------------------------------------------------
log "[2/10] Configurando usuarios, directorios y código fuente..."

id -u servicedelivery &>/dev/null || useradd -r -m -d /opt/servicedelivery -s /sbin/nologin servicedelivery
id -u servicedelivery-sidecar &>/dev/null || useradd -r -m -d /opt/servicedelivery-sidecar -s /sbin/nologin servicedelivery-sidecar
usermod -aG servicedelivery servicedelivery-sidecar

mkdir -p /opt/servicedelivery /opt/servicedelivery-sidecar \
  /etc/servicedelivery/ssl /var/lib/servicedelivery/backups /var/log/servicedelivery
chmod 755 /opt/servicedelivery /opt/servicedelivery-sidecar

SRC_ROOT=""
if [[ -n "${BASH_SOURCE[0]:-}" && -f "${BASH_SOURCE[0]}" ]]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  CANDIDATE_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
  if [[ -f "$CANDIDATE_ROOT/backend/pyproject.toml" ]]; then
    SRC_ROOT="$CANDIDATE_ROOT"
  fi
fi

if [[ -z "$SRC_ROOT" ]]; then
  # Ejecutado vía curl | sudo bash sobre un servidor limpio
  if [[ -d "/opt/servicedelivery/.git" ]]; then
    ok "Repositorio existente en /opt/servicedelivery; actualizando rama '$BRANCH'..."
    git config --global --add safe.directory /opt/servicedelivery || true
    git -C /opt/servicedelivery fetch origin "$BRANCH"
    git -C /opt/servicedelivery checkout "$BRANCH"
    git -C /opt/servicedelivery reset --hard "origin/$BRANCH"
  else
    [[ -z "$OFFLINE_WHEELS" ]] || fail "En modo offline ejecuta el script desde la carpeta extraída del bundle."
    ok "Clonando $REPO_URL (rama $BRANCH) en /opt/servicedelivery..."
    rm -rf /tmp/servicedelivery-clone
    git clone --branch "$BRANCH" --single-branch "$REPO_URL" /tmp/servicedelivery-clone
    cp -a /tmp/servicedelivery-clone/. /opt/servicedelivery/
    rm -rf /tmp/servicedelivery-clone
  fi
  APP_ROOT="/opt/servicedelivery"
elif [[ "$SRC_ROOT" != "/opt/servicedelivery" ]]; then
  ok "Copiando código fuente desde $SRC_ROOT hacia /opt/servicedelivery..."
  cp -a "$SRC_ROOT/." /opt/servicedelivery/
  APP_ROOT="/opt/servicedelivery"
else
  APP_ROOT="/opt/servicedelivery"
fi

git config --global --add safe.directory /opt/servicedelivery || true
mkdir -p /opt/servicedelivery/scripts
cp -rf "$APP_ROOT/deploy/rocky10/scripts/"* /opt/servicedelivery/scripts/
cp -rf "$APP_ROOT/sidecar/." /opt/servicedelivery-sidecar/
chmod +x /opt/servicedelivery/scripts/*.sh
ok "Código fuente y Sidecar sincronizados en /opt/servicedelivery."

# ------------------------------------------------------------------------------
# [3/10] PostgreSQL Multi-Versión (16 / 17 / 18+), pg_hba y BD 'servicedesk'
# ------------------------------------------------------------------------------
log "[3/10] Configurando PostgreSQL y verificando conectividad TCP..."

# Detectar unidad systemd y PGDATA reales (soporta PG 16 nativo de Rocky 10 y PGDG 17/18)
PG_SERVICE=""
PG_DATA=""
PG_INIT_CMD=""

for svc in postgresql postgresql-17 postgresql-18 postgresql-16; do
  if systemctl list-unit-files "${svc}.service" 2>/dev/null | grep -q "${svc}.service"; then
    PG_SERVICE="$svc"
    break
  fi
done
[[ -n "$PG_SERVICE" ]] || fail "No se encontró ninguna unidad systemd de PostgreSQL instalada."

if [[ "$PG_SERVICE" == "postgresql" ]]; then
  PG_DATA="/var/lib/pgsql/data"
  PG_INIT_CMD="$(command -v postgresql-setup || true)"
else
  PG_NUM="${PG_SERVICE#postgresql-}"
  PG_DATA="/var/lib/pgsql/${PG_NUM}/data"
  PG_INIT_CMD="/usr/pgsql-${PG_NUM}/bin/postgresql-${PG_NUM}-setup"
fi

if [[ ! -f "${PG_DATA}/PG_VERSION" ]]; then
  [[ -x "$PG_INIT_CMD" ]] || fail "No se encontró utilidad initdb para ${PG_SERVICE} (${PG_INIT_CMD})."
  ok "Inicializando cluster PostgreSQL (${PG_SERVICE})..."
  "$PG_INIT_CMD" --initdb
fi

PG_HBA="${PG_DATA}/pg_hba.conf"
[[ -f "$PG_HBA" ]] || fail "No se encontró ${PG_HBA}."

# Garantizar autenticación scram-sha-256 en 127.0.0.1/32 y ::1/128 de forma segura
"$PYTHON_BIN" - "$PG_HBA" <<'PYEOF'
import re, sys
path = sys.argv[1]
with open(path, "r", encoding="utf-8") as f:
    lines = f.readlines()

new_lines = []
has_v4 = False
has_v6 = False
for line in lines:
    if re.match(r"^\s*host\s+all\s+all\s+127\.0\.0\.1/32\s+", line):
        new_lines.append("host    all             all             127.0.0.1/32            scram-sha-256\n")
        has_v4 = True
    elif re.match(r"^\s*host\s+all\s+all\s+::1/128\s+", line):
        new_lines.append("host    all             all             ::1/128                 scram-sha-256\n")
        has_v6 = True
    else:
        new_lines.append(line)

if not has_v4:
    new_lines.append("host    all             all             127.0.0.1/32            scram-sha-256\n")
if not has_v6:
    new_lines.append("host    all             all             ::1/128                 scram-sha-256\n")

with open(path, "w", encoding="utf-8") as f:
    f.writelines(new_lines)
PYEOF

systemctl enable --now "${PG_SERVICE}.service"
systemctl reload-or-restart "${PG_SERVICE}.service"

# Esperar a que PostgreSQL acepte conexiones
for i in $(seq 1 30); do
  if su - postgres -c "pg_isready -q"; then
    break
  fi
  sleep 1
  [[ "$i" -lt 30 ]] || fail "PostgreSQL (${PG_SERVICE}) no respondió tras 30 segundos."
done
ok "PostgreSQL activo (${PG_SERVICE}, data: ${PG_DATA})."

# Determinar contraseña de BD (conservar existente en .env si es reinstalación idempotente)
if [[ -z "$DB_PASSWORD" && -f /etc/servicedelivery/servicedelivery.env ]]; then
  DB_PASSWORD=$("$PYTHON_BIN" -c '
import re
txt = open("/etc/servicedelivery/servicedelivery.env").read()
m = re.search(r"DATABASE_URL=postgresql\+psycopg://[^:]+:([^@]+)@", txt)
print(m.group(1) if m else "")
' 2>/dev/null || true)
fi
if [[ -z "$DB_PASSWORD" ]]; then
  DB_PASSWORD="$(openssl rand -hex 16)"
fi

if su - postgres -c "psql -tAc \"SELECT 1 FROM pg_roles WHERE rolname='servicedesk'\"" | grep -q 1; then
  su - postgres -c "psql -v ON_ERROR_STOP=1 -c \"ALTER USER servicedesk WITH PASSWORD '${DB_PASSWORD}';\"" >/dev/null
else
  su - postgres -c "psql -v ON_ERROR_STOP=1 -c \"CREATE USER servicedesk WITH PASSWORD '${DB_PASSWORD}';\"" >/dev/null
fi

if [[ "$CLEAN_DB" -eq 1 ]]; then
  warn "--clean-db activado: recreando base de datos 'servicedesk' desde cero..."
  su - postgres -c "psql -v ON_ERROR_STOP=1 -c \"DROP DATABASE IF EXISTS servicedesk WITH (FORCE);\"" >/dev/null
fi

if ! su - postgres -c "psql -tAc \"SELECT 1 FROM pg_database WHERE datname='servicedesk'\"" | grep -q 1; then
  su - postgres -c "psql -v ON_ERROR_STOP=1 -c \"CREATE DATABASE servicedesk OWNER servicedesk;\"" >/dev/null
fi

# Verificar conexión TCP real con las credenciales configuradas
PGPASSWORD="$DB_PASSWORD" psql -h 127.0.0.1 -U servicedesk -d servicedesk -tAc "SELECT version();" >/dev/null \
  || fail "No se pudo conectar por TCP a PostgreSQL como usuario 'servicedesk'. Revisa ${PG_HBA}."
ok "Base de datos 'servicedesk' lista y verificada por TCP."

# ------------------------------------------------------------------------------
# [4/10] Entornos Python (Backend + Sidecar) y Verificación de Imports
# ------------------------------------------------------------------------------
log "[4/10] Creando entornos virtuales Python e instalando librerías..."

[[ -x /opt/servicedelivery/venv/bin/python ]] || "$PYTHON_BIN" -m venv /opt/servicedelivery/venv
[[ -x /opt/servicedelivery-sidecar/venv/bin/python ]] || "$PYTHON_BIN" -m venv /opt/servicedelivery-sidecar/venv

if [[ -n "$OFFLINE_WHEELS" ]]; then
  /opt/servicedelivery/venv/bin/pip install --no-index --find-links="$OFFLINE_WHEELS" --upgrade /opt/servicedelivery/backend
  /opt/servicedelivery-sidecar/venv/bin/pip install --no-index --find-links="$OFFLINE_WHEELS" --upgrade /opt/servicedelivery-sidecar
else
  /opt/servicedelivery/venv/bin/pip install --upgrade pip setuptools wheel
  /opt/servicedelivery/venv/bin/pip install --upgrade /opt/servicedelivery/backend
  /opt/servicedelivery-sidecar/venv/bin/pip install --upgrade pip setuptools wheel
  /opt/servicedelivery-sidecar/venv/bin/pip install --upgrade /opt/servicedelivery-sidecar
fi

/opt/servicedelivery/venv/bin/python -c \
  "import fastapi, uvicorn, sqlalchemy, psycopg, alembic, openpyxl, reportlab, ldap3, httpx, jwt, bcrypt" \
  || fail "Faltan librerías críticas en el entorno Python del backend."
ok "Dependencias Python verificadas (Backend + Sidecar)."

# ------------------------------------------------------------------------------
# [5/10] Node.js >= 20 y Compilación del Frontend React/Vite
# ------------------------------------------------------------------------------
log "[5/10] Verificando Node.js >= 20 y compilando frontend..."

if [[ -n "$OFFLINE_WHEELS" && -f "/opt/servicedelivery/frontend/dist/index.html" ]]; then
  ok "Usando frontend precompilado del paquete offline."
else
  NEED_NODE22=0
  if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
    NEED_NODE22=1
  elif ! node -e "process.exit(Number(process.versions.node.split('.')[0]) >= 20 ? 0 : 1)" 2>/dev/null; then
    NEED_NODE22=1
  elif ! npm -v >/dev/null 2>&1; then
    NEED_NODE22=1
  fi

  if [[ "$NEED_NODE22" -eq 1 && -z "$OFFLINE_WHEELS" ]]; then
    # Intentar paquete del sistema primero, pero validar que funcione y sea >= 20
    dnf install -y nodejs npm >/dev/null 2>&1 || true
    if command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1 \
       && node -e "process.exit(Number(process.versions.node.split('.')[0]) >= 20 ? 0 : 1)" 2>/dev/null \
       && npm -v >/dev/null 2>&1; then
      NEED_NODE22=0
    fi
  fi

  if [[ "$NEED_NODE22" -eq 1 ]]; then
    [[ -z "$OFFLINE_WHEELS" ]] || fail "Modo offline requiere frontend/dist precompilado o Node.js >= 20 instalado."
    ARCH="$(uname -m)"
    case "$ARCH" in
      x86_64)  NODE_ARCH="x64" ;;
      aarch64) NODE_ARCH="arm64" ;;
      *) fail "Arquitectura no soportada para Node 22 automático: $ARCH" ;;
    esac
    ok "Instalando Node.js v${NODE_FALLBACK_VER} (${NODE_ARCH}) en /usr/local/node22..."
    curl -fsSL "https://nodejs.org/dist/v${NODE_FALLBACK_VER}/node-v${NODE_FALLBACK_VER}-linux-${NODE_ARCH}.tar.xz" -o /tmp/node22.tar.xz
    rm -rf /usr/local/node22
    mkdir -p /usr/local/node22
    tar -xJf /tmp/node22.tar.xz -C /usr/local/node22 --strip-components=1
    rm -f /tmp/node22.tar.xz
    ln -sf /usr/local/node22/bin/node /usr/local/bin/node
    ln -sf /usr/local/node22/bin/npm  /usr/local/bin/npm
    ln -sf /usr/local/node22/bin/npx  /usr/local/bin/npx
  fi

  ok "Node.js activo: $(node -v) / npm $(npm -v)"
  cd /opt/servicedelivery/frontend
  npm ci --no-audit --no-fund
  npm run build
fi

[[ -f "/opt/servicedelivery/frontend/dist/index.html" ]] \
  || fail "La compilación del frontend no generó /opt/servicedelivery/frontend/dist/index.html."
ok "Frontend React compilado correctamente."

# ------------------------------------------------------------------------------
# [6/10] Certificado TLS con SAN y Archivos .env
# ------------------------------------------------------------------------------
log "[6/10] Configurando certificado TLS (con SAN) y archivos de entorno..."

SERVER_IP="$(hostname -I 2>/dev/null | awk '{print $1}' || echo 127.0.0.1)"
CERT_CN="${TLS_DOMAIN:-$(hostname -f 2>/dev/null || echo servicedelivery.local)}"

if [[ ! -f /etc/servicedelivery/ssl/servicedelivery.crt || ! -f /etc/servicedelivery/ssl/servicedelivery.key ]]; then
  SAN_ENTRIES="DNS:${CERT_CN},DNS:localhost,IP:127.0.0.1"
  if [[ "$SERVER_IP" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ && "$SERVER_IP" != "127.0.0.1" ]]; then
    SAN_ENTRIES="${SAN_ENTRIES},IP:${SERVER_IP}"
  fi
  openssl req -x509 -nodes -days 825 -newkey rsa:2048 \
    -keyout /etc/servicedelivery/ssl/servicedelivery.key \
    -out /etc/servicedelivery/ssl/servicedelivery.crt \
    -subj "/CN=${CERT_CN}" \
    -addext "subjectAltName=${SAN_ENTRIES}"
  ok "Certificado TLS generado (CN=${CERT_CN}, SAN=${SAN_ENTRIES})."
else
  ok "Certificado TLS existente conservado."
fi
chmod 640 /etc/servicedelivery/ssl/servicedelivery.key
chmod 644 /etc/servicedelivery/ssl/servicedelivery.crt
chown root:servicedelivery /etc/servicedelivery/ssl/servicedelivery.key

if [[ ! -f /etc/servicedelivery/servicedelivery.env ]]; then
  JWT_SECRET="$(openssl rand -hex 32)"
  cat > /etc/servicedelivery/servicedelivery.env <<EOF
ENVIRONMENT=production
DATABASE_URL=postgresql+psycopg://servicedesk:${DB_PASSWORD}@127.0.0.1:5432/servicedesk
JWT_SECRET_KEY=${JWT_SECRET}
LOG_DIR=/var/log/servicedelivery
EOF
  ok "Archivo /etc/servicedelivery/servicedelivery.env creado."
else
  ok "Archivo /etc/servicedelivery/servicedelivery.env existente conservado."
fi
chmod 600 /etc/servicedelivery/servicedelivery.env
chown servicedelivery:servicedelivery /etc/servicedelivery/servicedelivery.env

if [[ ! -f /etc/servicedelivery/sidecar.env ]]; then
  if [[ -f "$APP_ROOT/sidecar/.env.example" ]]; then
    cp "$APP_ROOT/sidecar/.env.example" /etc/servicedelivery/sidecar.env
    SIDECAR_SECRET="$(openssl rand -hex 32)"
    sed -i "s|SIDECAR_JWT_SECRET=.*|SIDECAR_JWT_SECRET=${SIDECAR_SECRET}|" /etc/servicedelivery/sidecar.env
  else
    cat > /etc/servicedelivery/sidecar.env <<EOF
SIDECAR_JWT_SECRET=$(openssl rand -hex 32)
APP_LOG_DIR=/var/log/servicedelivery
EOF
  fi
  ok "Archivo /etc/servicedelivery/sidecar.env creado."
fi
chmod 600 /etc/servicedelivery/sidecar.env
chown servicedelivery-sidecar:servicedelivery-sidecar /etc/servicedelivery/sidecar.env

# ------------------------------------------------------------------------------
# [7/10] Migraciones de Base de Datos (Alembic base -> head)
# ------------------------------------------------------------------------------
log "[7/10] Aplicando migraciones Alembic..."
cd /opt/servicedelivery/backend
set -a
# shellcheck disable=SC1091
source /etc/servicedelivery/servicedelivery.env
set +a
/opt/servicedelivery/venv/bin/alembic upgrade head
ALEMBIC_REV="$(/opt/servicedelivery/venv/bin/alembic current | head -n 1)"
ok "Esquema actualizado: ${ALEMBIC_REV}"

# ------------------------------------------------------------------------------
# [8/10] Nginx (Sin Conflictos), systemd, cron y sudoers Validados
# ------------------------------------------------------------------------------
log "[8/10] Instalando Nginx, systemd, cron y sudoers..."

# Desactivar bloque 'server' por defecto dentro de /etc/nginx/nginx.conf para evitar conflictos con puerto 80
if [[ -f /etc/nginx/nginx.conf ]]; then
  [[ -f /etc/nginx/nginx.conf.servicedelivery.bak ]] || cp /etc/nginx/nginx.conf /etc/nginx/nginx.conf.servicedelivery.bak
  "$PYTHON_BIN" - /etc/nginx/nginx.conf <<'PYEOF'
import re, sys
path = sys.argv[1]
with open(path, "r", encoding="utf-8") as f:
    lines = f.readlines()

out = []
in_default_server = False
brace_depth = 0
for line in lines:
    stripped = line.strip()
    if not in_default_server and not stripped.startswith("#") and re.match(r"^server\s*\{", stripped):
        in_default_server = True
        brace_depth = line.count("{") - line.count("}")
        out.append("# [disabled by servicedelivery] " + line)
        if brace_depth <= 0:
            in_default_server = False
        continue
    if in_default_server:
        brace_depth += line.count("{") - line.count("}")
        out.append("# [disabled by servicedelivery] " + line)
        if brace_depth <= 0:
            in_default_server = False
        continue
    out.append(line)

with open(path, "w", encoding="utf-8") as f:
    f.writelines(out)
PYEOF
  ok "Bloque server por defecto en /etc/nginx/nginx.conf neutralizado."
fi

cp "$APP_ROOT/deploy/rocky10/nginx/servicedelivery.conf" /etc/nginx/conf.d/servicedelivery.conf
if ! nginx -t; then
  warn "Error en configuración Nginx; restaurando /etc/nginx/nginx.conf desde respaldo..."
  cp /etc/nginx/nginx.conf.servicedelivery.bak /etc/nginx/nginx.conf
  fail "nginx -t falló. Revisa $INSTALL_LOG."
fi
ok "Configuración Nginx validada (nginx -t OK)."

# Unidades systemd + drop-in dinámico para la versión real de PostgreSQL detectada
cp "$APP_ROOT/deploy/rocky10/systemd/servicedelivery-api.service" /etc/systemd/system/
cp "$APP_ROOT/deploy/rocky10/systemd/servicedelivery-scheduler.service" /etc/systemd/system/
cp "$APP_ROOT/deploy/rocky10/systemd/servicedelivery-scheduler.timer" /etc/systemd/system/
cp "$APP_ROOT/deploy/rocky10/systemd/servicedelivery-sidecar.service" /etc/systemd/system/

mkdir -p /etc/systemd/system/servicedelivery-api.service.d
cat > /etc/systemd/system/servicedelivery-api.service.d/10-postgresql.conf <<EOF
[Unit]
After=network-online.target ${PG_SERVICE}.service
Wants=${PG_SERVICE}.service
EOF

cp "$APP_ROOT/deploy/rocky10/cron/servicedelivery-backup" /etc/cron.d/servicedelivery-backup
chmod 644 /etc/cron.d/servicedelivery-backup

# Validar sudoers antes de activarlos
for sf in servicedelivery-admin servicedelivery-sidecar; do
  if command -v visudo >/dev/null 2>&1; then
    visudo -cf "$APP_ROOT/deploy/rocky10/sudoers/$sf" >/dev/null \
      || fail "Sintaxis inválida en sudoers/$sf"
  fi
  cp "$APP_ROOT/deploy/rocky10/sudoers/$sf" "/etc/sudoers.d/$sf"
  chmod 440 "/etc/sudoers.d/$sf"
done
ok "Unidades systemd, cron y sudoers validados e instalados."

# ------------------------------------------------------------------------------
# [9/10] Permisos, SELinux Persistente y Firewalld
# ------------------------------------------------------------------------------
log "[9/10] Aplicando permisos, SELinux persistente y firewalld..."

chown -R servicedelivery:servicedelivery /opt/servicedelivery /var/lib/servicedelivery /var/log/servicedelivery
chown -R servicedelivery-sidecar:servicedelivery-sidecar /opt/servicedelivery-sidecar
chmod 755 /opt/servicedelivery /opt/servicedelivery-sidecar
chmod 755 /opt/servicedelivery/frontend
chmod -R a+rX /opt/servicedelivery/frontend/dist

if command -v semanage >/dev/null 2>&1; then
  semanage fcontext -a -t httpd_sys_content_t "/opt/servicedelivery/frontend/dist(/.*)?" 2>/dev/null || \
    semanage fcontext -m -t httpd_sys_content_t "/opt/servicedelivery/frontend/dist(/.*)?" 2>/dev/null || true
  restorecon -Rv /opt/servicedelivery/frontend/dist >/dev/null 2>&1 || true
else
  chcon -R -t httpd_sys_content_t /opt/servicedelivery/frontend/dist 2>/dev/null || true
fi
setsebool -P httpd_can_network_connect 1 2>/dev/null || true

if systemctl list-unit-files firewalld.service 2>/dev/null | grep -q firewalld.service; then
  systemctl enable --now firewalld || true
  firewall-cmd --permanent --add-service=http --add-service=https >/dev/null 2>&1 || true
  firewall-cmd --permanent --add-port=5000/tcp >/dev/null 2>&1 || true
  firewall-cmd --reload >/dev/null 2>&1 || true
fi

if systemctl list-unit-files crond.service 2>/dev/null | grep -q crond.service; then
  systemctl enable --now crond || true
fi

systemctl daemon-reload
systemctl enable --now servicedelivery-api.service servicedelivery-scheduler.timer servicedelivery-sidecar.service nginx
systemctl restart servicedelivery-api.service servicedelivery-sidecar.service nginx

# ------------------------------------------------------------------------------
# [10/10] Verificación Post-Instalación Automática (Smoke Tests)
# ------------------------------------------------------------------------------
log "[10/10] Ejecutando verificación automática de salud de servicios..."

for svc in servicedelivery-api.service servicedelivery-scheduler.timer servicedelivery-sidecar.service nginx; do
  systemctl is-active --quiet "$svc" || fail "El servicio '$svc' no quedó activo. Revisa: journalctl -u $svc -n 50"
  ok "Servicio activo: $svc"
done

API_OK=0
for i in $(seq 1 20); do
  if curl -fsS http://127.0.0.1:8000/api/v1/health >/dev/null 2>&1; then
    API_OK=1
    break
  fi
  sleep 1
done
[[ "$API_OK" -eq 1 ]] || fail "La API no respondió en http://127.0.0.1:8000/api/v1/health."
ok "API interna OK: $(curl -fsS http://127.0.0.1:8000/api/v1/health)"

curl -skf https://127.0.0.1/api/v1/health >/dev/null \
  || fail "Nginx HTTPS no pudo proxear https://127.0.0.1/api/v1/health."
ok "Proxy HTTPS Nginx -> API OK."

curl -skf https://127.0.0.1/ | grep -qi "<!doctype html" \
  || fail "Nginx HTTPS no sirvió correctamente el frontend React."
ok "Frontend SPA servido correctamente por HTTPS."

if ss -tln 2>/dev/null | grep -q ':5000 '; then
  ok "Sidecar escuchando en puerto 5000 (HTTPS)."
else
  warn "El Sidecar aún está inicializando en puerto 5000."
fi

if [[ "$SKIP_BACKUP_TEST" -eq 0 ]]; then
  /opt/servicedelivery/scripts/backup-db.sh \
    || fail "La prueba inicial de respaldo (backup-db.sh) falló."
  ok "Prueba de respaldo PostgreSQL superada."
fi

echo ""
echo "========================================================================"
echo "  ServiceDelivery ITSM instalado y verificado correctamente en Rocky 10"
echo "========================================================================"
echo "  App Principal (HTTPS): https://${SERVER_IP}/"
echo "  Sidecar Ops   (HTTPS): https://${SERVER_IP}:5000/"
echo "  Esquema DB (Alembic) : ${ALEMBIC_REV}"
echo "  Log de instalación   : ${INSTALL_LOG}"
echo "========================================================================"
