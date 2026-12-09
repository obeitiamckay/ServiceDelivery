import socket
import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import get_current_user, require_permission
from app.db.models import (
    AssetTicketLink,
    CatalogSchedule,
    CmdbAsset,
    LifecycleAuditEvent,
    MediaObject,
    Role,
    SupportGroup,
    SystemSetting,
    Ticket,
    TicketAttachment,
    TicketComment,
    TicketEscalationLog,
    TicketStatus,
    TicketTransitionLog,
    User,
    UserCatalogRole,
)
from app.db.session import get_db
from app.services.assignment_service import (
    _terminal_status_codes,
    auto_assign_ticket,
    get_queue_summary,
)
from app.services.automation_service import AutomationService
from app.services.config_audit_service import ConfigAuditService
from app.services.media_storage import MediaStorageService, MediaTooLargeError
from app.services.sla_policy_service import compute_dual_sla_status, escalate_ticket
from app.services.ticket_service import (
    InvalidTicketTransitionError,
    MissingRequiredTriageFieldsError,
    MissingTransitionFieldsError,
    TechnicianCannotCloseError,
    TicketService,
    TransitionRoleForbiddenError,
    compute_sla_flag,
)

router = APIRouter()


class TicketCreateRequest(BaseModel):
    ticket_type: Literal["incidente", "solicitud"] = "incidente"
    title: str = Field(min_length=3, max_length=255)
    description: str = Field(min_length=3)
    priority_code: str = "media"
    category_id: uuid.UUID | None = None
    service_item_id: uuid.UUID | None = None
    support_group_id: uuid.UUID | None = None
    device_name: str | None = None
    custom_fields: dict[str, Any] = Field(default_factory=dict)


class TicketEscalateRequest(BaseModel):
    escalation_type: Literal["functional", "hierarchical"] = "functional"
    target_group_id: uuid.UUID | None = None
    target_support_level: Literal["L1", "L2", "L3"] | None = None
    target_supervisor_id: uuid.UUID | None = None
    reason: str = Field(min_length=3, max_length=1000)


class TicketAssignRequest(BaseModel):
    assignee_id: uuid.UUID | None = None
    support_group_id: uuid.UUID | None = None


class TicketAutoAssignRequest(BaseModel):
    support_group_id: uuid.UUID | None = None
    mode_override: Literal["round_robin", "least_loaded"] | None = None


class TicketTransitionRequest(BaseModel):
    status_code: str = Field(min_length=2, max_length=64)
    root_cause: str | None = None
    solution: str | None = None
    cancel_reason: str | None = None
    hold_reason: str | None = None
    estimated_resume_at: datetime | None = None
    reopen_reason: str | None = None
    fields: dict[str, Any] = Field(default_factory=dict)


class ResolutionActionRequest(BaseModel):
    action: Literal["approve_close", "reject_not_resolved"]
    comment: str | None = None


class CommentCreateRequest(BaseModel):
    body: str = Field(min_length=1)
    is_internal: bool = False


def _detect_client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    xri = request.headers.get("x-real-ip")
    if xri:
        return xri.strip()
    return request.client.host if request.client else "127.0.0.1"


def _detect_device_name(request: Request, client_ip: str) -> str:
    header_dev = request.headers.get("x-device-name")
    if header_dev:
        return header_dev.strip()
    try:
        host, _, _ = socket.gethostbyaddr(client_ip)
        if host and host != client_ip:
            return host
    except OSError:
        pass
    return f"PC-{client_ip}"


