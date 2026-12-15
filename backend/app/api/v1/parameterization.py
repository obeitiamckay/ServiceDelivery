import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import get_optional_current_user
from app.db.models import (
    CatalogSchedule,
    DynamicField,
    TicketCategory,
    TicketPriority,
    TicketStatus,
    User,
)
from app.db.session import get_db
from app.services.catalog_service import CatalogService
from app.services.config_audit_service import ConfigAuditService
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
    logo_media_id: uuid.UUID | None = None
    timezone: str | None = None
    date_format: str | None = None
    time_format: Literal["24h", "12h"] | None = None
    currency: str | None = None
    base_url: str | None = None
    default_notification_email: str | None = None
    show_sla_to_end_user: bool | None = None
    attachment_policy: dict[str, Any] | None = None
    numbering_config: dict[str, Any] | None = None
    sla_thresholds: dict[str, Any] | None = None
    branding: dict[str, Any] | None = None


class ScheduleUpsert(BaseModel):
    timezone: str = "America/Panama"
    weekly_hours: dict[str, Any] = Field(default_factory=lambda: DEFAULT_WEEKLY_HOURS)
    holidays: list[dict[str, Any]] = Field(default_factory=list)
    daily_work_hours: float = Field(default=7.5, gt=0, le=24)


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
    is_initial: bool = False
    is_reopen_status: bool = False
    description: str | None = None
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
    default_ticket_type: Literal["incidente", "solicitud"] = "incidente"
    default_priority_code: str = "media"
    default_sla_policy_id: uuid.UUID | None = None
    default_sla_response_minutes: int | None = Field(default=None, ge=1)
    default_sla_resolution_minutes: int | None = Field(default=None, ge=1)
    default_support_group_id: uuid.UUID | None = None
    script_template: str | None = None
    sort_order: int = 0


class CategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    parent_id: uuid.UUID | None = None
    description: str | None = None
    default_ticket_type: Literal["incidente", "solicitud"] | None = None
    default_priority_code: str | None = None
    default_sla_policy_id: uuid.UUID | None = None
    default_sla_response_minutes: int | None = Field(default=None, ge=1)
    default_sla_resolution_minutes: int | None = Field(default=None, ge=1)
    default_support_group_id: uuid.UUID | None = None
    script_template: str | None = None


class PublishCategoryServiceRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = None
    icon_name: str | None = Field(default=None, max_length=64)
    image_media_id: uuid.UUID | None = None
    clear_image: bool = False
    visual_style: Literal["icon", "banner"] | None = None
    accent_color: str | None = Field(default=None, max_length=16)
    requires_approval: bool = False
    approval_config: dict[str, Any] | None = None
    unpublish: bool = False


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


@router.get("/system/settings")
def get_system_settings(db: Session = Depends(get_db)) -> dict[str, Any]:
    svc = CatalogService(db)
    sys_settings = svc.get_or_create_system_settings()
    db.commit()
    return {
        "organization_name": sys_settings.organization_name,
        "logo_media_id": str(sys_settings.logo_media_id) if sys_settings.logo_media_id else None,
        "logo_url": f"/api/v1/media/{sys_settings.logo_media_id}" if sys_settings.logo_media_id else None,
        "timezone": sys_settings.timezone,
        "date_format": sys_settings.date_format,
        "time_format": sys_settings.time_format,
        "currency": sys_settings.currency,
        "base_url": sys_settings.base_url,
        "default_notification_email": sys_settings.default_notification_email,
        "show_sla_to_end_user": bool(getattr(sys_settings, "show_sla_to_end_user", False)),
        "attachment_policy": getattr(sys_settings, "attachment_policy", None) or {},
        "numbering_config": sys_settings.numbering_config,
        "sla_thresholds": sys_settings.sla_thresholds,
        "language_mode": sys_settings.language_mode,
        "default_language": sys_settings.default_language,
        "setup_completed": sys_settings.setup_completed,
        "sample_data_loaded": sys_settings.sample_data_loaded,
        "branding": sys_settings.branding,
    }


