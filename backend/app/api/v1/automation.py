import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import get_current_user, require_permission
from app.db.models import AutomationRule, InAppNotification, Ticket, User
from app.db.session import get_db
from app.services.automation_service import AutomationService
from app.services.config_audit_service import ConfigAuditService
from app.services.sla_engine import SlaEngine

router = APIRouter()


class RuleCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: str | None = None
    trigger_event: Literal["on_create", "on_update"] = "on_create"
    conditions: dict[str, Any] = Field(default_factory=dict)
    actions: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True
    stop_on_match: bool = False
    sort_order: int = 0


class RuleUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = None
    trigger_event: Literal["on_create", "on_update"] | None = None
    conditions: dict[str, Any] | None = None
    actions: dict[str, Any] | None = None
    is_active: bool | None = None
    stop_on_match: bool | None = None
    sort_order: int | None = None


def _serialize_rule(r: AutomationRule) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "catalog_id": str(r.catalog_id),
        "name": r.name,
        "description": r.description,
        "trigger_event": r.trigger_event,
        "conditions": r.conditions or {},
        "actions": r.actions or {},
        "is_active": r.is_active,
        "stop_on_match": r.stop_on_match,
        "sort_order": r.sort_order,
    }


@router.get("/notifications/unread")
def list_unread_notifications(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(InAppNotification)
            .where(InAppNotification.is_read.is_(False))
            .order_by(InAppNotification.created_at.desc())
            .limit(20)
        )
    )
    return [
        {
            "id": str(n.id),
            "catalog_id": str(n.catalog_id),
            "ticket_id": str(n.ticket_id) if n.ticket_id else None,
            "alert_type": n.alert_type,
            "severity": n.severity,
            "title": n.title,
            "message": n.message,
            "created_at": n.created_at.isoformat(),
        }
        for n in rows
    ]


@router.post("/notifications/{notification_id}/read")
def mark_notification_read(
    notification_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    notif = db.scalar(select(InAppNotification).where(InAppNotification.id == notification_id))
    if notif is None:
        raise HTTPException(status_code=404, detail="Notificación no encontrada")
    notif.is_read = True
    db.commit()
    return {"id": str(notif.id), "is_read": True}


@router.post("/sla/evaluate")
def run_sla_evaluation(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.assign")),
) -> dict[str, int]:
    engine = SlaEngine(db)
    result = engine.evaluate_all()
    db.commit()
    return result


@router.get("/catalogs/{catalog_id}/rules")
def list_automation_rules(
    catalog_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("catalog.manage_params")),
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(AutomationRule)
            .where(AutomationRule.catalog_id == catalog_id)
            .order_by(AutomationRule.sort_order.asc(), AutomationRule.created_at.asc())
        )
    )
    return [_serialize_rule(r) for r in rows]


@router.post("/catalogs/{catalog_id}/rules", status_code=status.HTTP_201_CREATED)
def create_automation_rule(
    catalog_id: uuid.UUID,
    payload: RuleCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    rule = AutomationRule(catalog_id=catalog_id, **payload.model_dump())
    db.add(rule)
    db.flush()
    after = _serialize_rule(rule)
    ConfigAuditService(db).record(
        section="workflow_rules",
        entity_type="automation_rule",
        entity_id=rule.id,
        catalog_id=catalog_id,
        action="create",
        actor=current_user,
        after_value=after,
        summary=f"Regla de workflow '{rule.name}' ({rule.trigger_event}) creada",
    )
    db.commit()
    return after


@router.patch("/catalogs/{catalog_id}/rules/{rule_id}")
def update_automation_rule(
    catalog_id: uuid.UUID,
    rule_id: uuid.UUID,
    payload: RuleUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    rule = db.scalar(
        select(AutomationRule).where(
            AutomationRule.catalog_id == catalog_id, AutomationRule.id == rule_id
        )
    )
    if rule is None:
        raise HTTPException(status_code=404, detail="Regla de workflow no encontrada")
    before = _serialize_rule(rule)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(rule, k, v)
    after = _serialize_rule(rule)
    ConfigAuditService(db).record(
        section="workflow_rules",
        entity_type="automation_rule",
        entity_id=rule.id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Regla de workflow '{rule.name}' actualizada",
    )
    db.commit()
    return after


@router.delete("/catalogs/{catalog_id}/rules/{rule_id}")
def delete_automation_rule(
    catalog_id: uuid.UUID,
    rule_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    rule = db.scalar(
        select(AutomationRule).where(
            AutomationRule.catalog_id == catalog_id, AutomationRule.id == rule_id
        )
    )
    if rule is None:
        raise HTTPException(status_code=404, detail="Regla de workflow no encontrada")
    before = _serialize_rule(rule)
    db.delete(rule)
    ConfigAuditService(db).record(
        section="workflow_rules",
        entity_type="automation_rule",
        entity_id=rule_id,
        catalog_id=catalog_id,
        action="delete",
        actor=current_user,
        before_value=before,
        summary=f"Regla de workflow '{rule.name}' eliminada",
    )
    db.commit()
    return {"deleted": True, "id": str(rule_id)}


@router.post("/catalogs/{catalog_id}/rules/evaluate-ticket/{ticket_id}")
def evaluate_rules_for_ticket(
    catalog_id: uuid.UUID,
    ticket_id: uuid.UUID,
    trigger_event: Literal["on_create", "on_update"] = "on_update",
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("tickets.work")),
) -> dict[str, Any]:
    ticket = db.scalar(
        select(Ticket).where(Ticket.catalog_id == catalog_id, Ticket.id == ticket_id)
    )
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    executed = AutomationService(db).run_rules(catalog_id, trigger_event, ticket)
    db.commit()
    return {
        "ticket_id": str(ticket.id),
        "ticket_number": ticket.ticket_number,
        "executed_rules": executed,
        "status_code": ticket.status_code,
        "priority_code": ticket.priority_code,
        "assignee_id": str(ticket.assignee_id) if ticket.assignee_id else None,
        "support_group_id": str(ticket.support_group_id) if ticket.support_group_id else None,
    }