def _serialize_ticket(ticket: Ticket, db: Session | None = None) -> dict[str, Any]:
    thresholds = None
    status_cfg = None
    schedule = None
    group_name = None
    assignee_name = None
    if db is not None:
        sys_settings = db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
        if sys_settings:
            thresholds = sys_settings.sla_thresholds
        status_cfg = db.scalar(
            select(TicketStatus).where(
                TicketStatus.catalog_id == ticket.catalog_id,
                TicketStatus.code == ticket.status_code,
            )
        )
        schedule = db.scalar(
            select(CatalogSchedule).where(CatalogSchedule.catalog_id == ticket.catalog_id)
        )
        if ticket.support_group_id is not None:
            grp = db.scalar(select(SupportGroup).where(SupportGroup.id == ticket.support_group_id))
            group_name = grp.name if grp else None
        if ticket.assignee_id is not None:
            usr = db.scalar(select(User).where(User.id == ticket.assignee_id))
            assignee_name = usr.display_name if usr else None
    return {
        "id": str(ticket.id),
        "catalog_id": str(ticket.catalog_id),
        "ticket_number": ticket.ticket_number,
        "ticket_type": ticket.ticket_type,
        "title": ticket.title,
        "description": ticket.description,
        "status_code": ticket.status_code,
        "priority_code": ticket.priority_code,
        "impact": ticket.impact,
        "urgency": ticket.urgency,
        "category_id": str(ticket.category_id) if ticket.category_id else None,
        "service_item_id": str(ticket.service_item_id) if ticket.service_item_id else None,
        "support_group_id": str(ticket.support_group_id) if ticket.support_group_id else None,
        "support_group_name": group_name,
        "support_level": ticket.support_level,
        "requester_id": str(ticket.requester_id),
        "assignee_id": str(ticket.assignee_id) if ticket.assignee_id else None,
        "assignee_name": assignee_name,
        "assignment_method": ticket.assignment_method,
        "assignment_rule_id": str(ticket.assignment_rule_id) if ticket.assignment_rule_id else None,
        "parent_ticket_id": str(ticket.parent_ticket_id) if ticket.parent_ticket_id else None,
        "merged_into_ticket_id": (
            str(ticket.merged_into_ticket_id) if ticket.merged_into_ticket_id else None
        ),
        "worklog_total_minutes": ticket.worklog_total_minutes,
        "approver_id": str(ticket.approver_id) if ticket.approver_id else None,
        "client_ip": ticket.client_ip,
        "device_name": ticket.device_name,
        "custom_fields": ticket.custom_fields,
        "time_to_assign_seconds": ticket.time_to_assign_seconds,
        "active_handling_seconds": ticket.active_handling_seconds,
        "wait_user_seconds": ticket.wait_user_seconds,
        "wait_vendor_seconds": ticket.wait_vendor_seconds,
        "sla_policy_id": str(ticket.sla_policy_id) if ticket.sla_policy_id else None,
        "sla_policy_name": ticket.sla_policy_name,
        "sla_calendar_mode": ticket.sla_calendar_mode,
        "sla_warning_pct": ticket.sla_warning_pct,
        "sla_response_target_minutes": ticket.sla_response_target_minutes,
        "sla_response_elapsed_seconds": ticket.sla_response_elapsed_seconds,
        "first_response_at": (
            ticket.first_response_at.isoformat() if ticket.first_response_at else None
        ),
        "sla_response_breached": ticket.sla_response_breached,
        "sla_resolution_breached": ticket.sla_resolution_breached,
        "sla_paused_at": ticket.sla_paused_at.isoformat() if ticket.sla_paused_at else None,
        "sla_paused_total_seconds": ticket.sla_paused_total_seconds,
        "sla_flag": compute_sla_flag(ticket, thresholds=thresholds, status_cfg=status_cfg),
        "sla_status": compute_dual_sla_status(
            ticket, thresholds=thresholds, status_cfg=status_cfg, schedule=schedule
        ),
        "escalation_count": ticket.escalation_count,
        "last_escalated_at": (
            ticket.last_escalated_at.isoformat() if ticket.last_escalated_at else None
        ),
        "root_cause": ticket.root_cause,
        "solution": ticket.solution,
        "cancel_reason": ticket.cancel_reason,
        "hold_reason": ticket.hold_reason,
        "estimated_resume_at": (
            ticket.estimated_resume_at.isoformat() if ticket.estimated_resume_at else None
        ),
        "reopen_count": ticket.reopen_count,
        "last_reopen_reason": ticket.last_reopen_reason,
        "excluded_from_stats": ticket.excluded_from_stats,
        "resolution_token": ticket.resolution_token,
        "created_at": ticket.created_at.isoformat(),
        "resolved_at": ticket.resolved_at.isoformat() if ticket.resolved_at else None,
        "closed_at": ticket.closed_at.isoformat() if ticket.closed_at else None,
    }


