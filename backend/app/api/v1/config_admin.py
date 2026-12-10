import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.security import get_current_user, hash_password, require_permission
from app.db.models import (
    AdDomain,
    AssignmentRule,
    EmailChannel,
    EmailTemplate,
    EscalationRule,
    Role,
    ServiceCatalog,
    SlaPolicy,
    StatusTransition,
    SupportGroup,
    SupportGroupMember,
    TicketPriority,
    TicketStatus,
    User,
    UserCatalogRole,
)
from app.db.session import get_db
from app.services.assignment_service import simulate_assignment
from app.services.config_audit_service import ConfigAuditService
from app.services.email_service import EmailService
from app.services.rbac_service import ALL_PERMISSIONS, RbacService, TechnicianLimitReachedError
from app.services.setup_wizard_service import (
    apply_default_email_templates,
    apply_default_sla_policies,
    apply_default_support_groups,
    apply_itil_statuses,
    apply_itil_transitions,
)
from app.services.sla_policy_service import apply_default_escalation_rules

router = APIRouter()


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class StatusUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    color: str | None = None
    clock_behavior: Literal["running", "paused", "stopped", "excluded"] | None = None
    tracks_metric: Literal[
        "time_to_assign",
        "active_handling",
        "wait_user",
        "wait_vendor",
        "resolution_pending",
        "none",
    ] | None = None
    followup_trigger_minutes: int | None = Field(default=None, ge=1)
    auto_close_minutes: int | None = Field(default=None, ge=1)
    require_end_user_close: bool | None = None
    is_terminal: bool | None = None
    is_initial: bool | None = None
    is_reopen_status: bool | None = None
    description: str | None = None
    sort_order: int | None = None
    is_active: bool | None = None


class TransitionCreate(BaseModel):
    from_status_code: str = Field(min_length=2, max_length=64)
    to_status_code: str = Field(min_length=2, max_length=64)
    label: str = Field(min_length=2, max_length=120)
    allowed_role_codes: list[str] = Field(default_factory=list)
    required_fields: list[str] = Field(default_factory=list)
    is_active: bool = True
    sort_order: int = 0


class TransitionUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=2, max_length=120)
    allowed_role_codes: list[str] | None = None
    required_fields: list[str] | None = None
    is_active: bool | None = None
    sort_order: int | None = None


class PriorityUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    level: int | None = Field(default=None, ge=1, le=10)
    color: str | None = None
    response_target_minutes: int | None = Field(default=None, ge=1)
    resolution_target_minutes: int | None = Field(default=None, ge=1)


class SlaPolicyCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: str | None = None
    calendar_mode: Literal["business_hours", "24x7"] = "business_hours"
    is_default: bool = False
    apply_order: int = Field(default=100, ge=1, le=10000)
    match_conditions: dict[str, Any] = Field(default_factory=dict)
    targets_by_priority: dict[str, Any] = Field(default_factory=dict)
    warning_threshold_pct: int = Field(default=75, ge=10, le=99)
    escalation_config: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class SlaPolicyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = None
    calendar_mode: Literal["business_hours", "24x7"] | None = None
    is_default: bool | None = None
    apply_order: int | None = Field(default=None, ge=1, le=10000)
    match_conditions: dict[str, Any] | None = None
    targets_by_priority: dict[str, Any] | None = None
    warning_threshold_pct: int | None = Field(default=None, ge=10, le=99)
    escalation_config: dict[str, Any] | None = None
    is_active: bool | None = None


class SupportGroupCreate(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=2, max_length=150)
    description: str | None = None
    support_level: Literal["L1", "L2", "L3"] = "L1"
    supervisor_user_id: uuid.UUID | None = None
    assignment_mode: Literal["manual", "round_robin", "least_loaded"] = "manual"
    email: str | None = None
    ad_group_dn: str | None = None
    ad_group_name: str | None = None
    is_active: bool = True


class SupportGroupUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = None
    support_level: Literal["L1", "L2", "L3"] | None = None
    supervisor_user_id: uuid.UUID | None = None
    assignment_mode: Literal["manual", "round_robin", "least_loaded"] | None = None
    email: str | None = None
    ad_group_dn: str | None = None
    ad_group_name: str | None = None
    is_active: bool | None = None


class GroupMemberItem(BaseModel):
    user_id: uuid.UUID
    is_lead: bool = False


class GroupMembersReplace(BaseModel):
    members: list[GroupMemberItem] = Field(default_factory=list)


class LocalUserCreate(BaseModel):
    upn: str = Field(min_length=3, max_length=255)
    display_name: str = Field(min_length=2, max_length=200)
    email: str | None = None
    password: str = Field(min_length=8, max_length=128)
    department: str | None = None
    location: str | None = None
    ip_phone: str | None = None
    is_vip: bool = False
    role_id: uuid.UUID | None = None
    catalog_id: uuid.UUID | None = None
    group_ids: list[uuid.UUID] = Field(default_factory=list)


class LocalUserUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=200)
    email: str | None = None
    department: str | None = None
    location: str | None = None
    ip_phone: str | None = None
    is_vip: bool | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


class CustomRoleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = None
    is_technician_role: bool | None = None
    permissions: list[str] | None = None


class EmailChannelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    catalog_id: uuid.UUID | None = None
    smtp_host: str | None = None
    smtp_port: int | None = None
    smtp_use_tls: bool | None = None
    smtp_username: str | None = None
    smtp_password: str | None = None
    from_address: str | None = None
    inbound_protocol: Literal["none", "imap", "m365_graph"] | None = None
    imap_host: str | None = None
    imap_port: int | None = None
    imap_use_ssl: bool | None = None
    imap_username: str | None = None
    imap_password: str | None = None
    imap_folder: str | None = None
    oauth_tenant_id: str | None = None
    oauth_client_id: str | None = None
    oauth_client_secret: str | None = None
    oauth_mailbox: str | None = None
    is_active: bool | None = None


class EmailChannelTestRequest(BaseModel):
    channel_id: uuid.UUID | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_use_tls: bool = True
    smtp_username: str = ""
    smtp_password: str = ""
    from_address: str = "soporte@empresa.local"
    inbound_protocol: Literal["none", "imap", "m365_graph"] | None = None
    imap_host: str | None = None
    imap_port: int = 993
    imap_use_ssl: bool = True
    imap_username: str | None = None
    imap_password: str | None = None
    imap_folder: str = "INBOX"
    oauth_tenant_id: str | None = None
    oauth_client_id: str | None = None
    oauth_client_secret: str | None = None
    oauth_mailbox: str | None = None


class EmailTemplateCreate(BaseModel):
    catalog_id: uuid.UUID | None = None
    template_code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=2, max_length=150)
    event_trigger: str = ""
    subject_template: str = Field(min_length=2, max_length=255)
    body_template: str = Field(min_length=2)
    available_variables: list[str] = Field(default_factory=list)
    is_active: bool = True


class EmailTemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    event_trigger: str | None = None
    subject_template: str | None = Field(default=None, min_length=2, max_length=255)
    body_template: str | None = Field(default=None, min_length=2)
    available_variables: list[str] | None = None
    is_active: bool | None = None


class AdDomainUpdate(BaseModel):
    ldap_url: str | None = None
    use_ssl: bool | None = None
    base_dn: str | None = None
    bind_dn: str | None = None
    bind_password: str | None = None
    room_discovery_mode: Literal["resource_mailbox", "ou_objects", "user_attribute", "all"] | None = None
    room_ou_dn: str | None = None
    room_attribute: str | None = None
    extra_attributes: list[str] | None = None
    is_active: bool | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _serialize_status(r: TicketStatus) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "code": r.code,
        "name": r.name,
        "color": r.color,
        "clock_behavior": r.clock_behavior,
        "tracks_metric": r.tracks_metric,
        "followup_trigger_minutes": r.followup_trigger_minutes,
        "auto_close_minutes": r.auto_close_minutes,
        "require_end_user_close": r.require_end_user_close,
        "is_terminal": r.is_terminal,
        "is_initial": r.is_initial,
        "is_reopen_status": r.is_reopen_status,
        "description": r.description,
        "sort_order": r.sort_order,
        "is_active": r.is_active,
    }


def _serialize_transition(t: StatusTransition) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "catalog_id": str(t.catalog_id),
        "from_status_code": t.from_status_code,
        "to_status_code": t.to_status_code,
        "label": t.label,
        "allowed_role_codes": t.allowed_role_codes or [],
        "required_fields": t.required_fields or [],
        "is_active": t.is_active,
        "sort_order": t.sort_order,
    }


