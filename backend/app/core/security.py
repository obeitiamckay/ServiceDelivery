import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Role, User, UserCatalogRole
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def create_access_token(*, user_id: uuid.UUID, upn: str) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "upn": upn,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    return jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Se requiere autenticación (Token Bearer)",
        )
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido o expirado",
        ) from exc

    user = db.scalar(select(User).where(User.id == user_id, User.is_active.is_(True)))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario no encontrado o inactivo",
        )
    return user


def get_optional_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    """Returns the authenticated user if a valid Bearer token is provided, else None."""
    if credentials is None or not credentials.credentials:
        return None
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None
    return db.scalar(select(User).where(User.id == user_id, User.is_active.is_(True)))


def get_user_permissions(
    db: Session, user_id: uuid.UUID, catalog_id: uuid.UUID | None = None
) -> set[str]:
    stmt = (
        select(Role.permissions)
        .join(UserCatalogRole, UserCatalogRole.role_id == Role.id)
        .where(UserCatalogRole.user_id == user_id)
    )
    if catalog_id is not None:
        stmt = stmt.where(
            (UserCatalogRole.catalog_id == catalog_id) | (UserCatalogRole.catalog_id.is_(None))
        )
    perms: set[str] = set()
    for perm_list in db.scalars(stmt):
        perms.update(perm_list or [])
    return perms


def require_permission(permission: str):
    def _dependency(
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        perms = get_user_permissions(db, current_user.id)
        if "*" in perms or permission in perms:
            return current_user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Permiso insuficiente: se requiere '{permission}'",
        )

    return _dependency


def ensure_portal_access(db: Session, user: User | None) -> None:
    """Enforces configurable AD portal/catalog access group (e.g. SG.ServiceDesk) when configured."""
    if user is None or user.auth_source == "local":
        return
    from app.db.models import AdDomain

    gated_domain = db.scalar(
        select(AdDomain).where(
            AdDomain.is_active.is_(True),
            AdDomain.allowed_access_group_dn.is_not(None),
        )
    )
    if gated_domain is None:
        return
    perms = get_user_permissions(db, user.id)
    if "*" in perms or "tickets.create" in perms:
        return
    grp_label = gated_domain.allowed_access_group_name or gated_domain.allowed_access_group_dn
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=(
            f"Acceso restringido: tu cuenta no pertenece al grupo de seguridad autorizado ({grp_label}) "
            "para acceder al catálogo o crear tickets."
        ),
    )