def _serialize_escalation_log(log: TicketEscalationLog) -> dict[str, Any]:
    return {
        "id": str(log.id),
        "escalation_type": log.escalation_type,
        "trigger_source": log.trigger_source,
        "from_level": log.from_level,
        "to_level": log.to_level,
        "from_group_id": str(log.from_group_id) if log.from_group_id else None,
        "to_group_id": str(log.to_group_id) if log.to_group_id else None,
        "escalated_to_user_id": (
            str(log.escalated_to_user_id) if log.escalated_to_user_id else None
        ),
        "actor_name": log.actor_name,
        "reason": log.reason,
        "occurred_at": log.occurred_at.isoformat(),
    }


def _serialize_transition_log(log: TicketTransitionLog) -> dict[str, Any]:
    return {
        "id": str(log.id),
        "from_status_code": log.from_status_code,
        "to_status_code": log.to_status_code,
        "transition_label": log.transition_label,
        "actor_id": str(log.actor_id) if log.actor_id else None,
        "actor_name": log.actor_name,
        "actor_upn": log.actor_upn,
        "captured_fields": log.captured_fields or {},
        "sla_was_paused": log.sla_was_paused,
        "elapsed_calendar_seconds": log.elapsed_calendar_seconds,
        "elapsed_working_seconds": log.elapsed_working_seconds,
        "occurred_at": log.occurred_at.isoformat(),
    }


