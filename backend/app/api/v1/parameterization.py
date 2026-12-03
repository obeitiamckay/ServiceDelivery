import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    CatalogSchedule,
    DynamicField,
    TicketCategory,
    TicketPriority,
    TicketStatus,
)
from app.db.session import get_db
from app.services.catalog_service import CatalogService
from app.services.parameterization_service import (
    DEFAULT_WEEKLY_HOURS,
    ParameterizationNotFoundError,
    ParameterizationService,
    WizardValidationError,
)

router = APIRouter()


class SystemSettingsUpdate(BaseModel):
    organization_name: str = Field(min_length=2, max_length=200)
    language_mode: Literal["es_only", "bilingual"] = "es_only"
    default_language: Literal["es", "en"] = "es"
    branding: dict[str, Any] | None = None


class ScheduleUpsert(BaseModel):
    timezone: str = "America/Mexico_City"
    weekly_hours: dict[str, Any] = Field(default_factory=lambda: DEFAULT_WEEKLY_HOURS)
    holidays: list[dict[str, Any]] = Field(default_factory=list)


class StatusCreate(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=2, max_length=120)
    color: str = "#7C3AED"
    clock_behavior: Literal["running", "paused", "stopped", "excluded"]
    tracks_metric: Literal[
        "time_to_assign",
        "active_handling",
        "wait_user",
        "wait_vendor",
        "resolution_pending",
        "none",
    ] = "none"
    followup_trigger_minutes: int | None = Field(default=None, ge=1)
    auto_close_minutes: int | None = Field(default=None, ge=1)
    require_end_user_close: bool = False
    is_terminal: bool = False
    sort_order: int = 0


class PriorityCreate(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=2, max_length=100)
    level: int = Field(ge=1, le=10)
    color: str = "#F97316"
    response_target_minutes: int = Field(ge=1)
    resolution_target_minutes: int = Field(ge=1)


class CategoryCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    parent_id: uuid.UUID | None = None
    description: str | None = None
    sort_order: int = 0


class DynamicFieldCreate(BaseModel):
    field_key: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    label: str = Field(min_length=2, max_length=150)
    field_type: Literal[
        "text",
        "textarea",
        "number",
        "select",
        "multiselect",
        "date",
        "checkbox",
        "media",
        "ad_attribute",
    ]
    ad_attribute_name: str | None = None
    options: list[str] = Field(default_factory=list)
    is_required: bool = False
    show_on_portal: bool = True
    sort_order: int = 0


class WizardStepUpdate(BaseModel):
    current_step: int = Field(ge=1, le=6)
    completed_steps: list[int] = Field(default_factory=list)
    ldap_mode: Literal["pending", "tested", "deferred_local"] | None = None
    ldap_config: dict[str, Any] | None = None


@router.put("/system/settings")
def update_system_settings(
    payload: SystemSettingsUpdate, db: Session = Depends(get_db)
) -> dict[str, Any]:
    svc = CatalogService(db)
    sys_settings = svc.get_or_create_system_settings()
    sys_settings.organization_name = payload.organization_name
    sys_settings.language_mode = payload.language_mode
    sys_settings.default_language = (
        "es" if payload.language_mode == "es_only" else payload.default_language
    )
    if payload.branding is not None:
        sys_settings.branding = payload.branding
    db.commit()
    return {
        "organization_name": sys_settings.organization_name,
        "language_mode": sys_settings.language_mode,
        "default_language": sys_settings.default_language,
        "branding": sys_settings.branding,
    }


@router.get("/catalogs/{catalog_id}/schedule")
def get_schedule(catalog_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, Any]:
    svc = ParameterizationService(db)
    try:
        svc.get_catalog(catalog_id)
    except ParameterizationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    sched = db.scalar(select(CatalogSchedule).where(CatalogSchedule.catalog_id == catalog_id))
    if sched is None:
        return {
            "catalog_id": str(catalog_id),
            "timezone": "America/Mexico_City",
            "weekly_hours": DEFAULT_WEEKLY_HOURS,
            "holidays": [],
            "configured": False,
        }
    return {
        "catalog_id": str(catalog_id),
        "timezone": sched.timezone,
        "weekly_hours": sched.weekly_hours,
        "holidays": sched.holidays,
        "configured": True,
    }


