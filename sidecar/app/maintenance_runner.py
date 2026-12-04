import json
import subprocess
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import get_sidecar_settings

CommandExecutor = Callable[[list[str]], subprocess.CompletedProcess[str]]


def default_executor(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    # Strictly shell=False (Zero Shell Injection)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=180, shell=False, check=False)


_executor: CommandExecutor = default_executor


def _build_allowlist() -> dict[str, dict[str, Any]]:
    settings = get_sidecar_settings()
    scripts = Path(settings.scripts_dir)
    prefix = ["sudo"] if settings.use_sudo else []

    return {
        "git_status": {
            "label": "Ver estado de Git",
            "cmd": ["git", "-C", settings.app_repo_dir, "status", "-sb"],
        },
        "backup_db": {
            "label": "Respaldar Base de Datos (pg_dump)",
            "cmd": [*prefix, str(scripts / "backup-db.sh")],
        },
        "upgrade_app": {
            "label": "Actualizar App desde Git + Migrar BD",
            "cmd": [*prefix, str(scripts / "upgrade-rocky10.sh")],
        },
        "restart_api": {
            "label": "Reiniciar API Principal (servicedelivery-api)",
            "cmd": [*prefix, "/usr/bin/systemctl", "restart", "servicedelivery-api.service"],
        },
        "restart_scheduler": {
            "label": "Reiniciar Worker SLA/Correo (servicedelivery-scheduler)",
            "cmd": [*prefix, "/usr/bin/systemctl", "restart", "servicedelivery-scheduler.timer"],
        },
        "restart_nginx": {
            "label": "Reiniciar Nginx (Puertos 80/443)",
            "cmd": [*prefix, "/usr/bin/systemctl", "restart", "nginx.service"],
        },
    }


def list_allowed_actions() -> list[dict[str, str]]:
    allowlist = _build_allowlist()
    return [{"action_id": k, "label": v["label"]} for k, v in allowlist.items()]


def _append_audit(entry: dict[str, Any]) -> None:
    settings = get_sidecar_settings()
    log_dir = Path(settings.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    audit_path = log_dir / "sidecar-audit.jsonl"
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def read_audit_log(limit: int = 50) -> list[dict[str, Any]]:
    settings = get_sidecar_settings()
    audit_path = Path(settings.log_dir) / "sidecar-audit.jsonl"
    if not audit_path.is_file():
        return []
    lines = audit_path.read_text(encoding="utf-8", errors="replace").splitlines()
    items: list[dict[str, Any]] = []
    for line in reversed(lines[-limit:]):
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return items


def execute_allowlisted_action(action_id: str, *, operator: str) -> dict[str, Any]:
    allowlist = _build_allowlist()
    spec = allowlist.get(action_id)
    if spec is None:
        raise KeyError(f"Acción '{action_id}' no está en la allowlist estática")

    cmd: list[str] = spec["cmd"]
    proc = _executor(cmd)
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "operator": operator,
        "action_id": action_id,
        "label": spec["label"],
        "returncode": proc.returncode,
        "stdout": proc.stdout[-4000:],
        "stderr": proc.stderr[-4000:],
    }
    _append_audit(record)
    return record
