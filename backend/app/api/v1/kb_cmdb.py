"""Phase 6 API: Knowledge Base (KB) & Advanced CMDB (CI relations, impact analysis, history, licenses)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.v1.tickets import _user_can_view_internal_notes
from app.core.security import get_current_user, require_permission
from app.db.models import (
    AssetTicketLink,
    ChangeAssetLink,
    ChangeRequest,
    CmdbAsset,
    CmdbCiRelation,
    CmdbLicense,
    CmdbLicenseAssignment,
    CmdbOracleDbConfig,
    KbArticle,
    LifecycleAuditEvent,
    Ticket,
    TicketCategory,
    User,
)
from app.db.session import get_db
from app.services.cmdb_import_service import (
    DEFAULT_ORACLE_COLUMN_MAPPING,
    DEFAULT_ORACLE_SQL_TEMPLATE,
    DEFAULT_ORACLE_STATUS_MAPPING,
    ExcelCmdbImportService,
    OracleCmdbService,
    validate_readonly_oracle_sql,
)
from app.services.config_audit_service import ConfigAuditService
from app.services.kb_cmdb_service import analyze_ci_impact, suggest_kb_articles
from app.services.kb_manuals_seeder import seed_or_regenerate_kb_manuals
from app.services.problem_change_service import next_entity_number

router = APIRouter()


# ---------------------------------------------------------------------------
# 1. Knowledge Base Endpoints
# ---------------------------------------------------------------------------


class KbArticleCreate(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    summary: str | None = None
    content: str = Field(min_length=5)
    category_name: str | None = Field(default=None, max_length=120)
    ticket_category_id: uuid.UUID | None = None
    tags: list[str] = Field(default_factory=list)
    visibility: Literal["public", "internal"] = "public"
    status: Literal["borrador", "publicado", "archivado"] = "publicado"
    source_ticket_id: uuid.UUID | None = None


class KbArticleUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=255)
    summary: str | None = None
    content: str | None = None
    category_name: str | None = None
    ticket_category_id: uuid.UUID | None = None
    tags: list[str] | None = None
    visibility: Literal["public", "internal"] | None = None
    status: Literal["borrador", "publicado", "archivado"] | None = None


class KbFromTicketRequest(BaseModel):
    title: str | None = None
    visibility: Literal["public", "internal"] = "public"
    category_name: str | None = None
    tags: list[str] = Field(default_factory=list)


class KbSeedManualsRequest(BaseModel):
    overwrite: bool = False


def _serialize_article(db: Session, art: KbArticle) -> dict[str, Any]:
    author_name = None
    if art.author_id:
        u = db.scalar(select(User).where(User.id == art.author_id))
        author_name = u.display_name if u else None
    source_ticket_number = None
    if art.source_ticket_id:
        t = db.scalar(select(Ticket).where(Ticket.id == art.source_ticket_id))
        source_ticket_number = t.ticket_number if t else None
    return {
        "id": str(art.id),
        "catalog_id": str(art.catalog_id),
        "article_number": art.article_number,
        "title": art.title,
        "summary": art.summary,
        "content": art.content,
        "category_name": art.category_name,
        "ticket_category_id": str(art.ticket_category_id) if art.ticket_category_id else None,
        "tags": art.tags or [],
        "visibility": art.visibility,
        "status": art.status,
        "source_ticket_id": str(art.source_ticket_id) if art.source_ticket_id else None,
        "source_ticket_number": source_ticket_number,
        "author_id": str(art.author_id) if art.author_id else None,
        "author_name": author_name,
        "view_count": art.view_count,
        "helpful_count": art.helpful_count,
        "created_at": art.created_at.isoformat(),
        "updated_at": art.updated_at.isoformat() if art.updated_at else art.created_at.isoformat(),
    }


@router.get("/catalogs/{catalog_id}/kb/articles")
def list_kb_articles(
    catalog_id: uuid.UUID,
    q: str | None = Query(default=None),
    category_name: str | None = Query(default=None),
    visibility: str | None = Query(default=None),
    status_filter: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    is_staff = _user_can_view_internal_notes(db, catalog_id, current_user)
    stmt = select(KbArticle).where(KbArticle.catalog_id == catalog_id)
    if not is_staff:
        stmt = stmt.where(KbArticle.visibility == "public", KbArticle.status == "publicado")
    else:
        if visibility and visibility != "all":
            stmt = stmt.where(KbArticle.visibility == visibility)
        if status_filter and status_filter != "all":
            stmt = stmt.where(KbArticle.status == status_filter)
    if category_name and category_name != "all":
        stmt = stmt.where(KbArticle.category_name == category_name)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                KbArticle.title.ilike(like),
                KbArticle.summary.ilike(like),
                KbArticle.content.ilike(like),
                KbArticle.article_number.ilike(like),
            )
        )
    rows = list(db.scalars(stmt.order_by(KbArticle.updated_at.desc())))
    return [_serialize_article(db, a) for a in rows]


@router.post("/catalogs/{catalog_id}/kb/manuals/seed")
def seed_kb_manuals(
    catalog_id: uuid.UUID,
    payload: KbSeedManualsRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    """Creates or regenerates the 12 step-by-step Spanish KB manuals (11 internal + 1 public)."""
    overwrite = bool(payload.overwrite) if payload else False
    result = seed_or_regenerate_kb_manuals(
        db,
        catalog_id,
        author_id=current_user.id,
        overwrite=overwrite,
    )
    ConfigAuditService(db).record(
        section="knowledge_base",
        entity_type="kb_manuals",
        entity_id=str(catalog_id),
        catalog_id=catalog_id,
        action="update" if overwrite else "create",
        actor=current_user,
        after_value={
            "overwrite": overwrite,
            "created": result["created"],
            "updated": result["updated"],
            "skipped": result["skipped"],
        },
        summary=(
            f"Manuales KB regenerados (creados={result['created']}, actualizados={result['updated']})"
            if overwrite
            else f"Manuales KB cargados (creados={result['created']}, omitidos={result['skipped']})"
        ),
    )
    db.commit()
    return result


@router.get("/catalogs/{catalog_id}/kb/suggest")
def suggest_kb(
    catalog_id: uuid.UUID,
    q: str = Query(default=""),
    category_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=5, ge=1, le=20),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    is_staff = _user_can_view_internal_notes(db, catalog_id, current_user)
    return suggest_kb_articles(
        db,
        catalog_id=catalog_id,
        query=q,
        category_id=category_id,
        include_internal=is_staff,
        limit=limit,
    )


@router.post("/catalogs/{catalog_id}/kb/articles", status_code=status.HTTP_201_CREATED)
def create_kb_article(
    catalog_id: uuid.UUID,
    payload: KbArticleCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    number = next_entity_number(db, catalog_id, "kb_article")
    # Default prefix for kb_article should be KB
    if number.startswith("REC-"):
        number = number.replace("REC-", "KB-", 1)
    art = KbArticle(
        catalog_id=catalog_id,
        article_number=number,
        author_id=current_user.id,
        **payload.model_dump(),
    )
    db.add(art)
    db.commit()
    return _serialize_article(db, art)


@router.get("/kb/articles/{article_id}")
def get_kb_article(
    article_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    art = db.scalar(select(KbArticle).where(KbArticle.id == article_id))
    if art is None:
        raise HTTPException(status_code=404, detail="Artículo no encontrado")
    is_staff = _user_can_view_internal_notes(db, art.catalog_id, current_user)
    if art.visibility == "internal" and not is_staff:
        raise HTTPException(
            status_code=403, detail="Este artículo es de uso interno solo para agentes"
        )
    art.view_count += 1
    db.commit()
    return _serialize_article(db, art)


@router.patch("/kb/articles/{article_id}")
def update_kb_article(
    article_id: uuid.UUID,
    payload: KbArticleUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    art = db.scalar(select(KbArticle).where(KbArticle.id == article_id))
    if art is None:
        raise HTTPException(status_code=404, detail="Artículo no encontrado")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(art, k, v)
    db.commit()
    return _serialize_article(db, art)


@router.delete("/kb/articles/{article_id}")
def delete_kb_article(
    article_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    art = db.scalar(select(KbArticle).where(KbArticle.id == article_id))
    if art is None:
        raise HTTPException(status_code=404, detail="Artículo no encontrado")
    db.delete(art)
    db.commit()
    return {"deleted": True, "id": str(article_id)}


@router.post("/kb/articles/{article_id}/helpful")
def mark_kb_helpful(
    article_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    art = db.scalar(select(KbArticle).where(KbArticle.id == article_id))
    if art is None:
        raise HTTPException(status_code=404, detail="Artículo no encontrado")
    art.helpful_count += 1
    db.commit()
    return {"id": str(art.id), "helpful_count": art.helpful_count}


@router.post("/tickets/{ticket_id}/create-kb-article", status_code=status.HTTP_201_CREATED)
def create_kb_from_resolved_ticket(
    ticket_id: uuid.UUID,
    payload: KbFromTicketRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    if ticket.status_code not in ("resuelto", "cerrado"):
        raise HTTPException(
            status_code=422,
            detail="Solo se puede generar un artículo de KB desde un ticket resuelto o cerrado",
        )
    req = payload or KbFromTicketRequest()
    cat_name = req.category_name
    if not cat_name and ticket.category_id:
        cat = db.scalar(select(TicketCategory).where(TicketCategory.id == ticket.category_id))
        cat_name = cat.name if cat else None

    sections = [f"## Síntoma / Problema\n{ticket.description}"]
    if ticket.root_cause:
        sections.append(f"## Causa raíz\n{ticket.root_cause}")
    if ticket.solution:
        sections.append(f"## Solución aplicada\n{ticket.solution}")
    content = "\n\n".join(sections)

    number = next_entity_number(db, ticket.catalog_id, "kb_article")
    if number.startswith("REC-"):
        number = number.replace("REC-", "KB-", 1)

    art = KbArticle(
        catalog_id=ticket.catalog_id,
        article_number=number,
        title=(req.title or f"Solución: {ticket.title}").strip(),
        summary=(ticket.solution or ticket.description)[:240],
        content=content,
        category_name=cat_name or "General",
        ticket_category_id=ticket.category_id,
        tags=req.tags or [ticket.ticket_type, ticket.ticket_number],
        visibility=req.visibility,
        status="publicado",
        source_ticket_id=ticket.id,
        author_id=current_user.id,
    )
    db.add(art)
    db.add(
        LifecycleAuditEvent(
            catalog_id=ticket.catalog_id,
            entity_type="ticket",
            entity_id=str(ticket.id),
            event_type="ticket.kb_article_created",
            actor_id=str(current_user.id),
            actor_name=current_user.display_name,
            new_state={"article_number": art.article_number, "title": art.title},
        )
    )
    db.commit()
    return _serialize_article(db, art)


# ---------------------------------------------------------------------------
# 2. Advanced CMDB Endpoints (Detail, Edit, CI Relations, Impact & History)
# ---------------------------------------------------------------------------


class AssetDetailUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    status: Literal["activo", "mantenimiento", "retirado"] | None = None
    criticality: Literal["baja", "media", "alta", "critica"] | None = None
    is_business_service: bool | None = None
    serial_number: str | None = None
    vendor: str | None = None
    location: str | None = None
    owner_user_id: uuid.UUID | None = None
    purchase_date: datetime | None = None
    warranty_expires_at: datetime | None = None
    notes: str | None = None
    attributes: dict[str, Any] | None = None


class CiRelationCreate(BaseModel):
    target_asset_id: uuid.UUID
    relation_type: Literal["depende_de", "conecta_con", "aloja_a", "respalda_a"] = "depende_de"
    description: str | None = Field(default=None, max_length=255)


def _serialize_asset_detail(db: Session, asset: CmdbAsset) -> dict[str, Any]:
    owner_name = None
    if asset.owner_user_id:
        u = db.scalar(select(User).where(User.id == asset.owner_user_id))
        owner_name = u.display_name if u else None

    outgoing = db.execute(
        select(CmdbCiRelation, CmdbAsset)
        .join(CmdbAsset, CmdbAsset.id == CmdbCiRelation.target_asset_id)
        .where(CmdbCiRelation.source_asset_id == asset.id)
    ).all()
    incoming = db.execute(
        select(CmdbCiRelation, CmdbAsset)
        .join(CmdbAsset, CmdbAsset.id == CmdbCiRelation.source_asset_id)
        .where(CmdbCiRelation.target_asset_id == asset.id)
    ).all()

    changes = list(
        db.scalars(
            select(ChangeRequest)
            .join(ChangeAssetLink, ChangeAssetLink.change_id == ChangeRequest.id)
            .where(ChangeAssetLink.asset_id == asset.id)
            .order_by(ChangeRequest.created_at.desc())
        )
    )
    tickets = list(
        db.scalars(
            select(Ticket)
            .join(AssetTicketLink, AssetTicketLink.ticket_id == Ticket.id)
            .where(AssetTicketLink.asset_id == asset.id)
            .order_by(Ticket.created_at.desc())
        )
    )
    licenses = list(
        db.scalars(
            select(CmdbLicense)
            .where(CmdbLicense.linked_asset_id == asset.id)
            .order_by(CmdbLicense.name.asc())
        )
    )
    impact = analyze_ci_impact(db, asset)

    return {
        "id": str(asset.id),
        "catalog_id": str(asset.catalog_id),
        "asset_tag": asset.asset_tag,
        "name": asset.name,
        "asset_type_code": asset.asset_type_code,
        "status": asset.status,
        "criticality": asset.criticality,
        "is_business_service": asset.is_business_service,
        "serial_number": asset.serial_number,
        "erp_external_id": asset.erp_external_id,
        "vendor": asset.vendor,
        "location": asset.location,
        "owner_user_id": str(asset.owner_user_id) if asset.owner_user_id else None,
        "owner_name": owner_name,
        "purchase_date": asset.purchase_date.isoformat() if asset.purchase_date else None,
        "warranty_expires_at": (
            asset.warranty_expires_at.isoformat() if asset.warranty_expires_at else None
        ),
        "notes": asset.notes,
        "attributes": asset.attributes or {},
        "outgoing_relations": [
            {
                "id": str(r.id),
                "relation_type": r.relation_type,
                "description": r.description,
                "asset_id": str(t.id),
                "asset_tag": t.asset_tag,
                "asset_name": t.name,
                "is_business_service": t.is_business_service,
            }
            for r, t in outgoing
        ],
        "incoming_relations": [
            {
                "id": str(r.id),
                "relation_type": r.relation_type,
                "description": r.description,
                "asset_id": str(s.id),
                "asset_tag": s.asset_tag,
                "asset_name": s.name,
                "is_business_service": s.is_business_service,
            }
            for r, s in incoming
        ],
        "impact": impact,
        "change_history": [
            {
                "id": str(c.id),
                "change_number": c.change_number,
                "title": c.title,
                "change_type": c.change_type,
                "status": c.status,
                "scheduled_start": c.scheduled_start.isoformat() if c.scheduled_start else None,
                "created_at": c.created_at.isoformat(),
            }
            for c in changes
        ],
        "linked_tickets": [
            {
                "id": str(t.id),
                "ticket_number": t.ticket_number,
                "title": t.title,
                "status_code": t.status_code,
                "priority_code": t.priority_code,
            }
            for t in tickets
        ],
        "linked_licenses": [
            {"id": str(l.id), "name": l.name, "vendor": l.vendor, "total_seats": l.total_seats}
            for l in licenses
        ],
    }


@router.get("/cmdb/assets/{asset_id}")
def get_asset_detail(
    asset_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    asset = db.scalar(select(CmdbAsset).where(CmdbAsset.id == asset_id))
    if asset is None:
        raise HTTPException(status_code=404, detail="Activo CMDB no encontrado")
    return _serialize_asset_detail(db, asset)


@router.patch("/cmdb/assets/{asset_id}")
def update_asset_detail(
    asset_id: uuid.UUID,
    payload: AssetDetailUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    asset = db.scalar(select(CmdbAsset).where(CmdbAsset.id == asset_id))
    if asset is None:
        raise HTTPException(status_code=404, detail="Activo CMDB no encontrado")
    updates = payload.model_dump(exclude_unset=True)
    for k, v in updates.items():
        setattr(asset, k, v)
    db.add(
        LifecycleAuditEvent(
            catalog_id=asset.catalog_id,
            entity_type="cmdb_asset",
            entity_id=str(asset.id),
            event_type="cmdb.asset_updated",
            actor_id=str(current_user.id),
            actor_name=current_user.display_name,
            new_state={
                k: v.isoformat() if isinstance(v, datetime) else str(v) if isinstance(v, uuid.UUID) else v
                for k, v in updates.items()
            },
        )
    )
    db.commit()
    return _serialize_asset_detail(db, asset)


@router.post("/cmdb/assets/{asset_id}/relations", status_code=status.HTTP_201_CREATED)
def add_ci_relation(
    asset_id: uuid.UUID,
    payload: CiRelationCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    src = db.scalar(select(CmdbAsset).where(CmdbAsset.id == asset_id))
    if src is None:
        raise HTTPException(status_code=404, detail="Activo origen no encontrado")
    if payload.target_asset_id == src.id:
        raise HTTPException(status_code=422, detail="Un activo no puede relacionarse consigo mismo")
    dst = db.scalar(select(CmdbAsset).where(CmdbAsset.id == payload.target_asset_id))
    if dst is None:
        raise HTTPException(status_code=404, detail="Activo destino no encontrado")
    exists = db.scalar(
        select(CmdbCiRelation).where(
            CmdbCiRelation.source_asset_id == src.id,
            CmdbCiRelation.target_asset_id == dst.id,
            CmdbCiRelation.relation_type == payload.relation_type,
        )
    )
    if exists is None:
        db.add(
            CmdbCiRelation(
                catalog_id=src.catalog_id,
                source_asset_id=src.id,
                target_asset_id=dst.id,
                relation_type=payload.relation_type,
                description=payload.description,
            )
        )
        db.commit()
    return _serialize_asset_detail(db, src)


@router.delete("/cmdb/relations/{relation_id}")
def delete_ci_relation(
    relation_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    rel = db.scalar(select(CmdbCiRelation).where(CmdbCiRelation.id == relation_id))
    if rel is None:
        raise HTTPException(status_code=404, detail="Relación CMDB no encontrada")
    db.delete(rel)
    db.commit()
    return {"deleted": True, "id": str(relation_id)}


@router.get("/cmdb/assets/{asset_id}/impact")
def get_ci_impact(
    asset_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    asset = db.scalar(select(CmdbAsset).where(CmdbAsset.id == asset_id))
    if asset is None:
        raise HTTPException(status_code=404, detail="Activo CMDB no encontrado")
    return analyze_ci_impact(db, asset)


# ---------------------------------------------------------------------------
# 3. CMDB Software Licenses & Seat Assignments
# ---------------------------------------------------------------------------


class LicenseCreate(BaseModel):
    name: str = Field(min_length=2, max_length=180)
    vendor: str | None = None
    license_key: str | None = None
    license_type: Literal["por_usuario", "por_dispositivo", "sitio"] = "por_usuario"
    total_seats: int = Field(default=1, ge=1, le=100000)
    cost_annual: str | None = None
    expires_at: datetime | None = None
    linked_asset_id: uuid.UUID | None = None
    notes: str | None = None


class LicenseUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=180)
    vendor: str | None = None
    license_key: str | None = None
    total_seats: int | None = Field(default=None, ge=1, le=100000)
    cost_annual: str | None = None
    expires_at: datetime | None = None
    linked_asset_id: uuid.UUID | None = None
    status: Literal["activa", "por_vencer", "vencida", "retirada"] | None = None
    notes: str | None = None


class LicenseAssignRequest(BaseModel):
    user_id: uuid.UUID | None = None
    asset_id: uuid.UUID | None = None
    notes: str | None = None


def _serialize_license(db: Session, lic: CmdbLicense) -> dict[str, Any]:
    assign_rows = list(
        db.scalars(
            select(CmdbLicenseAssignment)
            .where(CmdbLicenseAssignment.license_id == lic.id)
            .order_by(CmdbLicenseAssignment.assigned_at.desc())
        )
    )
    user_ids = [a.user_id for a in assign_rows if a.user_id]
    asset_ids = [a.asset_id for a in assign_rows if a.asset_id]
    users_map = (
        {u.id: u for u in db.scalars(select(User).where(User.id.in_(user_ids)))} if user_ids else {}
    )
    assets_map = (
        {a.id: a for a in db.scalars(select(CmdbAsset).where(CmdbAsset.id.in_(asset_ids)))}
        if asset_ids
        else {}
    )
    used = len(assign_rows)
    computed_status = lic.status
    if lic.expires_at is not None and lic.status != "retirada":
        now = datetime.now(timezone.utc)
        days_left = (lic.expires_at - now).total_seconds() / 86400
        if days_left < 0:
            computed_status = "vencida"
        elif days_left <= 30:
            computed_status = "por_vencer"

    return {
        "id": str(lic.id),
        "catalog_id": str(lic.catalog_id),
        "name": lic.name,
        "vendor": lic.vendor,
        "license_key": lic.license_key,
        "license_type": lic.license_type,
        "total_seats": lic.total_seats,
        "used_seats": used,
        "available_seats": max(0, lic.total_seats - used),
        "cost_annual": lic.cost_annual,
        "expires_at": lic.expires_at.isoformat() if lic.expires_at else None,
        "linked_asset_id": str(lic.linked_asset_id) if lic.linked_asset_id else None,
        "status": computed_status,
        "notes": lic.notes,
        "assignments": [
            {
                "id": str(a.id),
                "user_id": str(a.user_id) if a.user_id else None,
                "user_name": users_map[a.user_id].display_name
                if a.user_id and a.user_id in users_map
                else None,
                "asset_id": str(a.asset_id) if a.asset_id else None,
                "asset_tag": assets_map[a.asset_id].asset_tag
                if a.asset_id and a.asset_id in assets_map
                else None,
                "notes": a.notes,
                "assigned_at": a.assigned_at.isoformat(),
            }
            for a in assign_rows
        ],
    }


@router.get("/catalogs/{catalog_id}/cmdb/licenses")
def list_licenses(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(CmdbLicense)
            .where(CmdbLicense.catalog_id == catalog_id)
            .order_by(CmdbLicense.name.asc())
        )
    )
    return [_serialize_license(db, l) for l in rows]


@router.post("/catalogs/{catalog_id}/cmdb/licenses", status_code=status.HTTP_201_CREATED)
def create_license(
    catalog_id: uuid.UUID,
    payload: LicenseCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    lic = CmdbLicense(catalog_id=catalog_id, **payload.model_dump())
    db.add(lic)
    db.commit()
    return _serialize_license(db, lic)


@router.patch("/cmdb/licenses/{license_id}")
def update_license(
    license_id: uuid.UUID,
    payload: LicenseUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    lic = db.scalar(select(CmdbLicense).where(CmdbLicense.id == license_id))
    if lic is None:
        raise HTTPException(status_code=404, detail="Licencia no encontrada")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(lic, k, v)
    db.commit()
    return _serialize_license(db, lic)


@router.delete("/cmdb/licenses/{license_id}")
def delete_license(
    license_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    lic = db.scalar(select(CmdbLicense).where(CmdbLicense.id == license_id))
    if lic is None:
        raise HTTPException(status_code=404, detail="Licencia no encontrada")
    db.delete(lic)
    db.commit()
    return {"deleted": True, "id": str(license_id)}


@router.post("/cmdb/licenses/{license_id}/assign", status_code=status.HTTP_201_CREATED)
def assign_license_seat(
    license_id: uuid.UUID,
    payload: LicenseAssignRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    lic = db.scalar(select(CmdbLicense).where(CmdbLicense.id == license_id))
    if lic is None:
        raise HTTPException(status_code=404, detail="Licencia no encontrada")
    if payload.user_id is None and payload.asset_id is None:
        raise HTTPException(
            status_code=422, detail="Debes asignar la licencia a un usuario o a un activo CMDB"
        )
    used = (
        db.scalar(
            select(func.count())
            .select_from(CmdbLicenseAssignment)
            .where(CmdbLicenseAssignment.license_id == lic.id)
        )
        or 0
    )
    if used >= lic.total_seats:
        raise HTTPException(
            status_code=409,
            detail=f"No hay asientos disponibles para '{lic.name}' ({used}/{lic.total_seats} asignados)",
        )
    db.add(
        CmdbLicenseAssignment(
            license_id=lic.id,
            user_id=payload.user_id,
            asset_id=payload.asset_id,
            notes=payload.notes,
        )
    )
    db.commit()
    return _serialize_license(db, lic)


@router.delete("/cmdb/licenses/{license_id}/assignments/{assignment_id}")
def release_license_seat(
    license_id: uuid.UUID,
    assignment_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    lic = db.scalar(select(CmdbLicense).where(CmdbLicense.id == license_id))
    if lic is None:
        raise HTTPException(status_code=404, detail="Licencia no encontrada")
    a = db.scalar(
        select(CmdbLicenseAssignment).where(
            CmdbLicenseAssignment.license_id == lic.id,
            CmdbLicenseAssignment.id == assignment_id,
        )
    )
    if a is not None:
        db.delete(a)
        db.commit()
    return _serialize_license(db, lic)


# ---------------------------------------------------------------------------
# 4. CMDB Bulk Excel (.xlsx) Import
# ---------------------------------------------------------------------------


@router.get("/catalogs/{catalog_id}/cmdb/excel/template")
def download_cmdb_excel_template(
    catalog_id: uuid.UUID,
    _: User = Depends(require_permission("tickets.work")),
) -> Response:
    data = ExcelCmdbImportService.generate_template_bytes()
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="plantilla_cmdb_activos.xlsx"'
        },
    )


@router.get("/catalogs/{catalog_id}/cmdb/excel/export")
def export_cmdb_assets_excel(
    catalog_id: uuid.UUID,
    q: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    asset_type_code: str | None = None,
    location: str | None = None,
    year: int | None = None,
    only_with_mac: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> Response:
    rows = db.execute(
        select(CmdbAsset, User.display_name)
        .outerjoin(User, User.id == CmdbAsset.owner_user_id)
        .where(CmdbAsset.catalog_id == catalog_id)
        .order_by(CmdbAsset.purchase_date.desc().nullslast(), CmdbAsset.asset_tag.asc())
    ).all()

    q_norm = (q or "").strip().lower()
    serialized: list[dict[str, Any]] = []
    for a, owner_name in rows:
        if status_filter and status_filter != "all" and a.status != status_filter:
            continue
        if asset_type_code and asset_type_code != "all" and a.asset_type_code != asset_type_code:
            continue
        if location and location != "all" and (a.location or "") != location:
            continue
        if year and (not a.purchase_date or a.purchase_date.year != year):
            continue
        attrs = a.attributes or {}
        if only_with_mac and not str(attrs.get("mac_address") or "").strip():
            continue
        if q_norm:
            haystack = " ".join(
                [
                    a.asset_tag or "",
                    a.name or "",
                    a.serial_number or "",
                    a.location or "",
                    a.vendor or "",
                    owner_name or "",
                    str(attrs.get("marca") or ""),
                    str(attrs.get("modelo") or ""),
                    str(attrs.get("mac_address") or ""),
                    str(attrs.get("factura") or ""),
                    str(attrs.get("responsable_oracle") or ""),
                ]
            ).lower()
            if q_norm not in haystack:
                continue
        serialized.append(
            {
                "asset_tag": a.asset_tag,
                "name": a.name,
                "asset_type_code": a.asset_type_code,
                "status": a.status,
                "serial_number": a.serial_number,
                "location": a.location,
                "vendor": a.vendor,
                "owner_name": owner_name,
                "purchase_date": a.purchase_date.isoformat() if a.purchase_date else None,
                "warranty_expires_at": (
                    a.warranty_expires_at.isoformat() if a.warranty_expires_at else None
                ),
                "attributes": attrs,
            }
        )

    data = ExcelCmdbImportService.export_assets_bytes(serialized)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="inventario_cmdb.xlsx"'},
    )


@router.post("/catalogs/{catalog_id}/cmdb/excel/preview")
async def preview_cmdb_excel_import(
    catalog_id: uuid.UUID,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    fname = (file.filename or "").lower()
    if not fname.endswith(".xlsx"):
        raise HTTPException(
            status_code=422, detail="Solo se admiten archivos Excel en formato .xlsx."
        )
    content = await file.read()
    if len(content) > 15 * 1024 * 1024:
        raise HTTPException(
            status_code=422, detail="El archivo Excel excede el límite máximo de 15 MB."
        )
    try:
        return ExcelCmdbImportService.preview_excel(db, catalog_id, content)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=422, detail=f"No se pudo leer el archivo Excel: {exc}"
        ) from exc


@router.post("/catalogs/{catalog_id}/cmdb/excel/import")
async def execute_cmdb_excel_import(
    catalog_id: uuid.UUID,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    fname = (file.filename or "").lower()
    if not fname.endswith(".xlsx"):
        raise HTTPException(
            status_code=422, detail="Solo se admiten archivos Excel en formato .xlsx."
        )
    content = await file.read()
    if len(content) > 15 * 1024 * 1024:
        raise HTTPException(
            status_code=422, detail="El archivo Excel excede el límite máximo de 15 MB."
        )
    try:
        res = ExcelCmdbImportService.import_excel(db, catalog_id, content)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=422, detail=f"Error procesando Excel CMDB: {exc}"
        ) from exc

    ConfigAuditService(db).record(
        section="cmdb",
        entity_type="cmdb_excel_import",
        entity_id=str(catalog_id),
        catalog_id=catalog_id,
        action="import",
        actor=current_user,
        after_value={
            "filename": file.filename,
            "created": res["created"],
            "updated": res["updated"],
            "error_count": res["error_count"],
        },
        summary=f"Importación Excel CMDB: {res['created']} creados, {res['updated']} actualizados",
    )
    db.commit()
    return res


# ---------------------------------------------------------------------------
# 5. CMDB Direct Read-Only Oracle Database Connector (11g / 12c / 19c+)
# ---------------------------------------------------------------------------


class OracleDbConfigCreate(BaseModel):
    name: str = Field(default="Oracle Activo Fijo", min_length=2, max_length=120)
    host: str = Field(min_length=2, max_length=255)
    port: int = Field(default=1521, ge=1, le=65535)
    service_name: str | None = Field(default=None, max_length=120)
    sid: str | None = Field(default=None, max_length=120)
    use_thick_mode: bool = True
    instant_client_dir: str | None = Field(default="/opt/oracle/instantclient_19", max_length=255)
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(default="", max_length=255)
    sql_query: str = Field(min_length=10)
    column_mapping: dict[str, Any] = Field(default_factory=lambda: dict(DEFAULT_ORACLE_COLUMN_MAPPING))
    status_mapping: dict[str, str] = Field(default_factory=lambda: dict(DEFAULT_ORACLE_STATUS_MAPPING))
    auto_sync_enabled: bool = False
    sync_interval_minutes: int = Field(default=360, ge=15, le=10080)
    is_active: bool = True


class OracleDbConfigUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    host: str | None = Field(default=None, min_length=2, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    service_name: str | None = None
    sid: str | None = None
    use_thick_mode: bool | None = None
    instant_client_dir: str | None = None
    username: str | None = None
    password: str | None = None
    sql_query: str | None = None
    column_mapping: dict[str, Any] | None = None
    status_mapping: dict[str, str] | None = None
    auto_sync_enabled: bool | None = None
    sync_interval_minutes: int | None = Field(default=None, ge=15, le=10080)
    is_active: bool | None = None


class OracleDbTestRequest(BaseModel):
    config_id: uuid.UUID | None = None
    host: str | None = None
    port: int = 1521
    service_name: str | None = None
    sid: str | None = None
    use_thick_mode: bool = True
    instant_client_dir: str | None = "/opt/oracle/instantclient_19"
    username: str | None = None
    password: str | None = None
    sql_query: str | None = None
    limit: int = Field(default=8, ge=1, le=25)


def _serialize_oracle_cfg(cfg: CmdbOracleDbConfig) -> dict[str, Any]:
    return {
        "id": str(cfg.id),
        "catalog_id": str(cfg.catalog_id),
        "name": cfg.name,
        "host": cfg.host,
        "port": cfg.port,
        "service_name": cfg.service_name,
        "sid": cfg.sid,
        "use_thick_mode": cfg.use_thick_mode,
        "instant_client_dir": cfg.instant_client_dir,
        "username": cfg.username,
        "has_password": bool(cfg.password),
        "sql_query": cfg.sql_query,
        "column_mapping": cfg.column_mapping or {},
        "status_mapping": cfg.status_mapping or {},
        "auto_sync_enabled": cfg.auto_sync_enabled,
        "sync_interval_minutes": cfg.sync_interval_minutes,
        "last_sync_at": cfg.last_sync_at.isoformat() if cfg.last_sync_at else None,
        "last_sync_summary": cfg.last_sync_summary,
        "is_active": cfg.is_active,
    }


@router.get("/catalogs/{catalog_id}/cmdb/oracle-db/defaults")
def get_oracle_db_defaults(
    catalog_id: uuid.UUID,
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    return {
        "sql_query": DEFAULT_ORACLE_SQL_TEMPLATE,
        "column_mapping": DEFAULT_ORACLE_COLUMN_MAPPING,
        "status_mapping": DEFAULT_ORACLE_STATUS_MAPPING,
        "instant_client_dir": "/opt/oracle/instantclient_19",
    }


@router.get("/catalogs/{catalog_id}/cmdb/oracle-db")
def list_oracle_db_configs(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(CmdbOracleDbConfig)
            .where(CmdbOracleDbConfig.catalog_id == catalog_id)
            .order_by(CmdbOracleDbConfig.created_at.desc())
        )
    )
    return [_serialize_oracle_cfg(r) for r in rows]


@router.post("/catalogs/{catalog_id}/cmdb/oracle-db", status_code=status.HTTP_201_CREATED)
def create_oracle_db_config(
    catalog_id: uuid.UUID,
    payload: OracleDbConfigCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system.admin")),
) -> dict[str, Any]:
    if not (payload.service_name or payload.sid):
        raise HTTPException(status_code=422, detail="Debes indicar Service Name o SID de Oracle.")
    try:
        clean_sql = validate_readonly_oracle_sql(payload.sql_query)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    cfg = CmdbOracleDbConfig(
        catalog_id=catalog_id,
        name=payload.name.strip(),
        host=payload.host.strip(),
        port=payload.port,
        service_name=payload.service_name.strip() if payload.service_name else None,
        sid=payload.sid.strip() if payload.sid else None,
        use_thick_mode=payload.use_thick_mode,
        instant_client_dir=payload.instant_client_dir.strip() if payload.instant_client_dir else None,
        username=payload.username.strip(),
        password=payload.password,
        sql_query=clean_sql,
        column_mapping=payload.column_mapping,
        status_mapping=payload.status_mapping,
        auto_sync_enabled=payload.auto_sync_enabled,
        sync_interval_minutes=payload.sync_interval_minutes,
        is_active=payload.is_active,
    )
    db.add(cfg)
    db.flush()
    ConfigAuditService(db).record(
        section="cmdb",
        entity_type="cmdb_oracle_db_config",
        entity_id=cfg.id,
        catalog_id=catalog_id,
        action="create",
        actor=current_user,
        after_value={
            "name": cfg.name,
            "host": cfg.host,
            "port": cfg.port,
            "service_name": cfg.service_name,
            "sid": cfg.sid,
            "username": cfg.username,
            "auto_sync_enabled": cfg.auto_sync_enabled,
        },
        summary=f"Conector Oracle DB '{cfg.name}' creado",
    )
    db.commit()
    return _serialize_oracle_cfg(cfg)


@router.patch("/cmdb/oracle-db/{config_id}")
def update_oracle_db_config(
    config_id: uuid.UUID,
    payload: OracleDbConfigUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system.admin")),
) -> dict[str, Any]:
    cfg = db.scalar(select(CmdbOracleDbConfig).where(CmdbOracleDbConfig.id == config_id))
    if cfg is None:
        raise HTTPException(status_code=404, detail="Configuración Oracle DB no encontrada")
    updates = payload.model_dump(exclude_unset=True)
    if updates.get("password") == "":
        updates.pop("password", None)
    if "sql_query" in updates and updates["sql_query"] is not None:
        try:
            updates["sql_query"] = validate_readonly_oracle_sql(updates["sql_query"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    for k, v in updates.items():
        setattr(cfg, k, v)
    ConfigAuditService(db).record(
        section="cmdb",
        entity_type="cmdb_oracle_db_config",
        entity_id=cfg.id,
        catalog_id=cfg.catalog_id,
        action="update",
        actor=current_user,
        after_value={
            "name": cfg.name,
            "host": cfg.host,
            "port": cfg.port,
            "service_name": cfg.service_name,
            "auto_sync_enabled": cfg.auto_sync_enabled,
            "is_active": cfg.is_active,
        },
        summary=f"Conector Oracle DB '{cfg.name}' actualizado",
    )
    db.commit()
    return _serialize_oracle_cfg(cfg)


@router.delete("/cmdb/oracle-db/{config_id}")
def delete_oracle_db_config(
    config_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system.admin")),
) -> dict[str, Any]:
    cfg = db.scalar(select(CmdbOracleDbConfig).where(CmdbOracleDbConfig.id == config_id))
    if cfg is None:
        raise HTTPException(status_code=404, detail="Configuración Oracle DB no encontrada")
    name = cfg.name
    cat_id = cfg.catalog_id
    db.delete(cfg)
    ConfigAuditService(db).record(
        section="cmdb",
        entity_type="cmdb_oracle_db_config",
        entity_id=config_id,
        catalog_id=cat_id,
        action="delete",
        actor=current_user,
        summary=f"Conector Oracle DB '{name}' eliminado",
    )
    db.commit()
    return {"deleted": True, "id": str(config_id)}


@router.post("/cmdb/oracle-db/test")
def test_oracle_db_connection(
    payload: OracleDbTestRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.admin")),
) -> dict[str, Any]:
    stored: CmdbOracleDbConfig | None = None
    if payload.config_id is not None:
        stored = db.scalar(
            select(CmdbOracleDbConfig).where(CmdbOracleDbConfig.id == payload.config_id)
        )
        if stored is None:
            raise HTTPException(status_code=404, detail="Configuración Oracle DB no encontrada")

    host = (payload.host or (stored.host if stored else "") or "").strip()
    username = (payload.username or (stored.username if stored else "") or "").strip()
    password = payload.password if payload.password else (stored.password if stored else "")
    service_name = (
        payload.service_name
        if payload.service_name is not None
        else (stored.service_name if stored else None)
    )
    sid = payload.sid if payload.sid is not None else (stored.sid if stored else None)
    sql_query = payload.sql_query or (stored.sql_query if stored else DEFAULT_ORACLE_SQL_TEMPLATE)

    if not host or not username:
        raise HTTPException(status_code=422, detail="Debes indicar host y usuario Oracle.")
    try:
        clean_sql = validate_readonly_oracle_sql(sql_query)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    tmp_cfg = CmdbOracleDbConfig(
        catalog_id=stored.catalog_id if stored else uuid.uuid4(),
        name="Prueba Oracle",
        host=host,
        port=payload.port or (stored.port if stored else 1521),
        service_name=service_name,
        sid=sid,
        use_thick_mode=payload.use_thick_mode,
        instant_client_dir=payload.instant_client_dir
        or (stored.instant_client_dir if stored else "/opt/oracle/instantclient_19"),
        username=username,
        password=password,
        sql_query=clean_sql,
    )
    try:
        return OracleCmdbService().test_and_preview(tmp_cfg, limit=payload.limit)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@router.post("/cmdb/oracle-db/{config_id}/sync")
def sync_oracle_db_assets(
    config_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    cfg = db.scalar(select(CmdbOracleDbConfig).where(CmdbOracleDbConfig.id == config_id))
    if cfg is None:
        raise HTTPException(status_code=404, detail="Configuración Oracle DB no encontrada")
    try:
        res = OracleCmdbService().sync_from_oracle(db, cfg)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=502, detail=f"Error sincronizando desde Oracle DB: {exc}"
        ) from exc

    ConfigAuditService(db).record(
        section="cmdb",
        entity_type="cmdb_oracle_db_sync",
        entity_id=cfg.id,
        catalog_id=cfg.catalog_id,
        action="sync",
        actor=current_user,
        after_value=res,
        summary=f"Sincronización Oracle '{cfg.name}': {res['created']} creados, {res['updated']} actualizados",
    )
    db.commit()
    return {"config_id": str(cfg.id), "config_name": cfg.name, **res}
