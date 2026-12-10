import uuid
from datetime import datetime, timezone
from typing import Any

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.security import (
    create_access_token,
    get_current_user,
    get_user_permissions,
    hash_password,
    require_permission,
    verify_password,
)
from app.db.models import (
    LifecycleAuditEvent,
    Role,
    SupportGroupMember,
    User,
    UserCatalogRole,
)
from app.db.session import get_db
from app.services.config_audit_service import ConfigAuditService
from app.services.ldap_service import AdAccessDeniedError, LdapService
from app.services.rbac_service import (
    ALL_PERMISSIONS,
    RbacService,
    TechnicianLimitReachedError,
)
from app.services.sso_service import (
    build_entra_authorize_url,
    create_sso_exchange_code,
    exchange_entra_code_for_claims,
    get_system_sso_config,
    public_sso_summary,
    verify_sso_exchange_code,
    verify_sso_state_token,
)

router = APIRouter()


class BootstrapAdminRequest(BaseModel):
    upn: str = Field(min_length=3, max_length=255)
    display_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    upn: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class CustomRoleCreate(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=2, max_length=120)
    description: str | None = None
    is_technician_role: bool = True
    permissions: list[str] = Field(min_length=1)


class RoleAssignRequest(BaseModel):
    user_id: uuid.UUID
    role_id: uuid.UUID
    catalog_id: uuid.UUID | None = None


@router.get("/auth/status")
def auth_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    existing_count = db.scalar(select(func.count()).select_from(User)) or 0
    return {
        "has_users": existing_count > 0,
        "sso": public_sso_summary(db),
    }


class SsoExchangeRequest(BaseModel):
    code: str = Field(min_length=10, max_length=2048)