@router.put("/catalogs/{catalog_id}/schedule")
def upsert_schedule(
    catalog_id: uuid.UUID, payload: ScheduleUpsert, db: Session = Depends(get_db)
) -> dict[str, Any]:
    svc = ParameterizationService(db)
    try:
        sched = svc.upsert_schedule(
            catalog_id,
            timezone=payload.timezone,
            weekly_hours=payload.weekly_hours,
            holidays=payload.holidays,
        )
        db.commit()
    except ParameterizationNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "catalog_id": str(catalog_id),
        "timezone": sched.timezone,
        "weekly_hours": sched.weekly_hours,
        "holidays": sched.holidays,
        "configured": True,
    }


@router.get("/catalogs/{catalog_id}/statuses")
def list_statuses(catalog_id: uuid.UUID, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(TicketStatus)
        .where(TicketStatus.catalog_id == catalog_id)
        .order_by(TicketStatus.sort_order.asc())
    )
    return [
        {
            "id": str(r.id),
            "code": r.code,
            "name": r.name,
            "color": r.color,
            "clock_behavior": r.clock_behavior,
            "tracks_metric": r.tracks_metric,
            "followup_trigger_minutes": r.followup_trigger_minutes,
            "auto_close_minutes": r.auto_close_minutes,
            "require_end_user_close": r.require_end_user_close,
            "is_terminal": r.is_terminal,
            "sort_order": r.sort_order,
        }
        for r in rows
    ]


