"""Phase 7: Configurable No-Code Workflow Rule Engine (on_create / on_update)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    AutomationRule,
    EmailOutbox,
    InAppNotification,
    LifecycleAuditEvent,
    SupportGroup,
    Ticket,
    TicketCategory,
    TicketComment,
    TicketPriority,
    TicketTransitionLog,
    User,
)
from app.services.assignment_service import pick_agent_for_group


class AutomationService:
    """Evaluates parameterizable on_create / on_update workflow rules per catalog."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _category_lineage(self, category_id: uuid.UUID | None) -> set[str]:
        if category_id is None:
            return set()
        ids = {str(category_id)}
        cat = self.db.scalar(select(TicketCategory).where(TicketCategory.id == category_id))
        if cat is not None and cat.parent_id is not None:
            ids.add(str(cat.parent_id))
        return ids

    def _extract_field_value(self, field: str, ticket: Ticket, requester: User | None) -> Any:
        mapping: dict[str, Any] = {
            "ticket_type": ticket.ticket_type,
            "priority_code": ticket.priority_code,
            "status_code": ticket.status_code,
            "category_id": str(ticket.category_id) if ticket.category_id else None,
            "service_item_id": str(ticket.service_item_id) if ticket.service_item_id else None,
            "support_group_id": str(ticket.support_group_id) if ticket.support_group_id else None,
            "impact": ticket.impact,
            "urgency": ticket.urgency,
            "title": ticket.title,
            "description": ticket.description,
            "requester_vip": bool(requester.is_vip) if requester else False,
            "requester_location": (requester.location or "") if requester else "",
            "requester_department": (requester.department or "") if requester else "",
        }
        return mapping.get(field)

    def _eval_clause(self, clause: dict[str, Any], ticket: Ticket, requester: User | None) -> bool:
        field = str(clause.get("field") or "")
        op = str(clause.get("op") or "eq")
        expected = clause.get("value")
        actual = self._extract_field_value(field, ticket, requester)

        if field == "category_id" and op == "eq" and expected:
            return str(expected) in self._category_lineage(ticket.category_id)

        if op == "eq":
            if isinstance(actual, str) and isinstance(expected, str):
                return actual.strip().lower() == expected.strip().lower()
            return actual == expected
        if op == "neq":
            return actual != expected
        if op == "in":
            vals = expected if isinstance(expected, list) else [expected]
            return actual in vals or (
                isinstance(actual, str) and actual.lower() in {str(v).lower() for v in vals}
            )
        if op == "contains":
            return str(expected or "").lower() in str(actual or "").lower()
        return False

    def _matches(
        self, conditions: dict[str, Any], ticket: Ticket, requester: User | None = None
    ) -> bool:
        if not conditions:
            return True

        # Composite structured conditions (all / any)
        if "all" in conditions and isinstance(conditions["all"], list):
            if not all(self._eval_clause(c, ticket, requester) for c in conditions["all"]):
                return False
        if "any" in conditions and isinstance(conditions["any"], list) and conditions["any"]:
            if not any(self._eval_clause(c, ticket, requester) for c in conditions["any"]):
                return False

        # Flat condition keys (backwards-compatible + extended no-code fields)
        if conditions.get("ticket_type") and ticket.ticket_type != conditions["ticket_type"]:
            return False
        if conditions.get("priority_code") and ticket.priority_code != conditions["priority_code"]:
            return False
        if conditions.get("status_code") and ticket.status_code != conditions["status_code"]:
            return False
        if conditions.get("impact") and ticket.impact != conditions["impact"]:
            return False
        if conditions.get("urgency") and ticket.urgency != conditions["urgency"]:
            return False
        if conditions.get("category_id"):
            if str(conditions["category_id"]) not in self._category_lineage(ticket.category_id):
                return False
        if conditions.get("service_item_id"):
            if str(ticket.service_item_id or "") != str(conditions["service_item_id"]):
                return False
        if conditions.get("support_group_id"):
            if str(ticket.support_group_id or "") != str(conditions["support_group_id"]):
                return False
        if conditions.get("title_contains"):
            if str(conditions["title_contains"]).lower() not in (ticket.title or "").lower():
                return False
        if conditions.get("description_contains"):
            if (
                str(conditions["description_contains"]).lower()
                not in (ticket.description or "").lower()
            ):
                return False
        if conditions.get("requester_vip") is True:
            if not (requester and requester.is_vip):
                return False
        if conditions.get("requester_location"):
            loc = (requester.location or "").strip().lower() if requester else ""
            if str(conditions["requester_location"]).strip().lower() not in loc:
                return False
        if conditions.get("requester_department"):
            dept = (requester.department or "").strip().lower() if requester else ""
            if str(conditions["requester_department"]).strip().lower() not in dept:
                return False

        return True

    def _render_text(self, template: str, ticket: Ticket) -> str:
        return (
            template.replace("{ticket_number}", ticket.ticket_number)
            .replace("{title}", ticket.title)
            .replace("{priority}", ticket.priority_code)
            .replace("{status}", ticket.status_code)
        )

    def run_rules(
        self,
        catalog_id: uuid.UUID,
        trigger_event: str,
        ticket: Ticket,
    ) -> list[str]:
        rules = list(
            self.db.scalars(
                select(AutomationRule)
                .where(
                    AutomationRule.catalog_id == catalog_id,
                    AutomationRule.trigger_event == trigger_event,
                    AutomationRule.is_active.is_(True),
                )
                .order_by(AutomationRule.sort_order.asc(), AutomationRule.created_at.asc())
            )
        )
        if not rules:
            return []

        requester = self.db.scalar(select(User).where(User.id == ticket.requester_id))
        ts = datetime.now(timezone.utc)
        executed: list[str] = []

        for rule in rules:
            if not self._matches(rule.conditions or {}, ticket, requester):
                continue

            actions = rule.actions or {}
            applied_summary: dict[str, Any] = {}

            # 1. Change priority & update SLA target
            if actions.get("set_priority"):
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
                    ticket.sla_response_target_minutes = prio.response_target_minutes
                applied_summary["set_priority"] = p_code

            # 2. Assign to support group (+ optional queue auto-assign)
            if actions.get("assign_to_group_id"):
                gid = uuid.UUID(str(actions["assign_to_group_id"]))
                grp = self.db.scalar(
                    select(SupportGroup).where(
                        SupportGroup.id == gid, SupportGroup.catalog_id == catalog_id
                    )
                )
                if grp is not None:
                    ticket.support_group_id = grp.id
                    ticket.support_level = grp.support_level
                    applied_summary["assign_to_group_id"] = str(grp.id)
                    if actions.get("auto_assign_in_group") and not actions.get("assign_to_user_id"):
                        picked, mode, _ = pick_agent_for_group(self.db, grp.id)
                        if picked is not None:
                            ticket.assignee_id = picked.id
                            ticket.assignment_method = mode
                            applied_summary["auto_assigned_user_id"] = str(picked.id)

            # 3. Assign directly to specific agent
            if actions.get("assign_to_user_id"):
                uid = uuid.UUID(str(actions["assign_to_user_id"]))
                ticket.assignee_id = uid
                ticket.assignment_method = "rule_direct"
                if ticket.status_code == "nuevo" and not actions.get("set_status"):
                    ticket.status_code = "en_progreso"
                applied_summary["assign_to_user_id"] = str(uid)

            # 4. Change status
            if actions.get("set_status"):
                new_status = str(actions["set_status"])
                if new_status != ticket.status_code:
                    prev_st = ticket.status_code
                    ticket.status_code = new_status
                    ticket.last_state_changed_at = ts
                    self.db.add(
                        TicketTransitionLog(
                            ticket_id=ticket.id,
                            catalog_id=catalog_id,
                            from_status_code=prev_st,
                            to_status_code=new_status,
                            transition_label=f"Regla de workflow: {rule.name}",
                            actor_name=f"Workflow: {rule.name}",
                            captured_fields={"workflow_rule_id": str(rule.id)},
                            sla_was_paused=False,
                            elapsed_calendar_seconds=0,
                            elapsed_working_seconds=0,
                            occurred_at=ts,
                        )
                    )
                    applied_summary["set_status"] = new_status

            # 5. Notify emails
            raw_emails = actions.get("notify_emails") or []
            emails = [str(e).strip() for e in raw_emails if str(e).strip()]
            if emails:
                subj = self._render_text(
                    str(actions.get("notify_subject") or f"[{rule.name}] {{ticket_number}} - {{title}}"),
                    ticket,
                )
                body = self._render_text(
                    str(
                        actions.get("notify_message")
                        or "La regla de workflow '{rule}' se ejecutó sobre {ticket_number} ({title}) con prioridad {priority}."
                    ).replace("{rule}", rule.name),
                    ticket,
                )
                self.db.add(
                    EmailOutbox(
                        catalog_id=catalog_id,
                        ticket_id=ticket.id,
                        to_addresses=emails,
                        subject=subj,
                        body_text=body,
                        template_code="workflow_notification",
                    )
                )
                applied_summary["notify_emails"] = emails

            # 6. In-app notification
            if actions.get("notify_message") or actions.get("notify_in_app_user_ids") or actions.get("notify_role_code"):
                target_uids = actions.get("notify_in_app_user_ids") or []
                role_code = actions.get("notify_role_code")
                msg = self._render_text(
                    str(
                        actions.get("notify_message")
                        or f"Regla '{rule.name}' activada en {{ticket_number}}."
                    ),
                    ticket,
                )
                if target_uids:
                    for uid_str in target_uids:
                        self.db.add(
                            InAppNotification(
                                catalog_id=catalog_id,
                                ticket_id=ticket.id,
                                recipient_user_id=uuid.UUID(str(uid_str)),
                                alert_type="workflow_rule",
                                severity="info",
                                title=f"Workflow: {rule.name}",
                                message=msg,
                                cycle_key=f"wf:{rule.id}:{ticket.id}",
                            )
                        )
                elif role_code or not emails:
                    self.db.add(
                        InAppNotification(
                            catalog_id=catalog_id,
                            ticket_id=ticket.id,
                            recipient_role_code=str(role_code) if role_code else None,
                            alert_type="workflow_rule",
                            severity="info",
                            title=f"Workflow: {rule.name}",
                            message=msg,
                            cycle_key=f"wf:{rule.id}:{ticket.id}",
                        )
                    )
                applied_summary["notified_in_app"] = True

            # 7. Automatic internal note
            if actions.get("add_internal_note"):
                note_body = self._render_text(str(actions["add_internal_note"]), ticket)
                self.db.add(
                    TicketComment(
                        ticket_id=ticket.id,
                        author_id=ticket.requester_id,
                        body=f"[Workflow: {rule.name}] {note_body}",
                        is_internal=True,
                    )
                )
                applied_summary["add_internal_note"] = True

            # 8. Add tags to custom_fields
            if actions.get("add_tags"):
                new_tags = [str(t).strip() for t in actions["add_tags"] if str(t).strip()]
                existing_cf = dict(ticket.custom_fields or {})
                cur_tags = list(existing_cf.get("tags") or [])
                for tg in new_tags:
                    if tg not in cur_tags:
                        cur_tags.append(tg)
                existing_cf["tags"] = cur_tags
                ticket.custom_fields = existing_cf
                applied_summary["add_tags"] = new_tags

            self.db.add(
                LifecycleAuditEvent(
                    catalog_id=catalog_id,
                    entity_type="ticket",
                    entity_id=str(ticket.id),
                    event_type="automation.rule_executed",
                    actor_name=f"Regla: {rule.name}",
                    new_state=applied_summary or actions,
                    occurred_at=ts,
                )
            )
            executed.append(rule.name)
            if rule.stop_on_match:
                break

        self.db.flush()
        return executed
