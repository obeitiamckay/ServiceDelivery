import secrets
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.tickets import _detect_client_ip, _detect_device_name, _serialize_ticket
from app.core.security import (
    ensure_portal_access,
    get_current_user,
    get_optional_current_user,
    require_permission,
)
from app.db.models import (
    EmailOutbox,
    InAppNotification,
    LifecycleAuditEvent,
    ServiceCatalogItem,
    SharepointLink,
    SystemSetting,
    Ticket,
    TicketApproval,
    User,
)
from app.db.session import get_db
from app.services.config_audit_service import ConfigAuditService
from app.services.email_service import EmailService
from app.services.ticket_service import TicketService

router = APIRouter()


class CatalogItemCreate(BaseModel):
    category_id: uuid.UUID | None = None
    name: str = Field(min_length=2, max_length=150)
    description: str | None = None
    icon_name: str = "laptop"
    image_media_id: uuid.UUID | None = None
    visual_style: Literal["icon", "banner"] = "icon"
    accent_color: str | None = Field(default=None, max_length=16)
    requires_approval: bool = False
    default_priority_code: str = "media"
    estimated_sla_label: str = "4 horas"
    form_schema: list[dict[str, Any]] = Field(default_factory=list)
    approval_config: dict[str, Any] | None = None
    sort_order: int = 0


class VisualImportRequest(BaseModel):
    url: str = Field(min_length=8, max_length=1024)
    catalog_id: uuid.UUID | None = None
    filename_hint: str | None = Field(default=None, max_length=64)


class AutoAssignVisualsRequest(BaseModel):
    download_iconify: bool = True
    overwrite_existing: bool = False


class ServiceRequestCreate(BaseModel):
    title: str | None = None
    description: str = Field(min_length=2)
    custom_fields: dict[str, Any] = Field(default_factory=dict)


class SharepointLinkCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    url: str = Field(min_length=5, max_length=512)
    description: str | None = None


@router.get("/catalogs/{catalog_id}/items")
def list_catalog_items(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
) -> list[dict[str, Any]]:
    ensure_portal_access(db, current_user)
    from app.api.v1.parameterization import _compute_category_effective_sla
    from app.db.models import SlaPolicy, SupportGroup, TicketCategory, TicketPriority

    rows = list(
        db.scalars(
            select(ServiceCatalogItem)
            .where(
                ServiceCatalogItem.catalog_id == catalog_id,
                ServiceCatalogItem.is_active.is_(True),
            )
            .order_by(ServiceCatalogItem.sort_order.asc())
        )
    )
    cats = {
        c.id: c
        for c in db.scalars(select(TicketCategory).where(TicketCategory.catalog_id == catalog_id))
    }
    groups = {
        g.id: g
        for g in db.scalars(select(SupportGroup).where(SupportGroup.catalog_id == catalog_id))
    }
    policies = list(
        db.scalars(
            select(SlaPolicy).where(SlaPolicy.catalog_id == catalog_id, SlaPolicy.is_active.is_(True))
        )
    )
    policies_by_id = {p.id: p for p in policies}
    default_policy = next((p for p in policies if p.is_default), policies[0] if policies else None)
    priorities_by_code = {
        p.code: p
        for p in db.scalars(select(TicketPriority).where(TicketPriority.catalog_id == catalog_id))
    }

    out: list[dict[str, Any]] = []
    for i in rows:
        cat = cats.get(i.category_id) if i.category_id else None
        parent_cat = cats.get(cat.parent_id) if (cat and cat.parent_id) else None
        grp = (
            groups.get(cat.default_support_group_id)
            if (cat and cat.default_support_group_id)
            else None
        )
        eff_resp = None
        eff_res = None
        eff_pol_name = None
        if cat is not None:
            eff_resp, eff_res, eff_pol_name, _ = _compute_category_effective_sla(
                cat, policies_by_id, default_policy, priorities_by_code
            )
        out.append(
            {
                "id": str(i.id),
                "category_id": str(i.category_id) if i.category_id else None,
                "category_name": cat.name if cat else None,
                "parent_category_name": parent_cat.name if parent_cat else None,
                "default_support_group_id": (
                    str(cat.default_support_group_id)
                    if (cat and cat.default_support_group_id)
                    else None
                ),
                "default_support_group_name": grp.name if grp else None,
                "sla_policy_name": eff_pol_name,
                "sla_response_minutes": eff_resp,
                "sla_resolution_minutes": eff_res,
                "ticket_type": cat.default_ticket_type if cat else "solicitud",
                "script_template": cat.script_template if cat else None,
                "name": i.name,
                "description": i.description,
                "icon_name": i.icon_name,
                "image_media_id": str(i.image_media_id) if i.image_media_id else None,
                "image_url": f"/api/v1/media/{i.image_media_id}" if i.image_media_id else None,
                "visual_style": i.visual_style or "icon",
                "accent_color": i.accent_color,
                "requires_approval": i.requires_approval,
                "default_priority_code": cat.default_priority_code if cat else i.default_priority_code,
                "estimated_sla_label": i.estimated_sla_label,
                "form_schema": i.form_schema,
                "approval_config": i.approval_config,
            }
        )
    return out


