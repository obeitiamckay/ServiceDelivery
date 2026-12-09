#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# ServiceDelivery ITSM — Gestor de Certificados SSL/TLS Gratuitos y Auto-Renovables
# ==============================================================================
# Soporta Let's Encrypt vía acme.sh con:
#   - Modo DNS-01 (ideal para servidores internos / puerto 443 directo sin puerto 80 público)
#   - Modo HTTP-01 (para servidores con puerto 80 público hacia Internet)
#   - Respaldo automático con certificado local X.509 con SAN válido
#
# Instala un systemd timer diario (servicedelivery-ssl-renew.timer) que renueva
# automáticamente cada 60 días y recarga Nginx + Sidecar (:5000) sin caída.
#
# Uso:
#   sudo bash setup-ssl.sh --domain service.mayszl.com --email infraestructura@mayszl.com \
#        --mode dns --dns-provider dns_cf
#   sudo bash setup-ssl.sh --domain service.mayszl.com --email infraestructura@mayszl.com \
#        --mode http
#   sudo bash setup-ssl.sh --domain service.mayszl.com --mode selfsigned
# ==============================================================================

DOMAIN=""
EMAIL=""
SSL_MODE="selfsigned"      # dns | http | selfsigned | auto
DNS_PROVIDER=""            # ej: dns_cf, dns_gd, dns_aws, dns_azure, dns_dp, dns_namecheap, dns_nsupdate
DNS_ENV_FILE="/etc/servicedelivery/ssl-dns.env"
SSL_DIR="/etc/servicedelivery/ssl"
CERT_FILE="${SSL_DIR}/servicedelivery.crt"
KEY_FILE="${SSL_DIR}/servicedelivery.key"
WEBROOT="/var/www/certbot"
ACME_HOME="/opt/servicedelivery-acme"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain)       DOMAIN="$2"; shift 2 ;;
    --email)        EMAIL="$2"; shift 2 ;;
    --mode)         SSL_MODE="$2"; shift 2 ;;
    --dns-provider) DNS_PROVIDER="$2"; shift 2 ;;
    --dns-env)      DNS_ENV_FILE="$2"; shift 2 ;;
    -h|--help)
      sed -n '3,22p' "$0" 2>/dev/null || true
      exit 0
      ;;
    *) echo "ERROR: Opción desconocida en setup-ssl.sh: $1" >&2; exit 1 ;;
  esac
done

log()  { echo "[SSL] $*"; }
ok()   { echo "  [OK] $*"; }
warn() { echo "  [AVISO] $*" >&2; }
fail() { echo "  [ERROR] $*" >&2; exit 1; }

[[ "${EUID:-$(id -u)}" -eq 0 ]] || fail "setup-ssl.sh debe ejecutarse como root."
[[ -n "$DOMAIN" ]] || fail "Debes indicar --domain <fqdn> (ej. service.mayszl.com)."
unset SUDO_USER SUDO_UID SUDO_GID || true

mkdir -p "$SSL_DIR" "$WEBROOT"
SERVER_IP="$(hostname -I 2>/dev/null | awk '{print $1}' || echo 127.0.0.1)"

apply_ssl_permissions() {
  chmod 644 "$CERT_FILE"
  chmod 640 "$KEY_FILE"
  if getent group servicedelivery >/dev/null 2>&1; then
    chown root:servicedelivery "$KEY_FILE"
  fi
}

generate_selfsigned() {
  local san="DNS:${DOMAIN},DNS:localhost,IP:127.0.0.1"
  if [[ "$SERVER_IP" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ && "$SERVER_IP" != "127.0.0.1" ]]; then
    san="${san},IP:${SERVER_IP}"
  fi
  openssl req -x509 -nodes -days 825 -newkey rsa:2048 \
    -keyout "$KEY_FILE" \
    -out "$CERT_FILE" \
    -subj "/CN=${DOMAIN}" \
    -addext "subjectAltName=${san}" >/dev/null 2>&1
  apply_ssl_permissions
  ok "Certificado TLS local con SAN generado para ${DOMAIN} (${san})."
}

ensure_acme_installed() {
  if [[ ! -x "${ACME_HOME}/acme.sh" ]]; then
    log "Instalando cliente ACME (acme.sh) en ${ACME_HOME}..."
    rm -rf /tmp/acme-sh-install
    git clone --depth 1 https://github.com/acmesh-official/acme.sh.git /tmp/acme-sh-install >/dev/null 2>&1
    (cd /tmp/acme-sh-install && ./acme.sh --install --nocron --home "$ACME_HOME" --accountemail "${EMAIL:-admin@${DOMAIN}}" >/dev/null)
    rm -rf /tmp/acme-sh-install
  fi
  "${ACME_HOME}/acme.sh" --home "$ACME_HOME" --set-default-ca --server letsencrypt >/dev/null
  ok "Cliente ACME (Let's Encrypt) listo en ${ACME_HOME}."
}

