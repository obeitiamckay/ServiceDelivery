import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import get_current_user, require_permission
from app.db.models import (
    AssetTicketLink,
    CmdbAsset,
    CmdbAssetType,
    ErpRestConfig,
    User,
)
from app.db.session import get_db
from app.services.cmdb_erp_service import ErpIntegrationService, apply_default_asset_types

router = APIRouter()


class AssetTypeCreate(BaseModel):
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=120)
    fields_schema: list[dict[str, Any]] = Field(default_factory=list)


class AssetCreate(BaseModel):
    asset_tag: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=150)
    asset_type_code: str
    status: Literal["activo", "mantenimiento", "retirado"] = "activo"
    criticality: Literal["baja", "media", "alta", "critica"] = "media"
    is_business_service: bool = False
    serial_number: str | None = None
    erp_external_id: str | None = None
    vendor: str | None = None
    location: str | None = None
    owner_user_id: uuid.UUID | None = None
    ad_computer_id: uuid.UUID | None = None
    ad_room_id: uuid.UUID | None = None
    notes: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class AssetStatusUpdate(BaseModel):
    status: Literal["activo", "mantenimiento", "retirado"]


class ErpConfigCreate(BaseModel):
    catalog_id: uuid.UUID | None = None
    name: str = "Oracle ERP REST"
    base_url: str
    auth_type: str = "bearer"
    auth_token: str = ""
    status_mapping: dict[str, str] | None = None


@router.get("/catalogs/{catalog_id}/cmdb/asset-types")
def list_asset_types(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(CmdbAssetType)
            .where(CmdbAssetType.catalog_id == catalog_id)
            .order_by(CmdbAssetType.name.asc())
        )
    )
    return [
        {"id": str(r.id), "code": r.code, "name": r.name, "fields_schema": r.fields_schema}
        for r in rows
    ]


@router.get("/catalogs/{catalog_id}/cmdb/assets")
def list_assets(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = db.execute(
        select(CmdbAsset, User.display_name, User.email)
        .outerjoin(User, User.id == CmdbAsset.owner_user_id)
        .where(CmdbAsset.catalog_id == catalog_id)
        .order_by(CmdbAsset.purchase_date.desc().nullslast(), CmdbAsset.asset_tag.asc())
    ).all()
    return [
        {
            "id": str(a.id),
            "asset_tag": a.asset_tag,
            "name": a.name,
            "asset_type_code": a.asset_type_code,
            "status": a.status,
            "criticality": a.criticality,
            "is_business_service": a.is_business_service,
            "serial_number": a.serial_number,
            "erp_external_id": a.erp_external_id,
            "vendor": a.vendor,
            "location": a.location,
            "owner_user_id": str(a.owner_user_id) if a.owner_user_id else None,
            "owner_name": owner_display_name,
            "owner_email": owner_email,
            "purchase_date": a.purchase_date.isoformat() if a.purchase_date else None,
            "warranty_expires_at": (
                a.warranty_expires_at.isoformat() if a.warranty_expires_at else None
            ),
            "notes": a.notes,
            "attributes": a.attributes or {},
        }
        for a, owner_display_name, owner_email in rows
    ]


@router.post("/catalogs/{catalog_id}/cmdb/asset-types/apply-defaults")
def apply_cmdb_defaults(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("catalog.manage_params")),
) -> list[dict[str, Any]]:
    rows = apply_default_asset_types(db, catalog_id)
    db.commit()
    return [{"id": str(r.id), "code": r.code, "name": r.name} for r in rows]


@router.post("/catalogs/{catalog_id}/cmdb/asset-types", status_code=status.HTTP_201_CREATED)
def create_asset_type(
    catalog_id: uuid.UUID,
    payload: AssetTypeCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    at = CmdbAssetType(catalog_id=catalog_id, **payload.model_dump())
    db.add(at)
    db.commit()
    return {"id": str(at.id), "code": at.code, "name": at.name}


@router.post("/catalogs/{catalog_id}/cmdb/assets", status_code=status.HTTP_201_CREATED)
def create_asset(
    catalog_id: uuid.UUID,
    payload: AssetCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    asset = CmdbAsset(catalog_id=catalog_id, **payload.model_dump())
    db.add(asset)
    db.commit()
    return {"id": str(asset.id), "asset_tag": asset.asset_tag, "status": asset.status}


@router.patch("/cmdb/assets/{asset_id}/status")
def update_asset_status(
    asset_id: uuid.UUID,
    payload: AssetStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    asset = db.scalar(select(CmdbAsset).where(CmdbAsset.id == asset_id))
    if asset is None:
        raise HTTPException(status_code=404, detail="Activo no encontrado")
    asset.status = payload.status
    db.flush()
    erp_res = ErpIntegrationService(db).sync_asset_status(
        asset, actor_name=current_user.display_name
    )
    db.commit()
    return {"id": str(asset.id), "status": asset.status, "erp_sync": erp_res}


@router.post("/cmdb/assets/{asset_id}/link-ticket/{ticket_id}", status_code=status.HTTP_201_CREATED)
def link_asset_to_ticket(
    asset_id: uuid.UUID,
    ticket_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, str]:
    db.add(AssetTicketLink(asset_id=asset_id, ticket_id=ticket_id))
    db.commit()
    return {"asset_id": str(asset_id), "ticket_id": str(ticket_id)}


@router.post("/erp/config", status_code=status.HTTP_201_CREATED)
def create_erp_config(
    payload: ErpConfigCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.admin")),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    cfg = ErpRestConfig(**data)
    db.add(cfg)
    db.commit()
    return {"id": str(cfg.id), "name": cfg.name}