@router.get("/client-context")
def get_client_context(
    request: Request,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    client_ip = _detect_client_ip(request)
    device_name = _detect_device_name(request, client_ip)
    return {
        "upn": current_user.upn,
        "display_name": current_user.display_name,
        "department": current_user.department,
        "location": current_user.location,
        "ip_phone": current_user.ip_phone,
        "client_ip": client_ip,
        "device_name": device_name,
    }


@router.get("/catalogs/{catalog_id}/portal/my-tickets")
def list_portal_my_tickets(
    catalog_id: uuid.UUID,
    status_code: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Self-service portal endpoint: returns only tickets requested by the logged-in user."""
    stmt = select(Ticket).where(
        Ticket.catalog_id == catalog_id,
        Ticket.requester_id == current_user.id,
    )
    if status_code and status_code != "all":
        stmt = stmt.where(Ticket.status_code == status_code)
    tickets = list(db.scalars(stmt.order_by(Ticket.created_at.desc())))
    statuses_map = {
        s.code: s.name
        for s in db.scalars(select(TicketStatus).where(TicketStatus.catalog_id == catalog_id))
    }
    stage_map = {
        "nuevo": 1,
        "reabierto": 2,
        "en_progreso": 2,
        "espera_usuario": 3,
        "espera_proveedor": 3,
        "resuelto": 4,
        "cerrado": 5,
        "cancelado": 5,
    }
    out = []
    for t in tickets:
        item = _serialize_ticket(t, db=db)
        item["status_name"] = statuses_map.get(t.status_code, t.status_code)
        item["progress_stage"] = stage_map.get(t.status_code, 2)
        out.append(item)
    return out


@router.get("/catalogs/{catalog_id}/queues")
def list_catalog_queues(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    return get_queue_summary(db, catalog_id, current_user=current_user)


@router.get("/catalogs/{catalog_id}/tickets")
def list_tickets(
    catalog_id: uuid.UUID,
    support_group_id: str | None = None,
    assignee_id: str | None = None,
    status_code: str | None = None,
    only_open: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    stmt = select(Ticket).where(Ticket.catalog_id == catalog_id)
    if support_group_id and support_group_id != "all":
        if support_group_id == "unassigned":
            stmt = stmt.where(Ticket.support_group_id.is_(None))
        else:
            try:
                stmt = stmt.where(Ticket.support_group_id == uuid.UUID(support_group_id))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail="support_group_id inválido") from exc
    if assignee_id and assignee_id != "all":
        if assignee_id == "unassigned":
            stmt = stmt.where(Ticket.assignee_id.is_(None))
        elif assignee_id == "me":
            stmt = stmt.where(Ticket.assignee_id == current_user.id)
        else:
            try:
                stmt = stmt.where(Ticket.assignee_id == uuid.UUID(assignee_id))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail="assignee_id inválido") from exc
    if status_code:
        stmt = stmt.where(Ticket.status_code == status_code)
    if only_open:
        terminal = _terminal_status_codes(db, catalog_id)
        stmt = stmt.where(Ticket.status_code.notin_(terminal))

    tickets = list(db.scalars(stmt.order_by(Ticket.created_at.desc())))
    return [_serialize_ticket(t, db=db) for t in tickets]


@router.post("/catalogs/{catalog_id}/tickets", status_code=status.HTTP_201_CREATED)
def create_ticket(
    catalog_id: uuid.UUID,
    payload: TicketCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.create")),
) -> dict[str, Any]:
    client_ip = _detect_client_ip(request)
    device_name = payload.device_name or _detect_device_name(request, client_ip)
    svc = TicketService(db)
    ticket = svc.create_ticket(
        catalog_id=catalog_id,
        ticket_type=payload.ticket_type,
        title=payload.title,
        description=payload.description,
        requester=current_user,
        priority_code=payload.priority_code,
        category_id=payload.category_id,
        service_item_id=payload.service_item_id,
        support_group_id=payload.support_group_id,
        client_ip=client_ip,
        device_name=device_name,
        custom_fields=payload.custom_fields,
    )
    AutomationService(db).run_rules(catalog_id, "on_create", ticket)
    db.commit()
    return _serialize_ticket(ticket, db=db)


def _user_can_view_internal_notes(db: Session, catalog_id: uuid.UUID, user: User) -> bool:
    role_codes = set(
        db.scalars(
            select(Role.code)
            .join(UserCatalogRole, UserCatalogRole.role_id == Role.id)
            .where(
                UserCatalogRole.user_id == user.id,
                (UserCatalogRole.catalog_id == catalog_id) | (UserCatalogRole.catalog_id.is_(None)),
            )
        )
    )
    if not role_codes:
        return False
    return bool(role_codes - {"end_user"})


@router.get("/tickets/{ticket_id}")
def get_ticket_detail(
    ticket_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")

    can_see_internal = _user_can_view_internal_notes(db, ticket.catalog_id, current_user)
    timeline = list(
        db.scalars(
            select(LifecycleAuditEvent)
            .where(
                LifecycleAuditEvent.entity_type == "ticket",
                LifecycleAuditEvent.entity_id == str(ticket.id),
            )
            .order_by(LifecycleAuditEvent.occurred_at.asc())
        )
    )
    transition_logs = list(
        db.scalars(
            select(TicketTransitionLog)
            .where(TicketTransitionLog.ticket_id == ticket.id)
            .order_by(TicketTransitionLog.occurred_at.asc())
        )
    )
    escalation_logs = list(
        db.scalars(
            select(TicketEscalationLog)
            .where(TicketEscalationLog.ticket_id == ticket.id)
            .order_by(TicketEscalationLog.occurred_at.asc())
        )
    )
    comment_stmt = (
        select(TicketComment, User)
        .join(User, User.id == TicketComment.author_id)
        .where(TicketComment.ticket_id == ticket.id)
    )
    if not can_see_internal:
        comment_stmt = comment_stmt.where(TicketComment.is_internal.is_(False))
    comment_rows = db.execute(comment_stmt.order_by(TicketComment.created_at.asc())).all()
    attachments = list(
        db.execute(
            select(TicketAttachment, MediaObject)
            .join(MediaObject, MediaObject.id == TicketAttachment.media_id)
            .where(TicketAttachment.ticket_id == ticket.id)
        )
    )

    data = _serialize_ticket(ticket, db=db)
    data["can_view_internal_notes"] = can_see_internal
    data["available_transitions"] = TicketService(db).get_available_transitions(
        ticket, current_user
    )
    data["transition_history"] = [_serialize_transition_log(log) for log in transition_logs]
    data["escalation_history"] = [_serialize_escalation_log(log) for log in escalation_logs]
    data["timeline"] = [
        {
            "id": str(ev.id),
            "event_type": ev.event_type,
            "actor_name": ev.actor_name,
            "previous_state": ev.previous_state,
            "new_state": ev.new_state,
            "elapsed_calendar_seconds": ev.elapsed_calendar_seconds,
            "elapsed_working_seconds": ev.elapsed_working_seconds,
            "occurred_at": ev.occurred_at.isoformat(),
        }
        for ev in timeline
    ]
    data["comments"] = [
        {
            "id": str(c.id),
            "author_id": str(c.author_id),
            "author_name": u.display_name,
            "body": c.body,
            "is_internal": c.is_internal,
            "created_at": c.created_at.isoformat(),
        }
        for c, u in comment_rows
    ]
    data["attachments"] = [
        {
            "id": str(att.id),
            "media_id": str(media.id),
            "filename": media.filename,
            "mime_type": media.mime_type,
            "size_bytes": media.size_bytes,
            "download_url": f"/api/v1/media/{media.id}",
        }
        for att, media in attachments
    ]
    linked_assets = list(
        db.scalars(
            select(CmdbAsset)
            .join(AssetTicketLink, AssetTicketLink.asset_id == CmdbAsset.id)
            .where(AssetTicketLink.ticket_id == ticket.id)
            .order_by(CmdbAsset.name.asc())
        )
    )
    data["linked_assets"] = [
        {
            "id": str(a.id),
            "asset_tag": a.asset_tag,
            "name": a.name,
            "asset_type_code": a.asset_type_code,
            "status": a.status,
            "criticality": a.criticality,
        }
        for a in linked_assets
    ]
    return data


@router.post("/tickets/{ticket_id}/assign")
def assign_ticket(
    ticket_id: uuid.UUID,
    payload: TicketAssignRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.assign")),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    if payload.assignee_id is None and payload.support_group_id is None:
        raise HTTPException(
            status_code=422, detail="Debes indicar un agente o un grupo de soporte"
        )
    svc = TicketService(db)
    updated = svc.assign_ticket(
        ticket,
        assignee_id=payload.assignee_id,
        support_group_id=payload.support_group_id,
        actor=current_user,
    )
    db.commit()
    return _serialize_ticket(updated, db=db)


@router.post("/tickets/{ticket_id}/auto-assign")
def trigger_auto_assign_ticket(
    ticket_id: uuid.UUID,
    payload: TicketAutoAssignRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.assign")),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    requester = db.scalar(select(User).where(User.id == ticket.requester_id))
    req = payload or TicketAutoAssignRequest()
    result = auto_assign_ticket(
        db,
        ticket,
        requester,
        actor=current_user,
        force_group_id=req.support_group_id,
        mode_override=req.mode_override,
    )
    db.commit()
    data = _serialize_ticket(ticket, db=db)
    data["auto_assign_result"] = result
    return data


@router.get("/tickets/{ticket_id}/available-transitions")
def get_ticket_available_transitions(
    ticket_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    return TicketService(db).get_available_transitions(ticket, current_user)


@router.get("/tickets/{ticket_id}/transitions-log")
def get_ticket_transitions_log(
    ticket_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    rows = list(
        db.scalars(
            select(TicketTransitionLog)
            .where(TicketTransitionLog.ticket_id == ticket.id)
            .order_by(TicketTransitionLog.occurred_at.asc())
        )
    )
    return [_serialize_transition_log(r) for r in rows]


@router.post("/tickets/{ticket_id}/transition")
def transition_ticket_status(
    ticket_id: uuid.UUID,
    payload: TicketTransitionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    transition_fields: dict[str, Any] = dict(payload.fields or {})
    for key in (
        "root_cause",
        "solution",
        "cancel_reason",
        "hold_reason",
        "estimated_resume_at",
        "reopen_reason",
    ):
        val = getattr(payload, key)
        if val is not None:
            transition_fields[key] = val

    svc = TicketService(db)
    try:
        updated = svc.transition_status(
            ticket,
            target_status_code=payload.status_code,
            actor=current_user,
            transition_fields=transition_fields,
        )
        AutomationService(db).run_rules(ticket.catalog_id, "on_update", updated)
        db.commit()
    except (TechnicianCannotCloseError, TransitionRoleForbiddenError) as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except MissingTransitionFieldsError as exc:
        db.rollback()
        raise HTTPException(
            status_code=422,
            detail={
                "message": str(exc),
                "missing_fields": exc.missing_fields,
                "missing_labels": exc.missing_labels,
            },
        ) from exc
    except MissingRequiredTriageFieldsError as exc:
        db.rollback()
        raise HTTPException(
            status_code=422,
            detail={"message": str(exc), "missing_fields": exc.missing_fields},
        ) from exc
    except InvalidTicketTransitionError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _serialize_ticket(updated, db=db)


class TicketTriageRequest(BaseModel):
    category_id: uuid.UUID | None = None
    priority_code: str | None = None
    impact: Literal["alto", "medio", "bajo"] | None = None
    urgency: Literal["critica", "moderada", "nula"] | None = None
    assignee_id: uuid.UUID | None = None
    custom_fields: dict[str, Any] | None = None


class TriageRulesRequest(BaseModel):
    required_on_triage: list[str] = Field(default_factory=list)


@router.patch("/tickets/{ticket_id}/triage")
def triage_ticket(
    ticket_id: uuid.UUID,
    payload: TicketTriageRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    updated = TicketService(db).triage_ticket(
        ticket,
        actor=current_user,
        category_id=payload.category_id,
        priority_code=payload.priority_code,
        impact=payload.impact,
        urgency=payload.urgency,
        assignee_id=payload.assignee_id,
        custom_fields=payload.custom_fields,
    )
    AutomationService(db).run_rules(ticket.catalog_id, "on_update", updated)
    db.commit()
    return _serialize_ticket(updated, db=db)


@router.put("/catalogs/{catalog_id}/triage-rules")
def update_triage_rules(
    catalog_id: uuid.UUID,
    payload: TriageRulesRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    from app.db.models import ServiceCatalog

    cat = db.scalar(select(ServiceCatalog).where(ServiceCatalog.id == catalog_id))
    if cat is None:
        raise HTTPException(status_code=404, detail="Catálogo no encontrado")
    before = {"required_on_triage": (cat.config or {}).get("required_on_triage", [])}
    cat.config = {**(cat.config or {}), "required_on_triage": payload.required_on_triage}
    ConfigAuditService(db).record(
        section="categories_catalog",
        entity_type="triage_rules",
        entity_id=cat.id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value={"required_on_triage": payload.required_on_triage},
        summary="Reglas de campos obligatorios en triage actualizadas",
    )
    db.commit()
    return {"catalog_id": str(cat.id), "required_on_triage": payload.required_on_triage}


@router.post("/tickets/{ticket_id}/resolution-action")
def end_user_resolution_action(
    ticket_id: uuid.UUID,
    payload: ResolutionActionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    svc = TicketService(db)
    try:
        updated = svc.end_user_resolution_action(
            ticket,
            actor=current_user,
            action=payload.action,
            comment_body=payload.comment,
        )
        db.commit()
    except TechnicianCannotCloseError as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except InvalidTicketTransitionError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _serialize_ticket(updated)


@router.get("/tickets/{ticket_id}/escalations")
def get_ticket_escalations(
    ticket_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    rows = list(
        db.scalars(
            select(TicketEscalationLog)
            .where(TicketEscalationLog.ticket_id == ticket.id)
            .order_by(TicketEscalationLog.occurred_at.asc())
        )
    )
    return [_serialize_escalation_log(r) for r in rows]


@router.post("/tickets/{ticket_id}/escalate")
def escalate_ticket_manual(
    ticket_id: uuid.UUID,
    payload: TicketEscalateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    try:
        log = escalate_ticket(
            db,
            ticket,
            escalation_type=payload.escalation_type,
            trigger_source="manual",
            actor=current_user,
            target_group_id=payload.target_group_id,
            target_support_level=payload.target_support_level,
            target_supervisor_id=payload.target_supervisor_id,
            reason=payload.reason,
        )
        db.commit()
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    res = _serialize_ticket(ticket, db=db)
    res["escalation"] = _serialize_escalation_log(log)
    return res


@router.post("/tickets/{ticket_id}/comments", status_code=status.HTTP_201_CREATED)
def add_comment(
    ticket_id: uuid.UUID,
    payload: CommentCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    if payload.is_internal and not _user_can_view_internal_notes(db, ticket.catalog_id, current_user):
        raise HTTPException(
            status_code=403,
            detail="Solo los agentes pueden crear notas internas privadas",
        )
    comment = TicketComment(
        ticket_id=ticket.id,
        author_id=current_user.id,
        body=payload.body,
        is_internal=payload.is_internal,
    )
    db.add(comment)
    if not payload.is_internal:
        TicketService(db).record_first_response(ticket, actor=current_user)
    db.add(
        LifecycleAuditEvent(
            catalog_id=ticket.catalog_id,
            entity_type="ticket",
            entity_id=str(ticket.id),
            event_type="ticket.comment_added",
            actor_id=str(current_user.id),
            actor_name=current_user.display_name,
            new_state={"is_internal": payload.is_internal},
        )
    )
    db.commit()
    return {
        "id": str(comment.id),
        "author_name": current_user.display_name,
        "body": comment.body,
        "is_internal": comment.is_internal,
    }


@router.post("/tickets/{ticket_id}/attachments", status_code=status.HTTP_201_CREATED)
def upload_ticket_attachment(
    ticket_id: uuid.UUID,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    storage = MediaStorageService(db)
    try:
        media = storage.store_stream(
            file.file,
            filename=file.filename or "evidencia.bin",
            mime_type=file.content_type or "application/octet-stream",
            catalog_id=ticket.catalog_id,
        )
        att = TicketAttachment(
            ticket_id=ticket.id,
            media_id=media.id,
            uploaded_by_id=current_user.id,
        )
        db.add(att)
        db.add(
            LifecycleAuditEvent(
                catalog_id=ticket.catalog_id,
                entity_type="ticket",
                entity_id=str(ticket.id),
                event_type="ticket.attachment_added",
                actor_id=str(current_user.id),
                actor_name=current_user.display_name,
                new_state={"filename": media.filename, "mime_type": media.mime_type},
            )
        )
        db.commit()
    except MediaTooLargeError as exc:
        db.rollback()
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    return {
        "id": str(att.id),
        "media_id": str(media.id),
        "filename": media.filename,
        "download_url": f"/api/v1/media/{media.id}",
    }