@router.post("/catalogs/{catalog_id}/statuses/apply-recommended")
def apply_recommended_statuses(
    catalog_id: uuid.UUID, db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    svc = ParameterizationService(db)
    try:
        rows = svc.apply_recommended_statuses(catalog_id)
        db.commit()
    except ParameterizationNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return [
        {
            "id": str(r.id),
            "code": r.code,
            "name": r.name,
            "clock_behavior": r.clock_behavior,
            "followup_trigger_minutes": r.followup_trigger_minutes,
            "auto_close_minutes": r.auto_close_minutes,
            "require_end_user_close": r.require_end_user_close,
        }
        for r in rows
    ]


@router.post("/catalogs/{catalog_id}/statuses", status_code=status.HTTP_201_CREATED)
def create_status(
    catalog_id: uuid.UUID, payload: StatusCreate, db: Session = Depends(get_db)
) -> dict[str, Any]:
    svc = ParameterizationService(db)
    try:
        svc.get_catalog(catalog_id)
    except ParameterizationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    st = TicketStatus(catalog_id=catalog_id, **payload.model_dump())
    db.add(st)
    db.commit()
    return {"id": str(st.id), "code": st.code, "name": st.name}


@router.get("/catalogs/{catalog_id}/priorities")
def list_priorities(catalog_id: uuid.UUID, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(TicketPriority)
        .where(TicketPriority.catalog_id == catalog_id)
        .order_by(TicketPriority.level.asc())
    )
    return [
        {
            "id": str(r.id),
            "code": r.code,
            "name": r.name,
            "level": r.level,
            "color": r.color,
            "response_target_minutes": r.response_target_minutes,
            "resolution_target_minutes": r.resolution_target_minutes,
        }
        for r in rows
    ]


@router.post("/catalogs/{catalog_id}/priorities/apply-recommended")
def apply_recommended_priorities(
    catalog_id: uuid.UUID, db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    svc = ParameterizationService(db)
    try:
        rows = svc.apply_recommended_priorities(catalog_id)
        db.commit()
    except ParameterizationNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return [{"id": str(r.id), "code": r.code, "name": r.name} for r in rows]


@router.post("/catalogs/{catalog_id}/priorities", status_code=status.HTTP_201_CREATED)
def create_priority(
    catalog_id: uuid.UUID, payload: PriorityCreate, db: Session = Depends(get_db)
) -> dict[str, Any]:
    svc = ParameterizationService(db)
    try:
        svc.get_catalog(catalog_id)
    except ParameterizationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    pr = TicketPriority(catalog_id=catalog_id, **payload.model_dump())
    db.add(pr)
    db.commit()
    return {"id": str(pr.id), "code": pr.code, "name": pr.name}


@router.get("/catalogs/{catalog_id}/categories")
def list_categories(catalog_id: uuid.UUID, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(TicketCategory)
        .where(TicketCategory.catalog_id == catalog_id)
        .order_by(TicketCategory.sort_order.asc())
    )
    return [
        {
            "id": str(r.id),
            "name": r.name,
            "parent_id": str(r.parent_id) if r.parent_id else None,
            "description": r.description,
        }
        for r in rows
    ]


@router.post("/catalogs/{catalog_id}/categories", status_code=status.HTTP_201_CREATED)
def create_category(
    catalog_id: uuid.UUID, payload: CategoryCreate, db: Session = Depends(get_db)
) -> dict[str, Any]:
    svc = ParameterizationService(db)
    try:
        svc.get_catalog(catalog_id)
    except ParameterizationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    cat = TicketCategory(catalog_id=catalog_id, **payload.model_dump())
    db.add(cat)
    db.commit()
    return {"id": str(cat.id), "name": cat.name}


@router.get("/catalogs/{catalog_id}/fields")
def list_dynamic_fields(
    catalog_id: uuid.UUID, db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(DynamicField)
        .where(DynamicField.catalog_id == catalog_id)
        .order_by(DynamicField.sort_order.asc())
    )
    return [
        {
            "id": str(r.id),
            "field_key": r.field_key,
            "label": r.label,
            "field_type": r.field_type,
            "ad_attribute_name": r.ad_attribute_name,
            "options": r.options,
            "is_required": r.is_required,
            "show_on_portal": r.show_on_portal,
        }
        for r in rows
    ]


@router.post("/catalogs/{catalog_id}/fields/apply-recommended-ad")
def apply_recommended_ad_fields(
    catalog_id: uuid.UUID, db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    svc = ParameterizationService(db)
    try:
        rows = svc.apply_recommended_ad_fields(catalog_id)
        db.commit()
    except ParameterizationNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return [
        {
            "id": str(r.id),
            "field_key": r.field_key,
            "label": r.label,
            "ad_attribute_name": r.ad_attribute_name,
        }
        for r in rows
    ]


@router.post("/catalogs/{catalog_id}/fields", status_code=status.HTTP_201_CREATED)
def create_dynamic_field(
    catalog_id: uuid.UUID, payload: DynamicFieldCreate, db: Session = Depends(get_db)
) -> dict[str, Any]:
    if payload.field_type == "ad_attribute" and not payload.ad_attribute_name:
        raise HTTPException(
            status_code=422,
            detail="Los campos de tipo 'ad_attribute' requieren 'ad_attribute_name' (ej. ipPhone)",
        )
    svc = ParameterizationService(db)
    try:
        svc.get_catalog(catalog_id)
    except ParameterizationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    df = DynamicField(catalog_id=catalog_id, **payload.model_dump())
    db.add(df)
    db.commit()
    return {
        "id": str(df.id),
        "field_key": df.field_key,
        "label": df.label,
        "field_type": df.field_type,
        "ad_attribute_name": df.ad_attribute_name,
    }


@router.get("/catalogs/{catalog_id}/wizard")
def get_wizard_status(catalog_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, Any]:
    svc = ParameterizationService(db)
    try:
        res = svc.get_wizard_checklist(catalog_id)
        db.commit()
        return res
    except ParameterizationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/catalogs/{catalog_id}/wizard")
def update_wizard_progress(
    catalog_id: uuid.UUID, payload: WizardStepUpdate, db: Session = Depends(get_db)
) -> dict[str, Any]:
    svc = ParameterizationService(db)
    try:
        wp = svc.get_or_create_wizard(catalog_id)
    except ParameterizationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    wp.current_step = payload.current_step
    wp.completed_steps = sorted(set(payload.completed_steps))
    if payload.ldap_mode is not None:
        wp.ldap_mode = payload.ldap_mode
    if payload.ldap_config is not None:
        wp.ldap_config = payload.ldap_config
    db.commit()
    return svc.get_wizard_checklist(catalog_id)


@router.post("/catalogs/{catalog_id}/wizard/activate")
def activate_catalog_wizard(
    catalog_id: uuid.UUID, db: Session = Depends(get_db)
) -> dict[str, Any]:
    svc = ParameterizationService(db)
    try:
        catalog = svc.activate_catalog(catalog_id)
        db.commit()
    except ParameterizationNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WizardValidationError as exc:
        db.rollback()
        raise HTTPException(
            status_code=422,
            detail={"message": str(exc), "missing_items": exc.missing_items},
        ) from exc
    return {
        "id": str(catalog.id),
        "slug": catalog.slug,
        "name": catalog.name,
        "wizard_completed": catalog.wizard_completed,
        "is_active": catalog.is_active,
    }
