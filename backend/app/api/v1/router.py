import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.v1.ad import router as ad_router
from app.api.v1.analytics import router as analytics_router
from app.api.v1.auth_rbac import router as auth_rbac_router
from app.api.v1.automation import router as automation_router
from app.api.v1.catalog_items import router as catalog_items_router
from app.api.v1.cmdb_itsm import router as cmdb_itsm_router
from app.api.v1.config_admin import router as config_admin_router
from app.api.v1.email_channels import router as email_router
from app.api.v1.kb_cmdb import router as kb_cmdb_router
from app.api.v1.maintenance import router as maintenance_router
from app.api.v1.parameterization import router as parameterization_router
from app.api.v1.problems_changes import router as problems_changes_router
from app.api.v1.productivity import router as productivity_router
from app.api.v1.setup_wizard import router as setup_wizard_router
from app.api.v1.tickets import router as tickets_router
from app.core.config import get_settings
from app.db.session import get_db
from app.services.catalog_service import CatalogLimitReachedError, CatalogService
from app.services.media_storage import (
    MediaNotFoundError,
    MediaStorageService,
    MediaTooLargeError,
)

router = APIRouter()
router.include_router(parameterization_router)
router.include_router(auth_rbac_router)
router.include_router(ad_router)
router.include_router(tickets_router)
router.include_router(automation_router)
router.include_router(email_router)
router.include_router(catalog_items_router)
router.include_router(cmdb_itsm_router)
router.include_router(kb_cmdb_router)
router.include_router(problems_changes_router)
router.include_router(productivity_router)
router.include_router(analytics_router)
router.include_router(maintenance_router)
router.include_router(setup_wizard_router)
router.include_router(config_admin_router)


class CatalogCreateRequest(BaseModel):
    slug: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9-]+$")
    name: str = Field(min_length=2, max_length=150)
    department_code: str = Field(min_length=1, max_length=64)
    description: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)


@router.get("/health")
def health_check(db: Session = Depends(get_db)) -> dict[str, Any]:
    pg_version = db.execute(text("SELECT version()")).scalar_one()
    settings = get_settings()
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.app_version,
        "database": "postgresql",
        "database_version": pg_version,
    }


