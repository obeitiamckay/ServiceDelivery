import subprocess
from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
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
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)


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
                "stderr": proc.stderr[-1000:],
            },
        )

    return {
        "action": payload.action,
        "returncode": proc.returncode,
        "stdout": proc.stdout[-1000:],
    }