@router.post("/catalogs/{catalog_id}/items", status_code=status.HTTP_201_CREATED)
def create_catalog_item(
    catalog_id: uuid.UUID,
    payload: CatalogItemCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    # Auto-suggest thematic icon & color if user kept defaults and provided no custom image
    if (
        data.get("icon_name", "laptop") == "laptop"
        and not data.get("image_media_id")
        and not data.get("accent_color")
    ):
        from app.services.catalog_visuals_service import suggest_visual_for_text

        sugg = suggest_visual_for_text(data["name"], description=data.get("description"))
        if sugg["matched"]:
            data["icon_name"] = sugg["icon_name"]
            data["accent_color"] = sugg["accent_color"]
    item = ServiceCatalogItem(catalog_id=catalog_id, **data)
    db.add(item)
    db.flush()
    ConfigAuditService(db).record(
        section="categories_catalog",
        entity_type="service_catalog_item",
        entity_id=item.id,
        catalog_id=catalog_id,
        action="create",
        actor=current_user,
        after_value={"name": item.name, "requires_approval": item.requires_approval},
        summary=f"Servicio '{item.name}' creado en catálogo",
    )
    db.commit()
    return {
        "id": str(item.id),
        "name": item.name,
        "icon_name": item.icon_name,
        "image_media_id": str(item.image_media_id) if item.image_media_id else None,
        "image_url": f"/api/v1/media/{item.image_media_id}" if item.image_media_id else None,
        "visual_style": item.visual_style,
        "accent_color": item.accent_color,
        "requires_approval": item.requires_approval,
        "approval_config": item.approval_config,
    }


class CatalogItemUpdate(BaseModel):
    category_id: uuid.UUID | None = None
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = None
    icon_name: str | None = Field(default=None, max_length=64)
    image_media_id: uuid.UUID | None = None
    visual_style: Literal["icon", "banner"] | None = None
    accent_color: str | None = Field(default=None, max_length=16)
    requires_approval: bool | None = None
    default_priority_code: str | None = None
    estimated_sla_label: str | None = None
    approval_config: dict[str, Any] | None = None


@router.patch("/catalog-items/{item_id}")
def update_catalog_item(
    item_id: uuid.UUID,
    payload: CatalogItemUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    item = db.scalar(select(ServiceCatalogItem).where(ServiceCatalogItem.id == item_id))
    if item is None:
        raise HTTPException(status_code=404, detail="Servicio no encontrado")
    before = {
        "name": item.name,
        "requires_approval": item.requires_approval,
        "estimated_sla_label": item.estimated_sla_label,
    }
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(item, k, v)
    ConfigAuditService(db).record(
        section="categories_catalog",
        entity_type="service_catalog_item",
        entity_id=item.id,
        catalog_id=item.catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value={
            "name": item.name,
            "requires_approval": item.requires_approval,
            "estimated_sla_label": item.estimated_sla_label,
        },
        summary=f"Servicio '{item.name}' actualizado",
    )
    db.commit()
    return {
        "id": str(item.id),
        "category_id": str(item.category_id) if item.category_id else None,
        "name": item.name,
        "description": item.description,
        "icon_name": item.icon_name,
        "image_media_id": str(item.image_media_id) if item.image_media_id else None,
        "image_url": f"/api/v1/media/{item.image_media_id}" if item.image_media_id else None,
        "visual_style": item.visual_style or "icon",
        "accent_color": item.accent_color,
        "requires_approval": item.requires_approval,
        "default_priority_code": item.default_priority_code,
        "estimated_sla_label": item.estimated_sla_label,
        "approval_config": item.approval_config,
    }


@router.get("/catalog-visuals/presets")
def get_catalog_visual_presets(
    suggest_for: str | None = Query(default=None),
    category_name: str | None = Query(default=None),
) -> dict[str, Any]:
    from app.services.catalog_visuals_service import (
        CURATED_VISUAL_PRESETS,
        suggest_visual_for_text,
    )

    suggestion = (
        suggest_visual_for_text(suggest_for, category_name=category_name)
        if suggest_for
        else None
    )
    return {
        "presets": [
            {
                "icon_name": p["icon_name"],
                "label": p["label"],
                "accent_color": p["accent_color"],
                "iconify_id": p["iconify_id"],
            }
            for p in CURATED_VISUAL_PRESETS
        ],
        "suggestion": suggestion,
    }


@router.get("/catalog-visuals/search")
def search_catalog_visuals(
    q: str = Query(min_length=2, max_length=120),
    source: Literal["iconify", "photos"] = Query(default="iconify"),
    limit: int = Query(default=16, ge=4, le=32),
    _: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    from app.services.catalog_visuals_service import search_public_visuals

    try:
        return search_public_visuals(q, source=source, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/catalog-visuals/import", status_code=status.HTTP_201_CREATED)
def import_catalog_visual(
    payload: VisualImportRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    from app.services.catalog_visuals_service import import_remote_visual

    try:
        result = import_remote_visual(
            db,
            url=payload.url,
            catalog_id=payload.catalog_id,
            filename_hint=payload.filename_hint,
        )
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=502,
            detail=f"No se pudo importar la imagen desde la librería pública: {exc}",
        ) from exc


@router.post("/catalogs/{catalog_id}/items/auto-assign-visuals")
def auto_assign_visuals_endpoint(
    catalog_id: uuid.UUID,
    payload: AutoAssignVisualsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    from app.services.catalog_visuals_service import auto_assign_catalog_visuals

    summary = auto_assign_catalog_visuals(
        db,
        catalog_id=catalog_id,
        download_iconify=payload.download_iconify,
        overwrite_existing=payload.overwrite_existing,
    )
    ConfigAuditService(db).record(
        section="categories_catalog",
        entity_type="service_catalog_item",
        entity_id=catalog_id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        after_value=summary,
        summary=(
            f"Auto-asignación visual en catálogo: {summary['updated_items']} servicios actualizados "
            f"({summary['cached_iconify_svgs']} íconos cacheados localmente)"
        ),
    )
    db.commit()
    return summary


@router.delete("/catalog-items/{item_id}")
def delete_catalog_item(
    item_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    item = db.scalar(select(ServiceCatalogItem).where(ServiceCatalogItem.id == item_id))
    if item is None:
        raise HTTPException(status_code=404, detail="Servicio no encontrado")
    item.is_active = False
    db.commit()
    return {"deleted": True, "id": str(item_id)}


@router.post("/catalog-items/{item_id}/request", status_code=status.HTTP_201_CREATED)
def request_catalog_item(
    item_id: uuid.UUID,
    payload: ServiceRequestCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    ensure_portal_access(db, current_user)
    item = db.scalar(select(ServiceCatalogItem).where(ServiceCatalogItem.id == item_id))
    if item is None:
        raise HTTPException(status_code=404, detail="Servicio no encontrado")

    from app.db.models import TicketCategory

    resolved_type = "solicitud"
    resolved_prio = item.default_priority_code
    resolved_group_id = None
    if item.category_id:
        cat = db.scalar(select(TicketCategory).where(TicketCategory.id == item.category_id))
        if cat is not None:
            resolved_type = cat.default_ticket_type
            resolved_prio = cat.default_priority_code
            resolved_group_id = cat.default_support_group_id

    client_ip = _detect_client_ip(request)
    device_name = _detect_device_name(request, client_ip)
    svc = TicketService(db)
    ticket = svc.create_ticket(
        catalog_id=item.catalog_id,
        ticket_type=resolved_type,
        title=payload.title or f"{item.name}",
        description=payload.description,
        requester=current_user,
        priority_code=resolved_prio,
        category_id=item.category_id,
        service_item_id=item.id,
        support_group_id=resolved_group_id,
        client_ip=client_ip,
        device_name=device_name,
        custom_fields={"service_item_id": str(item.id), **payload.custom_fields},
    )

    approval_info = None
    if item.requires_approval and current_user.manager_user_id:
        manager = db.scalar(select(User).where(User.id == current_user.manager_user_id))
        if manager is not None:
            token = secrets.token_urlsafe(24)
            approval = TicketApproval(
                ticket_id=ticket.id,
                approver_id=manager.id,
                status="pending",
                approval_token=token,
            )
            db.add(approval)
            db.flush()

            sys_settings = db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
            base_url = (sys_settings.base_url if sys_settings else "").rstrip("/")
            org_name = sys_settings.organization_name if sys_settings else "Mi Empresa"
            approve_url = f"{base_url}/api/v1/public/approvals/{token}?decision=approved"
            reject_url = f"{base_url}/api/v1/public/approvals/{token}?decision=rejected"
            if manager.email:
                subj, body = EmailService(db).render_template(
                    "manager_approval_request",
                    {
                        "ticket_number": ticket.ticket_number,
                        "service_name": item.name,
                        "requester_name": current_user.display_name,
                        "approve_url": approve_url,
                        "reject_url": reject_url,
                        "organization_name": org_name,
                    },
                    catalog_id=item.catalog_id,
                    fallback_subject=f"Aprobación requerida [{ticket.ticket_number}]: {item.name}",
                    fallback_body=(
                        f"{current_user.display_name} solicitó '{item.name}'.\n"
                        f"Aprobar: {approve_url}\nRechazar: {reject_url}"
                    ),
                )
                db.add(
                    EmailOutbox(
                        catalog_id=item.catalog_id,
                        ticket_id=ticket.id,
                        to_addresses=[manager.email],
                        subject=subj,
                        body_text=body,
                        template_code="manager_approval_request",
                    )
                )
            db.add(
                InAppNotification(
                    catalog_id=item.catalog_id,
                    ticket_id=ticket.id,
                    recipient_user_id=manager.id,
                    alert_type="approval_pending",
                    severity="info",
                    title=f"Aprobación pendiente: {ticket.ticket_number}",
                    message=f"{current_user.display_name} solicita {item.name}.",
                    cycle_key=str(approval.id),
                )
            )
            approval_info = {
                "id": str(approval.id),
                "approver_upn": manager.upn,
                "status": "pending",
                "approval_token": token,
            }

    db.commit()
    res = _serialize_ticket(ticket, db=db)
    res["approval"] = approval_info
    return res


@router.post("/public/approvals/{approval_token}")
def decide_approval_by_email_link(
    approval_token: str,
    decision: Literal["approved", "rejected"] = Query(...),
    comment: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    approval = db.scalar(
        select(TicketApproval).where(TicketApproval.approval_token == approval_token)
    )
    if approval is None:
        raise HTTPException(status_code=404, detail="Enlace de aprobación inválido")
    if approval.status != "pending":
        raise HTTPException(status_code=409, detail="Esta solicitud ya fue dictaminada")

    ticket = db.scalar(select(Ticket).where(Ticket.id == approval.ticket_id))
    approver = db.scalar(select(User).where(User.id == approval.approver_id))
    if ticket is None or approver is None:
        raise HTTPException(status_code=404, detail="Ticket o aprobador no encontrado")

    now = datetime.now(timezone.utc)
    approval.status = decision
    approval.decision_comment = comment
    approval.decided_at = now

    db.add(
        LifecycleAuditEvent(
            catalog_id=ticket.catalog_id,
            entity_type="ticket",
            entity_id=str(ticket.id),
            event_type=f"ticket.approval_{decision}",
            actor_id=str(approver.id),
            actor_name=approver.display_name,
            new_state={"decision": decision, "comment": comment},
            occurred_at=now,
        )
    )

    if decision == "rejected":
        TicketService(db).transition_status(
            ticket,
            target_status_code="cancelado",
            actor=approver,
            now=now,
            transition_fields={
                "cancel_reason": (comment or "").strip() or "Solicitud rechazada por el aprobador"
            },
            bypass_graph_rules=True,
        )

    db.commit()
    return {
        "ticket_number": ticket.ticket_number,
        "approval_status": approval.status,
        "ticket_status": ticket.status_code,
    }


@router.get("/catalogs/{catalog_id}/sharepoint-links")
def list_sharepoint_links(
    catalog_id: uuid.UUID, db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(SharepointLink).where(
                SharepointLink.catalog_id == catalog_id, SharepointLink.is_active.is_(True)
            )
        )
    )
    return [
        {"id": str(r.id), "title": r.title, "url": r.url, "description": r.description}
        for r in rows
    ]


@router.post("/catalogs/{catalog_id}/sharepoint-links", status_code=status.HTTP_201_CREATED)
def create_sharepoint_link(
    catalog_id: uuid.UUID,
    payload: SharepointLinkCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    link = SharepointLink(catalog_id=catalog_id, **payload.model_dump())
    db.add(link)
    db.commit()
    return {"id": str(link.id), "title": link.title, "url": link.url}