def _serialize_sla_policy(p: SlaPolicy) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "catalog_id": str(p.catalog_id),
        "name": p.name,
        "description": p.description,
        "calendar_mode": p.calendar_mode,
        "is_default": p.is_default,
        "apply_order": p.apply_order,
        "match_conditions": p.match_conditions or {},
        "targets_by_priority": p.targets_by_priority or {},
        "warning_threshold_pct": p.warning_threshold_pct,
        "escalation_config": p.escalation_config or {},
        "is_active": p.is_active,
    }


def _serialize_template(t: EmailTemplate) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "catalog_id": str(t.catalog_id) if t.catalog_id else None,
        "template_code": t.template_code,
        "name": t.name or t.template_code,
        "event_trigger": t.event_trigger,
        "subject_template": t.subject_template,
        "body_template": t.body_template,
        "available_variables": t.available_variables or [],
        "is_active": t.is_active,
    }


# ---------------------------------------------------------------------------
# Statuses & Transitions (Lifecycle Graph)
# ---------------------------------------------------------------------------


@router.post("/catalogs/{catalog_id}/statuses/apply-itil")
def apply_itil_lifecycle_statuses(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> list[dict[str, Any]]:
    cat = db.scalar(select(ServiceCatalog).where(ServiceCatalog.id == catalog_id))
    if cat is None:
        raise HTTPException(status_code=404, detail="Catálogo no encontrado")
    rows = apply_itil_statuses(db, catalog_id)
    ConfigAuditService(db).record(
        section="lifecycle",
        entity_type="ticket_status",
        catalog_id=catalog_id,
        action="apply_defaults",
        actor=current_user,
        after_value={"codes": [r.code for r in rows]},
        summary="Catálogo de estados ITIL completo aplicado",
    )
    db.commit()
    return [_serialize_status(r) for r in rows]


@router.patch("/catalogs/{catalog_id}/statuses/{status_id}")
def update_status(
    catalog_id: uuid.UUID,
    status_id: uuid.UUID,
    payload: StatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    st = db.scalar(
        select(TicketStatus).where(
            TicketStatus.catalog_id == catalog_id, TicketStatus.id == status_id
        )
    )
    if st is None:
        raise HTTPException(status_code=404, detail="Estado no encontrado")
    before = _serialize_status(st)
    updates = payload.model_dump(exclude_unset=True)
    next_is_initial = updates.get("is_initial", st.is_initial)
    next_is_reopen = updates.get("is_reopen_status", st.is_reopen_status)
    next_is_terminal = updates.get("is_terminal", st.is_terminal)
    if next_is_initial and (next_is_reopen or next_is_terminal or st.code == "reabierto"):
        raise HTTPException(
            status_code=422,
            detail="Un estado de reapertura o terminal no puede configurarse como estado inicial de tickets nuevos.",
        )
    if updates.get("is_initial") is True:
        for other in db.scalars(
            select(TicketStatus).where(TicketStatus.catalog_id == catalog_id)
        ):
            other.is_initial = False
    if updates.get("is_reopen_status") is True:
        for other in db.scalars(
            select(TicketStatus).where(TicketStatus.catalog_id == catalog_id)
        ):
            other.is_reopen_status = False
    for k, v in updates.items():
        setattr(st, k, v)
    after = _serialize_status(st)
    ConfigAuditService(db).record(
        section="lifecycle",
        entity_type="ticket_status",
        entity_id=st.id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Estado '{st.name}' ({st.code}) actualizado",
    )
    db.commit()
    return after


@router.delete("/catalogs/{catalog_id}/statuses/{status_id}")
def delete_status(
    catalog_id: uuid.UUID,
    status_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    st = db.scalar(
        select(TicketStatus).where(
            TicketStatus.catalog_id == catalog_id, TicketStatus.id == status_id
        )
    )
    if st is None:
        raise HTTPException(status_code=404, detail="Estado no encontrado")
    before = _serialize_status(st)
    db.execute(
        delete(StatusTransition).where(
            StatusTransition.catalog_id == catalog_id,
            (StatusTransition.from_status_code == st.code)
            | (StatusTransition.to_status_code == st.code),
        )
    )
    db.delete(st)
    ConfigAuditService(db).record(
        section="lifecycle",
        entity_type="ticket_status",
        entity_id=status_id,
        catalog_id=catalog_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Estado '{st.name}' ({st.code}) eliminado",
    )
    db.commit()
    return {"deleted": True, "id": str(status_id)}


@router.get("/catalogs/{catalog_id}/transitions")
def list_transitions(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(StatusTransition)
            .where(StatusTransition.catalog_id == catalog_id)
            .order_by(StatusTransition.sort_order.asc(), StatusTransition.from_status_code.asc())
        )
    )
    return [_serialize_transition(t) for t in rows]


@router.post("/catalogs/{catalog_id}/transitions/apply-itil-defaults")
def apply_default_transitions(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> list[dict[str, Any]]:
    cat = db.scalar(select(ServiceCatalog).where(ServiceCatalog.id == catalog_id))
    if cat is None:
        raise HTTPException(status_code=404, detail="Catálogo no encontrado")
    rows = apply_itil_transitions(db, catalog_id)
    ConfigAuditService(db).record(
        section="lifecycle",
        entity_type="status_transition",
        catalog_id=catalog_id,
        action="apply_defaults",
        actor=current_user,
        after_value={"count": len(rows)},
        summary=f"Grafo de {len(rows)} transiciones ITIL por defecto aplicado",
    )
    db.commit()
    return [_serialize_transition(t) for t in rows]


@router.post("/catalogs/{catalog_id}/transitions", status_code=status.HTTP_201_CREATED)
def create_transition(
    catalog_id: uuid.UUID,
    payload: TransitionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    if payload.from_status_code == payload.to_status_code:
        raise HTTPException(status_code=422, detail="El estado origen y destino deben ser distintos")
    existing = db.scalar(
        select(StatusTransition).where(
            StatusTransition.catalog_id == catalog_id,
            StatusTransition.from_status_code == payload.from_status_code,
            StatusTransition.to_status_code == payload.to_status_code,
        )
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="Ya existe una transición entre esos estados")
    tr = StatusTransition(catalog_id=catalog_id, **payload.model_dump())
    db.add(tr)
    db.flush()
    after = _serialize_transition(tr)
    ConfigAuditService(db).record(
        section="lifecycle",
        entity_type="status_transition",
        entity_id=tr.id,
        catalog_id=catalog_id,
        action="create",
        actor=current_user,
        after_value=after,
        summary=f"Transición '{tr.from_status_code} → {tr.to_status_code}' creada",
    )
    db.commit()
    return after


@router.patch("/catalogs/{catalog_id}/transitions/{transition_id}")
def update_transition(
    catalog_id: uuid.UUID,
    transition_id: uuid.UUID,
    payload: TransitionUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    tr = db.scalar(
        select(StatusTransition).where(
            StatusTransition.catalog_id == catalog_id, StatusTransition.id == transition_id
        )
    )
    if tr is None:
        raise HTTPException(status_code=404, detail="Transición no encontrada")
    before = _serialize_transition(tr)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(tr, k, v)
    after = _serialize_transition(tr)
    ConfigAuditService(db).record(
        section="lifecycle",
        entity_type="status_transition",
        entity_id=tr.id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Transición '{tr.from_status_code} → {tr.to_status_code}' actualizada",
    )
    db.commit()
    return after


@router.delete("/catalogs/{catalog_id}/transitions/{transition_id}")
def delete_transition(
    catalog_id: uuid.UUID,
    transition_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    tr = db.scalar(
        select(StatusTransition).where(
            StatusTransition.catalog_id == catalog_id, StatusTransition.id == transition_id
        )
    )
    if tr is None:
        raise HTTPException(status_code=404, detail="Transición no encontrada")
    before = _serialize_transition(tr)
    db.delete(tr)
    ConfigAuditService(db).record(
        section="lifecycle",
        entity_type="status_transition",
        entity_id=transition_id,
        catalog_id=catalog_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Transición '{tr.from_status_code} → {tr.to_status_code}' eliminada",
    )
    db.commit()
    return {"deleted": True, "id": str(transition_id)}


# ---------------------------------------------------------------------------
# Priorities & Triage Rules
# ---------------------------------------------------------------------------


@router.patch("/catalogs/{catalog_id}/priorities/{priority_id}")
def update_priority(
    catalog_id: uuid.UUID,
    priority_id: uuid.UUID,
    payload: PriorityUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    pr = db.scalar(
        select(TicketPriority).where(
            TicketPriority.catalog_id == catalog_id, TicketPriority.id == priority_id
        )
    )
    if pr is None:
        raise HTTPException(status_code=404, detail="Prioridad no encontrada")
    before = {
        "name": pr.name,
        "level": pr.level,
        "color": pr.color,
        "response_target_minutes": pr.response_target_minutes,
        "resolution_target_minutes": pr.resolution_target_minutes,
    }
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(pr, k, v)
    after = {
        "id": str(pr.id),
        "code": pr.code,
        "name": pr.name,
        "level": pr.level,
        "color": pr.color,
        "response_target_minutes": pr.response_target_minutes,
        "resolution_target_minutes": pr.resolution_target_minutes,
    }
    ConfigAuditService(db).record(
        section="priority_matrix",
        entity_type="ticket_priority",
        entity_id=pr.id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Prioridad '{pr.name}' actualizada",
    )
    db.commit()
    return after


@router.delete("/catalogs/{catalog_id}/priorities/{priority_id}")
def delete_priority(
    catalog_id: uuid.UUID,
    priority_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    pr = db.scalar(
        select(TicketPriority).where(
            TicketPriority.catalog_id == catalog_id, TicketPriority.id == priority_id
        )
    )
    if pr is None:
        raise HTTPException(status_code=404, detail="Prioridad no encontrada")
    before = {"code": pr.code, "name": pr.name}
    db.delete(pr)
    ConfigAuditService(db).record(
        section="priority_matrix",
        entity_type="ticket_priority",
        entity_id=priority_id,
        catalog_id=catalog_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Prioridad '{pr.name}' eliminada",
    )
    db.commit()
    return {"deleted": True, "id": str(priority_id)}


@router.get("/catalogs/{catalog_id}/triage-rules")
def get_triage_rules(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    cat = db.scalar(select(ServiceCatalog).where(ServiceCatalog.id == catalog_id))
    if cat is None:
        raise HTTPException(status_code=404, detail="Catálogo no encontrado")
    return {
        "catalog_id": str(cat.id),
        "required_on_triage": (cat.config or {}).get("required_on_triage", []),
    }


# ---------------------------------------------------------------------------
# SLA Policies
# ---------------------------------------------------------------------------


@router.get("/catalogs/{catalog_id}/sla-policies")
def list_sla_policies(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(SlaPolicy)
            .where(SlaPolicy.catalog_id == catalog_id)
            .order_by(SlaPolicy.apply_order.asc(), SlaPolicy.name.asc())
        )
    )
    return [_serialize_sla_policy(p) for p in rows]


@router.post("/catalogs/{catalog_id}/sla-policies/apply-defaults")
def seed_default_sla_policies(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> list[dict[str, Any]]:
    cat = db.scalar(select(ServiceCatalog).where(ServiceCatalog.id == catalog_id))
    if cat is None:
        raise HTTPException(status_code=404, detail="Catálogo no encontrado")
    rows = apply_default_sla_policies(db, catalog_id)
    ConfigAuditService(db).record(
        section="sla_policies",
        entity_type="sla_policy",
        catalog_id=catalog_id,
        action="apply_defaults",
        actor=current_user,
        after_value={"names": [r.name for r in rows]},
        summary="Políticas SLA iniciales aplicadas",
    )
    db.commit()
    return [_serialize_sla_policy(p) for p in rows]


@router.post("/catalogs/{catalog_id}/sla-policies", status_code=status.HTTP_201_CREATED)
def create_sla_policy(
    catalog_id: uuid.UUID,
    payload: SlaPolicyCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    if payload.is_default:
        for other in db.scalars(select(SlaPolicy).where(SlaPolicy.catalog_id == catalog_id)):
            other.is_default = False
    pol = SlaPolicy(catalog_id=catalog_id, **payload.model_dump())
    db.add(pol)
    db.flush()
    after = _serialize_sla_policy(pol)
    ConfigAuditService(db).record(
        section="sla_policies",
        entity_type="sla_policy",
        entity_id=pol.id,
        catalog_id=catalog_id,
        action="create",
        actor=current_user,
        after_value=after,
        summary=f"Política SLA '{pol.name}' creada ({pol.calendar_mode})",
    )
    db.commit()
    return after


@router.patch("/catalogs/{catalog_id}/sla-policies/{policy_id}")
def update_sla_policy(
    catalog_id: uuid.UUID,
    policy_id: uuid.UUID,
    payload: SlaPolicyUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    pol = db.scalar(
        select(SlaPolicy).where(SlaPolicy.catalog_id == catalog_id, SlaPolicy.id == policy_id)
    )
    if pol is None:
        raise HTTPException(status_code=404, detail="Política SLA no encontrada")
    before = _serialize_sla_policy(pol)
    updates = payload.model_dump(exclude_unset=True)
    if updates.get("is_default") is True:
        for other in db.scalars(select(SlaPolicy).where(SlaPolicy.catalog_id == catalog_id)):
            other.is_default = False
    for k, v in updates.items():
        setattr(pol, k, v)
    after = _serialize_sla_policy(pol)
    ConfigAuditService(db).record(
        section="sla_policies",
        entity_type="sla_policy",
        entity_id=pol.id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Política SLA '{pol.name}' actualizada",
    )
    db.commit()
    return after


@router.delete("/catalogs/{catalog_id}/sla-policies/{policy_id}")
def delete_sla_policy(
    catalog_id: uuid.UUID,
    policy_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    pol = db.scalar(
        select(SlaPolicy).where(SlaPolicy.catalog_id == catalog_id, SlaPolicy.id == policy_id)
    )
    if pol is None:
        raise HTTPException(status_code=404, detail="Política SLA no encontrada")
    before = _serialize_sla_policy(pol)
    db.delete(pol)
    ConfigAuditService(db).record(
        section="sla_policies",
        entity_type="sla_policy",
        entity_id=policy_id,
        catalog_id=catalog_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Política SLA '{pol.name}' eliminada",
    )
    db.commit()
    return {"deleted": True, "id": str(policy_id)}


# ---------------------------------------------------------------------------
# Support Groups & Members
# ---------------------------------------------------------------------------


def _serialize_groups(db: Session, groups: list[SupportGroup]) -> list[dict[str, Any]]:
    group_ids = [g.id for g in groups]
    members_map: dict[uuid.UUID, list[dict[str, Any]]] = {gid: [] for gid in group_ids}
    if group_ids:
        rows = db.execute(
            select(SupportGroupMember, User)
            .join(User, User.id == SupportGroupMember.user_id)
            .where(SupportGroupMember.group_id.in_(group_ids))
            .order_by(User.display_name.asc())
        ).all()
        for mem, usr in rows:
            members_map[mem.group_id].append(
                {
                    "user_id": str(usr.id),
                    "upn": usr.upn,
                    "display_name": usr.display_name,
                    "email": usr.email,
                    "is_lead": mem.is_lead,
                }
            )
    users_by_id = {
        u.id: u
        for u in db.scalars(
            select(User).where(User.id.in_([g.supervisor_user_id for g in groups if g.supervisor_user_id]))
        )
    } if any(g.supervisor_user_id for g in groups) else {}
    return [
        {
            "id": str(g.id),
            "catalog_id": str(g.catalog_id),
            "code": g.code,
            "name": g.name,
            "description": g.description,
            "support_level": g.support_level,
            "supervisor_user_id": str(g.supervisor_user_id) if g.supervisor_user_id else None,
            "supervisor_name": users_by_id[g.supervisor_user_id].display_name
            if g.supervisor_user_id and g.supervisor_user_id in users_by_id
            else None,
            "assignment_mode": g.assignment_mode,
            "email": g.email,
            "ad_group_dn": g.ad_group_dn,
            "ad_group_name": g.ad_group_name,
            "is_active": g.is_active,
            "members": members_map.get(g.id, []),
        }
        for g in groups
    ]


@router.get("/catalogs/{catalog_id}/groups")
def list_support_groups(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    groups = list(
        db.scalars(
            select(SupportGroup)
            .where(SupportGroup.catalog_id == catalog_id)
            .order_by(SupportGroup.support_level.asc(), SupportGroup.name.asc())
        )
    )
    return _serialize_groups(db, groups)


@router.post("/catalogs/{catalog_id}/groups/apply-defaults")
def seed_default_groups(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> list[dict[str, Any]]:
    cat = db.scalar(select(ServiceCatalog).where(ServiceCatalog.id == catalog_id))
    if cat is None:
        raise HTTPException(status_code=404, detail="Catálogo no encontrado")
    groups = apply_default_support_groups(db, catalog_id)
    ConfigAuditService(db).record(
        section="groups_agents",
        entity_type="support_group",
        catalog_id=catalog_id,
        action="apply_defaults",
        actor=current_user,
        after_value={"groups": [g.code for g in groups]},
        summary="Grupos de soporte predeterminados aplicados",
    )
    db.commit()
    return _serialize_groups(db, groups)


@router.post("/catalogs/{catalog_id}/groups", status_code=status.HTTP_201_CREATED)
def create_support_group(
    catalog_id: uuid.UUID,
    payload: SupportGroupCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    existing = db.scalar(
        select(SupportGroup).where(
            SupportGroup.catalog_id == catalog_id, SupportGroup.code == payload.code
        )
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="Ya existe un grupo con ese código")
    grp = SupportGroup(catalog_id=catalog_id, **payload.model_dump())
    db.add(grp)
    db.flush()
    res = _serialize_groups(db, [grp])[0]
    ConfigAuditService(db).record(
        section="groups_agents",
        entity_type="support_group",
        entity_id=grp.id,
        catalog_id=catalog_id,
        action="create",
        actor=current_user,
        after_value=res,
        summary=f"Grupo de soporte '{grp.name}' ({grp.support_level}) creado",
    )
    db.commit()
    return res


@router.patch("/catalogs/{catalog_id}/groups/{group_id}")
def update_support_group(
    catalog_id: uuid.UUID,
    group_id: uuid.UUID,
    payload: SupportGroupUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    grp = db.scalar(
        select(SupportGroup).where(SupportGroup.catalog_id == catalog_id, SupportGroup.id == group_id)
    )
    if grp is None:
        raise HTTPException(status_code=404, detail="Grupo no encontrado")
    before = _serialize_groups(db, [grp])[0]
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(grp, k, v)
    after = _serialize_groups(db, [grp])[0]
    ConfigAuditService(db).record(
        section="groups_agents",
        entity_type="support_group",
        entity_id=grp.id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Grupo de soporte '{grp.name}' actualizado",
    )
    db.commit()
    return after


@router.delete("/catalogs/{catalog_id}/groups/{group_id}")
def delete_support_group(
    catalog_id: uuid.UUID,
    group_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    grp = db.scalar(
        select(SupportGroup).where(SupportGroup.catalog_id == catalog_id, SupportGroup.id == group_id)
    )
    if grp is None:
        raise HTTPException(status_code=404, detail="Grupo no encontrado")
    before = _serialize_groups(db, [grp])[0]
    db.delete(grp)
    ConfigAuditService(db).record(
        section="groups_agents",
        entity_type="support_group",
        entity_id=group_id,
        catalog_id=catalog_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Grupo de soporte '{grp.name}' eliminado",
    )
    db.commit()
    return {"deleted": True, "id": str(group_id)}


@router.put("/groups/{group_id}/members")
def replace_group_members(
    group_id: uuid.UUID,
    payload: GroupMembersReplace,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    grp = db.scalar(select(SupportGroup).where(SupportGroup.id == group_id))
    if grp is None:
        raise HTTPException(status_code=404, detail="Grupo no encontrado")
    before_members = [
        str(uid)
        for uid in db.scalars(
            select(SupportGroupMember.user_id).where(SupportGroupMember.group_id == group_id)
        )
    ]
    db.execute(delete(SupportGroupMember).where(SupportGroupMember.group_id == group_id))
    seen: set[uuid.UUID] = set()
    for item in payload.members:
        if item.user_id not in seen:
            seen.add(item.user_id)
            db.add(
                SupportGroupMember(
                    group_id=group_id, user_id=item.user_id, is_lead=item.is_lead
                )
            )
    db.flush()
    res = _serialize_groups(db, [grp])[0]
    ConfigAuditService(db).record(
        section="groups_agents",
        entity_type="support_group_members",
        entity_id=group_id,
        catalog_id=grp.catalog_id,
        action="update",
        actor=current_user,
        before_value={"member_ids": before_members},
        after_value={"member_ids": [m["user_id"] for m in res["members"]]},
        summary=f"Miembros del grupo '{grp.name}' actualizados ({len(res['members'])} agentes)",
    )
    db.commit()
    return res


@router.post("/catalogs/{catalog_id}/groups/{group_id}/sync-ad-members")
def sync_support_group_from_ad(
    catalog_id: uuid.UUID,
    group_id: uuid.UUID,
    ad_domain_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    """Read-only LDAP sync of members from the AD Security Group linked to this SupportGroup."""
    from app.db.models import AdDomain
    from app.services.ldap_service import LdapService

    grp = db.scalar(
        select(SupportGroup).where(
            SupportGroup.catalog_id == catalog_id, SupportGroup.id == group_id
        )
    )
    if grp is None:
        raise HTTPException(status_code=404, detail="Grupo de soporte no encontrado")
    if not grp.ad_group_dn:
        raise HTTPException(
            status_code=422,
            detail="Vincula primero un Grupo de Seguridad de AD a esta cola antes de sincronizar.",
        )

    domain = (
        db.scalar(select(AdDomain).where(AdDomain.id == ad_domain_id))
        if ad_domain_id is not None
        else db.scalar(select(AdDomain).where(AdDomain.is_active.is_(True)))
    )
    if domain is None:
        raise HTTPException(
            status_code=404,
            detail="No hay ningún dominio Active Directory activo configurado.",
        )

    svc = LdapService(db)
    try:
        result = svc.sync_support_group_members(domain, grp)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error LDAP al sincronizar cola: {exc}") from exc

    ConfigAuditService(db).record(
        section="groups_agents",
        entity_type="support_group_ad_sync",
        entity_id=grp.id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        after_value={
            "ad_group_dn": grp.ad_group_dn,
            "ad_group_name": grp.ad_group_name,
            "synced_count": result["synced_count"],
        },
        summary=f"Cola '{grp.name}' sincronizada desde grupo AD '{grp.ad_group_name or grp.ad_group_dn}' ({result['synced_count']} agentes)",
    )
    db.commit()
    return result


# ---------------------------------------------------------------------------
# Users / Agents & Roles CRUD
# ---------------------------------------------------------------------------


@router.get("/rbac/users/detailed")
def list_users_detailed(
    catalog_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    users = list(db.scalars(select(User).order_by(User.display_name.asc())))
    role_rows = db.execute(
        select(UserCatalogRole, Role).join(Role, Role.id == UserCatalogRole.role_id)
    ).all()
    roles_by_user: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for ucr, role in role_rows:
        if catalog_id is not None and ucr.catalog_id not in (None, catalog_id):
            continue
        roles_by_user.setdefault(ucr.user_id, []).append(
            {
                "assignment_id": str(ucr.id),
                "role_id": str(role.id),
                "role_code": role.code,
                "role_name": role.name,
                "catalog_id": str(ucr.catalog_id) if ucr.catalog_id else None,
            }
        )

    mem_rows = db.execute(
        select(SupportGroupMember, SupportGroup).join(
            SupportGroup, SupportGroup.id == SupportGroupMember.group_id
        )
    ).all()
    groups_by_user: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for mem, grp in mem_rows:
        if catalog_id is not None and grp.catalog_id != catalog_id:
            continue
        groups_by_user.setdefault(mem.user_id, []).append(
            {"group_id": str(grp.id), "group_name": grp.name, "is_lead": mem.is_lead}
        )

    return [
        {
            "id": str(u.id),
            "upn": u.upn,
            "display_name": u.display_name,
            "email": u.email,
            "department": u.department,
            "location": u.location,
            "ip_phone": u.ip_phone,
            "auth_source": u.auth_source,
            "is_vip": u.is_vip,
            "is_active": u.is_active,
            "roles": roles_by_user.get(u.id, []),
            "groups": groups_by_user.get(u.id, []),
        }
        for u in users
    ]


@router.post("/rbac/users", status_code=status.HTTP_201_CREATED)
def create_local_user(
    payload: LocalUserCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("rbac.manage")),
) -> dict[str, Any]:
    upn = payload.upn.strip().lower()
    existing = db.scalar(select(User).where(User.upn == upn))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Ya existe un usuario con ese UPN/correo")
    user = User(
        username=upn.split("@")[0],
        upn=upn,
        email=(payload.email or upn).strip().lower(),
        display_name=payload.display_name.strip(),
        department=payload.department,
        location=payload.location,
        ip_phone=payload.ip_phone,
        is_vip=payload.is_vip,
        auth_source="local",
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    db.add(user)
    db.flush()

    if payload.role_id is not None:
        try:
            RbacService(db).assign_user_role(
                user_id=user.id,
                role_id=payload.role_id,
                catalog_id=payload.catalog_id,
                assigned_via="manual",
            )
        except LookupError as exc:
            db.rollback()
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except TechnicianLimitReachedError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    for gid in payload.group_ids:
        grp = db.scalar(select(SupportGroup).where(SupportGroup.id == gid))
        if grp is not None:
            db.add(SupportGroupMember(group_id=grp.id, user_id=user.id, is_lead=False))

    ConfigAuditService(db).record(
        section="groups_agents",
        entity_type="user",
        entity_id=user.id,
        catalog_id=payload.catalog_id,
        action="create",
        actor=current_user,
        after_value={"upn": user.upn, "display_name": user.display_name, "department": user.department},
        summary=f"Agente/usuario '{user.display_name}' ({user.upn}) creado",
    )
    db.commit()
    return {
        "id": str(user.id),
        "upn": user.upn,
        "display_name": user.display_name,
        "email": user.email,
        "department": user.department,
        "is_active": user.is_active,
    }


@router.patch("/rbac/users/{user_id}")
def update_local_user(
    user_id: uuid.UUID,
    payload: LocalUserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("rbac.manage")),
) -> dict[str, Any]:
    user = db.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    before = {
        "display_name": user.display_name,
        "email": user.email,
        "department": user.department,
        "location": user.location,
        "is_vip": user.is_vip,
        "is_active": user.is_active,
    }
    updates = payload.model_dump(exclude_unset=True)
    new_pwd = updates.pop("password", None)
    for k, v in updates.items():
        setattr(user, k, v)
    if new_pwd:
        user.password_hash = hash_password(new_pwd)
    after = {
        "display_name": user.display_name,
        "email": user.email,
        "department": user.department,
        "location": user.location,
        "is_vip": user.is_vip,
        "is_active": user.is_active,
    }
    ConfigAuditService(db).record(
        section="groups_agents",
        entity_type="user",
        entity_id=user.id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Usuario '{user.display_name}' actualizado",
    )
    db.commit()
    return {"id": str(user.id), "upn": user.upn, **after}


@router.delete("/rbac/assignments/{assignment_id}")
def delete_role_assignment(
    assignment_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("rbac.manage")),
) -> dict[str, Any]:
    ucr = db.scalar(select(UserCatalogRole).where(UserCatalogRole.id == assignment_id))
    if ucr is None:
        raise HTTPException(status_code=404, detail="Asignación no encontrada")
    before = {
        "user_id": str(ucr.user_id),
        "role_id": str(ucr.role_id),
        "catalog_id": str(ucr.catalog_id) if ucr.catalog_id else None,
    }
    db.delete(ucr)
    ConfigAuditService(db).record(
        section="roles",
        entity_type="user_catalog_role",
        entity_id=assignment_id,
        catalog_id=ucr.catalog_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary="Asignación de rol removida",
    )
    db.commit()
    return {"deleted": True, "id": str(assignment_id)}


@router.patch("/rbac/roles/{role_id}")
def update_custom_role(
    role_id: uuid.UUID,
    payload: CustomRoleUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("rbac.manage")),
) -> dict[str, Any]:
    role = db.scalar(select(Role).where(Role.id == role_id))
    if role is None:
        raise HTTPException(status_code=404, detail="Rol no encontrado")
    if role.is_system:
        raise HTTPException(status_code=422, detail="Los roles del sistema no pueden modificarse")
    before = {
        "name": role.name,
        "description": role.description,
        "is_technician_role": role.is_technician_role,
        "permissions": role.permissions,
    }
    updates = payload.model_dump(exclude_unset=True)
    if "permissions" in updates and updates["permissions"] is not None:
        valid_keys = {p["key"] for p in ALL_PERMISSIONS}
        invalid = [p for p in updates["permissions"] if p not in valid_keys]
        if invalid:
            raise HTTPException(status_code=422, detail=f"Permisos inválidos: {invalid}")
        updates["permissions"] = sorted(set(updates["permissions"]))
    for k, v in updates.items():
        setattr(role, k, v)
    after = {
        "id": str(role.id),
        "code": role.code,
        "name": role.name,
        "description": role.description,
        "is_system": role.is_system,
        "is_technician_role": role.is_technician_role,
        "permissions": role.permissions,
    }
    ConfigAuditService(db).record(
        section="roles",
        entity_type="role",
        entity_id=role.id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Rol personalizado '{role.name}' actualizado",
    )
    db.commit()
    return after


@router.delete("/rbac/roles/{role_id}")
def delete_custom_role(
    role_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("rbac.manage")),
) -> dict[str, Any]:
    role = db.scalar(select(Role).where(Role.id == role_id))
    if role is None:
        raise HTTPException(status_code=404, detail="Rol no encontrado")
    if role.is_system:
        raise HTTPException(status_code=422, detail="Los roles del sistema no pueden eliminarse")
    before = {"code": role.code, "name": role.name}
    db.delete(role)
    ConfigAuditService(db).record(
        section="roles",
        entity_type="role",
        entity_id=role_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Rol personalizado '{role.name}' eliminado",
    )
    db.commit()
    return {"deleted": True, "id": str(role_id)}


# ---------------------------------------------------------------------------
# Email Channels (CRUD + Connection Test) & Templates
# ---------------------------------------------------------------------------


@router.get("/email/channels/detailed")
def list_email_channels_detailed(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.admin")),
) -> list[dict[str, Any]]:
    rows = list(db.scalars(select(EmailChannel).order_by(EmailChannel.created_at.desc())))
    return [
        {
            "id": str(c.id),
            "catalog_id": str(c.catalog_id) if c.catalog_id else None,
            "name": c.name,
            "smtp_host": c.smtp_host,
            "smtp_port": c.smtp_port,
            "smtp_use_tls": c.smtp_use_tls,
            "smtp_username": c.smtp_username,
            "has_smtp_password": bool(c.smtp_password),
            "from_address": c.from_address,
            "inbound_protocol": c.inbound_protocol,
            "imap_host": c.imap_host,
            "imap_port": c.imap_port,
            "imap_use_ssl": c.imap_use_ssl,
            "imap_username": c.imap_username,
            "has_imap_password": bool(c.imap_password),
            "imap_folder": c.imap_folder,
            "oauth_tenant_id": c.oauth_tenant_id,
            "oauth_client_id": c.oauth_client_id,
            "has_oauth_client_secret": bool(c.oauth_client_secret),
            "oauth_mailbox": c.oauth_mailbox,
            "is_active": c.is_active,
            "last_polled_at": c.last_polled_at.isoformat() if c.last_polled_at else None,
        }
        for c in rows
    ]


@router.patch("/email/channels/{channel_id}")
def update_email_channel(
    channel_id: uuid.UUID,
    payload: EmailChannelUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system.admin")),
) -> dict[str, Any]:
    ch = db.scalar(select(EmailChannel).where(EmailChannel.id == channel_id))
    if ch is None:
        raise HTTPException(status_code=404, detail="Canal de correo no encontrado")
    before = {
        "name": ch.name,
        "smtp_host": ch.smtp_host,
        "smtp_port": ch.smtp_port,
        "from_address": ch.from_address,
        "inbound_protocol": ch.inbound_protocol,
        "imap_host": ch.imap_host,
        "oauth_tenant_id": ch.oauth_tenant_id,
        "oauth_client_id": ch.oauth_client_id,
        "oauth_mailbox": ch.oauth_mailbox,
        "is_active": ch.is_active,
    }
    updates = payload.model_dump(exclude_unset=True)
    # Keep existing passwords/secrets when blank string is sent on edit
    if updates.get("smtp_password") == "":
        updates.pop("smtp_password", None)
    if updates.get("imap_password") == "":
        updates.pop("imap_password", None)
    if updates.get("oauth_client_secret") == "":
        updates.pop("oauth_client_secret", None)
    for k, v in updates.items():
        setattr(ch, k, v)
    after = {
        "name": ch.name,
        "smtp_host": ch.smtp_host,
        "smtp_port": ch.smtp_port,
        "from_address": ch.from_address,
        "inbound_protocol": ch.inbound_protocol,
        "imap_host": ch.imap_host,
        "oauth_tenant_id": ch.oauth_tenant_id,
        "oauth_client_id": ch.oauth_client_id,
        "oauth_mailbox": ch.oauth_mailbox,
        "is_active": ch.is_active,
    }
    ConfigAuditService(db).record(
        section="email",
        entity_type="email_channel",
        entity_id=ch.id,
        catalog_id=ch.catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Canal de correo '{ch.name}' actualizado",
    )
    db.commit()
    return {"id": str(ch.id), **after}


@router.delete("/email/channels/{channel_id}")
def delete_email_channel(
    channel_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system.admin")),
) -> dict[str, Any]:
    ch = db.scalar(select(EmailChannel).where(EmailChannel.id == channel_id))
    if ch is None:
        raise HTTPException(status_code=404, detail="Canal de correo no encontrado")
    before = {"name": ch.name, "smtp_host": ch.smtp_host, "from_address": ch.from_address}
    db.delete(ch)
    ConfigAuditService(db).record(
        section="email",
        entity_type="email_channel",
        entity_id=channel_id,
        catalog_id=ch.catalog_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Canal de correo '{ch.name}' eliminado",
    )
    db.commit()
    return {"deleted": True, "id": str(channel_id)}


@router.post("/email/channels/test")
def test_email_channel_connection(
    payload: EmailChannelTestRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.admin")),
) -> dict[str, Any]:
    stored: EmailChannel | None = None
    if payload.channel_id is not None:
        stored = db.scalar(select(EmailChannel).where(EmailChannel.id == payload.channel_id))
        if stored is None:
            raise HTTPException(status_code=404, detail="Canal de correo no encontrado")

    if stored is not None and not payload.smtp_host:
        ch = stored
    else:
        smtp_host = payload.smtp_host or (stored.smtp_host if stored else None)
        if not smtp_host:
            raise HTTPException(
                status_code=422, detail="Debe especificar smtp_host para probar la conexión"
            )
        inferred_protocol = payload.inbound_protocol
        if inferred_protocol is None:
            if payload.oauth_tenant_id and payload.oauth_client_id:
                inferred_protocol = "m365_graph"
            elif payload.imap_host:
                inferred_protocol = "imap"
            elif stored is not None:
                inferred_protocol = stored.inbound_protocol
            else:
                inferred_protocol = "none"

        ch = EmailChannel(
            name="Prueba",
            smtp_host=smtp_host,
            smtp_port=payload.smtp_port,
            smtp_use_tls=payload.smtp_use_tls,
            smtp_username=payload.smtp_username,
            smtp_password=payload.smtp_password
            or (stored.smtp_password if stored else ""),
            from_address=payload.from_address,
            inbound_protocol=inferred_protocol,
            imap_host=payload.imap_host,
            imap_port=payload.imap_port,
            imap_use_ssl=payload.imap_use_ssl,
            imap_username=payload.imap_username,
            imap_password=payload.imap_password
            or (stored.imap_password if stored else None),
            imap_folder=payload.imap_folder,
            oauth_tenant_id=payload.oauth_tenant_id
            if payload.oauth_tenant_id is not None
            else (stored.oauth_tenant_id if stored else None),
            oauth_client_id=payload.oauth_client_id
            if payload.oauth_client_id is not None
            else (stored.oauth_client_id if stored else None),
            oauth_client_secret=payload.oauth_client_secret
            or (stored.oauth_client_secret if stored else None),
            oauth_mailbox=payload.oauth_mailbox
            if payload.oauth_mailbox is not None
            else (stored.oauth_mailbox if stored else None),
        )
    return EmailService(db).test_connection(ch)


@router.get("/email/templates")
def list_email_templates(
    catalog_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("catalog.manage_params")),
) -> list[dict[str, Any]]:
    stmt = select(EmailTemplate).order_by(EmailTemplate.template_code.asc())
    if catalog_id is not None:
        stmt = stmt.where(
            (EmailTemplate.catalog_id == catalog_id) | (EmailTemplate.catalog_id.is_(None))
        )
    rows = list(db.scalars(stmt))
    return [_serialize_template(t) for t in rows]


@router.post("/email/templates/apply-defaults")
def seed_email_templates(
    catalog_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> list[dict[str, Any]]:
    rows = apply_default_email_templates(db, catalog_id)
    ConfigAuditService(db).record(
        section="email",
        entity_type="email_template",
        catalog_id=catalog_id,
        action="apply_defaults",
        actor=current_user,
        after_value={"count": len(rows)},
        summary="Plantillas de correo predeterminadas en español aplicadas",
    )
    db.commit()
    return [_serialize_template(t) for t in rows]


@router.post("/email/templates", status_code=status.HTTP_201_CREATED)
def create_email_template(
    payload: EmailTemplateCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    tmpl = EmailTemplate(**payload.model_dump())
    db.add(tmpl)
    db.flush()
    after = _serialize_template(tmpl)
    ConfigAuditService(db).record(
        section="email",
        entity_type="email_template",
        entity_id=tmpl.id,
        catalog_id=tmpl.catalog_id,
        action="create",
        actor=current_user,
        after_value=after,
        summary=f"Plantilla de correo '{tmpl.name}' ({tmpl.template_code}) creada",
    )
    db.commit()
    return after


@router.patch("/email/templates/{template_id}")
def update_email_template(
    template_id: uuid.UUID,
    payload: EmailTemplateUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    tmpl = db.scalar(select(EmailTemplate).where(EmailTemplate.id == template_id))
    if tmpl is None:
        raise HTTPException(status_code=404, detail="Plantilla de correo no encontrada")
    before = _serialize_template(tmpl)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(tmpl, k, v)
    after = _serialize_template(tmpl)
    ConfigAuditService(db).record(
        section="email",
        entity_type="email_template",
        entity_id=tmpl.id,
        catalog_id=tmpl.catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Plantilla de correo '{tmpl.name}' actualizada",
    )
    db.commit()
    return after


@router.delete("/email/templates/{template_id}")
def delete_email_template(
    template_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    tmpl = db.scalar(select(EmailTemplate).where(EmailTemplate.id == template_id))
    if tmpl is None:
        raise HTTPException(status_code=404, detail="Plantilla de correo no encontrada")
    before = _serialize_template(tmpl)
    db.delete(tmpl)
    ConfigAuditService(db).record(
        section="email",
        entity_type="email_template",
        entity_id=template_id,
        catalog_id=tmpl.catalog_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Plantilla de correo '{tmpl.name}' eliminada",
    )
    db.commit()
    return {"deleted": True, "id": str(template_id)}


# ---------------------------------------------------------------------------
# Active Directory Domain Update & Delete
# ---------------------------------------------------------------------------


@router.patch("/ad/domains/{domain_id}")
def update_ad_domain(
    domain_id: uuid.UUID,
    payload: AdDomainUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("ad.sync")),
) -> dict[str, Any]:
    dom = db.scalar(select(AdDomain).where(AdDomain.id == domain_id))
    if dom is None:
        raise HTTPException(status_code=404, detail="Dominio AD no encontrado")
    before = {"domain_name": dom.domain_name, "ldap_url": dom.ldap_url, "base_dn": dom.base_dn, "is_active": dom.is_active}
    updates = payload.model_dump(exclude_unset=True)
    if updates.get("bind_password") == "":
        updates.pop("bind_password", None)
    for k, v in updates.items():
        setattr(dom, k, v)
    after = {"domain_name": dom.domain_name, "ldap_url": dom.ldap_url, "base_dn": dom.base_dn, "is_active": dom.is_active}
    ConfigAuditService(db).record(
        section="directory",
        entity_type="ad_domain",
        entity_id=dom.id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Dominio Active Directory '{dom.domain_name}' actualizado",
    )
    db.commit()
    return {"id": str(dom.id), **after}


@router.delete("/ad/domains/{domain_id}")
def delete_ad_domain(
    domain_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("ad.sync")),
) -> dict[str, Any]:
    dom = db.scalar(select(AdDomain).where(AdDomain.id == domain_id))
    if dom is None:
        raise HTTPException(status_code=404, detail="Dominio AD no encontrado")
    before = {"domain_name": dom.domain_name, "ldap_url": dom.ldap_url}
    db.delete(dom)
    ConfigAuditService(db).record(
        section="directory",
        entity_type="ad_domain",
        entity_id=domain_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Dominio Active Directory '{dom.domain_name}' eliminado",
    )
    db.commit()
    return {"deleted": True, "id": str(domain_id)}


# ---------------------------------------------------------------------------
# Escalation Rules (Phase 2: L1/L2/L3 Functional & Hierarchical)
# ---------------------------------------------------------------------------


class EscalationRuleCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: str | None = None
    trigger_type: Literal[
        "sla_response_warning",
        "sla_response_breach",
        "sla_resolution_warning",
        "sla_resolution_breach",
        "time_in_status",
    ]
    trigger_status_code: str | None = None
    trigger_minutes: int | None = Field(default=None, ge=1)
    trigger_pct: int | None = Field(default=None, ge=10, le=99)
    match_priority_codes: list[str] = Field(default_factory=list)
    match_support_levels: list[str] = Field(default_factory=list)
    escalation_type: Literal["functional", "hierarchical"] = "functional"
    target_group_id: uuid.UUID | None = None
    target_support_level: Literal["L1", "L2", "L3"] | None = None
    target_supervisor_id: uuid.UUID | None = None
    notify_emails: list[str] = Field(default_factory=list)
    is_active: bool = True
    sort_order: int = 0


class EscalationRuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = None
    trigger_type: Literal[
        "sla_response_warning",
        "sla_response_breach",
        "sla_resolution_warning",
        "sla_resolution_breach",
        "time_in_status",
    ] | None = None
    trigger_status_code: str | None = None
    trigger_minutes: int | None = Field(default=None, ge=1)
    trigger_pct: int | None = Field(default=None, ge=10, le=99)
    match_priority_codes: list[str] | None = None
    match_support_levels: list[str] | None = None
    escalation_type: Literal["functional", "hierarchical"] | None = None
    target_group_id: uuid.UUID | None = None
    target_support_level: Literal["L1", "L2", "L3"] | None = None
    target_supervisor_id: uuid.UUID | None = None
    notify_emails: list[str] | None = None
    is_active: bool | None = None
    sort_order: int | None = None


def _serialize_escalation_rule(r: EscalationRule) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "catalog_id": str(r.catalog_id),
        "name": r.name,
        "description": r.description,
        "trigger_type": r.trigger_type,
        "trigger_status_code": r.trigger_status_code,
        "trigger_minutes": r.trigger_minutes,
        "trigger_pct": r.trigger_pct,
        "match_priority_codes": r.match_priority_codes or [],
        "match_support_levels": r.match_support_levels or [],
        "escalation_type": r.escalation_type,
        "target_group_id": str(r.target_group_id) if r.target_group_id else None,
        "target_support_level": r.target_support_level,
        "target_supervisor_id": str(r.target_supervisor_id) if r.target_supervisor_id else None,
        "notify_emails": r.notify_emails or [],
        "is_active": r.is_active,
        "sort_order": r.sort_order,
    }


@router.get("/catalogs/{catalog_id}/escalation-rules")
def list_escalation_rules(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(EscalationRule)
            .where(EscalationRule.catalog_id == catalog_id)
            .order_by(EscalationRule.sort_order.asc(), EscalationRule.name.asc())
        )
    )
    return [_serialize_escalation_rule(r) for r in rows]


@router.post("/catalogs/{catalog_id}/escalation-rules/apply-defaults")
def seed_escalation_rules(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> list[dict[str, Any]]:
    cat = db.scalar(select(ServiceCatalog).where(ServiceCatalog.id == catalog_id))
    if cat is None:
        raise HTTPException(status_code=404, detail="Catálogo no encontrado")
    rows = apply_default_escalation_rules(db, catalog_id)
    ConfigAuditService(db).record(
        section="sla_policies",
        entity_type="escalation_rule",
        catalog_id=catalog_id,
        action="apply_defaults",
        actor=current_user,
        after_value={"count": len(rows)},
        summary="Reglas de escalamiento L1/L2/L3 recomendadas aplicadas",
    )
    db.commit()
    return [_serialize_escalation_rule(r) for r in rows]


@router.post("/catalogs/{catalog_id}/escalation-rules", status_code=status.HTTP_201_CREATED)
def create_escalation_rule(
    catalog_id: uuid.UUID,
    payload: EscalationRuleCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    rule = EscalationRule(catalog_id=catalog_id, **payload.model_dump())
    db.add(rule)
    db.flush()
    after = _serialize_escalation_rule(rule)
    ConfigAuditService(db).record(
        section="sla_policies",
        entity_type="escalation_rule",
        entity_id=rule.id,
        catalog_id=catalog_id,
        action="create",
        actor=current_user,
        after_value=after,
        summary=f"Regla de escalamiento '{rule.name}' creada",
    )
    db.commit()
    return after


@router.patch("/catalogs/{catalog_id}/escalation-rules/{rule_id}")
def update_escalation_rule(
    catalog_id: uuid.UUID,
    rule_id: uuid.UUID,
    payload: EscalationRuleUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    rule = db.scalar(
        select(EscalationRule).where(
            EscalationRule.catalog_id == catalog_id, EscalationRule.id == rule_id
        )
    )
    if rule is None:
        raise HTTPException(status_code=404, detail="Regla de escalamiento no encontrada")
    before = _serialize_escalation_rule(rule)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(rule, k, v)
    after = _serialize_escalation_rule(rule)
    ConfigAuditService(db).record(
        section="sla_policies",
        entity_type="escalation_rule",
        entity_id=rule.id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Regla de escalamiento '{rule.name}' actualizada",
    )
    db.commit()
    return after


@router.delete("/catalogs/{catalog_id}/escalation-rules/{rule_id}")
def delete_escalation_rule(
    catalog_id: uuid.UUID,
    rule_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    rule = db.scalar(
        select(EscalationRule).where(
            EscalationRule.catalog_id == catalog_id, EscalationRule.id == rule_id
        )
    )
    if rule is None:
        raise HTTPException(status_code=404, detail="Regla de escalamiento no encontrada")
    before = _serialize_escalation_rule(rule)
    db.delete(rule)
    ConfigAuditService(db).record(
        section="sla_policies",
        entity_type="escalation_rule",
        entity_id=rule_id,
        catalog_id=catalog_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Regla de escalamiento '{rule.name}' eliminada",
    )
    db.commit()
    return {"deleted": True, "id": str(rule_id)}


# ---------------------------------------------------------------------------
# Phase 3: Assignment Business Rules (Category / Service / Site / Requester)
# ---------------------------------------------------------------------------


class AssignmentRuleCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: str | None = None
    apply_order: int = 100
    is_active: bool = True
    match_ticket_types: list[str] = Field(default_factory=list)
    match_category_ids: list[str] = Field(default_factory=list)
    match_service_item_ids: list[str] = Field(default_factory=list)
    match_locations: list[str] = Field(default_factory=list)
    match_departments: list[str] = Field(default_factory=list)
    match_requester_ids: list[str] = Field(default_factory=list)
    match_vip_only: bool = False
    target_group_id: uuid.UUID | None = None
    target_assignee_id: uuid.UUID | None = None
    assignment_mode_override: Literal["manual", "round_robin", "least_loaded"] | None = None
    auto_transition_on_assign: bool = False


class AssignmentRuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = None
    apply_order: int | None = None
    is_active: bool | None = None
    match_ticket_types: list[str] | None = None
    match_category_ids: list[str] | None = None
    match_service_item_ids: list[str] | None = None
    match_locations: list[str] | None = None
    match_departments: list[str] | None = None
    match_requester_ids: list[str] | None = None
    match_vip_only: bool | None = None
    target_group_id: uuid.UUID | None = None
    target_assignee_id: uuid.UUID | None = None
    assignment_mode_override: Literal["manual", "round_robin", "least_loaded"] | None = None
    auto_transition_on_assign: bool | None = None


class AssignmentRuleTestRequest(BaseModel):
    ticket_type: Literal["incidente", "solicitud"] = "incidente"
    category_id: uuid.UUID | None = None
    service_item_id: uuid.UUID | None = None
    requester_id: uuid.UUID | None = None
    location: str | None = None
    department: str | None = None
    is_vip: bool = False


def _serialize_assignment_rule(db: Session, r: AssignmentRule) -> dict[str, Any]:
    grp_name = None
    if r.target_group_id:
        grp = db.scalar(select(SupportGroup).where(SupportGroup.id == r.target_group_id))
        grp_name = grp.name if grp else None
    assignee_name = None
    if r.target_assignee_id:
        usr = db.scalar(select(User).where(User.id == r.target_assignee_id))
        assignee_name = usr.display_name if usr else None
    return {
        "id": str(r.id),
        "catalog_id": str(r.catalog_id),
        "name": r.name,
        "description": r.description,
        "apply_order": r.apply_order,
        "is_active": r.is_active,
        "match_ticket_types": r.match_ticket_types or [],
        "match_category_ids": r.match_category_ids or [],
        "match_service_item_ids": r.match_service_item_ids or [],
        "match_locations": r.match_locations or [],
        "match_departments": r.match_departments or [],
        "match_requester_ids": r.match_requester_ids or [],
        "match_vip_only": r.match_vip_only,
        "target_group_id": str(r.target_group_id) if r.target_group_id else None,
        "target_group_name": grp_name,
        "target_assignee_id": str(r.target_assignee_id) if r.target_assignee_id else None,
        "target_assignee_name": assignee_name,
        "assignment_mode_override": r.assignment_mode_override,
        "auto_transition_on_assign": r.auto_transition_on_assign,
    }


@router.get("/catalogs/{catalog_id}/assignment-rules")
def list_assignment_rules(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(AssignmentRule)
            .where(AssignmentRule.catalog_id == catalog_id)
            .order_by(AssignmentRule.apply_order.asc(), AssignmentRule.created_at.asc())
        )
    )
    return [_serialize_assignment_rule(db, r) for r in rows]


@router.post("/catalogs/{catalog_id}/assignment-rules", status_code=status.HTTP_201_CREATED)
def create_assignment_rule(
    catalog_id: uuid.UUID,
    payload: AssignmentRuleCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    if payload.target_group_id is None and payload.target_assignee_id is None:
        raise HTTPException(
            status_code=422,
            detail="Debes especificar un grupo destino o un agente destino",
        )
    rule = AssignmentRule(catalog_id=catalog_id, **payload.model_dump())
    db.add(rule)
    db.flush()
    after = _serialize_assignment_rule(db, rule)
    ConfigAuditService(db).record(
        section="groups_agents",
        entity_type="assignment_rule",
        entity_id=rule.id,
        catalog_id=catalog_id,
        action="create",
        actor=current_user,
        after_value=after,
        summary=f"Regla de asignación '{rule.name}' creada (orden {rule.apply_order})",
    )
    db.commit()
    return after


@router.patch("/catalogs/{catalog_id}/assignment-rules/{rule_id}")
def update_assignment_rule(
    catalog_id: uuid.UUID,
    rule_id: uuid.UUID,
    payload: AssignmentRuleUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    rule = db.scalar(
        select(AssignmentRule).where(
            AssignmentRule.catalog_id == catalog_id, AssignmentRule.id == rule_id
        )
    )
    if rule is None:
        raise HTTPException(status_code=404, detail="Regla de asignación no encontrada")
    before = _serialize_assignment_rule(db, rule)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(rule, k, v)
    after = _serialize_assignment_rule(db, rule)
    ConfigAuditService(db).record(
        section="groups_agents",
        entity_type="assignment_rule",
        entity_id=rule.id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Regla de asignación '{rule.name}' actualizada",
    )
    db.commit()
    return after


@router.delete("/catalogs/{catalog_id}/assignment-rules/{rule_id}")
def delete_assignment_rule(
    catalog_id: uuid.UUID,
    rule_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    rule = db.scalar(
        select(AssignmentRule).where(
            AssignmentRule.catalog_id == catalog_id, AssignmentRule.id == rule_id
        )
    )
    if rule is None:
        raise HTTPException(status_code=404, detail="Regla de asignación no encontrada")
    before = _serialize_assignment_rule(db, rule)
    db.delete(rule)
    ConfigAuditService(db).record(
        section="groups_agents",
        entity_type="assignment_rule",
        entity_id=rule_id,
        catalog_id=catalog_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Regla de asignación '{rule.name}' eliminada",
    )
    db.commit()
    return {"deleted": True, "id": str(rule_id)}


@router.post("/catalogs/{catalog_id}/assignment-rules/test")
def test_assignment_rules(
    catalog_id: uuid.UUID,
    payload: AssignmentRuleTestRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    return simulate_assignment(
        db,
        catalog_id=catalog_id,
        ticket_type=payload.ticket_type,
        category_id=payload.category_id,
        service_item_id=payload.service_item_id,
        requester_id=payload.requester_id,
        location=payload.location,
        department=payload.department,
        is_vip=payload.is_vip,
    )


# ---------------------------------------------------------------------------
# Microsoft Entra ID SSO (OpenID Connect) Admin Configuration
# ---------------------------------------------------------------------------


class SsoConfigUpdateRequest(BaseModel):
    enabled: bool = False
    provider: Literal["entra_id"] = "entra_id"
    tenant_id: str = ""
    client_id: str = ""
    client_secret: str = ""
    reuse_m365_mail_credentials: bool = False
    auto_redirect: bool = False
    end_user_landing: Literal["catalog", "portal"] = "catalog"
    allow_local_fallback: bool = True
    button_label: str = Field(default="Entrar con Microsoft 365 (SSO)", max_length=120)


class SsoConfigTestRequest(BaseModel):
    tenant_id: str | None = None
    client_id: str | None = None
    client_secret: str | None = None
    reuse_m365_mail_credentials: bool = False


@router.get("/auth/sso/config")
def get_sso_config_admin(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.admin")),
) -> dict[str, Any]:
    from app.services.sso_service import admin_sso_summary

    return admin_sso_summary(db)


@router.put("/auth/sso/config")
def update_sso_config_admin(
    payload: SsoConfigUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system.admin")),
) -> dict[str, Any]:
    from app.db.models import SystemSetting
    from app.services.sso_service import admin_sso_summary, get_system_sso_config

    sys_cfg = db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
    if sys_cfg is None:
        sys_cfg = SystemSetting(id=1)
        db.add(sys_cfg)
        db.flush()

    prev_cfg, _ = get_system_sso_config(db)
    tenant_id = payload.tenant_id.strip()
    client_id = payload.client_id.strip()
    client_secret = payload.client_secret.strip()

    if payload.reuse_m365_mail_credentials:
        m365_ch = db.scalar(
            select(EmailChannel).where(
                EmailChannel.oauth_tenant_id.is_not(None),
                EmailChannel.oauth_client_id.is_not(None),
                EmailChannel.oauth_client_secret.is_not(None),
            )
        )
        if m365_ch is None:
            raise HTTPException(
                status_code=422,
                detail="No existe un canal de correo Microsoft 365 con credenciales OAuth2 guardadas.",
            )
        tenant_id = (m365_ch.oauth_tenant_id or "").strip()
        client_id = (m365_ch.oauth_client_id or "").strip()
        client_secret = (m365_ch.oauth_client_secret or "").strip()
    elif not client_secret:
        client_secret = str(prev_cfg.get("client_secret") or "")

    new_cfg = {
        "enabled": payload.enabled,
        "provider": payload.provider,
        "tenant_id": tenant_id,
        "client_id": client_id,
        "client_secret": client_secret,
        "auto_redirect": payload.auto_redirect,
        "end_user_landing": payload.end_user_landing,
        "allow_local_fallback": payload.allow_local_fallback,
        "button_label": payload.button_label.strip() or "Entrar con Microsoft 365 (SSO)",
    }
    sys_cfg.sso_config = new_cfg

    safe_before = {k: v for k, v in prev_cfg.items() if k != "client_secret"}
    safe_after = {k: v for k, v in new_cfg.items() if k != "client_secret"}
    ConfigAuditService(db).record(
        section="directory",
        entity_type="sso_config",
        entity_id="1",
        action="update",
        actor=current_user,
        before_value=safe_before,
        after_value=safe_after,
        summary="Configuración SSO Microsoft Entra ID actualizada",
    )
    db.commit()
    return admin_sso_summary(db)


@router.post("/auth/sso/test")
def test_sso_config_admin(
    payload: SsoConfigTestRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.admin")),
) -> dict[str, Any]:
    from app.services.sso_service import get_system_sso_config, test_entra_sso_configuration

    cur_cfg, base_url = get_system_sso_config(db)
    tenant_id = (payload.tenant_id or "").strip() or str(cur_cfg.get("tenant_id") or "")
    client_id = (payload.client_id or "").strip() or str(cur_cfg.get("client_id") or "")
    client_secret = (payload.client_secret or "").strip() or str(cur_cfg.get("client_secret") or "")

    if payload.reuse_m365_mail_credentials:
        m365_ch = db.scalar(
            select(EmailChannel).where(
                EmailChannel.oauth_tenant_id.is_not(None),
                EmailChannel.oauth_client_id.is_not(None),
                EmailChannel.oauth_client_secret.is_not(None),
            )
        )
        if m365_ch is not None:
            tenant_id = (m365_ch.oauth_tenant_id or "").strip()
            client_id = (m365_ch.oauth_client_id or "").strip()
            client_secret = (m365_ch.oauth_client_secret or "").strip()

    return test_entra_sso_configuration(
        tenant_id=tenant_id,
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=f"{base_url}/api/v1/auth/sso/entra/callback",
    )
