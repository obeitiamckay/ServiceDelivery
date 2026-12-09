"""Phase 3: Support queues, Round-Robin / Least-Loaded auto-assignment, and business rules."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models import (
    AssignmentRule,
    LifecycleAuditEvent,
    Role,
    SupportGroup,
    SupportGroupMember,
    Ticket,
    TicketCategory,
    TicketStatus,
    TicketTransitionLog,
    User,
    UserCatalogRole,
)

TERMINAL_FALLBACK_CODES = {"resuelto", "cerrado", "cancelado"}


def _norm_lower_set(values: list[str] | None) -> set[str]:
    return {str(v).strip().lower() for v in (values or []) if str(v).strip()}


def _terminal_status_codes(db: Session, catalog_id: uuid.UUID) -> set[str]:
    codes = set(
        db.scalars(
            select(TicketStatus.code).where(
                TicketStatus.catalog_id == catalog_id,
                TicketStatus.is_terminal.is_(True),
            )
        )
    )
    return codes or set(TERMINAL_FALLBACK_CODES)


def _category_lineage(db: Session, category_id: uuid.UUID | None) -> set[str]:
    """Returns string IDs of the category and its parent (so parent rules catch subcategories)."""
    if category_id is None:
        return set()
    ids = {str(category_id)}
    cat = db.scalar(select(TicketCategory).where(TicketCategory.id == category_id))
    if cat is not None and cat.parent_id is not None:
        ids.add(str(cat.parent_id))
    return ids


def rule_matches_context(
    db: Session,
    rule: AssignmentRule,
    *,
    ticket_type: str,
    category_id: uuid.UUID | None,
    service_item_id: uuid.UUID | None,
    requester: User | None,
) -> bool:
    if not rule.is_active:
        return False

    if rule.match_vip_only and not (requester and requester.is_vip):
        return False

    if rule.match_ticket_types:
        allowed_types = _norm_lower_set(rule.match_ticket_types)
        if ticket_type.lower() not in allowed_types:
            return False

    if rule.match_category_ids:
        cat_ids = _category_lineage(db, category_id)
        rule_cats = {str(c) for c in rule.match_category_ids if c}
        if not (cat_ids & rule_cats):
            return False

    if rule.match_service_item_ids:
        if service_item_id is None or str(service_item_id) not in {
            str(s) for s in rule.match_service_item_ids if s
        }:
            return False

    if rule.match_locations:
        loc = (requester.location or "").strip().lower() if requester else ""
        if not loc or loc not in _norm_lower_set(rule.match_locations):
            return False

    if rule.match_departments:
        dept = (requester.department or "").strip().lower() if requester else ""
        if not dept or dept not in _norm_lower_set(rule.match_departments):
            return False

    if rule.match_requester_ids:
        req_id = str(requester.id) if requester else ""
        if not req_id or req_id not in {str(r) for r in rule.match_requester_ids if r}:
            return False

    return True


def match_assignment_rule(
    db: Session,
    *,
    catalog_id: uuid.UUID,
    ticket_type: str,
    category_id: uuid.UUID | None,
    service_item_id: uuid.UUID | None,
    requester: User | None,
) -> AssignmentRule | None:
    rules = list(
        db.scalars(
            select(AssignmentRule)
            .where(
                AssignmentRule.catalog_id == catalog_id,
                AssignmentRule.is_active.is_(True),
            )
            .order_by(AssignmentRule.apply_order.asc(), AssignmentRule.created_at.asc())
        )
    )
    for rule in rules:
        if rule_matches_context(
            db,
            rule,
            ticket_type=ticket_type,
            category_id=category_id,
            service_item_id=service_item_id,
            requester=requester,
        ):
            return rule
    return None


def _get_open_counts_by_user(
    db: Session, catalog_id: uuid.UUID, user_ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    if not user_ids:
        return {}
    terminal = _terminal_status_codes(db, catalog_id)
    rows = db.execute(
        select(Ticket.assignee_id, func.count(Ticket.id))
        .where(
            Ticket.catalog_id == catalog_id,
            Ticket.assignee_id.in_(user_ids),
            Ticket.status_code.notin_(terminal),
        )
        .group_by(Ticket.assignee_id)
    ).all()
    counts = {uid: 0 for uid in user_ids}
    for uid, cnt in rows:
        if uid is not None:
            counts[uid] = int(cnt)
    return counts


def pick_agent_for_group(
    db: Session,
    group_id: uuid.UUID,
    *,
    mode_override: str | None = None,
    dry_run: bool = False,
) -> tuple[User | None, str, SupportGroup | None]:
    """Selects the next eligible active agent for a SupportGroup.

    Uses SELECT ... FOR UPDATE on support_groups (when not dry_run) so round-robin
    is safe across multiple uvicorn workers.
    """
    stmt = select(SupportGroup).where(SupportGroup.id == group_id, SupportGroup.is_active.is_(True))
    if not dry_run:
        stmt = stmt.with_for_update()
    group = db.scalar(stmt)
    if group is None:
        return None, "manual", None

    mode = mode_override or group.assignment_mode or "manual"
    if mode == "manual":
        return None, "manual", group

    # Enforce authorized support roles (technician / supervisor / admin_global) so
    # auto-assign never picks an end_user even if accidentally added to a queue.
    authorized_agent_ids = (
        select(UserCatalogRole.user_id)
        .join(Role, Role.id == UserCatalogRole.role_id)
        .where(
            or_(
                Role.is_technician_role.is_(True),
                Role.code.in_(("admin_global", "supervisor", "technician")),
            ),
            or_(
                UserCatalogRole.catalog_id == group.catalog_id,
                UserCatalogRole.catalog_id.is_(None),
            ),
        )
    )
    member_rows = db.execute(
        select(User)
        .join(SupportGroupMember, SupportGroupMember.user_id == User.id)
        .where(
            SupportGroupMember.group_id == group.id,
            User.is_active.is_(True),
            User.id.in_(authorized_agent_ids),
        )
        .order_by(SupportGroupMember.created_at.asc(), User.id.asc())
    ).scalars().all()
    members = list(member_rows)
    if not members:
        return None, mode, group

    picked: User
    if mode == "round_robin":
        member_ids = [m.id for m in members]
        if group.last_assigned_user_id in member_ids:
            next_idx = (member_ids.index(group.last_assigned_user_id) + 1) % len(members)
        else:
            next_idx = group.round_robin_cursor % len(members)
        picked = members[next_idx]
        if not dry_run:
            group.last_assigned_user_id = picked.id
            group.round_robin_cursor = (group.round_robin_cursor or 0) + 1
    elif mode == "least_loaded":
        counts = _get_open_counts_by_user(db, group.catalog_id, [m.id for m in members])
        # Pick agent with fewest open tickets; break ties preferring someone other than last_assigned
        picked = min(
            members,
            key=lambda u: (
                counts.get(u.id, 0),
                1 if u.id == group.last_assigned_user_id else 0,
            ),
        )
        if not dry_run:
            group.last_assigned_user_id = picked.id
    else:
        return None, "manual", group

    return picked, mode, group


def auto_assign_ticket(
    db: Session,
    ticket: Ticket,
    requester: User | None,
    *,
    actor: User | None = None,
    force_group_id: uuid.UUID | None = None,
    mode_override: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Routes a ticket through configurable business rules and queue auto-assignment.

    Safe fallback: if no rule matches and no support_group_id is specified, leaves the ticket
    untouched (manual triage).
    """
    ts = now or datetime.now(timezone.utc)
    matched_rule: AssignmentRule | None = None
    target_group_id: uuid.UUID | None = force_group_id
    effective_mode_override = mode_override
    direct_assignee_id: uuid.UUID | None = None
    auto_transition = False

    if target_group_id is None:
        matched_rule = match_assignment_rule(
            db,
            catalog_id=ticket.catalog_id,
            ticket_type=ticket.ticket_type,
            category_id=ticket.category_id,
            service_item_id=ticket.service_item_id,
            requester=requester,
        )
        if matched_rule is not None:
            ticket.assignment_rule_id = matched_rule.id
            target_group_id = matched_rule.target_group_id
            direct_assignee_id = matched_rule.target_assignee_id
            effective_mode_override = effective_mode_override or matched_rule.assignment_mode_override
            auto_transition = bool(matched_rule.auto_transition_on_assign)
        elif ticket.support_group_id is not None:
            target_group_id = ticket.support_group_id

    if target_group_id is None and direct_assignee_id is None:
        return {"assigned": False, "reason": "no_rule_or_group"}

    prev_group_id = str(ticket.support_group_id) if ticket.support_group_id else None
    prev_assignee_id = str(ticket.assignee_id) if ticket.assignee_id else None
    chosen_group: SupportGroup | None = None
    chosen_agent: User | None = None
    method: str | None = None

    if target_group_id is not None:
        chosen_group = db.scalar(
            select(SupportGroup).where(
                SupportGroup.id == target_group_id,
                SupportGroup.catalog_id == ticket.catalog_id,
                SupportGroup.is_active.is_(True),
            )
        )
        if chosen_group is not None:
            ticket.support_group_id = chosen_group.id
            ticket.support_level = chosen_group.support_level

    if direct_assignee_id is not None:
        chosen_agent = db.scalar(
            select(User).where(User.id == direct_assignee_id, User.is_active.is_(True))
        )
        if chosen_agent is not None:
            ticket.assignee_id = chosen_agent.id
            method = "rule_direct"
    elif chosen_group is not None:
        picked, picked_mode, _ = pick_agent_for_group(
            db, chosen_group.id, mode_override=effective_mode_override, dry_run=False
        )
        if picked is not None:
            chosen_agent = picked
            ticket.assignee_id = picked.id
            method = picked_mode
        else:
            method = picked_mode  # 'manual' or queue with no active members

    if method:
        ticket.assignment_method = method

    if auto_transition and chosen_agent is not None and ticket.status_code == "nuevo":
        prev_status = ticket.status_code
        ticket.status_code = "en_progreso"
        ticket.last_state_changed_at = ts
        db.add(
            TicketTransitionLog(
                ticket_id=ticket.id,
                catalog_id=ticket.catalog_id,
                from_status_code=prev_status,
                to_status_code="en_progreso",
                transition_label="Asignación automática por regla de negocio",
                actor_id=actor.id if actor else None,
                actor_name=actor.display_name if actor else "Motor de Asignación",
                actor_upn=actor.upn if actor else None,
                captured_fields={"assignee_id": str(chosen_agent.id)},
                sla_was_paused=False,
                elapsed_calendar_seconds=0,
                elapsed_working_seconds=0,
                occurred_at=ts,
            )
        )

    ticket.updated_at = ts
    changed = (
        str(ticket.support_group_id) != prev_group_id
        or str(ticket.assignee_id) != prev_assignee_id
    )
    if changed:
        db.add(
            LifecycleAuditEvent(
                catalog_id=ticket.catalog_id,
                entity_type="ticket",
                entity_id=str(ticket.id),
                event_type="ticket.auto_assigned",
                actor_id=str(actor.id) if actor else None,
                actor_name=actor.display_name if actor else "Motor de Asignación",
                previous_state={
                    "support_group_id": prev_group_id,
                    "assignee_id": prev_assignee_id,
                },
                new_state={
                    "support_group_id": (
                        str(ticket.support_group_id) if ticket.support_group_id else None
                    ),
                    "support_group_name": chosen_group.name if chosen_group else None,
                    "assignee_id": str(ticket.assignee_id) if ticket.assignee_id else None,
                    "assignee_name": chosen_agent.display_name if chosen_agent else None,
                    "assignment_method": method,
                    "rule_id": str(matched_rule.id) if matched_rule else None,
                    "rule_name": matched_rule.name if matched_rule else None,
                },
                occurred_at=ts,
            )
        )
        db.flush()

    return {
        "assigned": chosen_agent is not None or chosen_group is not None,
        "rule_id": str(matched_rule.id) if matched_rule else None,
        "rule_name": matched_rule.name if matched_rule else None,
        "support_group_id": str(ticket.support_group_id) if ticket.support_group_id else None,
        "support_group_name": chosen_group.name if chosen_group else None,
        "assignee_id": str(ticket.assignee_id) if ticket.assignee_id else None,
        "assignee_name": chosen_agent.display_name if chosen_agent else None,
        "assignment_method": method,
    }


