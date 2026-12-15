import socket
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.security import ensure_portal_access, get_current_user, require_permission
from app.db.models import (
    AssetTicketLink,
    CatalogSchedule,
    CmdbAsset,
    LifecycleAuditEvent,
    MediaObject,
    Role,
    SupportGroup,
    SupportGroupMember,
    SystemSetting,
    Ticket,
    TicketApproval,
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
    compute_ticket_live_kpis,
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
    requester_info: dict[str, Any] | None = None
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
        req_user = db.scalar(select(User).where(User.id == ticket.requester_id))
        if req_user is not None:
            mgr_name = ticket.requester_manager_name
            if not mgr_name and req_user.manager_user_id is not None:
                mgr_u = db.scalar(select(User).where(User.id == req_user.manager_user_id))
                mgr_name = mgr_u.display_name if mgr_u else None
            requester_info = {
                "id": str(req_user.id),
                "display_name": req_user.display_name,
                "upn": req_user.upn,
                "email": ticket.requester_email or req_user.email or req_user.upn,
                "department": ticket.requester_department or req_user.department,
                "location": ticket.requester_location or req_user.location,
                "ip_phone": ticket.requester_ip_phone or req_user.ip_phone,
                "manager_name": mgr_name,
                "device_name": ticket.device_name or req_user.device_name,
                "device_ip": ticket.client_ip or req_user.device_ip,
                "is_vip": bool(req_user.is_vip),
            }
    now_utc = datetime.now(timezone.utc)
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
        "requester_info": requester_info,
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
        "sla_flag": compute_sla_flag(
            ticket,
            thresholds=thresholds,
            status_cfg=status_cfg,
            schedule=schedule,
            now=now_utc,
        ),
        "sla_status": compute_dual_sla_status(
            ticket,
            thresholds=thresholds,
            status_cfg=status_cfg,
            schedule=schedule,
            now=now_utc,
        ),
        "live_kpis": compute_ticket_live_kpis(
            ticket,
            status_cfg=status_cfg,
            schedule=schedule,
            now=now_utc,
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
    now_utc = datetime.now(timezone.utc)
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
    now_utc = datetime.now(timezone.utc)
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
    now_utc = datetime.now(timezone.utc)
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


@router.get("/catalogs/{catalog_id}/tickets/search")
def search_tickets_autocomplete(
    catalog_id: uuid.UUID,
    q: str = "",
    exclude_ticket_id: uuid.UUID | None = None,
    limit: int = 15,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Fast server-side ticket autocomplete (scales to tens of thousands of tickets)."""
    safe_limit = max(1, min(limit, 50))
    needle = (q or "").strip()

    stmt = (
        select(Ticket, SupportGroup.name, User.display_name)
        .outerjoin(SupportGroup, SupportGroup.id == Ticket.support_group_id)
        .outerjoin(User, User.id == Ticket.requester_id)
        .where(Ticket.catalog_id == catalog_id)
    )
    if exclude_ticket_id is not None:
        stmt = stmt.where(Ticket.id != exclude_ticket_id)

    if needle:
        pattern = f"%{needle}%"
        stmt = stmt.where(
            or_(
                Ticket.ticket_number.ilike(pattern),
                Ticket.title.ilike(pattern),
                SupportGroup.name.ilike(pattern),
                User.display_name.ilike(pattern),
                User.email.ilike(pattern),
            )
        )

    rows = db.execute(stmt.order_by(Ticket.created_at.desc()).limit(safe_limit)).all()
    return [
        {
            "id": str(t.id),
            "ticket_number": t.ticket_number,
            "title": t.title,
            "status_code": t.status_code,
            "priority_code": t.priority_code,
            "support_group_name": grp_name,
            "requester_name": req_name,
        }
        for t, grp_name, req_name in rows
    ]


@router.post("/catalogs/{catalog_id}/tickets", status_code=status.HTTP_201_CREATED)
def create_ticket(
    catalog_id: uuid.UUID,
    payload: TicketCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.create")),
) -> dict[str, Any]:
    ensure_portal_access(db, current_user)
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
    att_stmt = (
        select(TicketAttachment, MediaObject)
        .join(MediaObject, MediaObject.id == TicketAttachment.media_id)
        .where(TicketAttachment.ticket_id == ticket.id)
    )
    if not can_see_internal:
        att_stmt = att_stmt.where(TicketAttachment.is_internal.is_(False))
    attachments = list(db.execute(att_stmt.order_by(TicketAttachment.created_at.asc())))

    data = _serialize_ticket(ticket, db=db)
    data["can_view_internal_notes"] = can_see_internal
    data["available_transitions"] = TicketService(db).get_available_transitions(
        ticket, current_user
    )
    data["transition_history"] = [_serialize_transition_log(log) for log in transition_logs]
    data["escalation_history"] = [_serialize_escalation_log(log) for log in escalation_logs]

    # Build human-readable Spanish timeline + exact lifecycle milestones for KPI corroboration
    from app.db.models import TicketCategory

    statuses_map = {
        s.code: s.name
        for s in db.scalars(select(TicketStatus).where(TicketStatus.catalog_id == ticket.catalog_id))
    }
    groups_map = {
        str(g.id): g.name
        for g in db.scalars(select(SupportGroup).where(SupportGroup.catalog_id == ticket.catalog_id))
    }
    cats_map = {
        str(c.id): c.name
        for c in db.scalars(select(TicketCategory).where(TicketCategory.catalog_id == ticket.catalog_id))
    }
    ref_user_ids: set[uuid.UUID] = set()
    for ev in timeline:
        for state_dict in (ev.previous_state or {}, ev.new_state or {}):
            uid = state_dict.get("assignee_id")
            if uid:
                try:
                    ref_user_ids.add(uuid.UUID(str(uid)))
                except ValueError:
                    pass
    users_map = (
        {
            str(u.id): u.display_name
            for u in db.scalars(select(User).where(User.id.in_(list(ref_user_ids))))
        }
        if ref_user_ids
        else {}
    )

    event_labels = {
        "ticket.created": "Ticket creado",
        "ticket.assigned": "Ticket asignado / atendido",
        "ticket.reassigned": "Ticket reasignado / actualización de asignación",
        "ticket.auto_assigned": "Asignación automática (cola/regla)",
        "ticket.status_changed": "Cambio de estado",
        "ticket.first_response_recorded": "Primera respuesta registrada",
        "ticket.triaged": "Triage y SLA actualizados",
        "ticket.sla_updated": "SLA configurado manualmente",
        "ticket.comment_added": "Comentario / nota agregada",
        "ticket.attachment_added": "Evidencia adjuntada",
        "ticket.escalated": "Ticket escalado",
        "ticket.approval_approved": "Aprobación otorgada por Manager",
        "ticket.approval_rejected": "Solicitud rechazada por Manager",
        "ticket.closed_by_user": "Cerrado por el usuario final",
        "ticket.auto_closed": "Auto-cierre por vencimiento 48h",
        "ticket.notify_engineer_not_resolved": "Reabierto por usuario final (no resuelto)",
        "ticket.reopened": "Ticket reabierto",
        "ticket.merged": "Ticket fusionado como duplicado",
        "ticket.relation_added": "Vínculo entre tickets agregado",
        "ticket.relation_removed": "Vínculo entre tickets eliminado",
    }

    def _describe_event(ev: LifecycleAuditEvent) -> str:
        prev = ev.previous_state or {}
        nxt = ev.new_state or {}
        et = ev.event_type
        parts: list[str] = []
        if et == "ticket.created":
            st_lbl = statuses_map.get(str(nxt.get("status_code") or ""), str(nxt.get("status_code") or "Nuevo"))
            parts.append(f"Estado inicial: {st_lbl}")
            if nxt.get("priority_code"):
                parts.append(f"Prioridad: {nxt['priority_code']}")
            if nxt.get("device_name"):
                parts.append(f"Equipo: {nxt['device_name']}")
        elif et in ("ticket.assigned", "ticket.reassigned", "ticket.auto_assigned"):
            asg_id = nxt.get("assignee_id")
            grp_id = nxt.get("support_group_id")
            if asg_id:
                parts.append(f"Ingeniero: {users_map.get(str(asg_id), str(asg_id))}")
            if grp_id:
                parts.append(f"Cola: {groups_map.get(str(grp_id), str(grp_id))}")
            if nxt.get("status_code"):
                st_lbl = statuses_map.get(str(nxt["status_code"]), str(nxt["status_code"]))
                prev_st = prev.get("status_code")
                if prev_st and prev_st != nxt["status_code"]:
                    prev_lbl = statuses_map.get(str(prev_st), str(prev_st))
                    parts.append(f"Estado: {prev_lbl} → {st_lbl}")
                else:
                    parts.append(f"Estado: {st_lbl}")
            if nxt.get("assignment_method"):
                parts.append(f"Método: {nxt['assignment_method']}")
        elif et == "ticket.status_changed":
            p_st = statuses_map.get(str(prev.get("status_code") or ""), str(prev.get("status_code") or ""))
            n_st = statuses_map.get(str(nxt.get("status_code") or ""), str(nxt.get("status_code") or ""))
            if p_st or n_st:
                parts.append(f"{p_st} → {n_st}")
            if nxt.get("root_cause"):
                parts.append(f"Causa: {nxt['root_cause']}")
            if nxt.get("solution"):
                parts.append(f"Solución: {nxt['solution']}")
            if nxt.get("hold_reason"):
                parts.append(f"Motivo espera: {nxt['hold_reason']}")
            if nxt.get("cancel_reason"):
                parts.append(f"Motivo cancelación: {nxt['cancel_reason']}")
            if nxt.get("reopen_reason"):
                parts.append(f"Motivo reapertura: {nxt['reopen_reason']}")
        elif et == "ticket.triaged":
            if nxt.get("category_id"):
                parts.append(f"Categoría: {cats_map.get(str(nxt['category_id']), str(nxt['category_id']))}")
            if nxt.get("impact") or nxt.get("urgency"):
                parts.append(f"Impacto: {nxt.get('impact', '-')} · Urgencia: {nxt.get('urgency', '-')}")
            if nxt.get("priority_code"):
                parts.append(f"Prioridad: {nxt['priority_code']}")
            if nxt.get("sla_target_minutes"):
                parts.append(f"SLA Meta: {nxt['sla_target_minutes']} min")
        elif et == "ticket.sla_updated":
            if nxt.get("sla_policy_name"):
                parts.append(f"Política: {nxt['sla_policy_name']}")
            if nxt.get("sla_response_target_minutes"):
                parts.append(f"Respuesta: {nxt['sla_response_target_minutes']} min")
            if nxt.get("sla_target_minutes"):
                parts.append(f"Resolución: {nxt['sla_target_minutes']} min")
            if nxt.get("sla_calendar_mode"):
                cal_lbl = "24×7" if nxt["sla_calendar_mode"] == "24x7" else "Horario laboral"
                parts.append(f"Calendario: {cal_lbl}")
            if nxt.get("reason"):
                parts.append(f"Motivo: {nxt['reason']}")
        elif et == "ticket.comment_added":
            parts.append("Nota interna privada" if nxt.get("is_internal") else "Respuesta pública al solicitante")
        elif et == "ticket.attachment_added":
            parts.append(f"Archivo: {nxt.get('filename', 'adjunto')}")
            if nxt.get("is_internal"):
                parts.append("Adjunto en nota interna privada")
        elif et in ("ticket.relation_added", "ticket.relation_removed"):
            if nxt.get("relation_label") or nxt.get("relation_type"):
                parts.append(str(nxt.get("relation_label") or nxt.get("relation_type")))
            if nxt.get("target_ticket_number"):
                parts.append(str(nxt["target_ticket_number"]))
            if nxt.get("notes"):
                parts.append(f"Motivo: {nxt['notes']}")
        elif et == "ticket.first_response_recorded":
            parts.append("Reloj de SLA de Respuesta completado")
        elif et == "ticket.escalated":
            if nxt.get("to_level"):
                parts.append(f"Escalado a {nxt['to_level']}")
            if nxt.get("reason"):
                parts.append(str(nxt["reason"]))
        elif nxt:
            for k, v in list(nxt.items())[:4]:
                if v is not None:
                    parts.append(f"{k}: {v}")
        return " · ".join(parts)

    enriched_timeline: list[dict[str, Any]] = []
    assigned_at: str | None = None
    work_started_at: str | None = None
    has_created_ev = False

    for ev in timeline:
        iso_ts = ev.occurred_at.isoformat()
        nxt = ev.new_state or {}
        if ev.event_type == "ticket.created":
            has_created_ev = True
        if assigned_at is None and ev.event_type in (
            "ticket.assigned",
            "ticket.auto_assigned",
            "ticket.reassigned",
        ):
            if nxt.get("assignee_id") or nxt.get("support_group_id"):
                assigned_at = iso_ts
        if work_started_at is None and nxt.get("status_code") == "en_progreso":
            work_started_at = iso_ts
        enriched_timeline.append(
            {
                "id": str(ev.id),
                "event_type": ev.event_type,
                "event_label": event_labels.get(ev.event_type, ev.event_type),
                "detail": _describe_event(ev),
                "actor_name": ev.actor_name or "Sistema",
                "previous_state": ev.previous_state,
                "new_state": ev.new_state,
                "elapsed_calendar_seconds": ev.elapsed_calendar_seconds,
                "elapsed_working_seconds": ev.elapsed_working_seconds,
                "occurred_at": iso_ts,
            }
        )

    if not has_created_ev:
        enriched_timeline.insert(
            0,
            {
                "id": f"created-{ticket.id}",
                "event_type": "ticket.created",
                "event_label": "Ticket creado",
                "detail": f"Ticket {ticket.ticket_number} registrado",
                "actor_name": (data.get("requester_info") or {}).get("display_name") or "Solicitante",
                "previous_state": None,
                "new_state": {"ticket_number": ticket.ticket_number},
                "elapsed_calendar_seconds": 0,
                "elapsed_working_seconds": 0,
                "occurred_at": ticket.created_at.isoformat(),
            },
        )

    if work_started_at is None:
        for tr in transition_logs:
            if tr.to_status_code == "en_progreso":
                work_started_at = tr.occurred_at.isoformat()
                break

    data["milestones"] = {
        "created_at": ticket.created_at.isoformat(),
        "assigned_at": assigned_at,
        "work_started_at": work_started_at,
        "first_response_at": ticket.first_response_at.isoformat() if ticket.first_response_at else None,
        "resolved_at": ticket.resolved_at.isoformat() if ticket.resolved_at else None,
        "closed_at": ticket.closed_at.isoformat() if ticket.closed_at else None,
        "last_state_changed_at": (
            ticket.last_state_changed_at.isoformat() if ticket.last_state_changed_at else None
        ),
    }
    data["timeline"] = enriched_timeline
    att_by_comment: dict[str, list[dict[str, Any]]] = {}
    serialized_attachments: list[dict[str, Any]] = []
    for att, media in attachments:
        item = {
            "id": str(att.id),
            "media_id": str(media.id),
            "comment_id": str(att.comment_id) if att.comment_id else None,
            "is_internal": bool(att.is_internal),
            "filename": media.filename,
            "mime_type": media.mime_type,
            "size_bytes": media.size_bytes,
            "download_url": f"/api/v1/media/{media.id}",
        }
        serialized_attachments.append(item)
        if att.comment_id:
            att_by_comment.setdefault(str(att.comment_id), []).append(item)

    data["comments"] = [
        {
            "id": str(c.id),
            "author_id": str(c.author_id),
            "author_name": u.display_name,
            "body": c.body,
            "is_internal": c.is_internal,
            "created_at": c.created_at.isoformat(),
            "attachments": att_by_comment.get(str(c.id), []),
        }
        for c, u in comment_rows
    ]
    data["attachments"] = serialized_attachments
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
    if payload.assignee_id is not None:
        is_authorized_agent = db.scalar(
            select(UserCatalogRole.id)
            .join(Role, Role.id == UserCatalogRole.role_id)
            .where(
                UserCatalogRole.user_id == payload.assignee_id,
                or_(
                    Role.is_technician_role.is_(True),
                    Role.code.in_(("admin_global", "supervisor", "technician")),
                ),
                or_(
                    UserCatalogRole.catalog_id == ticket.catalog_id,
                    UserCatalogRole.catalog_id.is_(None),
                ),
            )
        )
        if is_authorized_agent is None:
            raise HTTPException(
                status_code=422,
                detail="Solo puedes asignar tickets a usuarios con rol de agente, supervisor o administrador (grupo de seguridad autorizado).",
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


class TicketManualSlaRequest(BaseModel):
    sla_policy_id: uuid.UUID | None = None
    sla_response_target_minutes: int | None = Field(default=None, ge=1, le=525600)
    sla_target_minutes: int | None = Field(default=None, ge=1, le=525600)
    sla_calendar_mode: Literal["business_hours", "24x7"] | None = None
    sla_warning_pct: int | None = Field(default=None, ge=10, le=99)
    reason: str | None = Field(default=None, max_length=500)


@router.patch("/tickets/{ticket_id}/sla")
def update_ticket_sla_manual(
    ticket_id: uuid.UUID,
    payload: TicketManualSlaRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    try:
        updated = TicketService(db).update_ticket_sla(
            ticket,
            actor=current_user,
            sla_policy_id=payload.sla_policy_id,
            sla_response_target_minutes=payload.sla_response_target_minutes,
            sla_target_minutes=payload.sla_target_minutes,
            sla_calendar_mode=payload.sla_calendar_mode,
            sla_warning_pct=payload.sla_warning_pct,
            reason=payload.reason,
        )
        db.commit()
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _serialize_ticket(updated, db=db)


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
    now_utc = datetime.now(timezone.utc)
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
    now_utc = datetime.now(timezone.utc)
    return {
        "id": str(comment.id),
        "author_name": current_user.display_name,
        "body": comment.body,
        "is_internal": comment.is_internal,
    }


DEFAULT_ALLOWED_EXTENSIONS = {
    "png", "jpg", "jpeg", "webp", "gif", "pdf", "txt", "csv", "docx", "xlsx", "mp4", "webm"
}
DEFAULT_BLOCKED_EXTENSIONS = {
    "exe", "msi", "bat", "cmd", "ps1", "sh", "js", "vbs", "html", "htm", "svg", "php", "jar", "scr"
}
BLOCKED_MIME_TYPES = {
    "text/html",
    "application/javascript",
    "text/javascript",
    "image/svg+xml",
    "application/x-msdownload",
    "application/x-dosexec",
    "application/x-sh",
    "application/x-httpd-php",
}


def _validate_attachment_policy(db: Session, filename: str, mime_type: str) -> int:
    """Validates filename extension & MIME type against system_settings.attachment_policy.
    Returns max allowed file size in bytes.
    """
    sys_cfg = db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
    policy = (sys_cfg.attachment_policy or {}) if sys_cfg else {}
    max_mb = max(1, int(policy.get("max_file_mb", 10)))
    allowed = {str(x).lower().lstrip(".") for x in policy.get("allowed_extensions", DEFAULT_ALLOWED_EXTENSIONS)}
    blocked = {str(x).lower().lstrip(".") for x in policy.get("blocked_extensions", DEFAULT_BLOCKED_EXTENSIONS)}

    ext = filename.rsplit(".", 1)[-1].lower().strip() if "." in filename else ""
    if not ext or ext in blocked:
        raise HTTPException(
            status_code=422,
            detail=f"Tipo de archivo no permitido por seguridad (.{ext or 'sin extensión'}).",
        )
    if allowed and ext not in allowed:
        allowed_list = ", ".join(sorted(allowed))
        raise HTTPException(
            status_code=422,
            detail=f"Extensión '.{ext}' no permitida. Extensiones admitidas: {allowed_list}.",
        )
    norm_mime = (mime_type or "").split(";")[0].strip().lower()
    if norm_mime in BLOCKED_MIME_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"Tipo MIME '{norm_mime}' bloqueado por política de seguridad.",
        )
    return max_mb * 1024 * 1024


@router.get("/catalogs/{catalog_id}/inbox/summary")
def get_operational_inbox_summary(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Operational Inbox for agents, supervisors, and admins."""
    terminal = _terminal_status_codes(db, catalog_id)
    open_tickets = list(
        db.scalars(
            select(Ticket)
            .where(
                Ticket.catalog_id == catalog_id,
                Ticket.excluded_from_stats.is_(False),
                Ticket.status_code.notin_(terminal),
            )
            .order_by(Ticket.created_at.desc())
        )
    )

    my_group_ids = set(
        db.scalars(
            select(SupportGroupMember.group_id)
            .join(SupportGroup, SupportGroup.id == SupportGroupMember.group_id)
            .where(
                SupportGroup.catalog_id == catalog_id,
                SupportGroupMember.user_id == current_user.id,
            )
        )
    )
    my_groups = (
        list(
            db.scalars(
                select(SupportGroup)
                .where(SupportGroup.id.in_(my_group_ids))
                .order_by(SupportGroup.name.asc())
            )
        )
        if my_group_ids
        else []
    )
    all_groups_by_id = {
        g.id: g.name
        for g in db.scalars(select(SupportGroup).where(SupportGroup.catalog_id == catalog_id))
    }

    my_open_count = 0
    my_queues_unassigned_count = 0
    total_unassigned_count = 0
    sla_warning_or_breached_count = 0
    sla_breached_count = 0
    waiting_user_count = 0
    priority_rows: list[tuple[int, int, Ticket, dict[str, Any]]] = []
    prio_rank = {"critica": 0, "alta": 1, "media": 2, "baja": 3}
    flag_rank = {"red": 0, "orange": 1, "yellow": 2, "green": 3}

    for t in open_tickets:
        flag_info = compute_sla_flag(t)
        if t.assignee_id == current_user.id:
            my_open_count += 1
        if t.assignee_id is None:
            total_unassigned_count += 1
            if not my_group_ids or t.support_group_id in my_group_ids or t.support_group_id is None:
                my_queues_unassigned_count += 1
        if flag_info["flag"] in ("orange", "red") or t.sla_resolution_breached or t.sla_response_breached:
            sla_warning_or_breached_count += 1
        if flag_info["flag"] == "red" or t.sla_resolution_breached:
            sla_breached_count += 1
        if t.status_code in ("espera_usuario", "espera_proveedor"):
            waiting_user_count += 1
        priority_rows.append(
            (
                flag_rank.get(flag_info["flag"], 3),
                prio_rank.get(t.priority_code, 2),
                t,
                flag_info,
            )
        )

    priority_rows.sort(key=lambda r: (r[0], r[1], r[2].created_at))
    top_priority = priority_rows[:12]

    user_ids = {t.assignee_id for _, _, t, _ in top_priority if t.assignee_id} | {
        t.requester_id for _, _, t, _ in top_priority if t.requester_id
    }
    users_by_id = (
        {u.id: u.display_name for u in db.scalars(select(User).where(User.id.in_(user_ids)))}
        if user_ids
        else {}
    )

    pending_approvals = list(
        db.execute(
            select(TicketApproval, Ticket)
            .join(Ticket, Ticket.id == TicketApproval.ticket_id)
            .where(
                Ticket.catalog_id == catalog_id,
                TicketApproval.status == "pending",
            )
            .order_by(TicketApproval.created_at.desc())
            .limit(10)
        ).all()
    )

    now_utc = datetime.now(timezone.utc)
    return {
        "counts": {
            "total_open": len(open_tickets),
            "my_open": my_open_count,
            "my_queues_unassigned": my_queues_unassigned_count,
            "total_unassigned": total_unassigned_count,
            "sla_warning_or_breached": sla_warning_or_breached_count,
            "sla_breached": sla_breached_count,
            "waiting_user_or_vendor": waiting_user_count,
            "pending_approvals": len(pending_approvals),
        },
        "my_groups": [
            {"id": str(g.id), "name": g.name, "support_level": g.support_level} for g in my_groups
        ],
        "priority_tickets": [
            {
                "id": str(t.id),
                "ticket_number": t.ticket_number,
                "ticket_type": t.ticket_type,
                "title": t.title,
                "status_code": t.status_code,
                "priority_code": t.priority_code,
                "assignee_name": users_by_id.get(t.assignee_id) if t.assignee_id else None,
                "requester_name": users_by_id.get(t.requester_id),
                "support_group_name": all_groups_by_id.get(t.support_group_id)
                if t.support_group_id
                else None,
                "sla_flag": flag_info,
                "created_at": t.created_at.isoformat(),
            }
            for _, _, t, flag_info in top_priority
        ],
        "pending_approvals": [
            {
                "approval_id": str(appr.id),
                "ticket_id": str(tk.id),
                "ticket_number": tk.ticket_number,
                "title": tk.title,
                "approver_email": appr.approver_email,
                "created_at": appr.created_at.isoformat(),
            }
            for appr, tk in pending_approvals
        ],
    }


@router.post("/tickets/{ticket_id}/attachments", status_code=status.HTTP_201_CREATED)
def upload_ticket_attachment(
    ticket_id: uuid.UUID,
    file: UploadFile = File(...),
    comment_id: uuid.UUID | None = Form(default=None),
    is_internal: bool = Form(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")

    effective_internal = bool(is_internal)
    if comment_id is not None:
        cmt = db.scalar(
            select(TicketComment).where(
                TicketComment.id == comment_id, TicketComment.ticket_id == ticket.id
            )
        )
        if cmt is None:
            raise HTTPException(status_code=404, detail="Comentario no encontrado en este ticket")
        effective_internal = bool(cmt.is_internal)

    if effective_internal and not _user_can_view_internal_notes(db, ticket.catalog_id, current_user):
        raise HTTPException(
            status_code=403,
            detail="Solo los agentes pueden adjuntar evidencia en notas internas privadas",
        )

    safe_filename = file.filename or "evidencia.bin"
    safe_mime = file.content_type or "application/octet-stream"
    max_bytes = _validate_attachment_policy(db, safe_filename, safe_mime)

    storage = MediaStorageService(db)
    try:
        media = storage.store_stream(
            file.file,
            filename=safe_filename,
            mime_type=safe_mime,
            catalog_id=ticket.catalog_id,
            max_bytes_override=max_bytes,
        )
        att = TicketAttachment(
            ticket_id=ticket.id,
            comment_id=comment_id,
            is_internal=effective_internal,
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
                new_state={
                    "filename": media.filename,
                    "mime_type": media.mime_type,
                    "comment_id": str(comment_id) if comment_id else None,
                    "is_internal": effective_internal,
                },
            )
        )
        db.commit()
    except MediaTooLargeError as exc:
        db.rollback()
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    return {
        "id": str(att.id),
        "media_id": str(media.id),
        "comment_id": str(att.comment_id) if att.comment_id else None,
        "is_internal": bool(att.is_internal),
        "filename": media.filename,
        "mime_type": media.mime_type,
        "size_bytes": media.size_bytes,
        "download_url": f"/api/v1/media/{media.id}",
    }
