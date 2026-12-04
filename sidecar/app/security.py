import hmac
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_sidecar_settings

bearer_scheme = HTTPBearer(auto_error=False)


def verify_operator_credentials(username: str, password: str) -> bool:
    settings = get_sidecar_settings()
    user_ok = hmac.compare_digest(username.strip(), settings.sidecar_admin_user)
    pass_ok = hmac.compare_digest(password, settings.sidecar_admin_password)
    return user_ok and pass_ok


def create_sidecar_token(username: str) -> str:
    settings = get_sidecar_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": username,
        "role": "sidecar_operator",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.sidecar_jwt_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.sidecar_jwt_secret, algorithm=settings.sidecar_jwt_algorithm)


def get_current_operator(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autenticación obligatoria para acceder al Sidecar (Puerto 5000)",
        )
    settings = get_sidecar_settings()
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.sidecar_jwt_secret,
            algorithms=[settings.sidecar_jwt_algorithm],
        )
        sub = payload.get("sub")
        if not sub:
            raise ValueError("Missing sub")
        return str(sub)
    except (jwt.PyJWTError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de Sidecar inválido o expirado",
        ) from exc