def simulate_assignment(
    db: Session,
    *,
    catalog_id: uuid.UUID,
    ticket_type: str = "incidente",
    category_id: uuid.UUID | None = None,
    service_item_id: uuid.UUID | None = None,
    requester_id: uuid.UUID | None = None,
    location: str | None = None,
    department: str | None = None,
    is_vip: bool = False,
) -> dict[str, Any]:
    """Dry-run simulation of assignment rules + queue agent selection without mutating DB."""
    requester: User | None = None
    if requester_id is not None:
        requester = db.scalar(select(User).where(User.id == requester_id))
    if requester is None:
        # Build lightweight in-memory user proxy for rule testing
        requester = User(
            id=uuid.uuid4(),
            upn="simulacion@local",
            display_name="Usuario Simulado",
            location=location,
            department=department,
            is_vip=is_vip,
            is_active=True,
        )

    rule = match_assignment_rule(
        db,
        catalog_id=catalog_id,
        ticket_type=ticket_type,
        category_id=category_id,
        service_item_id=service_item_id,
        requester=requester,
    )
    if rule is None:
        return {
            "matched": False,
            "message": "Ninguna regla coincidió; el ticket quedará para asignación manual.",
        }

    group: SupportGroup | None = None
    if rule.target_group_id:
        group = db.scalar(select(SupportGroup).where(SupportGroup.id == rule.target_group_id))

    picked_agent: User | None = None
    method = "manual"
    if rule.target_assignee_id:
        picked_agent = db.scalar(select(User).where(User.id == rule.target_assignee_id))
        method = "rule_direct"
    elif group is not None:
        picked_agent, method, _ = pick_agent_for_group(
            db, group.id, mode_override=rule.assignment_mode_override, dry_run=True
        )

    return {
        "matched": True,
        "rule_id": str(rule.id),
        "rule_name": rule.name,
        "target_group_id": str(group.id) if group else None,
        "target_group_name": group.name if group else None,
        "assignment_method": method,
        "predicted_assignee_id": str(picked_agent.id) if picked_agent else None,
        "predicted_assignee_name": picked_agent.display_name if picked_agent else None,
    }


