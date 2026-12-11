import json
import subprocess
from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.security import require_permission
from app.db.models import LifecycleAuditEvent, User
from app.db.session import get_db

router = APIRouter()

ALLOWED_MAINTENANCE_ACTIONS: dict[str, list[str]] = {
    "git_status": ["git", "status", "-sb"],
    "git_pull": ["git", "pull", "--ff-only"],
    "db_migrate": ["alembic", "upgrade", "head"],
    "db_backup": ["sudo", "/opt/servicedelivery/scripts/backup-db.sh"],
    "restart_api": ["sudo", "/usr/bin/systemctl", "restart", "servicedelivery-api"],
    "restart_scheduler": ["sudo", "/usr/bin/systemctl", "restart", "servicedelivery-scheduler.timer"],
    "restart_nginx": ["sudo", "/usr/bin/systemctl", "restart", "nginx"],
    "full_upgrade": ["sudo", "/opt/servicedelivery/scripts/upgrade-rocky10.sh"],
}

CommandRunner = Callable[[list[str]], subprocess.CompletedProcess[str]]


def default_command_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    timeout_sec = 600 if any("upgrade-rocky10.sh" in c for c in cmd) else 120
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec, check=False)


_command_runner: CommandRunner = default_command_runner


class MaintenanceActionRequest(BaseModel):
    action: Literal[
        "git_status",
        "git_pull",
        "db_migrate",
        "db_backup",
        "restart_api",
        "restart_scheduler",
        "restart_nginx",
        "full_upgrade",
    ]


@router.get("/system/maintenance/actions")
def list_maintenance_actions(
    _: User = Depends(require_permission("system.admin")),
) -> list[dict[str, str]]:
    return [
        {"action": k, "command": " ".join(v)} for k, v in ALLOWED_MAINTENANCE_ACTIONS.items()
    ]


@router.get("/system/maintenance/update-status")
def check_update_status(
    _: User = Depends(require_permission("system.admin")),
) -> dict[str, Any]:
    """Checks installed Git revision and whether newer commits are available upstream."""
    try:
        cur = _command_runner(["git", "rev-parse", "--short", "HEAD"])
        branch = _command_runner(["git", "rev-parse", "--abbrev-ref", "HEAD"])
        _command_runner(["git", "fetch", "--quiet", "origin"])
        behind = _command_runner(["git", "rev-list", "--count", "HEAD..@{u}"])
        commits_behind = int(behind.stdout.strip()) if behind.returncode == 0 and behind.stdout.strip().isdigit() else 0
        return {
            "current_commit": cur.stdout.strip() if cur.returncode == 0 else "desconocido",
            "branch": branch.stdout.strip() if branch.returncode == 0 else "main",
            "commits_behind": commits_behind,
            "update_available": commits_behind > 0,
        }
    except Exception as exc:
        return {
            "current_commit": "desconocido",
            "branch": "main",
            "commits_behind": 0,
            "update_available": False,
            "error": str(exc),
        }


@router.get("/system/maintenance/autoconfig/export")
def export_autoconfig_download(
    include_secrets: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system.admin")),
) -> Response:
    """Exports the complete platform autoconfiguration JSON for clean Rocky Linux 10 reinstalls."""
    from app.cli.autoconfig import _detect_deploy_meta
    from app.services.autoconfig_service import export_autoconfig

    deploy_meta = _detect_deploy_meta(db, include_secrets=include_secrets)
    payload = export_autoconfig(
        db, include_secrets=include_secrets, deploy_meta=deploy_meta
    )
    db.add(
        LifecycleAuditEvent(
            entity_type="system",
            entity_id="rocky10_host",
            event_type="system.autoconfig_exported",
            actor_id=str(current_user.id),
            actor_name=current_user.display_name,
            new_state={"include_secrets": include_secrets},
        )
    )
    db.commit()

    fname = (
        "servicedelivery-autoconfig-completo.json"
        if include_secrets
        else "servicedelivery-autoconfig-plantilla.json"
    )
    return Response(
        content=json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.post("/system/maintenance/execute")
def execute_maintenance_action(
    payload: MaintenanceActionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system.admin")),
) -> dict[str, Any]:
    cmd = ALLOWED_MAINTENANCE_ACTIONS.get(payload.action)
    if cmd is None:
        raise HTTPException(status_code=400, detail="Acción de mantenimiento no permitida")

    proc = _command_runner(cmd)
    db.add(
        LifecycleAuditEvent(
            entity_type="system",
            entity_id="rocky10_host",
            event_type="system.maintenance_executed",
            actor_id=str(current_user.id),
            actor_name=current_user.display_name,
            new_state={
                "action": payload.action,
                "returncode": proc.returncode,
            },
        )
    )
    db.commit()

    if proc.returncode != 0:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "action": payload.action,
                "returncode": proc.returncode,
                "stderr": proc.stderr[-4000:],
            },
        )

    return {
        "action": payload.action,
        "returncode": proc.returncode,
        "stdout": proc.stdout[-4000:],
    }
