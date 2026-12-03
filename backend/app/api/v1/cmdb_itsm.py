import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import require_permission
from app.db.models import (
    AssetTicketLink,
    ChangeRequest,
    CmdbAsset,
    CmdbAssetType,
    ErpRestConfig,
    ProblemRecord,
    ProblemTicketLink,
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
    serial_number: str | None = None
    erp_external_id: str | None = None
    ad_computer_id: uuid.UUID | None = None
    ad_room_id: uuid.UUID | None = None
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


class ProblemCreate(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    root_cause: str | None = None
    workaround: str | None = None
    ticket_ids: list[uuid.UUID] = Field(default_factory=list)


class ChangeCreate(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    change_type: Literal["estandar", "normal", "emergencia"] = "normal"
    implementation_plan: str = Field(min_length=3)
    rollback_plan: str = Field(min_length=3)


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


@router.post("/catalogs/{catalog_id}/problems", status_code=status.HTTP_201_CREATED)
def create_problem(
    catalog_id: uuid.UUID,
    payload: ProblemCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    count = (db.scalar(select(func.count()).select_from(ProblemRecord)) or 0) + 1
    prb = ProblemRecord(
        catalog_id=catalog_id,
        problem_number=f"PRB-{count:04d}",
        title=payload.title,
        root_cause=payload.root_cause,
        workaround=payload.workaround,
    )
    db.add(prb)
    db.flush()
    for tid in payload.ticket_ids:
        db.add(ProblemTicketLink(problem_id=prb.id, ticket_id=tid))
    db.commit()
    return {"id": str(prb.id), "problem_number": prb.problem_number}


@router.post("/catalogs/{catalog_id}/changes", status_code=status.HTTP_201_CREATED)
def create_change(
    catalog_id: uuid.UUID,
    payload: ChangeCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    count = (db.scalar(select(func.count()).select_from(ChangeRequest)) or 0) + 1
    chg = ChangeRequest(
        catalog_id=catalog_id,
        change_number=f"CHG-{count:04d}",
        **payload.model_dump(),
    )
    db.add(chg)
    db.commit()
    return {"id": str(chg.id), "change_number": chg.change_number, "status": chg.status}


@router.post("/changes/{change_id}/approve-cab")
def approve_change_cab(
    change_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.assign")),
) -> dict[str, Any]:
    chg = db.scalar(select(ChangeRequest).where(ChangeRequest.id == change_id))
    if chg is None:
        raise HTTPException(status_code=404, detail="Cambio no encontrado")
    chg.status = "aprobado_cab"
    chg.approved_by_id = current_user.id
    db.commit()
    return {"change_number": chg.change_number, "status": chg.status}