@router.put("/system/settings")
def update_system_settings(
    payload: SystemSettingsUpdate,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
) -> dict[str, Any]:
    svc = CatalogService(db)
    sys_settings = svc.get_or_create_system_settings()
    before = {
        "organization_name": sys_settings.organization_name,
        "language_mode": sys_settings.language_mode,
        "default_language": sys_settings.default_language,
        "timezone": sys_settings.timezone,
        "date_format": sys_settings.date_format,
        "time_format": sys_settings.time_format,
        "currency": sys_settings.currency,
        "base_url": sys_settings.base_url,
        "default_notification_email": sys_settings.default_notification_email,
        "show_sla_to_end_user": bool(getattr(sys_settings, "show_sla_to_end_user", False)),
        "attachment_policy": getattr(sys_settings, "attachment_policy", None) or {},
        "numbering_config": sys_settings.numbering_config,
        "sla_thresholds": sys_settings.sla_thresholds,
    }
    sys_settings.organization_name = payload.organization_name
    sys_settings.language_mode = payload.language_mode
    sys_settings.default_language = (
        "es" if payload.language_mode == "es_only" else payload.default_language
    )
    fields_set = payload.model_fields_set
    if "logo_media_id" in fields_set:
        sys_settings.logo_media_id = payload.logo_media_id
    if payload.timezone is not None:
        sys_settings.timezone = payload.timezone
    if payload.date_format is not None:
        sys_settings.date_format = payload.date_format
    if payload.time_format is not None:
        sys_settings.time_format = payload.time_format
    if payload.currency is not None:
        sys_settings.currency = payload.currency
    if payload.base_url is not None:
        sys_settings.base_url = payload.base_url
    if "default_notification_email" in fields_set:
        sys_settings.default_notification_email = payload.default_notification_email
    if payload.show_sla_to_end_user is not None:
        sys_settings.show_sla_to_end_user = payload.show_sla_to_end_user
    if payload.attachment_policy is not None:
        sys_settings.attachment_policy = payload.attachment_policy
    if payload.numbering_config is not None:
        sys_settings.numbering_config = payload.numbering_config
    if payload.sla_thresholds is not None:
        sys_settings.sla_thresholds = payload.sla_thresholds
    if payload.branding is not None:
        sys_settings.branding = payload.branding

    after = {
        "organization_name": sys_settings.organization_name,
        "logo_media_id": str(sys_settings.logo_media_id) if sys_settings.logo_media_id else None,
        "logo_url": f"/api/v1/media/{sys_settings.logo_media_id}" if sys_settings.logo_media_id else None,
        "timezone": sys_settings.timezone,
        "date_format": sys_settings.date_format,
        "time_format": sys_settings.time_format,
        "currency": sys_settings.currency,
        "base_url": sys_settings.base_url,
        "default_notification_email": sys_settings.default_notification_email,
        "show_sla_to_end_user": bool(getattr(sys_settings, "show_sla_to_end_user", False)),
        "attachment_policy": getattr(sys_settings, "attachment_policy", None) or {},
        "numbering_config": sys_settings.numbering_config,
        "sla_thresholds": sys_settings.sla_thresholds,
        "language_mode": sys_settings.language_mode,
        "default_language": sys_settings.default_language,
        "branding": sys_settings.branding,
    }
    ConfigAuditService(db).record(
        section="organization",
        entity_type="system_settings",
        entity_id="1",
        action="update",
        actor=current_user,
        before_value=before,
        after_value=after,
        summary=f"Configuración de organización '{sys_settings.organization_name}' actualizada",
    )
    db.commit()
    return after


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
            "timezone": "America/Panama",
            "weekly_hours": DEFAULT_WEEKLY_HOURS,
            "holidays": [],
            "daily_work_hours": 7.5,
            "configured": False,
        }
    return {
        "catalog_id": str(catalog_id),
        "timezone": sched.timezone,
        "weekly_hours": sched.weekly_hours,
        "holidays": sched.holidays,
        "daily_work_hours": float(getattr(sched, "daily_work_hours", 7.5) or 7.5),
        "configured": True,
    }


