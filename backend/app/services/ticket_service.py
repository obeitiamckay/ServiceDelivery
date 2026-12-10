import secrets
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    CatalogSchedule,
    CsatSurveyConfig,
    LifecycleAuditEvent,
    Role,
    ServiceCatalog,
    StatusTransition,
    SupportGroup,
    SystemSetting,
    Ticket,
    TicketComment,
    TicketPriority,
    TicketSequence,
    TicketStatus,
    TicketTask,
    TicketTransitionLog,
    User,
    UserCatalogRole,
)
from app.services.assignment_service import auto_assign_ticket
from app.services.kb_cmdb_service import auto_link_ticket_cis
from app.services.numbering_service import next_atomic_number
from app.services.schedule_calculator import (
    compute_sla_seconds,
    compute_working_seconds,
    is_within_working_hours,
)
from app.services.sla_policy_service import apply_sla_policy_to_ticket

TRANSITION_FIELD_SPECS: dict[str, dict[str, str]] = {
    "root_cause": {"label": "Causa raíz", "type": "textarea"},
    "solution": {"label": "Solución aplicada", "type": "textarea"},
    "cancel_reason": {"label": "Motivo de cancelación", "type": "textarea"},
    "hold_reason": {"label": "Motivo de espera", "type": "textarea"},
    "estimated_resume_at": {"label": "Fecha estimada de reanudación", "type": "datetime"},
    "reopen_reason": {"label": "Motivo de reapertura", "type": "textarea"},
}


class TechnicianCannotCloseError(PermissionError):
    pass


class TransitionRoleForbiddenError(PermissionError):
    pass


class InvalidTicketTransitionError(ValueError):
    pass


class MissingTransitionFieldsError(ValueError):
    def __init__(self, missing_fields: list[str], missing_labels: list[str], target_name: str) -> None:
        self.missing_fields = missing_fields
        self.missing_labels = missing_labels
        super().__init__(
            f"Campos obligatorios faltantes para pasar a '{target_name}': "
            + ", ".join(missing_labels)
        )


class MissingRequiredTriageFieldsError(ValueError):
    def __init__(self, missing_fields: list[str]) -> None:
        self.missing_fields = missing_fields
        super().__init__("Campos obligatorios faltantes: " + ", ".join(missing_fields))


class TicketNotFoundError(LookupError):
    pass


def _parse_iso_datetime(raw: Any) -> datetime | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    try:
        s = str(raw).strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise InvalidTicketTransitionError(
            f"Formato de fecha inválido para 'estimated_resume_at': {raw}"
        ) from exc