install_reload_hook_and_timer() {
  cat > /opt/servicedelivery/scripts/ssl-reload-hook.sh <<EOF
#!/usr/bin/env bash
set -euo pipefail
chmod 644 "${CERT_FILE}"
chmod 640 "${KEY_FILE}"
if getent group servicedelivery >/dev/null 2>&1; then
  chown root:servicedelivery "${KEY_FILE}"
fi
systemctl reload nginx.service 2>/dev/null || systemctl restart nginx.service || true
systemctl restart servicedelivery-sidecar.service 2>/dev/null || true
EOF
  chmod +x /opt/servicedelivery/scripts/ssl-reload-hook.sh

  cat > /etc/systemd/system/servicedelivery-ssl-renew.service <<EOF
[Unit]
Description=ServiceDelivery Automatic SSL/TLS Certificate Renewal (Let's Encrypt)
After=network-online.target

[Service]
Type=oneshot
EnvironmentFile=-${DNS_ENV_FILE}
ExecStart=${ACME_HOME}/acme.sh --cron --home ${ACME_HOME}
EOF

  cat > /etc/systemd/system/servicedelivery-ssl-renew.timer <<EOF
[Unit]
Description=Daily SSL/TLS Certificate Renewal Check for ServiceDelivery

[Timer]
OnCalendar=*-*-* 03:15:00
RandomizedDelaySec=1800
Persistent=true

[Install]
WantedBy=timers.target
EOF

  systemctl daemon-reload
  systemctl enable --now servicedelivery-ssl-renew.timer
  ok "Renovación automática diaria habilitada (servicedelivery-ssl-renew.timer)."
}

issue_and_install_le() {
  local mode="$1"
  [[ -n "$EMAIL" ]] || fail "Let's Encrypt requiere --email <correo> (ej. infraestructura@mayszl.com)."
  ensure_acme_installed
  install_reload_hook_and_timer

  if [[ "$mode" == "dns" ]]; then
    [[ -n "$DNS_PROVIDER" ]] || fail "El modo DNS-01 requiere --dns-provider (ej. dns_cf, dns_gd, dns_aws, dns_azure)."
    if [[ -f "$DNS_ENV_FILE" ]]; then
      set -a
      # shellcheck disable=SC1090
      source "$DNS_ENV_FILE"
      set +a
    fi
    log "Emitiendo certificado Let's Encrypt vía DNS-01 (${DNS_PROVIDER}) para ${DOMAIN}..."
    "${ACME_HOME}/acme.sh" --home "$ACME_HOME" --issue \
      --dns "$DNS_PROVIDER" -d "$DOMAIN" --keylength 2048 --server letsencrypt
  elif [[ "$mode" == "http" ]]; then
    log "Emitiendo certificado Let's Encrypt vía HTTP-01 (webroot ${WEBROOT}) para ${DOMAIN}..."
    "${ACME_HOME}/acme.sh" --home "$ACME_HOME" --issue \
      -w "$WEBROOT" -d "$DOMAIN" --keylength 2048 --server letsencrypt
  else
    fail "Modo ACME inválido: $mode"
  fi

  "${ACME_HOME}/acme.sh" --home "$ACME_HOME" --install-cert -d "$DOMAIN" \
    --key-file "$KEY_FILE" \
    --fullchain-file "$CERT_FILE" \
    --reloadcmd "/opt/servicedelivery/scripts/ssl-reload-hook.sh"

  apply_ssl_permissions
  ok "Certificado Let's Encrypt instalado para ${DOMAIN} (Nginx :443 y Sidecar :5000)."
}

case "$SSL_MODE" in
  selfsigned)
    generate_selfsigned
    ;;
  dns)
    issue_and_install_le "dns"
    ;;
  http)
    issue_and_install_le "http"
    ;;
  auto)
    if [[ -n "$DNS_PROVIDER" && -n "$EMAIL" ]]; then
      if ! issue_and_install_le "dns"; then
        warn "Falló la emisión DNS-01; manteniendo certificado local con SAN para ${DOMAIN}."
        generate_selfsigned
      fi
    elif [[ -n "$EMAIL" ]]; then
      if ! issue_and_install_le "http"; then
        warn "No se pudo validar HTTP-01 (puerto 80 no público); manteniendo certificado local con SAN para ${DOMAIN}."
        generate_selfsigned
      fi
    else
      generate_selfsigned
    fi
    ;;
  *)
    fail "Valor inválido para --mode: $SSL_MODE (usa: dns | http | selfsigned | auto)"
    ;;
esac
