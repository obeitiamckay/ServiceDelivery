import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    CatalogSchedule,
    EmailOutbox,
    InAppNotification,
    LifecycleAuditEvent,
    Role,
    Ticket,
    TicketStatus,
    User,
    UserCatalogRole,
)
from app.services.schedule_calculator import compute_working_seconds
from app.services.ticket_service import TicketService


class SlaEngine:
    """Evaluates working-hour follow-up triggers (3h/8h), 48h auto-close, and SLA escalations."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _supervisor_emails(self, catalog_id: uuid.UUID) -> list[str]:
        stmt = (
            select(User.email)
            .join(UserCatalogRole, UserCatalogRole.user_id == User.id)
            .join(Role, Role.id == UserCatalogRole.role_id)
            .where(
                UserCatalogRole.catalog_id == catalog_id,
                Role.code == "supervisor",
                User.email.is_not(None),
            )
        )
        emails = [e for e in self.db.scalars(stmt) if e]
        return emails or ["servicedelivery@empresa.local"]

    def _emit_popup_and_email(
        self,
        *,
        ticket: Ticket,
        alert_type: str,
        severity: str,
        title: str,
        message: str,
        cycle_key: str,
        to_addresses: list[str],
        template_code: str,
    ) -> bool:
        existing = self.db.scalar(
            select(InAppNotification).where(
                InAppNotification.ticket_id == ticket.id,
                InAppNotification.alert_type == alert_type,
                InAppNotification.cycle_key == cycle_key,
            )
        )
        if existing is not None:
            return False

        self.db.add(
            InAppNotification(
                catalog_id=ticket.catalog_id,
                ticket_id=ticket.id,
                recipient_role_code="supervisor",
                alert_type=alert_type,
                severity=severity,
                title=title,
                message=message,
                cycle_key=cycle_key,
            )
        )
        self.db.add(
            EmailOutbox(
                catalog_id=ticket.catalog_id,
                ticket_id=ticket.id,
                to_addresses=to_addresses,
                subject=title,
                body_text=message,
                template_code=template_code,
                status="pending",
            )
        )
        return True

    def evaluate_all(self, *, now: datetime | None = None) -> dict[str, int]:
        ts = now or datetime.now(timezone.utc)
        tickets = list(
            self.db.scalars(
                select(Ticket).where(
                    Ticket.excluded_from_stats.is_(False),
                    Ticket.status_code.notin_(["cerrado", "cancelado"]),
                )
            )
        )

        followups_triggered = 0
        auto_closed = 0
        sla_escalations = 0
        ticket_svc = TicketService(self.db)

        for ticket in tickets:
            status_cfg = self.db.scalar(
                select(TicketStatus).where(
                    TicketStatus.catalog_id == ticket.catalog_id,
                    TicketStatus.code == ticket.status_code,
                )
            )
            if status_cfg is None:
                continue

            schedule = self.db.scalar(
                select(CatalogSchedule).where(CatalogSchedule.catalog_id == ticket.catalog_id)
            )
            cycle_key = ticket.last_state_changed_at.isoformat()
            sup_emails = self._supervisor_emails(ticket.catalog_id)

            # 1) Paused statuses: 3h (wait_user) / 8h (wait_vendor) EXCLUSIVE to catalog working hours
            if status_cfg.clock_behavior == "paused" and status_cfg.followup_trigger_minutes:
                working_sec = compute_working_seconds(ticket.last_state_changed_at, ts, schedule)
                if working_sec >= status_cfg.followup_trigger_minutes * 60:
                    hours = round(status_cfg.followup_trigger_minutes / 60, 1)
                    emitted = self._emit_popup_and_email(
                        ticket=ticket,
                        alert_type=f"followup_{status_cfg.code}",
                        severity="warning",
                        title=f"Seguimiento requerido ({hours}h): {ticket.ticket_number}",
                        message=(
                            f"El ticket {ticket.ticket_number} ({ticket.title}) lleva más de "
                            f"{hours} horas hábiles en '{status_cfg.name}' sin respuesta."
                        ),
                        cycle_key=cycle_key,
                        to_addresses=sup_emails,
                        template_code="followup_trigger",
                    )
                    if emitted:
                        followups_triggered += 1
                        self.db.add(
                            LifecycleAuditEvent(
                                catalog_id=ticket.catalog_id,
                                entity_type="ticket",
                                entity_id=str(ticket.id),
                                event_type="sla.followup_triggered",
                                actor_name="SLA Engine",
                                new_state={
                                    "status_code": ticket.status_code,
                                    "working_seconds": working_sec,
                                },
                                occurred_at=ts,
                            )
                        )

            # 2) Resuelto -> Auto-cierre a las 48h calendario
            if ticket.status_code == "resuelto" and status_cfg.auto_close_minutes:
                ref_dt = ticket.resolved_at or ticket.last_state_changed_at
                elapsed_cal = int((ts - ref_dt).total_seconds())
                if elapsed_cal >= status_cfg.auto_close_minutes * 60:
                    system_actor = self.db.scalar(
                        select(User).where(User.id == ticket.requester_id)
                    )
                    if system_actor is not None:
                        ticket_svc.transition_status(
                            ticket,
                            target_status_code="cerrado",
                            actor=system_actor,
                            now=ts,
                            allow_end_user_close=True,
                        )
                        self.db.add(
                            LifecycleAuditEvent(
                                catalog_id=ticket.catalog_id,
                                entity_type="ticket",
                                entity_id=str(ticket.id),
                                event_type="ticket.auto_closed_48h",
                                actor_name="SLA Engine",
                                occurred_at=ts,
                            )
                        )
                        auto_closed += 1

            # 3) Running SLA escalation (75% Orange / 100% Red)
            if status_cfg.clock_behavior == "running":
                live_working = compute_working_seconds(ticket.last_state_changed_at, ts, schedule)
                total_working = ticket.sla_elapsed_working_seconds + live_working
                target_sec = max(1, ticket.sla_target_minutes * 60)
                pct = (total_working / target_sec) * 100.0
                if pct >= 100.0:
                    if self._emit_popup_and_email(
                        ticket=ticket,
                        alert_type="sla_red_100",
                        severity="critical",
                        title=f"SLA Vencido (Rojo): {ticket.ticket_number}",
                        message=f"El ticket {ticket.ticket_number} ha superado el 100% de su SLA.",
                        cycle_key="sla_100",
                        to_addresses=sup_emails,
                        template_code="sla_breached",
                    ):
                        sla_escalations += 1
                elif pct >= 75.0:
                    if self._emit_popup_and_email(
                        ticket=ticket,
                        alert_type="sla_orange_75",
                        severity="warning",
                        title=f"SLA Por Vencer (Naranja 75%): {ticket.ticket_number}",
                        message=f"El ticket {ticket.ticket_number} alcanzó el {round(pct, 1)}% de su SLA.",
                        cycle_key="sla_75",
                        to_addresses=sup_emails,
                        template_code="sla_warning",
                    ):
                        sla_escalations += 1

        self.db.flush()
        return {
            "evaluated_tickets": len(tickets),
            "followups_triggered": followups_triggered,
            "auto_closed": auto_closed,
            "sla_escalations": sla_escalations,
        }
