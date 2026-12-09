import uuid
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import (
    CatalogSchedule,
    DynamicField,
    ServiceCatalog,
    TicketCategory,
    TicketPriority,
    TicketStatus,
    WizardProgress,
)


class WizardValidationError(ValueError):
    def __init__(self, missing_items: list[str]) -> None:
        self.missing_items = missing_items
        super().__init__("Faltan requisitos para activar el catálogo: " + "; ".join(missing_items))


class ParameterizationNotFoundError(LookupError):
    pass


DEFAULT_WEEKLY_HOURS: dict[str, Any] = {
    "mon": {"enabled": True, "start": "08:00", "end": "17:00"},
    "tue": {"enabled": True, "start": "08:00", "end": "17:00"},
    "wed": {"enabled": True, "start": "08:00", "end": "17:00"},
    "thu": {"enabled": True, "start": "08:00", "end": "17:00"},
    "fri": {"enabled": True, "start": "08:00", "end": "17:00"},
    "sat": {"enabled": False, "start": "09:00", "end": "13:00"},
    "sun": {"enabled": False, "start": "09:00", "end": "13:00"},
}

RECOMMENDED_STATUSES: list[dict[str, Any]] = [
    {
        "code": "nuevo",
        "name": "Nuevo",
        "color": "#7C3AED",
        "clock_behavior": "running",
        "tracks_metric": "time_to_assign",
        "followup_trigger_minutes": None,
        "auto_close_minutes": None,
        "require_end_user_close": False,
        "is_terminal": False,
        "is_initial": True,
        "sort_order": 1,
    },
    {
        "code": "en_progreso",
        "name": "En Progreso",
        "color": "#2563EB",
        "clock_behavior": "running",
        "tracks_metric": "active_handling",
        "followup_trigger_minutes": None,
        "auto_close_minutes": None,
        "require_end_user_close": False,
        "is_terminal": False,
        "sort_order": 2,
    },
    {
        "code": "espera_usuario",
        "name": "En Espera de Usuario",
        "color": "#F59E0B",
        "clock_behavior": "paused",
        "tracks_metric": "wait_user",
        "followup_trigger_minutes": 180,  # 3 horas
        "auto_close_minutes": None,
        "require_end_user_close": False,
        "is_terminal": False,
        "sort_order": 3,
    },
    {
        "code": "espera_proveedor",
        "name": "En Espera de Proveedor",
        "color": "#EA580C",
        "clock_behavior": "paused",
        "tracks_metric": "wait_vendor",
        "followup_trigger_minutes": 480,  # 8 horas
        "auto_close_minutes": None,
        "require_end_user_close": False,
        "is_terminal": False,
        "sort_order": 4,
    },
    {
        "code": "resuelto",
        "name": "Resuelto",
        "color": "#10B981",
        "clock_behavior": "stopped",
        "tracks_metric": "resolution_pending",
        "followup_trigger_minutes": None,
        "auto_close_minutes": 2880,  # 48 horas
        "require_end_user_close": True,
        "is_terminal": False,
        "sort_order": 5,
    },
    {
        "code": "cerrado",
        "name": "Cerrado",
        "color": "#475569",
        "clock_behavior": "stopped",
        "tracks_metric": "none",
        "followup_trigger_minutes": None,
        "auto_close_minutes": None,
        "require_end_user_close": False,
        "is_terminal": True,
        "sort_order": 6,
    },
    {
        "code": "cancelado",
        "name": "Cancelado",
        "color": "#94A3B8",
        "clock_behavior": "excluded",
        "tracks_metric": "none",
        "followup_trigger_minutes": None,
        "auto_close_minutes": None,
        "require_end_user_close": False,
        "is_terminal": True,
        "sort_order": 7,
    },
]

