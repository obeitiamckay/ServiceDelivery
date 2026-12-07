import secrets
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    CatalogSchedule,
    LifecycleAuditEvent,
    ServiceCatalog,
    SystemSetting,
    Ticket,
    TicketComment,
    TicketPriority,
    TicketSequence,
    TicketStatus,
    User,
)
from app.services.schedule_calculator import compute_working_seconds


class TechnicianCannotCloseError(PermissionError):
    pass


class InvalidTicketTransitionError(ValueError):
    pass


class MissingRequiredTriageFieldsError(ValueError):
    def __init__(self, missing_fields: list[str]) -> None:
        self.missing_fields = missing_fields
        super().__init__("Campos obligatorios faltantes: " + ", ".join(missing_fields))


class TicketNotFoundError(LookupError):
    pass


def compute_sla_flag(
    ticket: Ticket, thresholds: dict[str, Any] | None = None
) -> dict[str, Any]:
    cfg = thresholds or {}
    red_pct = float(cfg.get("red_pct", 100.0))
    orange_pct = float(cfg.get("orange_pct", 75.0))
    yellow_pct = float(cfg.get("yellow_pct", 50.0))

    target_seconds = max(1, ticket.sla_target_minutes * 60)
    pct = round((ticket.sla_elapsed_working_seconds / target_seconds) * 100, 1)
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
        "label": label,
        "target_minutes": ticket.sla_target_minutes,
        "elapsed_working_seconds": ticket.sla_elapsed_working_seconds,
    }


class TicketService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def _next_ticket_number(self, catalog_id: uuid.UUID, ticket_type: str) -> str:
        sys_settings = self.db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
        numbering = (sys_settings.numbering_config or {}) if sys_settings else {}
        type_cfg = numbering.get(ticket_type) or {}
        default_prefix = "INC" if ticket_type == "incidente" else "SOL"
        prefix = str(type_cfg.get("prefix") or default_prefix).upper()
        padding = max(1, int(type_cfg.get("padding") or 4))

        seq = self.db.scalar(
            select(TicketSequence)
            .where(
                TicketSequence.catalog_id == catalog_id,
                TicketSequence.ticket_type == ticket_type,
            )
            .with_for_update()
        )
        if seq is None:
            seq = TicketSequence(catalog_id=catalog_id, ticket_type=ticket_type, last_number=1)
            self.db.add(seq)
        else:
            seq.last_number += 1
        self.db.flush()
        return f"{prefix}-{seq.last_number:0{padding}d}"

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

    def _accumulate_elapsed(
        self, ticket: Ticket, now: datetime
    ) -> tuple[int, int, TicketStatus | None]:
        prev_status = self._get_status(ticket.catalog_id, ticket.status_code)
        schedule = self._get_schedule(ticket.catalog_id)
        cal_sec = max(0, int((now - ticket.last_state_changed_at).total_seconds()))
        work_sec = compute_working_seconds(ticket.last_state_changed_at, now, schedule)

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
            ticket.sla_elapsed_working_seconds += work_sec

        return cal_sec, work_sec, prev_status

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
        number = self._next_ticket_number(catalog_id, ticket_type)

        initial_status = self.db.scalar(
            select(TicketStatus).where(
                TicketStatus.catalog_id == catalog_id,
                TicketStatus.is_initial.is_(True),
                TicketStatus.is_active.is_(True),
            )
        )
        initial_status_code = initial_status.code if initial_status else "nuevo"

        ticket = Ticket(
            catalog_id=catalog_id,
            ticket_number=number,
            ticket_type=ticket_type,
            title=title,
            description=description,
            status_code=initial_status_code,
            priority_code=priority_code,
            category_id=category_id,
            requester_id=requester.id,
            approver_id=requester.manager_user_id,
            client_ip=client_ip,
            device_name=device_name,
            custom_fields=custom_fields or {},
            sla_target_minutes=sla_minutes,
            resolution_token=secrets.token_urlsafe(24),
            last_state_changed_at=ts,
            created_at=ts,
            updated_at=ts,
        )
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
                    "status_code": "nuevo",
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
        return ticket

    def assign_ticket(
        self,
        ticket: Ticket,
        *,
        assignee_id: uuid.UUID,
        actor: User,
        now: datetime | None = None,
    ) -> Ticket:
        ts = now or datetime.now(timezone.utc)
        prev_assignee = str(ticket.assignee_id) if ticket.assignee_id else None
        prev_status = ticket.status_code
        cal_sec, work_sec, _ = self._accumulate_elapsed(ticket, ts)

        ticket.assignee_id = assignee_id
        if ticket.status_code == "nuevo":
            ticket.status_code = "en_progreso"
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
                previous_state={"assignee_id": prev_assignee, "status_code": prev_status},
                new_state={"assignee_id": str(assignee_id), "status_code": ticket.status_code},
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
                ticket.sla_target_minutes = prio.resolution_target_minutes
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
    ) -> Ticket:
        ts = now or datetime.now(timezone.utc)
        target_status = self._get_status(ticket.catalog_id, target_status_code)
        if target_status is None:
            raise InvalidTicketTransitionError(f"Estado '{target_status_code}' no existe")

        prev_status_code = ticket.status_code
        prev_status = self._get_status(ticket.catalog_id, prev_status_code)

        # Enforce parameterizable required triage fields when moving into active work/resolution
        if target_status_code in ("en_progreso", "resuelto"):
            self._validate_required_triage_fields(ticket)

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

        cal_sec, work_sec, _ = self._accumulate_elapsed(ticket, ts)
        ticket.status_code = target_status_code
        ticket.last_state_changed_at = ts
        ticket.updated_at = ts

        if target_status_code == "resuelto":
            ticket.resolved_at = ts
        elif target_status_code == "cerrado":
            ticket.closed_at = ts
        elif target_status_code == "cancelado":
            ticket.excluded_from_stats = True

        self.db.add(
            LifecycleAuditEvent(
                catalog_id=ticket.catalog_id,
                entity_type="ticket",
                entity_id=str(ticket.id),
                event_type="ticket.status_changed",
                actor_id=str(actor.id),
                actor_name=actor.display_name,
                previous_state={"status_code": prev_status_code},
                new_state={
                    "status_code": target_status_code,
                    "excluded_from_stats": ticket.excluded_from_stats,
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
            updated = self.transition_status(
                ticket,
                target_status_code="en_progreso",
                actor=actor,
                now=ts,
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
