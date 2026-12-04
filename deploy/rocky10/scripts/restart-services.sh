#!/usr/bin/env bash
set -euo pipefail

systemctl restart servicedelivery-api.service
systemctl restart servicedelivery-scheduler.timer
systemctl restart nginx.service
echo "Servicios principales reiniciados correctamente."