@router.get("/auth/sso/entra/login")
def entra_sso_login(
    next_path: str = Query(default="/"),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    cfg, base_url = get_system_sso_config(db)
    tenant_id = str(cfg.get("tenant_id") or "").strip()
    client_id = str(cfg.get("client_id") or "").strip()
    client_secret = str(cfg.get("client_secret") or "").strip()
    if not cfg.get("enabled") or not tenant_id or not client_id or not client_secret:
        err = quote("SSO con Microsoft Entra ID no está habilitado o configurado.")
        return RedirectResponse(url=f"{base_url}/?sso_error={err}", status_code=302)

    redirect_uri = f"{base_url}/api/v1/auth/sso/entra/callback"
    auth_url, _ = build_entra_authorize_url(
        tenant_id=tenant_id,
        client_id=client_id,
        redirect_uri=redirect_uri,
        next_path=next_path,
    )
    return RedirectResponse(url=auth_url, status_code=302)


@router.get("/auth/sso/entra/callback")
def entra_sso_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    cfg, base_url = get_system_sso_config(db)
    if error:
        msg = (error_description or error)[:220]
        return RedirectResponse(
            url=f"{base_url}/?sso_error={quote(f'Microsoft Entra ID: {msg}')}", status_code=302
        )
    if not code or not state:
        return RedirectResponse(
            url=f"{base_url}/?sso_error={quote('Respuesta SSO incompleta de Microsoft Entra ID.')}",
            status_code=302,
        )

    try:
        state_data = verify_sso_state_token(state)
    except Exception:
        return RedirectResponse(
            url=f"{base_url}/?sso_error={quote('La solicitud de inicio de sesión SSO expiró. Intenta nuevamente.')}",
            status_code=302,
        )

    tenant_id = str(cfg.get("tenant_id") or "").strip()
    client_id = str(cfg.get("client_id") or "").strip()
    client_secret = str(cfg.get("client_secret") or "").strip()
    redirect_uri = f"{base_url}/api/v1/auth/sso/entra/callback"

    try:
        claims = exchange_entra_code_for_claims(
            tenant_id=tenant_id,
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=redirect_uri,
            code=code,
            expected_nonce=state_data.get("nonce"),
        )
    except Exception as exc:
        return RedirectResponse(
            url=f"{base_url}/?sso_error={quote(str(exc)[:240])}", status_code=302
        )

    upn = str(
        claims.get("preferred_username") or claims.get("upn") or claims.get("email") or ""
    ).strip().lower()
    email_addr = str(claims.get("email") or upn).strip().lower()
    display_name = str(claims.get("name") or upn).strip()
    if not upn:
        return RedirectResponse(
            url=f"{base_url}/?sso_error={quote('Microsoft Entra ID no devolvió el correo o UPN del usuario.')}",
            status_code=302,
        )

    try:
        user = LdapService(db).sync_and_authorize_sso_user(
            upn=upn, display_name=display_name, email=email_addr
        )
    except AdAccessDeniedError as exc:
        db.rollback()
        return RedirectResponse(
            url=f"{base_url}/?sso_error={quote(str(exc)[:260])}", status_code=302
        )

    db.add(
        LifecycleAuditEvent(
            entity_type="user",
            entity_id=str(user.id),
            event_type="auth.sso_login",
            actor_id=str(user.id),
            actor_name=user.display_name,
            new_state={"provider": "entra_id", "upn": user.upn},
        )
    )
    db.commit()

    me = _serialize_me(db, user)
    landing_view = (
        "dashboard"
        if me["is_staff"]
        else str(cfg.get("end_user_landing") or "catalog")
    )
    exchange_code = create_sso_exchange_code(
        user_id=user.id, upn=user.upn, landing_view=landing_view
    )
    return RedirectResponse(
        url=f"{base_url}/?sso_code={quote(exchange_code)}", status_code=302
    )


@router.post("/auth/sso/exchange")
def entra_sso_exchange(
    payload: SsoExchangeRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        data = verify_sso_exchange_code(payload.code)
        user_id = uuid.UUID(data["sub"])
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Código SSO inválido o expirado",
        ) from exc

    user = db.scalar(select(User).where(User.id == user_id, User.is_active.is_(True)))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario no encontrado o inactivo",
        )
    token = create_access_token(user_id=user.id, upn=user.upn)
    me = _serialize_me(db, user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": me,
        "landing_view": data.get("landing_view") or ("dashboard" if me["is_staff"] else "catalog"),
    }


@router.post("/auth/bootstrap-admin", status_code=status.HTTP_201_CREATED)
def bootstrap_admin(
    payload: BootstrapAdminRequest, db: Session = Depends(get_db)
) -> dict[str, Any]:
    existing_count = db.scalar(select(func.count()).select_from(User)) or 0
    if existing_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El administrador inicial ya fue creado.",
        )

    rbac = RbacService(db)
    roles = rbac.seed_system_roles()
    admin_role = next(r for r in roles if r.code == "admin_global")

    upn = payload.upn.strip().lower()
    user = User(
        username=upn.split("@")[0],
        upn=upn,
        email=upn,
        display_name=payload.display_name.strip(),
        auth_source="local",
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    db.add(user)
    db.flush()

    rbac.assign_user_role(
        user_id=user.id, role_id=admin_role.id, catalog_id=None, assigned_via="bootstrap"
    )
    db.add(
        LifecycleAuditEvent(
            entity_type="user",
            entity_id=str(user.id),
            event_type="auth.bootstrap_admin",
            actor_id=str(user.id),
            actor_name=user.display_name,
        )
    )
    db.commit()
    token = create_access_token(user_id=user.id, upn=user.upn)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"id": str(user.id), "upn": user.upn, "display_name": user.display_name},
    }


