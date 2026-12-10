import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    CatalogSchedule,
    EmailOutbox,
    EscalationRule,
    InAppNotification,
    LifecycleAuditEvent,
    Role,
    SlaPolicy,
    SupportGroup,
    SupportGroupMember,
    SystemSetting,
    Ticket,
    TicketCategory,
    TicketEscalationLog,
    TicketPriority,
    TicketStatus,
    User,
    UserCatalogRole,
)
from app.services.schedule_calculator import compute_sla_seconds


def _policy_matches(
    db: Session,
    policy: SlaPolicy,
    *,
    requester: User,
    category_id: uuid.UUID | None,
    service_item_id: uuid.UUID | None,
    ticket_type: str,
) -> bool:
    cond = policy.match_conditions or {}
    if not cond:
        return True

    if cond.get("vip_only") is True and not requester.is_vip:
        return False

    svc_ids = [str(x) for x in (cond.get("service_item_ids") or []) if x]
    if svc_ids:
        if service_item_id is None or str(service_item_id) not in svc_ids:
            return False

    cat_ids = [str(x) for x in (cond.get("category_ids") or []) if x]
    if cat_ids:
        if category_id is None:
            return False
        matched_cat = str(category_id) in cat_ids
        if not matched_cat:
            cat_obj = db.scalar(select(TicketCategory).where(TicketCategory.id == category_id))
            if cat_obj and cat_obj.parent_id and str(cat_obj.parent_id) in cat_ids:
                matched_cat = True
        if not matched_cat:
            return False

    locations = [str(x).strip().lower() for x in (cond.get("locations") or []) if str(x).strip()]
    if locations:
        req_loc = (requester.location or "").strip().lower()
        if not req_loc or req_loc not in locations:
            return False

    departments = [
        str(x).strip().lower() for x in (cond.get("departments") or []) if str(x).strip()
    ]
    if departments:
        req_dept = (requester.department or "").strip().lower()
        if not req_dept or req_dept not in departments:
            return False

    ticket_types = [str(x).strip().lower() for x in (cond.get("ticket_types") or []) if str(x).strip()]
    if ticket_types and ticket_type.lower() not in ticket_types:
        return False

    return True


def resolve_sla_policy(
    db: Session,
    catalog_id: uuid.UUID,
    *,
    requester: User,
    category_id: uuid.UUID | None = None,
    service_item_id: uuid.UUID | None = None,
    ticket_type: str = "incidente",
) -> SlaPolicy | None:
    """Evaluates active SLA policies by priority (specific policies by apply_order first, default last)."""
    policies = list(
        db.scalars(
            select(SlaPolicy)
            .where(SlaPolicy.catalog_id == catalog_id, SlaPolicy.is_active.is_(True))
            .order_by(SlaPolicy.is_default.asc(), SlaPolicy.apply_order.asc(), SlaPolicy.created_at.asc())
        )
    )
    for pol in policies:
        if _policy_matches(
            db,
            pol,
            requester=requester,
            category_id=category_id,
            service_item_id=service_item_id,
            ticket_type=ticket_type,
        ):
            return pol
    return None


def apply_sla_policy_to_ticket(
    db: Session,
    ticket: Ticket,
    requester: User,
    *,
    preserve_resolution_override: bool = False,
) -> SlaPolicy | None:
    """Resolves and applies the best matching SLA policy & category SLA overrides onto the ticket."""
    cat_obj: TicketCategory | None = None
    if ticket.category_id is not None:
        cat_obj = db.scalar(select(TicketCategory).where(TicketCategory.id == ticket.category_id))

    policy = resolve_sla_policy(
        db,
        ticket.catalog_id,
        requester=requester,
        category_id=ticket.category_id,
        service_item_id=ticket.service_item_id,
        ticket_type=ticket.ticket_type,
    )
    # If category specifies a direct default_sla_policy_id and matched policy is only the fallback default (or none)
    if cat_obj is not None and cat_obj.default_sla_policy_id is not None:
        if policy is None or policy.is_default:
            cat_policy = db.scalar(
                select(SlaPolicy).where(
                    SlaPolicy.id == cat_obj.default_sla_policy_id,
                    SlaPolicy.is_active.is_(True),
                )
            )
            if cat_policy is not None:
                policy = cat_policy

    prio = db.scalar(
        select(TicketPriority).where(
            TicketPriority.catalog_id == ticket.catalog_id,
            TicketPriority.code == ticket.priority_code,
        )
    )

    if policy is not None:
        ticket.sla_policy_id = policy.id
        ticket.sla_policy_name = policy.name
        ticket.sla_calendar_mode = policy.calendar_mode or "business_hours"
        ticket.sla_warning_pct = policy.warning_threshold_pct or 75
        targets = (policy.targets_by_priority or {}).get(ticket.priority_code) or {}
        resp_min = targets.get("response_minutes")
        res_min = targets.get("resolution_minutes")
        if resp_min is not None:
            ticket.sla_response_target_minutes = int(resp_min)
        elif prio is not None:
            ticket.sla_response_target_minutes = prio.response_target_minutes
        if not preserve_resolution_override:
            if res_min is not None:
                ticket.sla_target_minutes = int(res_min)
            elif prio is not None:
                ticket.sla_target_minutes = prio.resolution_target_minutes
    elif prio is not None:
        ticket.sla_response_target_minutes = prio.response_target_minutes
        if not preserve_resolution_override:
            ticket.sla_target_minutes = prio.resolution_target_minutes

    # Direct per-category/subcategory SLA target overrides (Bloque 2 unified view)
    if cat_obj is not None:
        if cat_obj.default_sla_response_minutes:
            ticket.sla_response_target_minutes = int(cat_obj.default_sla_response_minutes)
        if not preserve_resolution_override and cat_obj.default_sla_resolution_minutes:
            ticket.sla_target_minutes = int(cat_obj.default_sla_resolution_minutes)

    return policy