RECOMMENDED_PRIORITIES: list[dict[str, Any]] = [
    {
        "code": "critica",
        "name": "Crítica",
        "level": 1,
        "color": "#DC2626",
        "response_target_minutes": 15,
        "resolution_target_minutes": 120,
    },
    {
        "code": "alta",
        "name": "Alta",
        "level": 2,
        "color": "#F97316",
        "response_target_minutes": 30,
        "resolution_target_minutes": 240,
    },
    {
        "code": "media",
        "name": "Media",
        "level": 3,
        "color": "#7C3AED",
        "response_target_minutes": 60,
        "resolution_target_minutes": 480,
    },
    {
        "code": "baja",
        "name": "Baja",
        "level": 4,
        "color": "#64748B",
        "response_target_minutes": 120,
        "resolution_target_minutes": 1440,
    },
]

RECOMMENDED_AD_FIELDS: list[dict[str, Any]] = [
    {
        "field_key": "ad_manager",
        "label": "Aprobador (Manager AD)",
        "field_type": "ad_attribute",
        "ad_attribute_name": "manager",
        "is_required": False,
        "show_on_portal": True,
        "sort_order": 1,
    },
    {
        "field_key": "ad_location",
        "label": "Ubicación",
        "field_type": "ad_attribute",
        "ad_attribute_name": "physicalDeliveryOfficeName",
        "is_required": False,
        "show_on_portal": True,
        "sort_order": 2,
    },
    {
        "field_key": "ad_ip_phone",
        "label": "Extensión (IP Phone)",
        "field_type": "ad_attribute",
        "ad_attribute_name": "ipPhone",
        "is_required": False,
        "show_on_portal": True,
        "sort_order": 3,
    },
    {
        "field_key": "ad_department",
        "label": "Departamento",
        "field_type": "ad_attribute",
        "ad_attribute_name": "department",
        "is_required": False,
        "show_on_portal": True,
        "sort_order": 4,
    },
]