def compute_sla_flag(
    ticket: Ticket,
    thresholds: dict[str, Any] | None = None,
    *,
    status_cfg: TicketStatus | None = None,
    schedule: CatalogSchedule | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    cfg = thresholds or {}
    red_pct = float(cfg.get("red_pct", 100.0))
    orange_pct = float(cfg.get("orange_pct", 75.0))
    yellow_pct = float(cfg.get("yellow_pct", 50.0))

    is_paused = (
        status_cfg.clock_behavior == "paused"
        if status_cfg is not None
        else ticket.sla_paused_at is not None
    )
    elapsed_working = ticket.sla_elapsed_working_seconds
    if status_cfg is not None and status_cfg.clock_behavior == "running" and now is not None:
        elapsed_working += compute_working_seconds(ticket.last_state_changed_at, now, schedule)

    target_seconds = max(1, ticket.sla_target_minutes * 60)
    pct = round((elapsed_working / target_seconds) * 100, 1)
    if pct >= red_pct:
        flag = "red"
        label = "Vencido"
    elif pct >= orange_pct:
        flag = "orange"
        label = "Por vencer"
    elif pct >= yellow_pct:
        flag = "yellow"
        label = "En seguimiento"
    else:
        flag = "green"
        label = "En tiempo"

    return {
        "percent": pct,
        "flag": flag,
        "label": "En pausa" if is_paused else label,
        "is_paused": is_paused,
        "paused_since": ticket.sla_paused_at.isoformat() if ticket.sla_paused_at else None,
        "paused_total_seconds": ticket.sla_paused_total_seconds,
        "target_minutes": ticket.sla_target_minutes,
        "elapsed_working_seconds": elapsed_working,
    }


def compute_ticket_live_kpis(
    ticket: Ticket,
    *,
    status_cfg: TicketStatus | None = None,
    schedule: CatalogSchedule | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Computes live per-ticket KPI timers and user-defined Workload / Utilization / Effectiveness."""
    ts = now or datetime.now(timezone.utc)
    daily_work_hours = float(getattr(schedule, "daily_work_hours", 7.5) or 7.5)
    daily_sec = max(1.0, daily_work_hours * 3600.0)

    clock_behavior = status_cfg.clock_behavior if status_cfg is not None else "stopped"
    tracks_metric = status_cfg.tracks_metric if status_cfg is not None else "none"
    is_terminal = bool(status_cfg.is_terminal) if status_cfg is not None else ticket.status_code in ("cerrado", "cancelado")

    delta_work_sec = 0
    is_ticking_now = False
    if (
        not is_terminal
        and clock_behavior in ("running", "paused")
        and tracks_metric in ("time_to_assign", "active_handling", "wait_user", "wait_vendor")
        and ticket.last_state_changed_at is not None
    ):
        last_dt = (
            ticket.last_state_changed_at
            if ticket.last_state_changed_at.tzinfo
            else ticket.last_state_changed_at.replace(tzinfo=timezone.utc)
        )
        delta_work_sec = compute_working_seconds(last_dt, ts, schedule)
        is_ticking_now = is_within_working_hours(ts, schedule)

    live_assign = int(ticket.time_to_assign_seconds or 0) + (
        delta_work_sec if tracks_metric == "time_to_assign" else 0
    )
    live_active = int(ticket.active_handling_seconds or 0) + (
        delta_work_sec if tracks_metric == "active_handling" else 0
    )
    live_wait_user = int(ticket.wait_user_seconds or 0) + (
        delta_work_sec if tracks_metric == "wait_user" else 0
    )
    live_wait_vendor = int(ticket.wait_vendor_seconds or 0) + (
        delta_work_sec if tracks_metric == "wait_vendor" else 0
    )

    sla_target_min = int(ticket.sla_target_minutes or 0)
    sla_target_sec = max(0, sla_target_min * 60)
    workload_sec = max(0, sla_target_sec - live_assign)

    work_time_hours = round(live_active / 3600.0, 2)
    workload_hours = round(workload_sec / 3600.0, 2)
    utilization_pct = round((live_active / daily_sec) * 100.0, 1)
    workload_pct = round((workload_sec / daily_sec) * 100.0, 1)
    effectiveness_pct = round((workload_sec / live_active) * 100.0, 1) if live_active > 0 else None

    return {
        "computed_at": ts.isoformat(),
        "daily_work_hours": daily_work_hours,
        "clock_behavior": clock_behavior,
        "active_metric": tracks_metric,
        "is_ticking_now": is_ticking_now,
        "within_working_hours": is_within_working_hours(ts, schedule),
        "sla_target_minutes": sla_target_min,
        "time_to_assign_seconds": live_assign,
        "active_handling_seconds": live_active,
        "wait_user_seconds": live_wait_user,
        "wait_vendor_seconds": live_wait_vendor,
        "work_time_hours": work_time_hours,
        "workload_seconds": workload_sec,
        "workload_hours": workload_hours,
        "utilization_pct": utilization_pct,
        "workload_pct": workload_pct,
        "effectiveness_pct": effectiveness_pct,
    }


class TicketService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def _next_ticket_number(self, catalog_id: uuid.UUID, ticket_type: str) -> str:
        return next_atomic_number(self.db, catalog_id, ticket_type)

    def _get_schedule(self, catalog_id: uuid.UUID) -> CatalogSchedule | None:
        return self.db.scalar(
            select(CatalogSchedule).where(CatalogSchedule.catalog_id == catalog_id)
        )

    def _get_status(self, catalog_id: uuid.UUID, code: str) -> TicketStatus | None:
        return self.db.scalar(
            select(TicketStatus).where(
                TicketStatus.catalog_id == catalog_id, TicketStatus.code == code
            )
        )

    def _get_actor_role_codes(self, ticket: Ticket, actor: User) -> set[str]:
        stmt = (
            select(Role.code)
            .join(UserCatalogRole, UserCatalogRole.role_id == Role.id)
            .where(
                UserCatalogRole.user_id == actor.id,
                (UserCatalogRole.catalog_id == ticket.catalog_id)
                | (UserCatalogRole.catalog_id.is_(None)),
            )
        )
        codes = set(self.db.scalars(stmt))
        if actor.id == ticket.requester_id:
            codes.add("end_user")
        return codes

    def _catalog_has_transition_graph(self, catalog_id: uuid.UUID) -> bool:
        count = (
            self.db.scalar(
                select(func.count())
                .select_from(StatusTransition)
                .where(
                    StatusTransition.catalog_id == catalog_id,
                    StatusTransition.is_active.is_(True),
                )
            )
            or 0
        )
        return count > 0

    def get_available_transitions(self, ticket: Ticket, actor: User) -> list[dict[str, Any]]:
        statuses = {
            s.code: s
            for s in self.db.scalars(
                select(TicketStatus)
                .where(
                    TicketStatus.catalog_id == ticket.catalog_id,
                    TicketStatus.is_active.is_(True),
                )
                .order_by(TicketStatus.sort_order.asc())
            )
        }
        prev_status = statuses.get(ticket.status_code)
        actor_roles = self._get_actor_role_codes(ticket, actor)

        if self._catalog_has_transition_graph(ticket.catalog_id):
            outgoing = list(
                self.db.scalars(
                    select(StatusTransition)
                    .where(
                        StatusTransition.catalog_id == ticket.catalog_id,
                        StatusTransition.from_status_code == ticket.status_code,
                        StatusTransition.is_active.is_(True),
                    )
                    .order_by(StatusTransition.sort_order.asc())
                )
            )
            result: list[dict[str, Any]] = []
            for tr in outgoing:
                target = statuses.get(tr.to_status_code)
                if target is None:
                    continue
                if tr.allowed_role_codes:
                    if "admin_global" not in actor_roles and not (
                        actor_roles & set(tr.allowed_role_codes)
                    ):
                        continue
                # Respect end-user close rule for direct transitions
                if (
                    tr.to_status_code == "cerrado"
                    and prev_status
                    and prev_status.require_end_user_close
                    and actor.id != ticket.requester_id
                ):
                    continue
                req_keys = list(tr.required_fields or [])
                if (target.is_reopen_status or target.code == "reabierto") and "reopen_reason" not in req_keys:
                    req_keys.append("reopen_reason")
                result.append(
                    {
                        "id": str(tr.id),
                        "from_status_code": tr.from_status_code,
                        "to_status_code": tr.to_status_code,
                        "to_status_name": target.name,
                        "to_status_color": target.color,
                        "to_clock_behavior": target.clock_behavior,
                        "label": tr.label,
                        "allowed_role_codes": tr.allowed_role_codes or [],
                        "required_fields": [
                            {
                                "key": k,
                                "label": TRANSITION_FIELD_SPECS.get(k, {}).get("label", k),
                                "type": TRANSITION_FIELD_SPECS.get(k, {}).get("type", "text"),
                            }
                            for k in req_keys
                        ],
                    }
                )
            return result

        # Fallback when catalog has no configured transition graph yet
        if prev_status and prev_status.is_terminal:
            targets = [s for s in statuses.values() if s.is_reopen_status or s.code == "reabierto"]
        else:
            targets = [s for s in statuses.values() if s.code != ticket.status_code]

        fallback_result: list[dict[str, Any]] = []
        for target in targets:
            if (
                target.code == "cerrado"
                and prev_status
                and prev_status.require_end_user_close
                and actor.id != ticket.requester_id
            ):
                continue
            req_keys = ["reopen_reason"] if (target.is_reopen_status or target.code == "reabierto") else []
            fallback_result.append(
                {
                    "id": None,
                    "from_status_code": ticket.status_code,
                    "to_status_code": target.code,
                    "to_status_name": target.name,
                    "to_status_color": target.color,
                    "to_clock_behavior": target.clock_behavior,
                    "label": f"Pasar a {target.name}",
                    "allowed_role_codes": [],
                    "required_fields": [
                        {
                            "key": k,
                            "label": TRANSITION_FIELD_SPECS.get(k, {}).get("label", k),
                            "type": TRANSITION_FIELD_SPECS.get(k, {}).get("type", "text"),
                        }
                        for k in req_keys
                    ],
                }
            )
        return fallback_result

    def _accumulate_elapsed(
        self, ticket: Ticket, now: datetime
    ) -> tuple[int, int, TicketStatus | None]:
        prev_status = self._get_status(ticket.catalog_id, ticket.status_code)
        schedule = self._get_schedule(ticket.catalog_id)
        cal_sec = max(0, int((now - ticket.last_state_changed_at).total_seconds()))
        work_sec = compute_working_seconds(ticket.last_state_changed_at, now, schedule)
        sla_sec = compute_sla_seconds(
            ticket.last_state_changed_at, now, schedule, ticket.sla_calendar_mode
        )

        metric = prev_status.tracks_metric if prev_status else "none"
        if metric == "time_to_assign":
            ticket.time_to_assign_seconds += work_sec
        elif metric == "active_handling":
            ticket.active_handling_seconds += work_sec
        elif metric == "wait_user":
            ticket.wait_user_seconds += work_sec
        elif metric == "wait_vendor":
            ticket.wait_vendor_seconds += work_sec

        if prev_status and prev_status.clock_behavior == "running":
            ticket.sla_elapsed_working_seconds += sla_sec
            if ticket.first_response_at is None:
                ticket.sla_response_elapsed_seconds += sla_sec
        elif prev_status and prev_status.clock_behavior == "paused":
            # Real SLA pause: working time is recorded in pause accumulator, never in SLA elapsed
            ticket.sla_paused_total_seconds += sla_sec

        return cal_sec, work_sec, prev_status

    def record_first_response(
        self, ticket: Ticket, *, actor: User, now: datetime | None = None
    ) -> None:
        """Marks first agent response once and freezes the Response SLA clock."""
        if ticket.first_response_at is not None or actor.id == ticket.requester_id:
            return
        ts = now or datetime.now(timezone.utc)
        prev_status = self._get_status(ticket.catalog_id, ticket.status_code)
        if prev_status and prev_status.clock_behavior == "running":
            schedule = self._get_schedule(ticket.catalog_id)
            delta = compute_sla_seconds(
                ticket.last_state_changed_at, ts, schedule, ticket.sla_calendar_mode
            )
            ticket.sla_response_elapsed_seconds += delta
        ticket.first_response_at = ts
        if ticket.sla_response_elapsed_seconds > (ticket.sla_response_target_minutes or 60) * 60:
            ticket.sla_response_breached = True
        self.db.add(
            LifecycleAuditEvent(
                catalog_id=ticket.catalog_id,
                entity_type="ticket",
                entity_id=str(ticket.id),
                event_type="ticket.first_response_recorded",
                actor_id=str(actor.id),
                actor_name=actor.display_name,
                new_state={
                    "first_response_at": ts.isoformat(),
                    "sla_response_elapsed_seconds": ticket.sla_response_elapsed_seconds,
                    "sla_response_breached": ticket.sla_response_breached,
                },
                occurred_at=ts,
            )
        )

    def create_ticket(
        self,
        *,
        catalog_id: uuid.UUID,
        ticket_type: str,
        title: str,
        description: str,
        requester: User,
        priority_code: str = "media",
        category_id: uuid.UUID | None = None,
        service_item_id: uuid.UUID | None = None,
        support_group_id: uuid.UUID | None = None,
        client_ip: str | None = None,
        device_name: str | None = None,
        custom_fields: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> Ticket:
        ts = now or datetime.now(timezone.utc)
        prio = self.db.scalar(
            select(TicketPriority).where(
                TicketPriority.catalog_id == catalog_id,
                TicketPriority.code == priority_code,
            )
        )
        sla_minutes = prio.resolution_target_minutes if prio else 480
        resp_minutes = prio.response_target_minutes if prio else 60
        number = self._next_ticket_number(catalog_id, ticket_type)

        initial_status = self.db.scalar(
            select(TicketStatus).where(
                TicketStatus.catalog_id == catalog_id,
                TicketStatus.is_initial.is_(True),
                TicketStatus.is_reopen_status.is_(False),
                TicketStatus.is_terminal.is_(False),
                TicketStatus.code != "reabierto",
                TicketStatus.is_active.is_(True),
            )
        )
        initial_status_code = initial_status.code if initial_status else "nuevo"

        # Inherit default support group from category/subcategory when not explicitly provided
        resolved_group_id = support_group_id
        if resolved_group_id is None and category_id is not None:
            from app.db.models import TicketCategory

            cat_obj = self.db.scalar(select(TicketCategory).where(TicketCategory.id == category_id))
            if cat_obj is not None and cat_obj.default_support_group_id is not None:
                resolved_group_id = cat_obj.default_support_group_id

        # Enrich requester AD profile & device/IP (read-only)
        from app.db.models import AdComputer, CmdbAsset

        manager_name: str | None = None
        if requester.manager_user_id is not None:
            mgr = self.db.scalar(select(User).where(User.id == requester.manager_user_id))
            if mgr is not None:
                manager_name = mgr.display_name

        matched_computer: AdComputer | None = self.db.scalar(
            select(AdComputer).where(AdComputer.owner_user_id == requester.id).limit(1)
        )
        if matched_computer is None and requester.device_name:
            matched_computer = self.db.scalar(
                select(AdComputer).where(AdComputer.cn == requester.device_name).limit(1)
            )
        owned_asset: CmdbAsset | None = self.db.scalar(
            select(CmdbAsset)
            .where(CmdbAsset.owner_user_id == requester.id, CmdbAsset.status == "activo")
            .limit(1)
        )

        is_generic_dev = (
            not device_name
            or device_name.startswith("PC-127.")
            or device_name.startswith("PC-::1")
            or device_name.startswith("PC-10.")
            or device_name.startswith("PC-192.")
            or device_name.startswith("PC-172.")
        )
        effective_device = device_name
        if is_generic_dev:
            effective_device = (
                requester.device_name
                or (matched_computer.cn if matched_computer else None)
                or (owned_asset.name if owned_asset else None)
                or device_name
            )
        is_loopback_ip = not client_ip or client_ip in ("127.0.0.1", "::1", "localhost")
        effective_ip = client_ip
        if is_loopback_ip:
            effective_ip = (
                requester.device_ip
                or (matched_computer.ip_address if matched_computer else None)
                or client_ip
            )

        # Backfill user profile with real observed non-loopback device/IP if empty
        if effective_device and not requester.device_name and not effective_device.startswith("PC-127."):
            requester.device_name = effective_device
        if effective_ip and not requester.device_ip and effective_ip not in ("127.0.0.1", "::1", "localhost"):
            requester.device_ip = effective_ip

        ticket = Ticket(
            catalog_id=catalog_id,
            ticket_number=number,
            ticket_type=ticket_type,
            title=title,
            description=description,
            status_code=initial_status_code,
            priority_code=priority_code,
            category_id=category_id,
            service_item_id=service_item_id,
            support_group_id=resolved_group_id,
            requester_id=requester.id,
            approver_id=requester.manager_user_id,
            client_ip=effective_ip,
            device_name=effective_device,
            computer_id=matched_computer.id if matched_computer else None,
            requester_department=requester.department,
            requester_location=requester.location,
            requester_email=requester.email or requester.upn,
            requester_ip_phone=requester.ip_phone,
            requester_manager_name=manager_name,
            custom_fields=custom_fields or {},
            sla_target_minutes=sla_minutes,
            sla_response_target_minutes=resp_minutes,
            resolution_token=secrets.token_urlsafe(24),
            last_state_changed_at=ts,
            created_at=ts,
            updated_at=ts,
        )
        # Apply best matching SLA Policy (by service, category, location/department, VIP, or default)
        apply_sla_policy_to_ticket(self.db, ticket, requester)
        self.db.add(ticket)
        self.db.flush()

        self.db.add(
            LifecycleAuditEvent(
                catalog_id=catalog_id,
                entity_type="ticket",
                entity_id=str(ticket.id),
                event_type="ticket.created",
                actor_id=str(requester.id),
                actor_name=requester.display_name,
                new_state={
                    "ticket_number": ticket.ticket_number,
                    "status_code": initial_status_code,
                    "priority_code": priority_code,
                    "client_ip": client_ip,
                    "device_name": device_name,
                },
                elapsed_calendar_seconds=0,
                elapsed_working_seconds=0,
                occurred_at=ts,
            )
        )
        self.db.flush()
        # Apply configurable assignment rules and queue auto-assignment (round-robin / least-loaded)
        auto_assign_ticket(self.db, ticket, requester, now=ts)
        # Phase 6: Automatically link matching CMDB CIs (by device_name, asset_tag mention, or owner)
        auto_link_ticket_cis(self.db, ticket, requester, now=ts)
        return ticket

    def assign_ticket(
        self,
        ticket: Ticket,
        *,
        assignee_id: uuid.UUID | None = None,
        support_group_id: uuid.UUID | None = None,
        actor: User,
        now: datetime | None = None,
    ) -> Ticket:
        ts = now or datetime.now(timezone.utc)
        prev_assignee = str(ticket.assignee_id) if ticket.assignee_id else None
        prev_group = str(ticket.support_group_id) if ticket.support_group_id else None
        prev_status = ticket.status_code
        cal_sec, work_sec, _ = self._accumulate_elapsed(ticket, ts)

        if support_group_id is not None:
            grp = self.db.scalar(
                select(SupportGroup).where(
                    SupportGroup.id == support_group_id,
                    SupportGroup.catalog_id == ticket.catalog_id,
                )
            )
            if grp is not None:
                ticket.support_group_id = grp.id
                ticket.support_level = grp.support_level

        if assignee_id is not None:
            ticket.assignee_id = assignee_id
        ticket.assignment_method = "manual"

        if assignee_id is not None and ticket.status_code == "nuevo":
            ticket.status_code = "en_progreso"
            if ticket.first_response_at is None and actor.id != ticket.requester_id:
                ticket.first_response_at = ts
                if ticket.sla_response_elapsed_seconds > (ticket.sla_response_target_minutes or 60) * 60:
                    ticket.sla_response_breached = True
            self.db.add(
                TicketTransitionLog(
                    ticket_id=ticket.id,
                    catalog_id=ticket.catalog_id,
                    from_status_code=prev_status,
                    to_status_code="en_progreso",
                    transition_label="Asignación manual a En Progreso",
                    actor_id=actor.id,
                    actor_name=actor.display_name,
                    actor_upn=actor.upn,
                    captured_fields={"assignee_id": str(assignee_id)},
                    sla_was_paused=False,
                    elapsed_calendar_seconds=cal_sec,
                    elapsed_working_seconds=work_sec,
                    occurred_at=ts,
                )
            )
        ticket.last_state_changed_at = ts
        ticket.updated_at = ts

        self.db.add(
            LifecycleAuditEvent(
                catalog_id=ticket.catalog_id,
                entity_type="ticket",
                entity_id=str(ticket.id),
                event_type="ticket.assigned" if prev_assignee is None else "ticket.reassigned",
                actor_id=str(actor.id),
                actor_name=actor.display_name,
                previous_state={
                    "assignee_id": prev_assignee,
                    "support_group_id": prev_group,
                    "status_code": prev_status,
                },
                new_state={
                    "assignee_id": str(ticket.assignee_id) if ticket.assignee_id else None,
                    "support_group_id": (
                        str(ticket.support_group_id) if ticket.support_group_id else None
                    ),
                    "assignment_method": "manual",
                    "status_code": ticket.status_code,
                },
                elapsed_calendar_seconds=cal_sec,
                elapsed_working_seconds=work_sec,
                occurred_at=ts,
            )
        )
        self.db.flush()
        return ticket

    def triage_ticket(
        self,
        ticket: Ticket,
        *,
        actor: User,
        category_id: uuid.UUID | None = None,
        priority_code: str | None = None,
        impact: str | None = None,
        urgency: str | None = None,
        assignee_id: uuid.UUID | None = None,
        custom_fields: dict[str, Any] | None = None,
    ) -> Ticket:
        from app.db.models import PriorityMatrix

        prev = {
            "category_id": str(ticket.category_id) if ticket.category_id else None,
            "priority_code": ticket.priority_code,
            "impact": ticket.impact,
            "urgency": ticket.urgency,
            "assignee_id": str(ticket.assignee_id) if ticket.assignee_id else None,
        }
        if category_id is not None:
            ticket.category_id = category_id
        if impact is not None:
            ticket.impact = impact
        if urgency is not None:
            ticket.urgency = urgency

        if impact is not None or urgency is not None:
            cell = None
            if ticket.category_id is not None:
                cell = self.db.scalar(
                    select(PriorityMatrix).where(
                        PriorityMatrix.catalog_id == ticket.catalog_id,
                        PriorityMatrix.category_id == ticket.category_id,
                        PriorityMatrix.impact == ticket.impact,
                        PriorityMatrix.urgency == ticket.urgency,
                    )
                )
            if cell is None:
                cell = self.db.scalar(
                    select(PriorityMatrix).where(
                        PriorityMatrix.catalog_id == ticket.catalog_id,
                        PriorityMatrix.category_id.is_(None),
                        PriorityMatrix.impact == ticket.impact,
                        PriorityMatrix.urgency == ticket.urgency,
                    )
                )
            if cell is not None:
                ticket.priority_code = cell.priority_code
                ticket.sla_response_target_minutes = cell.sla_response_minutes
                ticket.sla_target_minutes = cell.sla_resolution_minutes

        if priority_code is not None:
            ticket.priority_code = priority_code
            prio = self.db.scalar(
                select(TicketPriority).where(
                    TicketPriority.catalog_id == ticket.catalog_id,
                    TicketPriority.code == priority_code,
                )
            )
            if prio and impact is None and urgency is None:
                ticket.sla_response_target_minutes = prio.response_target_minutes
                ticket.sla_target_minutes = prio.resolution_target_minutes

        requester = self.db.scalar(select(User).where(User.id == ticket.requester_id))
        if requester is not None:
            has_matrix_override = impact is not None or urgency is not None
            apply_sla_policy_to_ticket(
                self.db,
                ticket,
                requester,
                preserve_resolution_override=has_matrix_override,
            )
        if assignee_id is not None:
            ticket.assignee_id = assignee_id
        if custom_fields:
            ticket.custom_fields = {**(ticket.custom_fields or {}), **custom_fields}

        self.db.add(
            LifecycleAuditEvent(
                catalog_id=ticket.catalog_id,
                entity_type="ticket",
                entity_id=str(ticket.id),
                event_type="ticket.triaged",
                actor_id=str(actor.id),
                actor_name=actor.display_name,
                previous_state=prev,
                new_state={
                    "category_id": str(ticket.category_id) if ticket.category_id else None,
                    "priority_code": ticket.priority_code,
                    "impact": ticket.impact,
                    "urgency": ticket.urgency,
                    "sla_target_minutes": ticket.sla_target_minutes,
                    "assignee_id": str(ticket.assignee_id) if ticket.assignee_id else None,
                },
            )
        )
        self.db.flush()
        return ticket

    def update_ticket_sla(
        self,
        ticket: Ticket,
        *,
        actor: User,
        sla_policy_id: uuid.UUID | None = None,
        sla_response_target_minutes: int | None = None,
        sla_target_minutes: int | None = None,
        sla_calendar_mode: str | None = None,
        sla_warning_pct: int | None = None,
        reason: str | None = None,
    ) -> Ticket:
        """Manually assigns an SLA policy and/or overrides SLA targets on a ticket with full audit."""
        from app.db.models import SlaPolicy

        prev = {
            "sla_policy_id": str(ticket.sla_policy_id) if ticket.sla_policy_id else None,
            "sla_policy_name": ticket.sla_policy_name,
            "sla_calendar_mode": ticket.sla_calendar_mode,
            "sla_warning_pct": ticket.sla_warning_pct,
            "sla_response_target_minutes": ticket.sla_response_target_minutes,
            "sla_target_minutes": ticket.sla_target_minutes,
        }

        if sla_policy_id is not None:
            policy = self.db.scalar(
                select(SlaPolicy).where(
                    SlaPolicy.id == sla_policy_id,
                    SlaPolicy.catalog_id == ticket.catalog_id,
                )
            )
            if policy is None:
                raise LookupError("Política SLA no encontrada en este catálogo")
            ticket.sla_policy_id = policy.id
            ticket.sla_policy_name = policy.name
            ticket.sla_calendar_mode = policy.calendar_mode or "business_hours"
            ticket.sla_warning_pct = policy.warning_threshold_pct or 75
            targets = (policy.targets_by_priority or {}).get(ticket.priority_code) or {}
            if targets.get("response_minutes") is not None:
                ticket.sla_response_target_minutes = int(targets["response_minutes"])
            if targets.get("resolution_minutes") is not None:
                ticket.sla_target_minutes = int(targets["resolution_minutes"])

        if sla_calendar_mode is not None:
            ticket.sla_calendar_mode = sla_calendar_mode
        if sla_warning_pct is not None:
            ticket.sla_warning_pct = int(sla_warning_pct)
        if sla_response_target_minutes is not None:
            ticket.sla_response_target_minutes = max(1, int(sla_response_target_minutes))
        if sla_target_minutes is not None:
            ticket.sla_target_minutes = max(1, int(sla_target_minutes))

        # Re-evaluate breach flags cleanly against the updated targets
        if ticket.first_response_at is None:
            ticket.sla_response_breached = (
                ticket.sla_response_elapsed_seconds >= max(1, ticket.sla_response_target_minutes) * 60
            )
        if ticket.status_code not in ("resuelto", "cerrado", "cancelado"):
            ticket.sla_resolution_breached = (
                ticket.sla_elapsed_working_seconds >= max(1, ticket.sla_target_minutes) * 60
            )

        now_ts = datetime.now(timezone.utc)
        ticket.updated_at = now_ts

        self.db.add(
            LifecycleAuditEvent(
                catalog_id=ticket.catalog_id,
                entity_type="ticket",
                entity_id=str(ticket.id),
                event_type="ticket.sla_updated",
                actor_id=str(actor.id),
                actor_name=actor.display_name,
                previous_state=prev,
                new_state={
                    "sla_policy_id": str(ticket.sla_policy_id) if ticket.sla_policy_id else None,
                    "sla_policy_name": ticket.sla_policy_name,
                    "sla_calendar_mode": ticket.sla_calendar_mode,
                    "sla_warning_pct": ticket.sla_warning_pct,
                    "sla_response_target_minutes": ticket.sla_response_target_minutes,
                    "sla_target_minutes": ticket.sla_target_minutes,
                    "reason": (reason or "").strip() or None,
                },
                occurred_at=now_ts,
            )
        )
        self.db.flush()
        return ticket

    def _validate_required_triage_fields(self, ticket: Ticket) -> None:
        catalog = self.db.scalar(
            select(ServiceCatalog).where(ServiceCatalog.id == ticket.catalog_id)
        )
        required_fields: list[str] = (
            (catalog.config or {}).get("required_on_triage", []) if catalog else []
        )
        if not required_fields:
            return
        missing: list[str] = []
        for field in required_fields:
            if field == "category_id" and ticket.category_id is None:
                missing.append("category_id")
            elif field == "assignee_id" and ticket.assignee_id is None:
                missing.append("assignee_id")
            elif field == "priority_code" and not ticket.priority_code:
                missing.append("priority_code")
            elif field not in ("category_id", "assignee_id", "priority_code"):
                val = (ticket.custom_fields or {}).get(field)
                if val is None or val == "":
                    missing.append(field)
        if missing:
            raise MissingRequiredTriageFieldsError(missing)

    def transition_status(
        self,
        ticket: Ticket,
        *,
        target_status_code: str,
        actor: User,
        now: datetime | None = None,
        allow_end_user_close: bool = False,
        transition_fields: dict[str, Any] | None = None,
        bypass_graph_rules: bool = False,
    ) -> Ticket:
        ts = now or datetime.now(timezone.utc)
        target_status = self._get_status(ticket.catalog_id, target_status_code)
        if target_status is None or not target_status.is_active:
            raise InvalidTicketTransitionError(f"Estado '{target_status_code}' no existe o está inactivo")

        prev_status_code = ticket.status_code
        prev_status = self._get_status(ticket.catalog_id, prev_status_code)

        if prev_status_code == target_status_code:
            raise InvalidTicketTransitionError(
                f"El ticket ya se encuentra en el estado '{target_status.name}'."
            )

        # Strict rule: technician cannot close a ticket when status requires end-user close
        if (
            target_status_code == "cerrado"
            and prev_status
            and prev_status.require_end_user_close
            and not allow_end_user_close
        ):
            raise TechnicianCannotCloseError(
                "El técnico no puede cerrar el ticket directamente; "
                "el usuario final debe aprobar y cerrar desde su enlace o esperar auto-cierre (48h)."
            )

        # Enforce configurable transition graph (Phase 1)
        transition_cfg: StatusTransition | None = None
        required_fields: list[str] = []
        has_graph = self._catalog_has_transition_graph(ticket.catalog_id)

        if has_graph and not bypass_graph_rules:
            transition_cfg = self.db.scalar(
                select(StatusTransition).where(
                    StatusTransition.catalog_id == ticket.catalog_id,
                    StatusTransition.from_status_code == prev_status_code,
                    StatusTransition.to_status_code == target_status_code,
                    StatusTransition.is_active.is_(True),
                )
            )
            if transition_cfg is None:
                allowed_outgoing = list(
                    self.db.scalars(
                        select(StatusTransition.to_status_code).where(
                            StatusTransition.catalog_id == ticket.catalog_id,
                            StatusTransition.from_status_code == prev_status_code,
                            StatusTransition.is_active.is_(True),
                        )
                    )
                )
                prev_label = prev_status.name if prev_status else prev_status_code
                allowed_str = ", ".join(allowed_outgoing) if allowed_outgoing else "ninguna"
                raise InvalidTicketTransitionError(
                    f"Transición no permitida de '{prev_label}' ({prev_status_code}) a "
                    f"'{target_status.name}' ({target_status_code}). "
                    f"Destinos permitidos desde '{prev_label}': {allowed_str}."
                )

            if transition_cfg.allowed_role_codes:
                actor_roles = self._get_actor_role_codes(ticket, actor)
                if "admin_global" not in actor_roles and not (
                    actor_roles & set(transition_cfg.allowed_role_codes)
                ):
                    raise TransitionRoleForbiddenError(
                        f"Tu rol no tiene permiso para ejecutar '{transition_cfg.label}' "
                        f"(roles permitidos: {', '.join(transition_cfg.allowed_role_codes)})."
                    )

            required_fields = list(transition_cfg.required_fields or [])
        elif not bypass_graph_rules and prev_status and prev_status.is_terminal:
            if not (target_status.is_reopen_status or target_status_code == "reabierto"):
                raise InvalidTicketTransitionError(
                    f"No se puede cambiar desde el estado terminal '{prev_status.name}' "
                    f"a '{target_status.name}'."
                )

        is_reopen = bool(target_status.is_reopen_status or target_status_code == "reabierto")
        if is_reopen and not bypass_graph_rules and "reopen_reason" not in required_fields:
            required_fields.append("reopen_reason")

        # Validate required fields for this transition
        provided = dict(transition_fields or {})
        if required_fields and not bypass_graph_rules:
            missing_keys: list[str] = []
            missing_labels: list[str] = []
            for key in required_fields:
                val = provided.get(key)
                if val is None or (isinstance(val, str) and not val.strip()):
                    missing_keys.append(key)
                    missing_labels.append(TRANSITION_FIELD_SPECS.get(key, {}).get("label", key))
            if missing_keys:
                raise MissingTransitionFieldsError(missing_keys, missing_labels, target_status.name)

        # Enforce parameterizable required triage fields when moving into active work/resolution
        if target_status_code in ("en_progreso", "resuelto") and not bypass_graph_rules:
            self._validate_required_triage_fields(ticket)

        # Phase 5: Configurable block when resolving a ticket with open subtasks
        if target_status_code == "resuelto" and not bypass_graph_rules:
            prod_cfg = self.db.scalar(
                select(CsatSurveyConfig).where(CsatSurveyConfig.catalog_id == ticket.catalog_id)
            )
            if prod_cfg and prod_cfg.block_resolve_with_open_tasks:
                open_tasks = (
                    self.db.scalar(
                        select(func.count())
                        .select_from(TicketTask)
                        .where(
                            TicketTask.ticket_id == ticket.id,
                            TicketTask.status.in_(["pendiente", "en_progreso"]),
                        )
                    )
                    or 0
                )
                if open_tasks > 0:
                    raise InvalidTicketTransitionError(
                        f"No se puede resolver el ticket porque tiene {open_tasks} tarea(s) abierta(s) pendiente(s). "
                        "Completa o cancela las tareas antes de resolver."
                    )

        # Parse & normalize captured fields before mutating ticket
        captured: dict[str, Any] = {}
        if "root_cause" in provided and provided["root_cause"]:
            ticket.root_cause = str(provided["root_cause"]).strip()
            captured["root_cause"] = ticket.root_cause
        if "solution" in provided and provided["solution"]:
            ticket.solution = str(provided["solution"]).strip()
            captured["solution"] = ticket.solution
        if "cancel_reason" in provided and provided["cancel_reason"]:
            ticket.cancel_reason = str(provided["cancel_reason"]).strip()
            captured["cancel_reason"] = ticket.cancel_reason
        if "hold_reason" in provided and provided["hold_reason"]:
            ticket.hold_reason = str(provided["hold_reason"]).strip()
            captured["hold_reason"] = ticket.hold_reason
        if "estimated_resume_at" in provided and provided["estimated_resume_at"] is not None:
            parsed_eta = _parse_iso_datetime(provided["estimated_resume_at"])
            ticket.estimated_resume_at = parsed_eta
            if parsed_eta is not None:
                captured["estimated_resume_at"] = parsed_eta.isoformat()
        if "reopen_reason" in provided and provided["reopen_reason"]:
            captured["reopen_reason"] = str(provided["reopen_reason"]).strip()

        extra_custom = {
            k: v
            for k, v in provided.items()
            if k not in TRANSITION_FIELD_SPECS and v is not None and v != ""
        }
        if extra_custom:
            ticket.custom_fields = {**(ticket.custom_fields or {}), **extra_custom}
            captured.update(extra_custom)

        # Accumulate elapsed times & handle real SLA pause
        sla_was_paused = bool(prev_status and prev_status.clock_behavior == "paused")
        cal_sec, work_sec, _ = self._accumulate_elapsed(ticket, ts)

        ticket.status_code = target_status_code
        ticket.last_state_changed_at = ts
        ticket.updated_at = ts

        # Record first agent response when transitioning into active work/resolution
        if (
            target_status_code in ("en_progreso", "resuelto")
            and ticket.first_response_at is None
            and actor.id != ticket.requester_id
        ):
            ticket.first_response_at = ts
            if ticket.sla_response_elapsed_seconds > (ticket.sla_response_target_minutes or 60) * 60:
                ticket.sla_response_breached = True

        if target_status.clock_behavior == "paused":
            ticket.sla_paused_at = ts
        else:
            ticket.sla_paused_at = None
            if sla_was_paused:
                ticket.hold_reason = None
                ticket.estimated_resume_at = None

        if target_status_code == "resuelto":
            ticket.resolved_at = ts
            if ticket.sla_elapsed_working_seconds > (ticket.sla_target_minutes or 480) * 60:
                ticket.sla_resolution_breached = True
        elif target_status_code == "cerrado":
            ticket.closed_at = ts
        elif target_status_code == "cancelado":
            ticket.excluded_from_stats = True
        elif is_reopen:
            ticket.reopen_count += 1
            ticket.last_reopen_reason = captured.get("reopen_reason") or ticket.last_reopen_reason
            ticket.resolved_at = None
            ticket.closed_at = None
            ticket.excluded_from_stats = False

        # Record structured transition audit log (Phase 1)
        self.db.add(
            TicketTransitionLog(
                ticket_id=ticket.id,
                catalog_id=ticket.catalog_id,
                from_status_code=prev_status_code,
                to_status_code=target_status_code,
                transition_label=transition_cfg.label if transition_cfg else target_status.name,
                actor_id=actor.id,
                actor_name=actor.display_name,
                actor_upn=actor.upn,
                captured_fields=captured,
                sla_was_paused=sla_was_paused,
                elapsed_calendar_seconds=cal_sec,
                elapsed_working_seconds=work_sec,
                occurred_at=ts,
            )
        )

        # Record lifecycle timeline audit event
        self.db.add(
            LifecycleAuditEvent(
                catalog_id=ticket.catalog_id,
                entity_type="ticket",
                entity_id=str(ticket.id),
                event_type="ticket.reopened" if is_reopen else "ticket.status_changed",
                actor_id=str(actor.id),
                actor_name=actor.display_name,
                previous_state={
                    "status_code": prev_status_code,
                    "sla_paused": sla_was_paused,
                },
                new_state={
                    "status_code": target_status_code,
                    "excluded_from_stats": ticket.excluded_from_stats,
                    "sla_paused": target_status.clock_behavior == "paused",
                    "reopen_count": ticket.reopen_count,
                    "captured_fields": captured,
                },
                elapsed_calendar_seconds=cal_sec,
                elapsed_working_seconds=work_sec,
                occurred_at=ts,
            )
        )
        self.db.flush()
        return ticket

    def end_user_resolution_action(
        self,
        ticket: Ticket,
        *,
        actor: User,
        action: str,
        comment_body: str | None = None,
        now: datetime | None = None,
    ) -> Ticket:
        if ticket.status_code != "resuelto":
            raise InvalidTicketTransitionError(
                "Solo los tickets en estado 'Resuelto' pueden aprobarse o rechazarse."
            )
        if actor.id != ticket.requester_id:
            raise TechnicianCannotCloseError(
                "Solo el usuario final solicitante puede aprobar o rechazar la solución."
            )

        ts = now or datetime.now(timezone.utc)
        if comment_body:
            self.db.add(
                TicketComment(
                    ticket_id=ticket.id,
                    author_id=actor.id,
                    body=comment_body,
                    is_internal=False,
                    created_at=ts,
                )
            )

        if action == "approve_close":
            return self.transition_status(
                ticket,
                target_status_code="cerrado",
                actor=actor,
                now=ts,
                allow_end_user_close=True,
            )
        if action == "reject_not_resolved":
            reopen_status = self.db.scalar(
                select(TicketStatus).where(
                    TicketStatus.catalog_id == ticket.catalog_id,
                    TicketStatus.is_active.is_(True),
                    (TicketStatus.is_reopen_status.is_(True)) | (TicketStatus.code == "reabierto"),
                )
            )
            if reopen_status is not None:
                updated = self.transition_status(
                    ticket,
                    target_status_code=reopen_status.code,
                    actor=actor,
                    now=ts,
                    transition_fields={
                        "reopen_reason": (comment_body or "").strip()
                        or "Solución rechazada por el usuario solicitante"
                    },
                )
            else:
                updated = self.transition_status(
                    ticket,
                    target_status_code="en_progreso",
                    actor=actor,
                    now=ts,
                    bypass_graph_rules=True,
                )
            self.db.add(
                LifecycleAuditEvent(
                    catalog_id=ticket.catalog_id,
                    entity_type="ticket",
                    entity_id=str(ticket.id),
                    event_type="ticket.notify_engineer_not_resolved",
                    actor_id=str(actor.id),
                    actor_name=actor.display_name,
                    new_state={"assignee_id": str(ticket.assignee_id) if ticket.assignee_id else None},
                    occurred_at=ts,
                )
            )
            self.db.flush()
            return updated
        raise InvalidTicketTransitionError(f"Acción inválida: {action}")
