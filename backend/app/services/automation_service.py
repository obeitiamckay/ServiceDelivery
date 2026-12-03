import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AutomationRule, LifecycleAuditEvent, Ticket, TicketPriority


class AutomationService:
    """Evaluates parameterizable on_create / on_update rules per catalog."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _matches(self, conditions: dict[str, Any], ticket: Ticket) -> bool:
        if not conditions:
            return True
        if "ticket_type" in conditions and ticket.ticket_type != conditions["ticket_type"]:
            return False
        if "priority_code" in conditions and ticket.priority_code != conditions["priority_code"]:
            return False
        if "title_contains" in conditions:
            needle = str(conditions["title_contains"]).lower()
            if needle not in ticket.title.lower():
                return False
        return True

    def run_rules(self, catalog_id: uuid.UUID, trigger_event: str, ticket: Ticket) -> list[str]:
        rules = list(
            self.db.scalars(
                select(AutomationRule)
                .where(
                    AutomationRule.catalog_id == catalog_id,
                    AutomationRule.trigger_event == trigger_event,
                    AutomationRule.is_active.is_(True),
                )
                .order_by(AutomationRule.sort_order.asc())
            )
        )
        executed: list[str] = []
        for rule in rules:
            if not self._matches(rule.conditions or {}, ticket):
                continue
            actions = rule.actions or {}
            if "set_priority" in actions:
                p_code = str(actions["set_priority"])
                ticket.priority_code = p_code
                prio = self.db.scalar(
                    select(TicketPriority).where(
                        TicketPriority.catalog_id == catalog_id,
                        TicketPriority.code == p_code,
                    )
                )
                if prio:
                    ticket.sla_target_minutes = prio.resolution_target_minutes
            if "assign_to_user_id" in actions and actions["assign_to_user_id"]:
                ticket.assignee_id = uuid.UUID(str(actions["assign_to_user_id"]))
                if ticket.status_code == "nuevo":
                    ticket.status_code = "en_progreso"

            self.db.add(
                LifecycleAuditEvent(
                    catalog_id=catalog_id,
                    entity_type="ticket",
                    entity_id=str(ticket.id),
                    event_type="automation.rule_executed",
                    actor_name=f"Regla: {rule.name}",
                    new_state=actions,
                )
            )
            executed.append(rule.name)
        self.db.flush()
        return executed
