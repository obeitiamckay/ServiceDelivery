#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/../../.." && pwd)"
OUT_DIR="${ROOT_DIR}/dist-offline"
BUNDLE_NAME="servicedelivery-offline-rocky10.tar.gz"

rm -rf "$OUT_DIR"
mkdir -p "$OUT_DIR/wheels" "$OUT_DIR/app/backend" "$OUT_DIR/app/frontend" "$OUT_DIR/app/deploy"

echo "[1/4] Descargando wheels Python para instalación offline..."
pip download -d "$OUT_DIR/wheels" "$ROOT_DIR/backend"

echo "[2/4] Compilando frontend React..."
cd "$ROOT_DIR/frontend"
npm ci && npm run build

echo "[3/4] Empaquetando código, scripts, systemd y nginx..."
cp -r "$ROOT_DIR/backend/app" "$ROOT_DIR/backend/alembic" "$ROOT_DIR/backend/alembic.ini" "$ROOT_DIR/backend/pyproject.toml" "$OUT_DIR/app/backend/"
cp -r "$ROOT_DIR/frontend/dist" "$OUT_DIR/app/frontend/"
cp -r "$ROOT_DIR/deploy/rocky10" "$OUT_DIR/app/deploy/"

echo "[4/4] Generando bundle $BUNDLE_NAME..."
tar -czf "${ROOT_DIR}/${BUNDLE_NAME}" -C "$OUT_DIR" .
echo "Paquete offline generado en: ${ROOT_DIR}/${BUNDLE_NAME}"