def compute_dual_sla_status(
    ticket: Ticket,
    *,
    thresholds: dict[str, Any] | None = None,
    status_cfg: TicketStatus | None = None,
    schedule: CatalogSchedule | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Computes independent Response SLA and Resolution SLA compliance objects."""
    cfg = thresholds or {}
    red_pct = float(cfg.get("red_pct", 100.0))
    orange_pct = float(ticket.sla_warning_pct or cfg.get("orange_pct", 75.0))
    yellow_pct = float(cfg.get("yellow_pct", 50.0))

    is_paused = (
        status_cfg.clock_behavior == "paused"
        if status_cfg is not None
        else ticket.sla_paused_at is not None
    )
    is_running = status_cfg.clock_behavior == "running" if status_cfg is not None else False
    live_sec = (
        compute_sla_seconds(ticket.last_state_changed_at, now, schedule, ticket.sla_calendar_mode)
        if is_running and now is not None
        else 0
    )

    # 1. Response SLA
    resp_target_sec = max(1, (ticket.sla_response_target_minutes or 60) * 60)
    resp_elapsed = ticket.sla_response_elapsed_seconds + (
        live_sec if ticket.first_response_at is None else 0
    )
    resp_pct = round((resp_elapsed / resp_target_sec) * 100, 1)
    if ticket.first_response_at is not None:
        resp_breached = ticket.sla_response_breached or resp_pct > red_pct
        resp_status = "breached" if resp_breached else "met"
        resp_flag = "red" if resp_breached else "green"
        resp_label = "Vencido" if resp_breached else "Cumplido"
    elif is_paused:
        resp_status = "paused"
        resp_flag = "yellow"
        resp_label = "En pausa"
    elif resp_pct >= red_pct:
        resp_status = "breached"
        resp_flag = "red"
        resp_label = "Vencido"
    elif resp_pct >= orange_pct:
        resp_status = "at_risk"
        resp_flag = "orange"
        resp_label = "Por vencer"
    elif resp_pct >= yellow_pct:
        resp_status = "in_progress"
        resp_flag = "yellow"
        resp_label = "En seguimiento"
    else:
        resp_status = "in_progress"
        resp_flag = "green"
        resp_label = "En tiempo"

    # 2. Resolution SLA
    res_target_sec = max(1, (ticket.sla_target_minutes or 480) * 60)
    res_elapsed = ticket.sla_elapsed_working_seconds + live_sec
    res_pct = round((res_elapsed / res_target_sec) * 100, 1)
    is_resolved_or_closed = ticket.status_code in ("resuelto", "cerrado")
    if is_resolved_or_closed:
        res_breached = ticket.sla_resolution_breached or res_pct > red_pct
        res_status = "breached" if res_breached else "met"
        res_flag = "red" if res_breached else "green"
        res_label = "Vencido" if res_breached else "Cumplido"
    elif is_paused:
        res_status = "paused"
        res_flag = "yellow"
        res_label = "En pausa"
    elif res_pct >= red_pct:
        res_status = "breached"
        res_flag = "red"
        res_label = "Vencido"
    elif res_pct >= orange_pct:
        res_status = "at_risk"
        res_flag = "orange"
        res_label = "Por vencer"
    elif res_pct >= yellow_pct:
        res_status = "in_progress"
        res_flag = "yellow"
        res_label = "En seguimiento"
    else:
        res_status = "in_progress"
        res_flag = "green"
        res_label = "En tiempo"

    return {
        "policy": {
            "id": str(ticket.sla_policy_id) if ticket.sla_policy_id else None,
            "name": ticket.sla_policy_name or "SLA por Prioridad",
            "calendar_mode": ticket.sla_calendar_mode,
            "warning_threshold_pct": ticket.sla_warning_pct,
        },
        "response": {
            "target_minutes": ticket.sla_response_target_minutes,
            "elapsed_seconds": resp_elapsed,
            "percent": resp_pct,
            "status": resp_status,
            "flag": resp_flag,
            "label": resp_label,
            "first_response_at": (
                ticket.first_response_at.isoformat() if ticket.first_response_at else None
            ),
            "breached": resp_status == "breached",
            "is_paused": is_paused and ticket.first_response_at is None,
        },
        "resolution": {
            "target_minutes": ticket.sla_target_minutes,
            "elapsed_seconds": res_elapsed,
            "percent": res_pct,
            "status": res_status,
            "flag": res_flag,
            "label": res_label,
            "breached": res_status == "breached",
            "is_paused": is_paused,
            "paused_since": ticket.sla_paused_at.isoformat() if ticket.sla_paused_at else None,
            "paused_total_seconds": ticket.sla_paused_total_seconds,
        },
    }


def _collect_escalation_emails(
    db: Session,
    catalog_id: uuid.UUID,
    *,
    target_group: SupportGroup | None = None,
    target_supervisor: User | None = None,
    extra_emails: list[str] | None = None,
) -> list[str]:
    emails: list[str] = []
    if target_supervisor and target_supervisor.email:
        emails.append(target_supervisor.email)
    if target_group:
        if target_group.email:
            emails.append(target_group.email)
        member_emails = list(
            db.scalars(
                select(User.email)
                .join(SupportGroupMember, SupportGroupMember.user_id == User.id)
                .where(SupportGroupMember.group_id == target_group.id, User.email.is_not(None))
            )
        )
        emails.extend(e for e in member_emails if e)
    if extra_emails:
        emails.extend(e for e in extra_emails if e)
    if not emails:
        sup_emails = list(
            db.scalars(
                select(User.email)
                .join(UserCatalogRole, UserCatalogRole.user_id == User.id)
                .join(Role, Role.id == UserCatalogRole.role_id)
                .where(
                    UserCatalogRole.catalog_id == catalog_id,
                    Role.code == "supervisor",
                    User.email.is_not(None),
                )
            )
        )
        emails.extend(e for e in sup_emails if e)
    if not emails:
        sys_settings = db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
        fallback = (
            sys_settings.default_notification_email
            if sys_settings and sys_settings.default_notification_email
            else "servicedelivery@empresa.local"
        )
        emails.append(fallback)
    return sorted(set(emails))


def escalate_ticket(
    db: Session,
    ticket: Ticket,
    *,
    escalation_type: str,
    trigger_source: str,
    actor: User | None = None,
    target_group_id: uuid.UUID | None = None,
    target_support_level: str | None = None,
    target_supervisor_id: uuid.UUID | None = None,
    reason: str | None = None,
    rule_id: uuid.UUID | None = None,
    notify_emails: list[str] | None = None,
    now: datetime | None = None,
) -> TicketEscalationLog:
    """Executes a functional (group/L1->L2->L3) or hierarchical (supervisor) escalation."""
    ts = now or datetime.now(timezone.utc)
    from_level = ticket.support_level
    from_group_id = ticket.support_group_id

    target_group: SupportGroup | None = None
    if target_group_id is not None:
        target_group = db.scalar(
            select(SupportGroup).where(
                SupportGroup.id == target_group_id, SupportGroup.catalog_id == ticket.catalog_id
            )
        )
        if target_group is None:
            raise LookupError("Grupo de soporte destino no encontrado en este catálogo")

    target_supervisor: User | None = None
    if target_supervisor_id is not None:
        target_supervisor = db.scalar(select(User).where(User.id == target_supervisor_id))
    elif escalation_type == "hierarchical" and ticket.support_group_id is not None:
        cur_grp = db.scalar(select(SupportGroup).where(SupportGroup.id == ticket.support_group_id))
        if cur_grp and cur_grp.supervisor_user_id:
            target_supervisor = db.scalar(select(User).where(User.id == cur_grp.supervisor_user_id))

    to_level = target_support_level or (target_group.support_level if target_group else from_level)
    to_group_id = target_group.id if target_group else from_group_id

    if escalation_type == "functional":
        if target_group is not None:
            ticket.support_group_id = target_group.id
        if to_level:
            ticket.support_level = to_level

    ticket.escalation_count += 1
    ticket.last_escalated_at = ts
    ticket.updated_at = ts

    log = TicketEscalationLog(
        ticket_id=ticket.id,
        catalog_id=ticket.catalog_id,
        rule_id=rule_id,
        escalation_type=escalation_type,
        trigger_source=trigger_source,
        from_level=from_level,
        to_level=to_level,
        from_group_id=from_group_id,
        to_group_id=to_group_id,
        escalated_to_user_id=target_supervisor.id if target_supervisor else None,
        actor_id=actor.id if actor else None,
        actor_name=actor.display_name if actor else "Motor SLA",
        reason=reason,
        occurred_at=ts,
    )
    db.add(log)

    to_emails = _collect_escalation_emails(
        db,
        ticket.catalog_id,
        target_group=target_group,
        target_supervisor=target_supervisor,
        extra_emails=notify_emails,
    )
    kind_label = "Funcional" if escalation_type == "functional" else "Jerárquico"
    dest_label = (
        f"grupo '{target_group.name}' ({to_level})"
        if escalation_type == "functional" and target_group
        else (
            f"supervisor {target_supervisor.display_name}"
            if target_supervisor
            else f"nivel {to_level}"
        )
    )
    title = f"Escalamiento {kind_label}: {ticket.ticket_number}"
    msg = (
        f"El ticket {ticket.ticket_number} ('{ticket.title}') fue escalado ({kind_label}) a "
        f"{dest_label}. Motivo: {reason or trigger_source}."
    )
    cycle_key = f"esc_{rule_id or ts.isoformat()}"
    db.add(
        InAppNotification(
            catalog_id=ticket.catalog_id,
            ticket_id=ticket.id,
            recipient_user_id=target_supervisor.id if target_supervisor else None,
            recipient_role_code="supervisor" if not target_supervisor else None,
            alert_type=f"escalation_{escalation_type}",
            severity="critical" if "breach" in trigger_source else "warning",
            title=title,
            message=msg,
            cycle_key=cycle_key,
        )
    )
    db.add(
        EmailOutbox(
            catalog_id=ticket.catalog_id,
            ticket_id=ticket.id,
            to_addresses=to_emails,
            subject=title,
            body_text=msg,
            template_code="ticket_escalated",
            status="pending",
        )
    )
    db.add(
        LifecycleAuditEvent(
            catalog_id=ticket.catalog_id,
            entity_type="ticket",
            entity_id=str(ticket.id),
            event_type=f"ticket.escalated_{escalation_type}",
            actor_id=str(actor.id) if actor else None,
            actor_name=actor.display_name if actor else "Motor SLA",
            previous_state={
                "support_level": from_level,
                "support_group_id": str(from_group_id) if from_group_id else None,
            },
            new_state={
                "support_level": to_level,
                "support_group_id": str(to_group_id) if to_group_id else None,
                "escalated_to_user_id": str(target_supervisor.id) if target_supervisor else None,
                "trigger_source": trigger_source,
                "reason": reason,
            },
            occurred_at=ts,
        )
    )
    db.flush()
    return log


def apply_default_escalation_rules(db: Session, catalog_id: uuid.UUID) -> list[EscalationRule]:
    """Seeds default L1->L2 functional and supervisor hierarchical escalation rules."""
    existing = list(db.scalars(select(EscalationRule).where(EscalationRule.catalog_id == catalog_id)))
    if existing:
        return existing

    l2_group = db.scalar(
        select(SupportGroup).where(
            SupportGroup.catalog_id == catalog_id, SupportGroup.support_level == "L2"
        )
    )
    specs = [
        {
            "name": "Escalamiento funcional L1 → L2 por riesgo de SLA de resolución",
            "description": "Escala tickets de nivel L1 al grupo L2 al alcanzar el porcentaje de advertencia.",
            "trigger_type": "sla_resolution_warning",
            "match_priority_codes": ["critica", "alta"],
            "match_support_levels": ["L1"],
            "escalation_type": "functional",
            "target_group_id": l2_group.id if l2_group else None,
            "target_support_level": "L2",
            "sort_order": 1,
        },
        {
            "name": "Escalamiento jerárquico a supervisor por vencimiento de SLA de respuesta",
            "description": "Notifica al supervisor si el ticket supera el SLA de primera respuesta sin atención.",
            "trigger_type": "sla_response_breach",
            "match_priority_codes": [],
            "match_support_levels": [],
            "escalation_type": "hierarchical",
            "target_support_level": "L2",
            "sort_order": 2,
        },
        {
            "name": "Escalamiento jerárquico por vencimiento de SLA de resolución",
            "description": "Notifica a gerencia/supervisión al vencerse el SLA de resolución.",
            "trigger_type": "sla_resolution_breach",
            "match_priority_codes": [],
            "match_support_levels": [],
            "escalation_type": "hierarchical",
            "target_support_level": "L3",
            "sort_order": 3,
        },
    ]
    created: list[EscalationRule] = []
    for spec in specs:
        rule = EscalationRule(catalog_id=catalog_id, **spec)
        db.add(rule)
        created.append(rule)
    db.flush()
    return created
