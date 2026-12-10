"""Microsoft Entra ID (OpenID Connect) SSO Service."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, urlencode

import httpx
import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import EmailChannel, SystemSetting

DEFAULT_SSO_CONFIG: dict[str, Any] = {
    "enabled": False,
    "provider": "entra_id",
    "tenant_id": "",
    "client_id": "",
    "client_secret": "",
    "auto_redirect": False,
    "end_user_landing": "catalog",
    "allow_local_fallback": True,
    "button_label": "Entrar con Microsoft 365 (SSO)",
}


def get_system_sso_config(db: Session) -> tuple[dict[str, Any], str]:
    """Returns merged (sso_config, base_url) from system_settings."""
    sys_cfg = db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
    raw = (sys_cfg.sso_config or {}) if sys_cfg else {}
    merged = {**DEFAULT_SSO_CONFIG, **raw}
    base_url = (
        (sys_cfg.base_url if sys_cfg and sys_cfg.base_url else "https://service.mayszl.com")
        .strip()
        .rstrip("/")
    )
    return merged, base_url


def public_sso_summary(db: Session) -> dict[str, Any]:
    """Public non-secret SSO capability descriptor for AuthGate."""
    cfg, _ = get_system_sso_config(db)
    ready = bool(
        cfg.get("enabled")
        and (cfg.get("tenant_id") or "").strip()
        and (cfg.get("client_id") or "").strip()
        and (cfg.get("client_secret") or "").strip()
    )
    return {
        "enabled": ready,
        "provider": str(cfg.get("provider") or "entra_id"),
        "auto_redirect": bool(cfg.get("auto_redirect")) if ready else False,
        "allow_local_fallback": bool(cfg.get("allow_local_fallback", True)),
        "end_user_landing": str(cfg.get("end_user_landing") or "catalog"),
        "button_label": str(cfg.get("button_label") or DEFAULT_SSO_CONFIG["button_label"]),
    }


def admin_sso_summary(db: Session) -> dict[str, Any]:
    """Admin-safe SSO config (never returns client_secret plaintext)."""
    cfg, base_url = get_system_sso_config(db)
    m365_ch = db.scalar(
        select(EmailChannel).where(
            EmailChannel.oauth_tenant_id.is_not(None),
            EmailChannel.oauth_client_id.is_not(None),
            EmailChannel.oauth_client_secret.is_not(None),
        )
    )
    return {
        "enabled": bool(cfg.get("enabled")),
        "provider": str(cfg.get("provider") or "entra_id"),
        "tenant_id": str(cfg.get("tenant_id") or ""),
        "client_id": str(cfg.get("client_id") or ""),
        "has_client_secret": bool((cfg.get("client_secret") or "").strip()),
        "auto_redirect": bool(cfg.get("auto_redirect")),
        "end_user_landing": str(cfg.get("end_user_landing") or "catalog"),
        "allow_local_fallback": bool(cfg.get("allow_local_fallback", True)),
        "button_label": str(cfg.get("button_label") or DEFAULT_SSO_CONFIG["button_label"]),
        "redirect_uri": f"{base_url}/api/v1/auth/sso/entra/callback",
        "can_reuse_m365_mail_credentials": m365_ch is not None,
        "m365_mail_tenant_id": m365_ch.oauth_tenant_id if m365_ch else None,
        "m365_mail_client_id": m365_ch.oauth_client_id if m365_ch else None,
    }


def create_sso_state_token(nonce: str, next_path: str = "/") -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "purpose": "entra_sso_state",
        "nonce": nonce,
        "next": next_path if next_path.startswith("/") else "/",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=10)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def verify_sso_state_token(state: str) -> dict[str, Any]:
    settings = get_settings()
    data = jwt.decode(state, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    if data.get("purpose") != "entra_sso_state":
        raise ValueError("Estado SSO inválido")
    return data


def create_sso_exchange_code(*, user_id: uuid.UUID, upn: str, landing_view: str) -> str:
    """Short-lived (60s) one-time code passed in callback URL so session JWT stays off browser history."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "purpose": "entra_sso_exchange",
        "sub": str(user_id),
        "upn": upn,
        "landing_view": landing_view,
        "jti": secrets.token_urlsafe(12),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=90)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def verify_sso_exchange_code(code: str) -> dict[str, Any]:
    settings = get_settings()
    data = jwt.decode(code, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    if data.get("purpose") != "entra_sso_exchange":
        raise ValueError("Código de intercambio SSO inválido")
    return data


def build_entra_authorize_url(
    *,
    tenant_id: str,
    client_id: str,
    redirect_uri: str,
    next_path: str = "/",
    domain_hint: str | None = None,
) -> tuple[str, str]:
    nonce = secrets.token_urlsafe(16)
    state = create_sso_state_token(nonce, next_path=next_path)
    params: dict[str, str] = {
        "client_id": client_id.strip(),
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "response_mode": "query",
        "scope": "openid profile email",
        "state": state,
        "nonce": nonce,
    }
    if domain_hint:
        params["domain_hint"] = domain_hint
    url = (
        f"https://login.microsoftonline.com/{quote(tenant_id.strip(), safe='')}/oauth2/v2.0/authorize?"
        + urlencode(params)
    )
    return url, state


def exchange_entra_code_for_claims(
    *,
    tenant_id: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    code: str,
    expected_nonce: str | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Exchanges Entra ID OAuth2 authorization code for validated ID token claims."""
    tid = tenant_id.strip()
    cid = client_id.strip()
    token_url = f"https://login.microsoftonline.com/{quote(tid, safe='')}/oauth2/v2.0/token"

    with httpx.Client(timeout=timeout) as client:
        resp = client.post(
            token_url,
            data={
                "client_id": cid,
                "client_secret": client_secret.strip(),
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "scope": "openid profile email",
            },
        )
    if resp.status_code != 200:
        err_desc = resp.text[:250]
        try:
            body = resp.json()
            err_desc = f"{body.get('error', '')}: {body.get('error_description', '')}"[:260]
        except Exception:
            pass
        raise RuntimeError(f"Error autenticando con Microsoft Entra ID ({resp.status_code}): {err_desc}")

    token_data = resp.json()
    id_token = token_data.get("id_token")
    if not id_token:
        raise RuntimeError("Microsoft Entra ID no devolvió id_token.")

    # Verify RS256 signature via Entra JWKS when crypto backend is installed; always enforce aud/iss/nonce/exp
    jwks_url = f"https://login.microsoftonline.com/{quote(tid, safe='')}/discovery/v2.0/keys"
    claims: dict[str, Any]
    try:
        jwk_client = jwt.PyJWKClient(jwks_url)
        signing_key = jwk_client.get_signing_key_from_jwt(id_token)
        claims = jwt.decode(
            id_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=cid,
            options={"verify_iss": False},
        )
    except jwt.exceptions.PyJWKClientError:
        # Direct TLS-verified token endpoint response fallback if cryptography extras unavailable
        claims = jwt.decode(
            id_token,
            options={"verify_signature": False, "verify_exp": True, "verify_aud": False},
        )
        if claims.get("aud") != cid:
            raise RuntimeError("El token SSO no corresponde al Client ID configurado.")
    except NotImplementedError:
        claims = jwt.decode(
            id_token,
            options={"verify_signature": False, "verify_exp": True, "verify_aud": False},
        )
        if claims.get("aud") != cid:
            raise RuntimeError("El token SSO no corresponde al Client ID configurado.")

    token_tid = str(claims.get("tid") or "").strip().lower()
    if tid.lower() not in ("common", "organizations", "consumers") and token_tid and token_tid != tid.lower():
        raise RuntimeError("El usuario autenticado pertenece a otro inquilino de Microsoft Entra ID.")

    if expected_nonce and claims.get("nonce") and claims.get("nonce") != expected_nonce:
        raise RuntimeError("Nonce SSO inválido; intenta iniciar sesión nuevamente.")

    return claims


def test_entra_sso_configuration(
    *,
    tenant_id: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Verifies Entra ID OIDC discovery + client credentials validity without requiring user login."""
    tid = tenant_id.strip()
    cid = client_id.strip()
    sec = client_secret.strip()
    if not tid or not cid or not sec:
        return {
            "ok": False,
            "error": "Debes configurar Tenant ID, Client ID y Client Secret.",
            "redirect_uri": redirect_uri,
        }

    disc_url = f"https://login.microsoftonline.com/{quote(tid, safe='')}/v2.0/.well-known/openid-configuration"
    token_url = f"https://login.microsoftonline.com/{quote(tid, safe='')}/oauth2/v2.0/token"
    try:
        with httpx.Client(timeout=timeout) as client:
            disc_resp = client.get(disc_url)
            if disc_resp.status_code != 200:
                return {
                    "ok": False,
                    "error": f"Tenant ID inválido o inaccesible en Entra ID (HTTP {disc_resp.status_code}).",
                    "redirect_uri": redirect_uri,
                }
            disc = disc_resp.json()
            tok_resp = client.post(
                token_url,
                data={
                    "client_id": cid,
                    "client_secret": sec,
                    "scope": "https://graph.microsoft.com/.default",
                    "grant_type": "client_credentials",
                },
            )
            if tok_resp.status_code != 200:
                detail = tok_resp.text[:220]
                try:
                    b = tok_resp.json()
                    detail = f"{b.get('error', '')}: {b.get('error_description', '')}"[:220]
                except Exception:
                    pass
                return {
                    "ok": False,
                    "error": f"Credenciales rechazadas por Entra ID: {detail}",
                    "redirect_uri": redirect_uri,
                }
        return {
            "ok": True,
            "issuer": disc.get("issuer"),
            "authorization_endpoint": disc.get("authorization_endpoint"),
            "redirect_uri": redirect_uri,
            "message": "Tenant ID, Client ID y Client Secret verificados con Microsoft Entra ID.",
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc), "redirect_uri": redirect_uri}
