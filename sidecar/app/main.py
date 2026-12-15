from pathlib import Path
from typing import Any, Literal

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
    authenticate_operator,
    create_operator,
    create_sidecar_token,
    delete_operator,
    get_current_operator_info,
    list_operators,
    require_sidecar_roles,
    update_operator,
)

STATIC_INDEX = Path(__file__).resolve().parent / "static" / "index.html"

app = FastAPI(
    title="ServiceDelivery Sidecar · Monitoreo y Mantenimiento",
    version="0.2.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)


class SidecarLoginRequest(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)


class OperatorCreateRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9._-]+$")
    display_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    role: Literal["admin", "operador", "lectura"] = "lectura"


class OperatorUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=120)
    password: str | None = Field(default=None, min_length=8, max_length=128)
    role: Literal["admin", "operador", "lectura"] | None = None
    is_active: bool | None = None


@app.get("/", include_in_schema=False)
def sidecar_ui() -> FileResponse:
    return FileResponse(STATIC_INDEX)


@app.post("/api/auth/login")
def sidecar_login(payload: SidecarLoginRequest) -> dict[str, Any]:
    op = authenticate_operator(payload.username, payload.password)
    if op is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales inválidas para consola Sidecar",
        )
    token = create_sidecar_token(op["username"], role=op["role"])
    return {
        "access_token": token,
        "token_type": "bearer",
        "operator": op["username"],
        "display_name": op["display_name"],
        "role": op["role"],
    }


@app.get("/api/auth/me")
def sidecar_me(info: dict[str, str] = Depends(get_current_operator_info)) -> dict[str, str]:
    return info


@app.get("/api/infra/snapshot")
def infra_snapshot(_: dict[str, str] = Depends(get_current_operator_info)) -> dict[str, Any]:
    return get_infrastructure_snapshot()


@app.get("/api/logs")
def logs_and_insights(
    level: str | None = Query(default=None),
    query: str | None = Query(default=None),
    source: str | None = Query(default="all"),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    _: dict[str, str] = Depends(get_current_operator_info),
) -> dict[str, Any]:
    return read_and_analyze_logs(
        level=level,
        query=query,
        source=source,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
    )


@app.get("/api/maintenance/actions")
def maintenance_actions(
    info: dict[str, str] = Depends(require_sidecar_roles("admin", "operador")),
) -> dict[str, Any]:
    return {"actions": list_allowed_actions(), "audit": read_audit_log(), "role": info["role"]}


@app.post("/api/maintenance/git-status")
def run_git_status(
    info: dict[str, str] = Depends(require_sidecar_roles("admin", "operador")),
) -> dict[str, Any]:
    return execute_allowlisted_action("git_status", operator=info["username"], role=info["role"])


@app.post("/api/maintenance/disk-backups")
def run_disk_backups(
    info: dict[str, str] = Depends(require_sidecar_roles("admin", "operador")),
) -> dict[str, Any]:
    return execute_allowlisted_action("disk_backups", operator=info["username"], role=info["role"])


@app.post("/api/maintenance/ssl-status")
def run_ssl_status(
    info: dict[str, str] = Depends(require_sidecar_roles("admin", "operador")),
) -> dict[str, Any]:
    return execute_allowlisted_action("ssl_status", operator=info["username"], role=info["role"])


@app.post("/api/maintenance/backup-db")
def run_backup_db(
    info: dict[str, str] = Depends(require_sidecar_roles("admin", "operador")),
) -> dict[str, Any]:
    return execute_allowlisted_action("backup_db", operator=info["username"], role=info["role"])


@app.post("/api/maintenance/upgrade-app")
def run_upgrade_app(
    info: dict[str, str] = Depends(require_sidecar_roles("admin")),
) -> dict[str, Any]:
    return execute_allowlisted_action("upgrade_app", operator=info["username"], role=info["role"])


@app.post("/api/maintenance/restart-api")
def run_restart_api(
    info: dict[str, str] = Depends(require_sidecar_roles("admin", "operador")),
) -> dict[str, Any]:
    return execute_allowlisted_action("restart_api", operator=info["username"], role=info["role"])


@app.post("/api/maintenance/restart-scheduler")
def run_restart_scheduler(
    info: dict[str, str] = Depends(require_sidecar_roles("admin", "operador")),
) -> dict[str, Any]:
    return execute_allowlisted_action(
        "restart_scheduler", operator=info["username"], role=info["role"]
    )


@app.post("/api/maintenance/restart-nginx")
def run_restart_nginx(
    info: dict[str, str] = Depends(require_sidecar_roles("admin", "operador")),
) -> dict[str, Any]:
    return execute_allowlisted_action("restart_nginx", operator=info["username"], role=info["role"])


# ---------------------------------------------------------------------------
# Sidecar Operators & Roles Management (Admin only)
# ---------------------------------------------------------------------------


@app.get("/api/operators")
def get_operators(
    _: dict[str, str] = Depends(require_sidecar_roles("admin")),
) -> list[dict[str, Any]]:
    return list_operators()


@app.post("/api/operators", status_code=status.HTTP_201_CREATED)
def add_operator(
    payload: OperatorCreateRequest,
    _: dict[str, str] = Depends(require_sidecar_roles("admin")),
) -> dict[str, Any]:
    try:
        return create_operator(
            username=payload.username,
            display_name=payload.display_name,
            password=payload.password,
            role=payload.role,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.patch("/api/operators/{username}")
def edit_operator(
    username: str,
    payload: OperatorUpdateRequest,
    _: dict[str, str] = Depends(require_sidecar_roles("admin")),
) -> dict[str, Any]:
    try:
        return update_operator(
            username,
            display_name=payload.display_name,
            role=payload.role,
            password=payload.password,
            is_active=payload.is_active,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.delete("/api/operators/{username}")
def remove_operator(
    username: str,
    _: dict[str, str] = Depends(require_sidecar_roles("admin")),
) -> dict[str, Any]:
    try:
        delete_operator(username)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"deleted": True, "username": username}