def get_queue_summary(
    db: Session, catalog_id: uuid.UUID, current_user: User | None = None
) -> dict[str, Any]:
    """Returns per-queue metrics and agent open-ticket workloads for a service catalog."""
    terminal = _terminal_status_codes(db, catalog_id)
    groups = list(
        db.scalars(
            select(SupportGroup)
            .where(SupportGroup.catalog_id == catalog_id, SupportGroup.is_active.is_(True))
            .order_by(SupportGroup.support_level.asc(), SupportGroup.name.asc())
        )
    )

    open_tickets = list(
        db.scalars(
            select(Ticket).where(
                Ticket.catalog_id == catalog_id,
                Ticket.status_code.notin_(terminal),
            )
        )
    )

    # Aggregate open counts per group and per assignee
    group_open: dict[uuid.UUID, int] = {}
    group_unassigned: dict[uuid.UUID, int] = {}
    group_breached: dict[uuid.UUID, int] = {}
    assignee_open: dict[uuid.UUID, int] = {}
    unassigned_group_open = 0
    my_open = 0

    for t in open_tickets:
        if t.assignee_id is not None:
            assignee_open[t.assignee_id] = assignee_open.get(t.assignee_id, 0) + 1
            if current_user is not None and t.assignee_id == current_user.id:
                my_open += 1
        if t.support_group_id is None:
            unassigned_group_open += 1
        else:
            gid = t.support_group_id
            group_open[gid] = group_open.get(gid, 0) + 1
            if t.assignee_id is None:
                group_unassigned[gid] = group_unassigned.get(gid, 0) + 1
            if t.sla_resolution_breached or t.sla_response_breached:
                group_breached[gid] = group_breached.get(gid, 0) + 1

    group_ids = [g.id for g in groups]
    members_map: dict[uuid.UUID, list[dict[str, Any]]] = {gid: [] for gid in group_ids}
    if group_ids:
        mem_rows = db.execute(
            select(SupportGroupMember, User)
            .join(User, User.id == SupportGroupMember.user_id)
            .where(SupportGroupMember.group_id.in_(group_ids))
            .order_by(SupportGroupMember.created_at.asc(), User.display_name.asc())
        ).all()
        for mem, usr in mem_rows:
            members_map[mem.group_id].append(
                {
                    "user_id": str(usr.id),
                    "upn": usr.upn,
                    "display_name": usr.display_name,
                    "is_lead": mem.is_lead,
                    "is_active": usr.is_active,
                    "open_tickets": assignee_open.get(usr.id, 0),
                }
            )

    queues_out = [
        {
            "id": str(g.id),
            "code": g.code,
            "name": g.name,
            "description": g.description,
            "support_level": g.support_level,
            "assignment_mode": g.assignment_mode,
            "open_count": group_open.get(g.id, 0),
            "unassigned_count": group_unassigned.get(g.id, 0),
            "breached_count": group_breached.get(g.id, 0),
            "member_count": len(members_map.get(g.id, [])),
            "members": members_map.get(g.id, []),
        }
        for g in groups
    ]

    return {
        "catalog_id": str(catalog_id),
        "total_open_count": len(open_tickets),
        "unassigned_group_open_count": unassigned_group_open,
        "my_open_count": my_open,
        "queues": queues_out,
    }