@router.put("/catalogs/{catalog_id}/schedule")
def upsert_schedule(
    catalog_id: uuid.UUID,
    payload: ScheduleUpsert,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
) -> dict[str, Any]:
    svc = ParameterizationService(db)
    existing = db.scalar(select(CatalogSchedule).where(CatalogSchedule.catalog_id == catalog_id))
    before = (
        {
            "timezone": existing.timezone,
            "weekly_hours": existing.weekly_hours,
            "holidays": existing.holidays,
        }
        if existing
        else None
    )
    try:
        sched = svc.upsert_schedule(
            catalog_id,
            timezone=payload.timezone,
            weekly_hours=payload.weekly_hours,
            holidays=payload.holidays,
            daily_work_hours=payload.daily_work_hours,
        )
        ConfigAuditService(db).record(
            section="schedule",
            entity_type="catalog_schedule",
            entity_id=sched.id,
            catalog_id=catalog_id,
            action="update" if before else "create",
            actor=current_user,
            before_value=before,
            after_value={
                "timezone": sched.timezone,
                "weekly_hours": sched.weekly_hours,
                "holidays_count": len(sched.holidays or []),
                "daily_work_hours": sched.daily_work_hours,
            },
            summary=f"Horario laboral actualizado ({sched.timezone}, {sched.daily_work_hours}h/día, {len(sched.holidays or [])} feriados)",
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
            "is_initial": r.is_initial,
            "is_reopen_status": r.is_reopen_status,
            "description": r.description,
            "sort_order": r.sort_order,
            "is_active": r.is_active,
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
    catalog_id: uuid.UUID,
    payload: StatusCreate,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
) -> dict[str, Any]:
    svc = ParameterizationService(db)
    try:
        svc.get_catalog(catalog_id)
    except ParameterizationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if payload.is_initial and (
        payload.is_reopen_status or payload.is_terminal or payload.code == "reabierto"
    ):
        raise HTTPException(
            status_code=422,
            detail="Un estado de reapertura o terminal no puede ser estado inicial.",
        )
    st = TicketStatus(catalog_id=catalog_id, **payload.model_dump())
    db.add(st)
    db.flush()
    ConfigAuditService(db).record(
        section="lifecycle",
        entity_type="ticket_status",
        entity_id=st.id,
        catalog_id=catalog_id,
        action="create",
        actor=current_user,
        after_value={"code": st.code, "name": st.name, "clock_behavior": st.clock_behavior},
        summary=f"Estado '{st.name}' ({st.code}) creado",
    )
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


def _format_minutes_label(minutes: int | None) -> str:
    if not minutes or minutes <= 0:
        return "4 horas"
    if minutes < 60:
        return f"{minutes} min"
    hrs = minutes / 60.0
    if hrs.is_integer():
        h_int = int(hrs)
        return "1 hora" if h_int == 1 else f"{h_int} horas"
    return f"{round(hrs, 1)} horas"


def _compute_category_effective_sla(
    cat: TicketCategory,
    policies_by_id: dict[uuid.UUID, Any],
    default_policy: Any | None,
    priorities_by_code: dict[str, TicketPriority],
) -> tuple[int, int, str | None, str]:
    pol = policies_by_id.get(cat.default_sla_policy_id) if cat.default_sla_policy_id else default_policy
    prio = priorities_by_code.get(cat.default_priority_code)
    resp_min = prio.response_target_minutes if prio else 60
    res_min = prio.resolution_target_minutes if prio else 480
    if pol is not None:
        t_map = (pol.targets_by_priority or {}).get(cat.default_priority_code) or {}
        if t_map.get("response_minutes") is not None:
            resp_min = int(t_map["response_minutes"])
        if t_map.get("resolution_minutes") is not None:
            res_min = int(t_map["resolution_minutes"])
    if cat.default_sla_response_minutes:
        resp_min = int(cat.default_sla_response_minutes)
    if cat.default_sla_resolution_minutes:
        res_min = int(cat.default_sla_resolution_minutes)
    label = f"Resp {_format_minutes_label(resp_min)} / Resol {_format_minutes_label(res_min)}"
    return resp_min, res_min, (pol.name if pol else None), label


