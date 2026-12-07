import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import get_current_user, require_permission
from app.db.models import ConfigAuditLog, User
from app.db.session import get_db
from app.services.catalog_service import CatalogLimitReachedError
from app.services.setup_wizard_service import WIZARD_STEP_METADATA, SetupWizardService

router = APIRouter()


class EnsureCatalogRequest(BaseModel):
    name: str = Field(default="Mesa de Servicio TI", min_length=2, max_length=150)
    slug: str = Field(default="ti-soporte", min_length=2, max_length=64, pattern=r"^[a-z0-9-]+$")
    department_code: str = Field(default="TI", min_length=1, max_length=64)


class WizardStepActionRequest(BaseModel):
    action: Literal["complete", "skip", "draft"] = "complete"
    draft: dict[str, Any] | None = None
    next_step: int | None = Field(default=None, ge=1, le=10)


class WizardCompleteRequest(BaseModel):
    load_sample_data: bool = False
    apply_missing_defaults: bool = True


def _serialize_state(state, summary: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": state.status,
        "current_step": state.current_step,
        "completed_steps": state.completed_steps or [],
        "skipped_steps": state.skipped_steps or [],
        "step_drafts": state.step_drafts or {},
        "active_catalog_id": str(state.active_catalog_id) if state.active_catalog_id else None,
        "completed_at": state.completed_at.isoformat() if state.completed_at else None,
        "steps": WIZARD_STEP_METADATA,
        "summary": summary,
    }


@router.get("/setup-wizard/state")
def get_setup_wizard_state(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    svc = SetupWizardService(db)
    state = svc.get_or_create_state(actor=current_user)
    summary = svc.get_summary()
    db.commit()
    return _serialize_state(state, summary)


@router.post("/setup-wizard/ensure-catalog")
def ensure_wizard_catalog(
    payload: EnsureCatalogRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wizard.access")),
) -> dict[str, Any]:
    svc = SetupWizardService(db)
    try:
        cat = svc.ensure_active_catalog(
            name=payload.name,
            slug=payload.slug,
            department_code=payload.department_code,
            actor=current_user,
        )
        db.commit()
    except CatalogLimitReachedError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "id": str(cat.id),
        "slug": cat.slug,
        "name": cat.name,
        "department_code": cat.department_code,
    }


@router.put("/setup-wizard/step/{step_number}")
def save_setup_wizard_step(
    step_number: int,
    payload: WizardStepActionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wizard.access")),
) -> dict[str, Any]:
    if step_number < 1 or step_number > 10:
        raise HTTPException(status_code=422, detail="El paso debe estar entre 1 y 10")
    svc = SetupWizardService(db)
    state = svc.update_step(
        step_number=step_number,
        action=payload.action,
        draft=payload.draft,
        next_step=payload.next_step,
        actor=current_user,
    )
    summary = svc.get_summary()
    db.commit()
    return _serialize_state(state, summary)


@router.post("/setup-wizard/apply-itil-defaults")
def apply_wizard_itil_defaults(
    catalog_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wizard.access")),
) -> dict[str, Any]:
    svc = SetupWizardService(db)
    if catalog_id is None:
        cat = svc.ensure_active_catalog(actor=current_user)
        catalog_id = cat.id
    res = svc.apply_itil_defaults(catalog_id, actor=current_user)
    db.commit()
    return res


@router.get("/setup-wizard/summary")
def get_setup_wizard_summary(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    svc = SetupWizardService(db)
    summary = svc.get_summary()
    db.commit()
    return summary


@router.post("/setup-wizard/complete")
def complete_setup_wizard(
    payload: WizardCompleteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("wizard.access")),
) -> dict[str, Any]:
    svc = SetupWizardService(db)
    res = svc.complete_wizard(
        load_sample_data=payload.load_sample_data,
        apply_missing_defaults=payload.apply_missing_defaults,
        actor=current_user,
    )
    db.commit()
    return res


@router.get("/config/audit-logs")
def list_config_audit_logs(
    section: str | None = Query(default=None),
    catalog_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("catalog.manage_params")),
) -> list[dict[str, Any]]:
    stmt = select(ConfigAuditLog).order_by(ConfigAuditLog.created_at.desc())
    if section:
        stmt = stmt.where(ConfigAuditLog.section == section)
    if catalog_id:
        stmt = stmt.where(ConfigAuditLog.catalog_id == catalog_id)
    rows = list(db.scalars(stmt.offset(offset).limit(limit)))
    return [
        {
            "id": str(r.id),
            "catalog_id": str(r.catalog_id) if r.catalog_id else None,
            "section": r.section,
            "entity_type": r.entity_type,
            "entity_id": r.entity_id,
            "action": r.action,
            "actor_id": str(r.actor_id) if r.actor_id else None,
            "actor_name": r.actor_name,
            "actor_upn": r.actor_upn,
            "before_value": r.before_value,
            "after_value": r.after_value,
            "summary": r.summary,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
