import json
import subprocess
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import get_sidecar_settings

CommandExecutor = Callable[[list[str]], subprocess.CompletedProcess[str]]


def default_executor(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    # Strictly shell=False (Zero Shell Injection)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300, shell=False, check=False)


_executor: CommandExecutor = default_executor


def _build_allowlist() -> dict[str, dict[str, Any]]:
    settings = get_sidecar_settings()
    scripts = Path(settings.scripts_dir)
    prefix = ["sudo"] if settings.use_sudo else []

    return {
        "git_status": {
            "label": "Ver estado de Git",
            "description": "Muestra rama, commit actual y si hay cambios pendientes en /opt/servicedelivery.",
            "dangerous": False,
            "cmd": ["git", "-c", f"safe.directory={settings.app_repo_dir}", "-C", settings.app_repo_dir, "status", "-sb"],
        },
        "disk_backups": {
            "label": "Listar Respaldos de BD",
            "description": "Muestra los respaldos PostgreSQL disponibles en /var/lib/servicedelivery/backups.",
            "dangerous": False,
            "cmd": ["ls", "-lh", "/var/lib/servicedelivery/backups"],
        },
        "ssl_status": {
            "label": "Verificar Certificado SSL",
            "description": "Inspecciona sujeto, emisor y fechas de vigencia del certificado HTTPS activo.",
            "dangerous": False,
            "cmd": [
                "openssl",
                "x509",
                "-in",
                settings.ssl_cert_path,
                "-noout",
                "-subject",
                "-issuer",
                "-dates",
            ],
        },
        "backup_db": {
            "label": "Respaldar Base de Datos (pg_dump)",
            "description": "Genera un respaldo completo comprimido de PostgreSQL en /var/lib/servicedelivery/backups.",
            "dangerous": False,
            "cmd": [*prefix, str(scripts / "backup-db.sh")],
        },
        "upgrade_app": {
            "label": "Actualizar App desde Git + Migrar BD",
            "description": "Respalda BD, baja última versión, compila frontend, aplica Alembic y reinicia servicios.",
            "dangerous": True,
            "cmd": [*prefix, str(scripts / "upgrade-rocky10.sh")],
        },
        "restart_api": {
            "label": "Reiniciar API Principal (servicedelivery-api)",
            "description": "Reinicia los workers FastAPI/Uvicorn del puerto 8000 (corte de ~2 segundos).",
            "dangerous": True,
            "cmd": [*prefix, "/usr/bin/systemctl", "restart", "servicedelivery-api.service"],
        },
        "restart_scheduler": {
            "label": "Reiniciar Worker SLA/Correo (servicedelivery-scheduler)",
            "description": "Reinicia el temporizador que procesa correo M365, SLA y sincronización CMDB Oracle.",
            "dangerous": True,
            "cmd": [*prefix, "/usr/bin/systemctl", "restart", "servicedelivery-scheduler.timer"],
        },
        "restart_nginx": {
            "label": "Reiniciar Nginx (Puertos 80/443)",
            "description": "Reinicia el proxy inverso HTTPS principal.",
            "dangerous": True,
            "cmd": [*prefix, "/usr/bin/systemctl", "restart", "nginx.service"],
        },
    }


def list_allowed_actions() -> list[dict[str, Any]]:
    allowlist = _build_allowlist()
    return [
        {
            "action_id": k,
            "label": v["label"],
            "description": v.get("description", ""),
            "dangerous": bool(v.get("dangerous", False)),
        }
        for k, v in allowlist.items()
    ]


def _resolve_audit_path() -> Path:
    """Stores audit log in data_dir (owned by sidecar user) with writable fallback to log_dir."""
    settings = get_sidecar_settings()
    for base in (Path(settings.data_dir), Path(settings.log_dir)):
        try:
            base.mkdir(parents=True, exist_ok=True)
            candidate = base / "sidecar-audit.jsonl"
            with candidate.open("a", encoding="utf-8"):
                pass
            return candidate
        except OSError:
            continue
    # Last resort temp fallback so maintenance never fails with HTTP 500
    tmp = Path("/tmp/servicedelivery-sidecar-audit.jsonl")
    return tmp


def _append_audit(entry: dict[str, Any]) -> None:
    audit_path = _resolve_audit_path()
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def read_audit_log(limit: int = 50) -> list[dict[str, Any]]:
    settings = get_sidecar_settings()
    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for candidate in (
        Path(settings.data_dir) / "sidecar-audit.jsonl",
        Path(settings.log_dir) / "sidecar-audit.jsonl",
    ):
        if not candidate.is_file():
            continue
        lines = candidate.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in reversed(lines[-limit:]):
            try:
                rec = json.loads(line)
                rid = rec.get("id") or f"{rec.get('timestamp')}-{rec.get('action_id')}"
                if rid not in seen_ids:
                    seen_ids.add(rid)
                    items.append(rec)
            except json.JSONDecodeError:
                pass
    items.sort(key=lambda x: x.get("timestamp") or "", reverse=True)
    return items[:limit]


def execute_allowlisted_action(
    action_id: str, *, operator: str, role: str = "admin"
) -> dict[str, Any]:
    allowlist = _build_allowlist()
    spec = allowlist.get(action_id)
    if spec is None:
        raise KeyError(f"Acción '{action_id}' no está en la allowlist estática")

    cmd: list[str] = spec["cmd"]
    t0 = time.perf_counter()
    proc = _executor(cmd)
    duration_ms = round((time.perf_counter() - t0) * 1000, 1)
    ok = proc.returncode == 0
    record = {
        "id": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "operator": operator,
        "role": role,
        "action_id": action_id,
        "label": spec["label"],
        "status": "ok" if ok else "error",
        "returncode": proc.returncode,
        "duration_ms": duration_ms,
        "stdout": (proc.stdout or "")[-6000:],
        "stderr": (proc.stderr or "")[-4000:],
    }
    _append_audit(record)
    return record
