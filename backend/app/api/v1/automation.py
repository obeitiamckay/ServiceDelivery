import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import get_current_user, require_permission
from app.db.models import AutomationRule, InAppNotification, User
from app.db.session import get_db
from app.services.sla_engine import SlaEngine

router = APIRouter()


class RuleCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    trigger_event: Literal["on_create", "on_update"] = "on_create"
    conditions: dict[str, Any] = Field(default_factory=dict)
    actions: dict[str, Any] = Field(default_factory=dict)
    sort_order: int = 0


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
            .order_by(AutomationRule.sort_order.asc())
        )
    )
    return [
        {
            "id": str(r.id),
            "name": r.name,
            "trigger_event": r.trigger_event,
            "conditions": r.conditions,
            "actions": r.actions,
            "is_active": r.is_active,
        }
        for r in rows
    ]


@router.post("/catalogs/{catalog_id}/rules", status_code=status.HTTP_201_CREATED)
def create_automation_rule(
    catalog_id: uuid.UUID,
    payload: RuleCreateRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("catalog.manage_params")),
) -> dict[str, Any]:
    rule = AutomationRule(catalog_id=catalog_id, **payload.model_dump())
    db.add(rule)
    db.commit()
    return {"id": str(rule.id), "name": rule.name}