@router.post("/auth/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    upn = payload.upn.strip().lower()
    user = db.scalar(select(User).where(User.upn == upn, User.is_active.is_(True)))

    authenticated_user: User | None = None
    if user is not None and user.auth_source == "local":
        if user.password_hash and verify_password(payload.password, user.password_hash):
            authenticated_user = user
    else:
        ldap_svc = LdapService(db)
        try:
            authenticated_user = ldap_svc.authenticate_upn(upn, payload.password)
        except AdAccessDeniedError as exc:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=str(exc),
            ) from exc

    if authenticated_user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales inválidas",
        )

    authenticated_user.last_login_at = datetime.now(timezone.utc)
    db.add(
        LifecycleAuditEvent(
            entity_type="user",
            entity_id=str(authenticated_user.id),
            event_type="auth.login",
            actor_id=str(authenticated_user.id),
            actor_name=authenticated_user.display_name,
            new_state={"auth_source": authenticated_user.auth_source},
        )
    )
    db.commit()

    token = create_access_token(user_id=authenticated_user.id, upn=authenticated_user.upn)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": _serialize_me(db, authenticated_user),
    }


def _serialize_me(db: Session, user: User) -> dict[str, Any]:
    perms = sorted(get_user_permissions(db, user.id))
    role_rows = list(
        db.scalars(
            select(Role)
            .join(UserCatalogRole, UserCatalogRole.role_id == Role.id)
            .where(UserCatalogRole.user_id == user.id)
        )
    )
    role_codes = sorted({r.code for r in role_rows})
    is_admin = "admin_global" in role_codes or "system.maintenance" in perms
    is_staff = is_admin or any(
        r.is_technician_role or r.code in ("supervisor", "technician", "admin_global")
        for r in role_rows
    )
    return {
        "id": str(user.id),
        "upn": user.upn,
        "email": user.email or user.upn,
        "display_name": user.display_name,
        "department": user.department,
        "location": user.location,
        "ip_phone": user.ip_phone,
        "roles": role_codes,
        "is_admin": is_admin,
        "is_staff": is_staff,
        "permissions": perms,
    }


