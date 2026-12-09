#!/usr/bin/env bash
set -euo pipefail

export PATH="/usr/local/bin:/usr/local/node22/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"

ROOT_DIR="$(cd "$(dirname "$0")/../../.." && pwd)"
OUT_DIR="${ROOT_DIR}/dist-offline"
BUNDLE_NAME="servicedelivery-offline-rocky10.tar.gz"

PIP_BIN=""
for candidate in "${ROOT_DIR}/venv/bin/pip" "${ROOT_DIR}/backend/.venv/bin/pip" "/opt/servicedelivery/venv/bin/pip" "$(command -v pip3 || true)"; do
  if [[ -n "$candidate" && -x "$candidate" ]]; then
    PIP_BIN="$candidate"
    break
  fi
done
[[ -n "$PIP_BIN" ]] || { echo "ERROR: No se encontró pip para descargar wheels." >&2; exit 1; }

rm -rf "$OUT_DIR"
mkdir -p "$OUT_DIR/wheels" "$OUT_DIR/app/backend" "$OUT_DIR/app/sidecar" "$OUT_DIR/app/frontend" "$OUT_DIR/app/deploy"

echo "[1/4] Descargando wheels Python (Backend + Sidecar) usando $PIP_BIN..."
"$PIP_BIN" download -d "$OUT_DIR/wheels" "$ROOT_DIR/backend" "$ROOT_DIR/sidecar"

echo "[2/4] Compilando frontend React..."
cd "$ROOT_DIR/frontend"
npm ci --no-audit --no-fund && npm run build

echo "[3/4] Empaquetando código (backend, sidecar, frontend/dist, deploy/rocky10)..."
cp -r "$ROOT_DIR/backend/app" "$ROOT_DIR/backend/alembic" "$ROOT_DIR/backend/alembic.ini" "$ROOT_DIR/backend/pyproject.toml" "$OUT_DIR/app/backend/"
cp -r "$ROOT_DIR/sidecar/app" "$ROOT_DIR/sidecar/pyproject.toml" "$ROOT_DIR/sidecar/.env.example" "$OUT_DIR/app/sidecar/"
cp -r "$ROOT_DIR/frontend/dist" "$OUT_DIR/app/frontend/"
cp -r "$ROOT_DIR/deploy/rocky10" "$OUT_DIR/app/deploy/"

cat > "$OUT_DIR/INSTALL_OFFLINE.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
exec bash "$DIR/app/deploy/rocky10/scripts/install-rocky10.sh" --offline-wheels "$DIR/wheels" "$@"
EOF
chmod +x "$OUT_DIR/INSTALL_OFFLINE.sh" "$OUT_DIR/app/deploy/rocky10/scripts/"*.sh

echo "[4/4] Generando bundle $BUNDLE_NAME..."
tar -czf "${ROOT_DIR}/${BUNDLE_NAME}" -C "$OUT_DIR" .
ls -lh "${ROOT_DIR}/${BUNDLE_NAME}"
echo "Paquete offline generado en: ${ROOT_DIR}/${BUNDLE_NAME}"
echo "En el servidor destino: tar -xzf ${BUNDLE_NAME} -C /tmp/sd-offline && sudo bash /tmp/sd-offline/INSTALL_OFFLINE.sh"
