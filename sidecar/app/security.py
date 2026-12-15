import hmac
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_sidecar_settings

bearer_scheme = HTTPBearer(auto_error=False)

VALID_ROLES = ("admin", "operador", "lectura")


def _operators_file() -> Path:
    settings = get_sidecar_settings()
    data_dir = Path(settings.data_dir)
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        return data_dir / "operators.json"
    except OSError:
        fallback = Path(settings.log_dir)
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback / "sidecar-operators.json"


def _load_extra_operators() -> list[dict[str, Any]]:
    fp = _operators_file()
    if not fp.is_file():
        return []
    try:
        data = json.loads(fp.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_extra_operators(items: list[dict[str, Any]]) -> None:
    fp = _operators_file()
    fp.parent.mkdir(parents=True, exist_ok=True)
    fp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(fp, 0o600)
    except OSError:
        pass


def hash_password(raw: str) -> str:
    return bcrypt.hashpw(raw.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password_hash(raw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(raw.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def authenticate_operator(username: str, password: str) -> dict[str, Any] | None:
    """Authenticates break-glass env admin first, then extra local operators from operators.json."""
    settings = get_sidecar_settings()
    uname = username.strip()

    if hmac.compare_digest(uname, settings.sidecar_admin_user) and hmac.compare_digest(
        password, settings.sidecar_admin_password
    ):
        return {
            "username": settings.sidecar_admin_user,
            "display_name": "Administrador Principal (Env)",
            "role": "admin",
            "is_env_admin": True,
        }

    for op in _load_extra_operators():
        if not op.get("is_active", True):
            continue
        if op.get("username", "").lower() == uname.lower():
            if verify_password_hash(password, op.get("password_hash", "")):
                return {
                    "username": op["username"],
                    "display_name": op.get("display_name") or op["username"],
                    "role": op.get("role") if op.get("role") in VALID_ROLES else "lectura",
                    "is_env_admin": False,
                }
    return None


def verify_operator_credentials(username: str, password: str) -> bool:
    return authenticate_operator(username, password) is not None


def list_operators() -> list[dict[str, Any]]:
    settings = get_sidecar_settings()
    result: list[dict[str, Any]] = [
        {
            "username": settings.sidecar_admin_user,
            "display_name": "Administrador Principal (sidecar.env)",
            "role": "admin",
            "is_active": True,
            "is_env_admin": True,
            "created_at": None,
        }
    ]
    for op in _load_extra_operators():
        result.append(
            {
                "username": op["username"],
                "display_name": op.get("display_name") or op["username"],
                "role": op.get("role", "lectura"),
                "is_active": bool(op.get("is_active", True)),
                "is_env_admin": False,
                "created_at": op.get("created_at"),
            }
        )
    return result


def create_operator(
    *, username: str, display_name: str, password: str, role: str
) -> dict[str, Any]:
    settings = get_sidecar_settings()
    uname = username.strip().lower()
    if role not in VALID_ROLES:
        raise ValueError(f"Rol inválido. Usa uno de: {', '.join(VALID_ROLES)}")
    if uname == settings.sidecar_admin_user.lower():
        raise ValueError("Ese nombre de usuario está reservado para el administrador principal.")
    ops = _load_extra_operators()
    if any(o.get("username", "").lower() == uname for o in ops):
        raise ValueError(f"El operador '{uname}' ya existe.")
    rec = {
        "username": uname,
        "display_name": (display_name or uname).strip(),
        "role": role,
        "password_hash": hash_password(password),
        "is_active": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    ops.append(rec)
    _save_extra_operators(ops)
    return {
        "username": rec["username"],
        "display_name": rec["display_name"],
        "role": rec["role"],
        "is_active": rec["is_active"],
        "is_env_admin": False,
        "created_at": rec["created_at"],
    }


def update_operator(
    username: str,
    *,
    display_name: str | None = None,
    role: str | None = None,
    password: str | None = None,
    is_active: bool | None = None,
) -> dict[str, Any]:
    uname = username.strip().lower()
    ops = _load_extra_operators()
    target = next((o for o in ops if o.get("username", "").lower() == uname), None)
    if target is None:
        raise KeyError("Operador no encontrado")
    if display_name is not None:
        target["display_name"] = display_name.strip() or target["username"]
    if role is not None:
        if role not in VALID_ROLES:
            raise ValueError(f"Rol inválido. Usa uno de: {', '.join(VALID_ROLES)}")
        target["role"] = role
    if password:
        target["password_hash"] = hash_password(password)
    if is_active is not None:
        target["is_active"] = bool(is_active)
    _save_extra_operators(ops)
    return {
        "username": target["username"],
        "display_name": target["display_name"],
        "role": target["role"],
        "is_active": target["is_active"],
        "is_env_admin": False,
        "created_at": target.get("created_at"),
    }


def delete_operator(username: str) -> None:
    uname = username.strip().lower()
    ops = _load_extra_operators()
    new_ops = [o for o in ops if o.get("username", "").lower() != uname]
    if len(new_ops) == len(ops):
        raise KeyError("Operador no encontrado")
    _save_extra_operators(new_ops)


def create_sidecar_token(username: str, role: str = "admin") -> str:
    settings = get_sidecar_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": username,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.sidecar_jwt_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.sidecar_jwt_secret, algorithm=settings.sidecar_jwt_algorithm)


def get_current_operator_info(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict[str, str]:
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
        role = payload.get("role") or "admin"
        if role == "sidecar_operator":
            role = "admin"
        if not sub:
            raise ValueError("Missing sub")
        return {"username": str(sub), "role": str(role)}
    except (jwt.PyJWTError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de Sidecar inválido o expirado",
        ) from exc


def get_current_operator(info: dict[str, str] = Depends(get_current_operator_info)) -> str:
    return info["username"]


def require_sidecar_roles(*allowed_roles: str):
    def _dep(info: dict[str, str] = Depends(get_current_operator_info)) -> dict[str, str]:
        if info["role"] not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Tu rol '{info['role']}' no tiene permiso para esta operación.",
            )
        return info

    return _dep