@router.get("/auth/me")
def get_me(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return _serialize_me(db, current_user)


@router.get("/rbac/permissions")
def list_available_permissions() -> list[dict[str, str]]:
    return ALL_PERMISSIONS


@router.get("/rbac/users/search")
def search_users(
    q: str = Query(default="", max_length=120),
    catalog_id: uuid.UUID | None = Query(default=None),
    support_group_id: uuid.UUID | None = Query(default=None),
    only_agents: bool = Query(default=True),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Scalable server-side user search (10,000+ AD accounts) with support-role & queue prioritization."""
    stmt = select(User).where(User.is_active.is_(True))

    if only_agents:
        agent_role_subq = (
            select(UserCatalogRole.user_id)
            .join(Role, Role.id == UserCatalogRole.role_id)
            .where(
                or_(
                    Role.is_technician_role.is_(True),
                    Role.code.in_(("admin_global", "supervisor", "technician")),
                )
            )
        )
        if catalog_id is not None:
            agent_role_subq = agent_role_subq.where(
                or_(
                    UserCatalogRole.catalog_id == catalog_id,
                    UserCatalogRole.catalog_id.is_(None),
                )
            )
        stmt = stmt.where(User.id.in_(agent_role_subq))

    term = q.strip()
    if term:
        pattern = f"%{term}%"
        stmt = stmt.where(
            or_(
                User.display_name.ilike(pattern),
                User.upn.ilike(pattern),
                User.email.ilike(pattern),
                User.department.ilike(pattern),
                User.username.ilike(pattern),
            )
        )

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)

    group_member_ids: set[uuid.UUID] = set()
    if support_group_id is not None:
        group_member_ids = set(
            db.scalars(
                select(SupportGroupMember.user_id).where(
                    SupportGroupMember.group_id == support_group_id
                )
            )
        )

    if group_member_ids:
        # Order members of the selected support group first, then alphabetically
        from sqlalchemy import case

        order_expr = case((User.id.in_(group_member_ids), 0), else_=1)
        rows = list(
            db.scalars(
                stmt.order_by(order_expr.asc(), User.display_name.asc()).offset(offset).limit(limit)
            )
        )
    else:
        rows = list(
            db.scalars(stmt.order_by(User.display_name.asc()).offset(offset).limit(limit))
        )

    user_ids = [u.id for u in rows]
    roles_by_user: dict[uuid.UUID, list[str]] = {}
    if user_ids:
        for uid, rcode in db.execute(
            select(UserCatalogRole.user_id, Role.code)
            .join(Role, Role.id == UserCatalogRole.role_id)
            .where(UserCatalogRole.user_id.in_(user_ids))
        ):
            roles_by_user.setdefault(uid, [])
            if rcode not in roles_by_user[uid]:
                roles_by_user[uid].append(rcode)

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": str(u.id),
                "upn": u.upn,
                "display_name": u.display_name,
                "email": u.email or u.upn,
                "department": u.department,
                "location": u.location,
                "ip_phone": u.ip_phone,
                "auth_source": u.auth_source,
                "roles": roles_by_user.get(u.id, []),
                "in_selected_group": u.id in group_member_ids,
            }
            for u in rows
        ],
    }


@router.get("/rbac/users")
def list_users(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    users = list(db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.display_name.asc())))
    return [
        {
            "id": str(u.id),
            "upn": u.upn,
            "display_name": u.display_name,
            "email": u.email,
        }
        for u in users
    ]


@router.get("/rbac/roles")
def list_roles(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rbac = RbacService(db)
    rbac.seed_system_roles()
    db.commit()
    roles = list(db.scalars(select(Role).order_by(Role.is_system.desc(), Role.name.asc())))
    return [
        {
            "id": str(r.id),
            "code": r.code,
            "name": r.name,
            "description": r.description,
            "is_system": r.is_system,
            "is_technician_role": r.is_technician_role,
            "permissions": r.permissions,
        }
        for r in roles
    ]


@router.post("/rbac/roles", status_code=status.HTTP_201_CREATED)
def create_custom_role(
    payload: CustomRoleCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("rbac.manage")),
) -> dict[str, Any]:
    rbac = RbacService(db)
    try:
        role = rbac.create_custom_role(
            code=payload.code,
            name=payload.name,
            description=payload.description,
            is_technician_role=payload.is_technician_role,
            permissions=payload.permissions,
        )
        ConfigAuditService(db).record(
            section="roles",
            entity_type="role",
            entity_id=role.id,
            action="create",
            actor=current_user,
            after_value={
                "code": role.code,
                "name": role.name,
                "is_technician_role": role.is_technician_role,
                "permissions": role.permissions,
            },
            summary=f"Rol personalizado '{role.name}' creado",
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "id": str(role.id),
        "code": role.code,
        "name": role.name,
        "is_system": role.is_system,
        "is_technician_role": role.is_technician_role,
        "permissions": role.permissions,
    }


@router.post("/rbac/assign", status_code=status.HTTP_201_CREATED)
def assign_role(
    payload: RoleAssignRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("rbac.manage")),
) -> dict[str, Any]:
    rbac = RbacService(db)
    try:
        assignment = rbac.assign_user_role(
            user_id=payload.user_id,
            role_id=payload.role_id,
            catalog_id=payload.catalog_id,
            assigned_via="manual",
        )
        ConfigAuditService(db).record(
            section="roles",
            entity_type="user_catalog_role",
            entity_id=assignment.id,
            catalog_id=payload.catalog_id,
            action="create",
            actor=current_user,
            after_value={
                "user_id": str(payload.user_id),
                "role_id": str(payload.role_id),
                "catalog_id": str(payload.catalog_id) if payload.catalog_id else None,
            },
            summary="Rol asignado a usuario",
        )
        db.commit()
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TechnicianLimitReachedError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"id": str(assignment.id), "assigned_via": assignment.assigned_via}