@router.get("/catalogs/{catalog_id}/categories")
def list_categories(catalog_id: uuid.UUID, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    from app.db.models import ServiceCatalogItem, SlaPolicy, SupportGroup

    rows = list(
        db.scalars(
            select(TicketCategory)
            .where(TicketCategory.catalog_id == catalog_id)
            .order_by(TicketCategory.sort_order.asc(), TicketCategory.name.asc())
        )
    )
    policies = list(
        db.scalars(
            select(SlaPolicy).where(SlaPolicy.catalog_id == catalog_id, SlaPolicy.is_active.is_(True))
        )
    )
    policies_by_id = {p.id: p for p in policies}
    default_policy = next((p for p in policies if p.is_default), policies[0] if policies else None)
    priorities_by_code = {
        p.code: p
        for p in db.scalars(select(TicketPriority).where(TicketPriority.catalog_id == catalog_id))
    }
    groups_by_id = {
        g.id: g
        for g in db.scalars(select(SupportGroup).where(SupportGroup.catalog_id == catalog_id))
    }
    services_by_cat: dict[uuid.UUID, ServiceCatalogItem] = {}
    for svc_item in db.scalars(
        select(ServiceCatalogItem).where(
            ServiceCatalogItem.catalog_id == catalog_id,
            ServiceCatalogItem.is_active.is_(True),
            ServiceCatalogItem.category_id.is_not(None),
        )
    ):
        if svc_item.category_id and svc_item.category_id not in services_by_cat:
            services_by_cat[svc_item.category_id] = svc_item

    out: list[dict[str, Any]] = []
    for r in rows:
        eff_resp, eff_res, eff_pol_name, eff_label = _compute_category_effective_sla(
            r, policies_by_id, default_policy, priorities_by_code
        )
        grp = groups_by_id.get(r.default_support_group_id) if r.default_support_group_id else None
        pub = services_by_cat.get(r.id)
        out.append(
            {
                "id": str(r.id),
                "name": r.name,
                "parent_id": str(r.parent_id) if r.parent_id else None,
                "description": r.description,
                "default_ticket_type": r.default_ticket_type,
                "default_priority_code": r.default_priority_code,
                "default_sla_policy_id": str(r.default_sla_policy_id) if r.default_sla_policy_id else None,
                "default_sla_policy_name": (
                    policies_by_id[r.default_sla_policy_id].name
                    if r.default_sla_policy_id and r.default_sla_policy_id in policies_by_id
                    else eff_pol_name
                ),
                "default_sla_response_minutes": r.default_sla_response_minutes,
                "default_sla_resolution_minutes": r.default_sla_resolution_minutes,
                "effective_sla_response_minutes": eff_resp,
                "effective_sla_resolution_minutes": eff_res,
                "effective_sla_label": eff_label,
                "default_support_group_id": str(r.default_support_group_id) if r.default_support_group_id else None,
                "default_support_group_name": grp.name if grp else None,
                "script_template": r.script_template,
                "published_service": (
                    {
                        "id": str(pub.id),
                        "name": pub.name,
                        "description": pub.description,
                        "icon_name": pub.icon_name,
                        "image_media_id": str(pub.image_media_id) if pub.image_media_id else None,
                        "image_url": f"/api/v1/media/{pub.image_media_id}" if pub.image_media_id else None,
                        "visual_style": pub.visual_style or "icon",
                        "accent_color": pub.accent_color,
                        "requires_approval": pub.requires_approval,
                        "approval_config": pub.approval_config,
                        "estimated_sla_label": pub.estimated_sla_label,
                    }
                    if pub is not None
                    else None
                ),
            }
        )
    return out


class PriorityMatrixCell(BaseModel):
    impact: Literal["alto", "medio", "bajo"]
    urgency: Literal["critica", "moderada", "nula"]
    priority_code: str = "media"
    sla_response_minutes: int = Field(ge=1)
    sla_resolution_minutes: int = Field(ge=1)


DEFAULT_PRIORITY_MATRIX: list[dict[str, Any]] = [
    {"impact": "alto", "urgency": "critica", "priority_code": "critica", "sla_response_minutes": 15, "sla_resolution_minutes": 120},
    {"impact": "alto", "urgency": "moderada", "priority_code": "alta", "sla_response_minutes": 30, "sla_resolution_minutes": 240},
    {"impact": "alto", "urgency": "nula", "priority_code": "media", "sla_response_minutes": 60, "sla_resolution_minutes": 480},
    {"impact": "medio", "urgency": "critica", "priority_code": "alta", "sla_response_minutes": 30, "sla_resolution_minutes": 240},
    {"impact": "medio", "urgency": "moderada", "priority_code": "media", "sla_response_minutes": 60, "sla_resolution_minutes": 480},
    {"impact": "medio", "urgency": "nula", "priority_code": "baja", "sla_response_minutes": 120, "sla_resolution_minutes": 960},
    {"impact": "bajo", "urgency": "critica", "priority_code": "media", "sla_response_minutes": 60, "sla_resolution_minutes": 480},
    {"impact": "bajo", "urgency": "moderada", "priority_code": "baja", "sla_response_minutes": 120, "sla_resolution_minutes": 960},
    {"impact": "bajo", "urgency": "nula", "priority_code": "baja", "sla_response_minutes": 180, "sla_resolution_minutes": 1440},
]


@router.get("/catalogs/{catalog_id}/priority-matrix")
def get_priority_matrix(
    catalog_id: uuid.UUID,
    category_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    from app.db.models import PriorityMatrix

    cond = (
        PriorityMatrix.category_id == category_id
        if category_id is not None
        else PriorityMatrix.category_id.is_(None)
    )
    rows = list(db.scalars(select(PriorityMatrix).where(PriorityMatrix.catalog_id == catalog_id, cond)))
    return [
        {
            "id": str(r.id),
            "category_id": str(r.category_id) if r.category_id else None,
            "impact": r.impact,
            "urgency": r.urgency,
            "priority_code": r.priority_code,
            "sla_response_minutes": r.sla_response_minutes,
            "sla_resolution_minutes": r.sla_resolution_minutes,
        }
        for r in rows
    ]


@router.post("/catalogs/{catalog_id}/priority-matrix/apply-recommended")
def apply_recommended_priority_matrix(
    catalog_id: uuid.UUID,
    category_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    from sqlalchemy import delete
    from app.db.models import PriorityMatrix

    cond = (
        PriorityMatrix.category_id == category_id
        if category_id is not None
        else PriorityMatrix.category_id.is_(None)
    )
    db.execute(delete(PriorityMatrix).where(PriorityMatrix.catalog_id == catalog_id, cond))
    created = []
    for cell in DEFAULT_PRIORITY_MATRIX:
        row = PriorityMatrix(catalog_id=catalog_id, category_id=category_id, **cell)
        db.add(row)
        created.append(row)
    db.commit()
    return [
        {
            "id": str(r.id),
            "category_id": str(r.category_id) if r.category_id else None,
            "impact": r.impact,
            "urgency": r.urgency,
            "priority_code": r.priority_code,
            "sla_response_minutes": r.sla_response_minutes,
            "sla_resolution_minutes": r.sla_resolution_minutes,
        }
        for r in created
    ]


@router.put("/catalogs/{catalog_id}/priority-matrix")
def upsert_priority_matrix(
    catalog_id: uuid.UUID,
    cells: list[PriorityMatrixCell],
    category_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
) -> list[dict[str, Any]]:
    from app.db.models import PriorityMatrix

    cond = (
        PriorityMatrix.category_id == category_id
        if category_id is not None
        else PriorityMatrix.category_id.is_(None)
    )
    for cell in cells:
        existing = db.scalar(
            select(PriorityMatrix).where(
                PriorityMatrix.catalog_id == catalog_id,
                cond,
                PriorityMatrix.impact == cell.impact,
                PriorityMatrix.urgency == cell.urgency,
            )
        )
        if existing is None:
            db.add(PriorityMatrix(catalog_id=catalog_id, category_id=category_id, **cell.model_dump()))
        else:
            existing.priority_code = cell.priority_code
            existing.sla_response_minutes = cell.sla_response_minutes
            existing.sla_resolution_minutes = cell.sla_resolution_minutes
    ConfigAuditService(db).record(
        section="priority_matrix",
        entity_type="priority_matrix",
        entity_id=str(category_id) if category_id else "catalog_default",
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        after_value={"cells_updated": len(cells), "category_id": str(category_id) if category_id else None},
        summary=f"Matriz de prioridades actualizada ({len(cells)} celdas)",
    )
    db.commit()
    return get_priority_matrix(catalog_id, category_id=category_id, db=db)


@router.post("/catalogs/{catalog_id}/categories", status_code=status.HTTP_201_CREATED)
def create_category(
    catalog_id: uuid.UUID,
    payload: CategoryCreate,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
) -> dict[str, Any]:
    svc = ParameterizationService(db)
    try:
        svc.get_catalog(catalog_id)
    except ParameterizationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    cat = TicketCategory(catalog_id=catalog_id, **payload.model_dump())
    db.add(cat)
    db.flush()
    ConfigAuditService(db).record(
        section="categories_catalog",
        entity_type="ticket_category",
        entity_id=cat.id,
        catalog_id=catalog_id,
        action="create",
        actor=current_user,
        after_value={
            "name": cat.name,
            "default_ticket_type": cat.default_ticket_type,
            "default_priority_code": cat.default_priority_code,
            "default_support_group_id": str(cat.default_support_group_id) if cat.default_support_group_id else None,
        },
        summary=f"Categoría '{cat.name}' creada",
    )
    db.commit()
    return {
        "id": str(cat.id),
        "name": cat.name,
        "parent_id": str(cat.parent_id) if cat.parent_id else None,
        "default_ticket_type": cat.default_ticket_type,
        "default_priority_code": cat.default_priority_code,
        "default_sla_policy_id": str(cat.default_sla_policy_id) if cat.default_sla_policy_id else None,
        "default_sla_response_minutes": cat.default_sla_response_minutes,
        "default_sla_resolution_minutes": cat.default_sla_resolution_minutes,
        "default_support_group_id": str(cat.default_support_group_id) if cat.default_support_group_id else None,
        "script_template": cat.script_template,
    }


@router.patch("/catalogs/{catalog_id}/categories/{category_id}")
def update_category(
    catalog_id: uuid.UUID,
    category_id: uuid.UUID,
    payload: CategoryUpdate,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
) -> dict[str, Any]:
    from app.db.models import ServiceCatalogItem, SlaPolicy

    cat = db.scalar(
        select(TicketCategory).where(
            TicketCategory.catalog_id == catalog_id,
            TicketCategory.id == category_id,
        )
    )
    if cat is None:
        raise HTTPException(status_code=404, detail="Categoría no encontrada")
    before = {
        "name": cat.name,
        "default_ticket_type": cat.default_ticket_type,
        "default_priority_code": cat.default_priority_code,
        "default_sla_response_minutes": cat.default_sla_response_minutes,
        "default_sla_resolution_minutes": cat.default_sla_resolution_minutes,
        "default_support_group_id": str(cat.default_support_group_id) if cat.default_support_group_id else None,
    }
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(cat, k, v)
    db.flush()

    # Keep any published catalog item synchronized with inherited priority & SLA label
    linked_services = list(
        db.scalars(
            select(ServiceCatalogItem).where(
                ServiceCatalogItem.catalog_id == catalog_id,
                ServiceCatalogItem.category_id == cat.id,
                ServiceCatalogItem.is_active.is_(True),
            )
        )
    )
    if linked_services:
        policies = list(
            db.scalars(
                select(SlaPolicy).where(SlaPolicy.catalog_id == catalog_id, SlaPolicy.is_active.is_(True))
            )
        )
        policies_by_id = {p.id: p for p in policies}
        default_policy = next((p for p in policies if p.is_default), policies[0] if policies else None)
        priorities_by_code = {
            p.code: p
            for p in db.scalars(select(TicketPriority).where(TicketPriority.catalog_id == catalog_id))
        }
        _, _, _, eff_label = _compute_category_effective_sla(
            cat, policies_by_id, default_policy, priorities_by_code
        )
        for svc_item in linked_services:
            svc_item.default_priority_code = cat.default_priority_code
            svc_item.estimated_sla_label = eff_label

    ConfigAuditService(db).record(
        section="categories_catalog",
        entity_type="ticket_category",
        entity_id=cat.id,
        catalog_id=catalog_id,
        action="update",
        actor=current_user,
        before_value=before,
        after_value={
            "name": cat.name,
            "default_ticket_type": cat.default_ticket_type,
            "default_priority_code": cat.default_priority_code,
            "default_sla_response_minutes": cat.default_sla_response_minutes,
            "default_sla_resolution_minutes": cat.default_sla_resolution_minutes,
            "default_support_group_id": str(cat.default_support_group_id) if cat.default_support_group_id else None,
        },
        summary=f"Categoría '{cat.name}' actualizada",
    )
    db.commit()
    return {
        "id": str(cat.id),
        "name": cat.name,
        "parent_id": str(cat.parent_id) if cat.parent_id else None,
        "default_ticket_type": cat.default_ticket_type,
        "default_priority_code": cat.default_priority_code,
        "default_sla_policy_id": str(cat.default_sla_policy_id) if cat.default_sla_policy_id else None,
        "default_sla_response_minutes": cat.default_sla_response_minutes,
        "default_sla_resolution_minutes": cat.default_sla_resolution_minutes,
        "default_support_group_id": str(cat.default_support_group_id) if cat.default_support_group_id else None,
        "script_template": cat.script_template,
    }


@router.post("/catalogs/{catalog_id}/categories/{category_id}/publish-service")
def publish_category_to_catalog(
    catalog_id: uuid.UUID,
    category_id: uuid.UUID,
    payload: PublishCategoryServiceRequest,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
) -> dict[str, Any]:
    """Creates, updates, or unpublishes the Portal Service linked to a Category/Subcategory."""
    from app.db.models import ServiceCatalogItem, SlaPolicy

    cat = db.scalar(
        select(TicketCategory).where(
            TicketCategory.catalog_id == catalog_id,
            TicketCategory.id == category_id,
        )
    )
    if cat is None:
        raise HTTPException(status_code=404, detail="Categoría no encontrada")

    existing = db.scalar(
        select(ServiceCatalogItem).where(
            ServiceCatalogItem.catalog_id == catalog_id,
            ServiceCatalogItem.category_id == cat.id,
            ServiceCatalogItem.is_active.is_(True),
        )
    )

    if payload.unpublish:
        if existing is not None:
            existing.is_active = False
            ConfigAuditService(db).record(
                section="categories_catalog",
                entity_type="service_catalog_item",
                entity_id=existing.id,
                catalog_id=catalog_id,
                action="update",
                actor=current_user,
                after_value={"published": False, "category_id": str(cat.id)},
                summary=f"Servicio '{existing.name}' retirado del portal",
            )
            db.commit()
        return {"published": False, "category_id": str(cat.id), "service": None}

    policies = list(
        db.scalars(
            select(SlaPolicy).where(SlaPolicy.catalog_id == catalog_id, SlaPolicy.is_active.is_(True))
        )
    )
    policies_by_id = {p.id: p for p in policies}
    default_policy = next((p for p in policies if p.is_default), policies[0] if policies else None)
    priorities_by_code = {
        p.code: p
        for p in db.scalars(select(TicketPriority).where(TicketPriority.catalog_id == catalog_id))
    }
    eff_resp, eff_res, _, eff_label = _compute_category_effective_sla(
        cat, policies_by_id, default_policy, priorities_by_code
    )

    friendly_name = (payload.name or "").strip() or cat.name
    friendly_desc = payload.description if payload.description is not None else cat.description
    approval_cfg = payload.approval_config or {
        "mode": "manager_ad",
        "approver_user_ids": [],
        "approver_role_code": None,
        "auto_approve_without_manager": False,
    }

    if existing is None:
        resolved_icon = payload.icon_name
        resolved_accent = payload.accent_color
        if not resolved_icon or (resolved_icon == "laptop" and not resolved_accent and not payload.image_media_id):
            from app.services.catalog_visuals_service import suggest_visual_for_text

            parent_cat = (
                db.scalar(select(TicketCategory).where(TicketCategory.id == cat.parent_id))
                if cat.parent_id
                else None
            )
            sugg = suggest_visual_for_text(
                friendly_name,
                category_name=cat.name,
                parent_category_name=parent_cat.name if parent_cat else None,
                description=friendly_desc,
            )
            resolved_icon = resolved_icon or sugg["icon_name"]
            if sugg["matched"] and resolved_icon == "laptop":
                resolved_icon = sugg["icon_name"]
            resolved_accent = resolved_accent or sugg["accent_color"]
        item = ServiceCatalogItem(
            catalog_id=catalog_id,
            category_id=cat.id,
            name=friendly_name,
            description=friendly_desc,
            icon_name=resolved_icon or "laptop",
            image_media_id=None if payload.clear_image else payload.image_media_id,
            visual_style=payload.visual_style or "icon",
            accent_color=resolved_accent,
            requires_approval=payload.requires_approval,
            default_priority_code=cat.default_priority_code,
            estimated_sla_label=eff_label,
            approval_config=approval_cfg,
            is_active=True,
        )
        db.add(item)
        db.flush()
        action = "create"
    else:
        item = existing
        item.name = friendly_name
        item.description = friendly_desc
        if payload.icon_name:
            item.icon_name = payload.icon_name
        if payload.clear_image:
            item.image_media_id = None
        elif payload.image_media_id is not None:
            item.image_media_id = payload.image_media_id
        if payload.visual_style:
            item.visual_style = payload.visual_style
        if payload.accent_color is not None:
            item.accent_color = payload.accent_color or None
        item.requires_approval = payload.requires_approval
        item.default_priority_code = cat.default_priority_code
        item.estimated_sla_label = eff_label
        item.approval_config = approval_cfg
        action = "update"

    ConfigAuditService(db).record(
        section="categories_catalog",
        entity_type="service_catalog_item",
        entity_id=item.id,
        catalog_id=catalog_id,
        action=action,
        actor=current_user,
        after_value={
            "name": item.name,
            "category_id": str(cat.id),
            "ticket_type": cat.default_ticket_type,
            "priority": cat.default_priority_code,
            "sla_label": eff_label,
            "requires_approval": item.requires_approval,
        },
        summary=f"Categoría '{cat.name}' publicada en Catálogo como '{item.name}'",
    )
    db.commit()
    return {
        "published": True,
        "category_id": str(cat.id),
        "inherited": {
            "ticket_type": cat.default_ticket_type,
            "priority_code": cat.default_priority_code,
            "sla_response_minutes": eff_resp,
            "sla_resolution_minutes": eff_res,
            "support_group_id": str(cat.default_support_group_id) if cat.default_support_group_id else None,
        },
        "service": {
            "id": str(item.id),
            "category_id": str(cat.id),
            "name": item.name,
            "description": item.description,
            "icon_name": item.icon_name,
            "image_media_id": str(item.image_media_id) if item.image_media_id else None,
            "image_url": f"/api/v1/media/{item.image_media_id}" if item.image_media_id else None,
            "visual_style": item.visual_style or "icon",
            "accent_color": item.accent_color,
            "requires_approval": item.requires_approval,
            "approval_config": item.approval_config,
            "default_priority_code": item.default_priority_code,
            "estimated_sla_label": item.estimated_sla_label,
        },
    }


@router.delete("/catalogs/{catalog_id}/categories/{category_id}")
def delete_category(
    catalog_id: uuid.UUID,
    category_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from sqlalchemy import update
    from app.db.models import ServiceCatalogItem, Ticket

    cat = db.scalar(
        select(TicketCategory).where(
            TicketCategory.catalog_id == catalog_id,
            TicketCategory.id == category_id,
        )
    )
    if cat is None:
        raise HTTPException(status_code=404, detail="Categoría no encontrada")

    sub_ids = list(
        db.scalars(select(TicketCategory.id).where(TicketCategory.parent_id == category_id))
    )
    all_ids = [category_id, *sub_ids]
    db.execute(
        update(Ticket).where(Ticket.category_id.in_(all_ids)).values(category_id=None)
    )
    db.execute(
        update(ServiceCatalogItem)
        .where(ServiceCatalogItem.category_id.in_(all_ids))
        .values(category_id=None)
    )
    db.delete(cat)
    db.commit()
    return {"deleted": True, "id": str(category_id)}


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