class ParameterizationService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_catalog(self, catalog_id: uuid.UUID) -> ServiceCatalog:
        catalog = self.db.scalar(select(ServiceCatalog).where(ServiceCatalog.id == catalog_id))
        if catalog is None:
            raise ParameterizationNotFoundError(f"Catálogo {catalog_id} no encontrado")
        return catalog

    def upsert_schedule(
        self,
        catalog_id: uuid.UUID,
        *,
        timezone: str,
        weekly_hours: dict[str, Any],
        holidays: list[dict[str, Any]],
        daily_work_hours: float | None = None,
    ) -> CatalogSchedule:
        self.get_catalog(catalog_id)
        for day, cfg in weekly_hours.items():
            if cfg.get("enabled") and cfg.get("start", "") >= cfg.get("end", ""):
                raise ValueError(
                    f"Horario inválido para '{day}': la hora de inicio debe ser menor a la de fin"
                )
        if daily_work_hours is not None and (daily_work_hours <= 0 or daily_work_hours > 24):
            raise ValueError("La jornada laboral diaria debe ser mayor a 0 y menor o igual a 24 horas")

        schedule = self.db.scalar(
            select(CatalogSchedule).where(CatalogSchedule.catalog_id == catalog_id)
        )
        if schedule is None:
            schedule = CatalogSchedule(
                catalog_id=catalog_id,
                timezone=timezone,
                weekly_hours=weekly_hours,
                holidays=holidays,
                daily_work_hours=float(daily_work_hours) if daily_work_hours is not None else 7.5,
            )
            self.db.add(schedule)
        else:
            schedule.timezone = timezone
            schedule.weekly_hours = weekly_hours
            schedule.holidays = holidays
            if daily_work_hours is not None:
                schedule.daily_work_hours = float(daily_work_hours)
        self.db.flush()
        return schedule

    def apply_recommended_statuses(self, catalog_id: uuid.UUID) -> list[TicketStatus]:
        self.get_catalog(catalog_id)
        self.db.execute(delete(TicketStatus).where(TicketStatus.catalog_id == catalog_id))
        created: list[TicketStatus] = []
        for item in RECOMMENDED_STATUSES:
            st = TicketStatus(catalog_id=catalog_id, **item)
            self.db.add(st)
            created.append(st)
        self.db.flush()
        return created

    def apply_recommended_priorities(self, catalog_id: uuid.UUID) -> list[TicketPriority]:
        self.get_catalog(catalog_id)
        self.db.execute(delete(TicketPriority).where(TicketPriority.catalog_id == catalog_id))
        created: list[TicketPriority] = []
        for item in RECOMMENDED_PRIORITIES:
            pr = TicketPriority(catalog_id=catalog_id, **item)
            self.db.add(pr)
            created.append(pr)
        self.db.flush()
        return created

    def apply_recommended_ad_fields(self, catalog_id: uuid.UUID) -> list[DynamicField]:
        self.get_catalog(catalog_id)
        existing_keys = set(
            self.db.scalars(
                select(DynamicField.field_key).where(DynamicField.catalog_id == catalog_id)
            )
        )
        created: list[DynamicField] = []
        for item in RECOMMENDED_AD_FIELDS:
            if item["field_key"] not in existing_keys:
                df = DynamicField(catalog_id=catalog_id, options=[], **item)
                self.db.add(df)
                created.append(df)
        self.db.flush()
        return created

    def get_or_create_wizard(self, catalog_id: uuid.UUID) -> WizardProgress:
        self.get_catalog(catalog_id)
        wp = self.db.scalar(select(WizardProgress).where(WizardProgress.catalog_id == catalog_id))
        if wp is None:
            wp = WizardProgress(
                catalog_id=catalog_id,
                current_step=1,
                completed_steps=[],
                ldap_mode="pending",
                ldap_config={},
            )
            self.db.add(wp)
            self.db.flush()
        return wp

    def get_wizard_checklist(self, catalog_id: uuid.UUID) -> dict[str, Any]:
        catalog = self.get_catalog(catalog_id)
        wp = self.get_or_create_wizard(catalog_id)
        schedule = self.db.scalar(
            select(CatalogSchedule).where(CatalogSchedule.catalog_id == catalog_id)
        )
        statuses = list(
            self.db.scalars(select(TicketStatus).where(TicketStatus.catalog_id == catalog_id))
        )
        priorities = list(
            self.db.scalars(select(TicketPriority).where(TicketPriority.catalog_id == catalog_id))
        )
        categories = list(
            self.db.scalars(select(TicketCategory).where(TicketCategory.catalog_id == catalog_id))
        )

        has_enabled_day = bool(
            schedule and any(cfg.get("enabled") for cfg in schedule.weekly_hours.values())
        )
        has_statuses = len(statuses) >= 2
        has_priorities = len(priorities) >= 1
        has_categories = len(categories) >= 1
        ldap_ok = wp.ldap_mode in ("tested", "deferred_local")

        missing: list[str] = []
        if not has_enabled_day:
            missing.append("Configurar al menos un día laboral en el horario del catálogo (Paso 3)")
        if not has_statuses:
            missing.append("Configurar los estados del ciclo de vida del ticket (Paso 4)")
        if not has_priorities:
            missing.append("Configurar al menos una prioridad con tiempos objetivo (Paso 4)")
        if not has_categories:
            missing.append("Crear al menos una categoría del catálogo de servicio (Paso 4)")
        if not ldap_ok:
            missing.append(
                "Probar conexión Active Directory/LDAP o seleccionar modo local de pruebas (Paso 5)"
            )

        return {
            "catalog_id": str(catalog.id),
            "wizard_completed": catalog.wizard_completed,
            "current_step": wp.current_step,
            "completed_steps": wp.completed_steps,
            "ldap_mode": wp.ldap_mode,
            "checks": {
                "catalog_created": True,
                "schedule_configured": has_enabled_day,
                "statuses_configured": has_statuses,
                "priorities_configured": has_priorities,
                "categories_configured": has_categories,
                "categories_count": len(categories),
                "ldap_ready": ldap_ok,
            },
            "ready_to_activate": len(missing) == 0,
            "missing_items": missing,
        }

    def activate_catalog(self, catalog_id: uuid.UUID) -> ServiceCatalog:
        checklist = self.get_wizard_checklist(catalog_id)
        if not checklist["ready_to_activate"]:
            raise WizardValidationError(checklist["missing_items"])

        catalog = self.get_catalog(catalog_id)
        catalog.wizard_completed = True
        catalog.is_active = True
        wp = self.get_or_create_wizard(catalog_id)
        wp.current_step = 6
        wp.completed_steps = [1, 2, 3, 4, 5, 6]
        self.db.flush()
        return catalog
