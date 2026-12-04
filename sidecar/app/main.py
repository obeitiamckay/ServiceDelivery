from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.infra_monitor import get_infrastructure_snapshot
from app.log_analyzer import read_and_analyze_logs
from app.maintenance_runner import (
    execute_allowlisted_action,
    list_allowed_actions,
    read_audit_log,
)
from app.security import (
    create_sidecar_token,
    get_current_operator,
    verify_operator_credentials,
)

STATIC_INDEX = Path(__file__).resolve().parent / "static" / "index.html"

app = FastAPI(
    title="ServiceDelivery Sidecar · Monitoreo y Mantenimiento",
    version="0.1.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)


class SidecarLoginRequest(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)


@app.get("/", include_in_schema=False)
def sidecar_ui() -> FileResponse:
    return FileResponse(STATIC_INDEX)


@app.post("/api/auth/login")
def sidecar_login(payload: SidecarLoginRequest) -> dict[str, Any]:
    if not verify_operator_credentials(payload.username, payload.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales inválidas para consola Sidecar",
        )
    token = create_sidecar_token(payload.username)
    return {"access_token": token, "token_type": "bearer", "operator": payload.username}


@app.get("/api/infra/snapshot")
def infra_snapshot(_: str = Depends(get_current_operator)) -> dict[str, Any]:
    return get_infrastructure_snapshot()


@app.get("/api/logs")
def logs_and_insights(
    level: str | None = Query(default=None),
    query: str | None = Query(default=None),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    _: str = Depends(get_current_operator),
) -> dict[str, Any]:
    return read_and_analyze_logs(
        level=level,
        query=query,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
    )


@app.get("/api/maintenance/actions")
def maintenance_actions(_: str = Depends(get_current_operator)) -> dict[str, Any]:
    return {"actions": list_allowed_actions(), "audit": read_audit_log()}


@app.post("/api/maintenance/git-status")
def run_git_status(operator: str = Depends(get_current_operator)) -> dict[str, Any]:
    return execute_allowlisted_action("git_status", operator=operator)


@app.post("/api/maintenance/backup-db")
def run_backup_db(operator: str = Depends(get_current_operator)) -> dict[str, Any]:
    return execute_allowlisted_action("backup_db", operator=operator)


@app.post("/api/maintenance/upgrade-app")
def run_upgrade_app(operator: str = Depends(get_current_operator)) -> dict[str, Any]:
    return execute_allowlisted_action("upgrade_app", operator=operator)


@app.post("/api/maintenance/restart-api")
def run_restart_api(operator: str = Depends(get_current_operator)) -> dict[str, Any]:
    return execute_allowlisted_action("restart_api", operator=operator)


@app.post("/api/maintenance/restart-scheduler")
def run_restart_scheduler(operator: str = Depends(get_current_operator)) -> dict[str, Any]:
    return execute_allowlisted_action("restart_scheduler", operator=operator)


@app.post("/api/maintenance/restart-nginx")
def run_restart_nginx(operator: str = Depends(get_current_operator)) -> dict[str, Any]:
    return execute_allowlisted_action("restart_nginx", operator=operator)
