#!/usr/bin/env bash
set -euo pipefail

# Reglas firewalld sugeridas para Rocky Linux 10:
# Restringe el puerto 5000 (Sidecar) únicamente a la subred administrativa.
ADMIN_SUBNET="${1:-10.0.0.0/8}"

firewall-cmd --permanent --add-service=http
firewall-cmd --permanent --add-service=https
firewall-cmd --permanent --add-rich-rule="rule family='ipv4' source address='${ADMIN_SUBNET}' port protocol='tcp' port='5000' accept"
firewall-cmd --reload
echo "Firewall configurado: 80/443 públicos, 5000 restringido a ${ADMIN_SUBNET}"