@router.get("/health/integrations")
def health_integrations_loopback(
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Loopback-only metadata for the local Sidecar console (zero secrets exposed)."""
    client_host = request.client.host if request.client else ""
    if client_host not in ("127.0.0.1", "::1", "testclient") or request.headers.get("X-Forwarded-For"):
        raise HTTPException(status_code=403, detail="Solo accesible desde localhost (Sidecar)")

    from app.db.models import (
        AdDomain,
        CmdbAsset,
        CmdbOracleDbConfig,
        EmailChannel,
        SystemSetting,
        Ticket,
        User,
    )

    alembic_rev = db.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).scalar_one_or_none()
    sys_cfg = db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
    sso_raw = dict((sys_cfg.sso_config or {}) if sys_cfg else {})

    ad_domains = [
        {
            "domain_name": d.domain_name,
            "ldap_url": d.ldap_url,
            "use_ssl": bool(d.use_ssl),
            "is_active": bool(d.is_active),
        }
        for d in db.scalars(select(AdDomain).order_by(AdDomain.domain_name.asc()))
    ]
    email_channels = [
        {
            "name": ch.name,
            "smtp_host": ch.smtp_host,
            "smtp_port": ch.smtp_port,
            "smtp_use_tls": bool(ch.smtp_use_tls),
            "inbound_protocol": ch.inbound_protocol,
            "imap_host": ch.imap_host,
            "imap_port": ch.imap_port,
            "oauth_mailbox": ch.oauth_mailbox,
            "is_active": bool(ch.is_active),
        }
        for ch in db.scalars(select(EmailChannel).order_by(EmailChannel.created_at.asc()))
    ]
    oracle_connectors = [
        {
            "name": oc.name,
            "host": oc.host,
            "port": oc.port,
            "service_name": oc.service_name,
            "sid": oc.sid,
            "use_thick_mode": bool(oc.use_thick_mode),
            "instant_client_dir": oc.instant_client_dir,
            "last_sync_at": oc.last_sync_at.isoformat() if oc.last_sync_at else None,
            "is_active": bool(oc.is_active),
        }
        for oc in db.scalars(select(CmdbOracleDbConfig).order_by(CmdbOracleDbConfig.created_at.asc()))
    ]

    return {
        "alembic_version": alembic_rev,
        "base_url": sys_cfg.base_url if sys_cfg else None,
        "sso": {
            "enabled": bool(sso_raw.get("enabled")),
            "provider": sso_raw.get("provider") or "entra_id",
            "tenant_configured": bool(sso_raw.get("tenant_id")),
        },
        "ad_domains": ad_domains,
        "email_channels": email_channels,
        "oracle_connectors": oracle_connectors,
        "counts": {
            "users": int(db.scalar(select(func.count(User.id))) or 0),
            "tickets": int(db.scalar(select(func.count(Ticket.id))) or 0),
            "cmdb_assets": int(db.scalar(select(func.count(CmdbAsset.id))) or 0),
        },
    }


@router.get("/system/info")
def system_info(db: Session = Depends(get_db)) -> dict[str, Any]:
    svc = CatalogService(db)
    sys_settings = svc.get_or_create_system_settings()
    db.commit()
    catalogs = svc.list_catalogs()
    return {
        "organization_name": sys_settings.organization_name,
        "logo_media_id": str(sys_settings.logo_media_id) if sys_settings.logo_media_id else None,
        "logo_url": f"/api/v1/media/{sys_settings.logo_media_id}" if sys_settings.logo_media_id else None,
        "timezone": sys_settings.timezone,
        "date_format": sys_settings.date_format,
        "time_format": sys_settings.time_format,
        "currency": sys_settings.currency,
        "base_url": sys_settings.base_url,
        "default_notification_email": sys_settings.default_notification_email,
        "show_sla_to_end_user": bool(getattr(sys_settings, "show_sla_to_end_user", False)),
        "attachment_policy": getattr(sys_settings, "attachment_policy", None) or {},
        "numbering_config": sys_settings.numbering_config,
        "sla_thresholds": sys_settings.sla_thresholds,
        "sample_data_loaded": sys_settings.sample_data_loaded,
        "language_mode": sys_settings.language_mode,
        "default_language": sys_settings.default_language,
        "max_catalogs": sys_settings.max_catalogs,
        "active_catalog_count": len(catalogs),
        "setup_completed": sys_settings.setup_completed,
        "branding": sys_settings.branding,
    }


@router.get("/catalogs")
def list_catalogs(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    svc = CatalogService(db)
    return [
        {
            "id": str(c.id),
            "slug": c.slug,
            "name": c.name,
            "department_code": c.department_code,
            "description": c.description,
            "is_active": c.is_active,
            "wizard_completed": c.wizard_completed,
        }
        for c in svc.list_catalogs()
    ]


@router.post("/catalogs", status_code=status.HTTP_201_CREATED)
def create_catalog(payload: CatalogCreateRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    svc = CatalogService(db)
    try:
        catalog = svc.create_catalog(
            slug=payload.slug,
            name=payload.name,
            department_code=payload.department_code,
            description=payload.description,
            config=payload.config,
        )
        db.commit()
    except CatalogLimitReachedError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return {
        "id": str(catalog.id),
        "slug": catalog.slug,
        "name": catalog.name,
        "department_code": catalog.department_code,
    }


@router.post("/media/upload", status_code=status.HTTP_201_CREATED)
def upload_media(
    file: UploadFile = File(...),
    catalog_id: uuid.UUID | None = Form(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    storage = MediaStorageService(db)
    try:
        media = storage.store_stream(
            file.file,
            filename=file.filename or "evidencia.bin",
            mime_type=file.content_type or "application/octet-stream",
            catalog_id=catalog_id,
        )
        db.commit()
    except MediaTooLargeError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(exc)
        ) from exc
    return {
        "id": str(media.id),
        "filename": media.filename,
        "mime_type": media.mime_type,
        "size_bytes": media.size_bytes,
        "sha256": media.sha256,
    }


@router.get("/media/{media_id}")
def download_media(media_id: uuid.UUID, db: Session = Depends(get_db)) -> StreamingResponse:
    storage = MediaStorageService(db)
    try:
        media = storage.get_metadata(media_id)
    except MediaNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    headers = {
        "Content-Disposition": f'inline; filename="{media.filename}"',
        "Content-Length": str(media.size_bytes),
        "X-Content-SHA256": media.sha256,
        "X-Content-Type-Options": "nosniff",
    }
    if (media.mime_type or "").startswith("image/"):
        headers["Cache-Control"] = "public, max-age=86400"
    return StreamingResponse(
        storage.iter_chunks(media),
        media_type=media.mime_type,
        headers=headers,
    )
