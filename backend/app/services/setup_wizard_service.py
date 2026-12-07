import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.models import (
    AdDomain,
    CatalogSchedule,
    EmailChannel,
    EmailTemplate,
    OnboardingWizardState,
    PriorityMatrix,
    ServiceCatalog,
    ServiceCatalogItem,
    SlaPolicy,
    StatusTransition,
    SupportGroup,
    SupportGroupMember,
    TicketCategory,
    TicketPriority,
    TicketStatus,
    User,
)
from app.services.catalog_service import CatalogService
from app.services.config_audit_service import ConfigAuditService
from app.services.parameterization_service import (
    DEFAULT_WEEKLY_HOURS,
    ParameterizationService,
)
from app.services.rbac_service import RbacService
from app.services.ticket_service import TicketService

WIZARD_STEP_METADATA: list[dict[str, Any]] = [
    {"step": 1, "key": "organization", "title": "Organización", "skippable": False},
    {"step": 2, "key": "schedule", "title": "Horario laboral", "skippable": True},
    {"step": 3, "key": "lifecycle", "title": "Ciclo de vida del ticket", "skippable": True},
    {"step": 4, "key": "priorities", "title": "Prioridades", "skippable": True},
    {"step": 5, "key": "sla_policies", "title": "Políticas SLA", "skippable": True},
    {"step": 6, "key": "groups_agents", "title": "Grupos y agentes", "skippable": True},
    {"step": 7, "key": "categories_catalog", "title": "Categorías y catálogo", "skippable": True},
    {"step": 8, "key": "email", "title": "Correo y plantillas", "skippable": True},
    {"step": 9, "key": "directory", "title": "Directorio AD/LDAP", "skippable": True},
    {"step": 10, "key": "summary", "title": "Resumen final", "skippable": False},
]

ITIL_STATUSES: list[dict[str, Any]] = [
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
        "is_reopen_status": False,
        "description": "Ticket recién creado pendiente de triage o asignación.",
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
        "is_initial": False,
        "is_reopen_status": False,
        "description": "El agente está trabajando activamente en el diagnóstico o ejecución.",
        "sort_order": 2,
    },
    {
        "code": "espera_usuario",
        "name": "En Espera de Usuario",
        "color": "#F59E0B",
        "clock_behavior": "paused",
        "tracks_metric": "wait_user",
        "followup_trigger_minutes": 180,
        "auto_close_minutes": None,
        "require_end_user_close": False,
        "is_terminal": False,
        "is_initial": False,
        "is_reopen_status": False,
        "description": "SLA en pausa esperando información o confirmación del solicitante.",
        "sort_order": 3,
    },
    {
        "code": "espera_proveedor",
        "name": "En Espera de Proveedor",
        "color": "#EA580C",
        "clock_behavior": "paused",
        "tracks_metric": "wait_vendor",
        "followup_trigger_minutes": 480,
        "auto_close_minutes": None,
        "require_end_user_close": False,
        "is_terminal": False,
        "is_initial": False,
        "is_reopen_status": False,
        "description": "SLA en pausa esperando respuesta de proveedor externo o fabricante.",
        "sort_order": 4,
    },
    {
        "code": "resuelto",
        "name": "Resuelto",
        "color": "#10B981",
        "clock_behavior": "stopped",
        "tracks_metric": "resolution_pending",
        "followup_trigger_minutes": None,
        "auto_close_minutes": 2880,
        "require_end_user_close": True,
        "is_terminal": False,
        "is_initial": False,
        "is_reopen_status": False,
        "description": "Solución aplicada; pendiente de confirmación del usuario o auto-cierre.",
        "sort_order": 5,
    },
    {
        "code": "reabierto",
        "name": "Reabierto",
        "color": "#E11D48",
        "clock_behavior": "running",
        "tracks_metric": "active_handling",
        "followup_trigger_minutes": None,
        "auto_close_minutes": None,
        "require_end_user_close": False,
        "is_terminal": False,
        "is_initial": False,
        "is_reopen_status": True,
        "description": "Ticket reabierto tras resolución o rechazo del solicitante.",
        "sort_order": 6,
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
        "is_initial": False,
        "is_reopen_status": False,
        "description": "Ticket finalizado y cerrado definitivamente.",
        "sort_order": 7,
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
        "is_initial": False,
        "is_reopen_status": False,
        "description": "Ticket anulado o rechazado; excluido de métricas SLA.",
        "sort_order": 8,
    },
]

ITIL_TRANSITIONS: list[dict[str, Any]] = [
    {
        "from_status_code": "nuevo",
        "to_status_code": "en_progreso",
        "label": "Iniciar atención",
        "allowed_role_codes": ["admin_global", "supervisor", "technician"],
        "required_fields": [],
        "sort_order": 1,
    },
    {
        "from_status_code": "nuevo",
        "to_status_code": "espera_usuario",
        "label": "Solicitar información",
        "allowed_role_codes": ["admin_global", "supervisor", "technician"],
        "required_fields": ["hold_reason", "estimated_resume_at"],
        "sort_order": 2,
    },
    {
        "from_status_code": "nuevo",
        "to_status_code": "cancelado",
        "label": "Cancelar ticket",
        "allowed_role_codes": ["admin_global", "supervisor"],
        "required_fields": ["cancel_reason"],
        "sort_order": 3,
    },
    {
        "from_status_code": "en_progreso",
        "to_status_code": "espera_usuario",
        "label": "Poner en espera de usuario",
        "allowed_role_codes": ["admin_global", "supervisor", "technician"],
        "required_fields": ["hold_reason", "estimated_resume_at"],
        "sort_order": 4,
    },
    {
        "from_status_code": "en_progreso",
        "to_status_code": "espera_proveedor",
        "label": "Poner en espera de proveedor",
        "allowed_role_codes": ["admin_global", "supervisor", "technician"],
        "required_fields": ["hold_reason", "estimated_resume_at"],
        "sort_order": 5,
    },
    {
        "from_status_code": "en_progreso",
        "to_status_code": "resuelto",
        "label": "Resolver ticket",
        "allowed_role_codes": ["admin_global", "supervisor", "technician"],
        "required_fields": ["root_cause", "solution"],
        "sort_order": 6,
    },
    {
        "from_status_code": "en_progreso",
        "to_status_code": "cancelado",
        "label": "Cancelar ticket",
        "allowed_role_codes": ["admin_global", "supervisor"],
        "required_fields": ["cancel_reason"],
        "sort_order": 7,
    },
    {
        "from_status_code": "espera_usuario",
        "to_status_code": "en_progreso",
        "label": "Reanudar atención",
        "allowed_role_codes": ["admin_global", "supervisor", "technician", "end_user"],
        "required_fields": [],
        "sort_order": 8,
    },
    {
        "from_status_code": "espera_usuario",
        "to_status_code": "resuelto",
        "label": "Resolver ticket",
        "allowed_role_codes": ["admin_global", "supervisor", "technician"],
        "required_fields": ["root_cause", "solution"],
        "sort_order": 9,
    },
    {
        "from_status_code": "espera_usuario",
        "to_status_code": "cancelado",
        "label": "Cancelar por falta de respuesta",
        "allowed_role_codes": ["admin_global", "supervisor"],
        "required_fields": ["cancel_reason"],
        "sort_order": 10,
    },
    {
        "from_status_code": "espera_proveedor",
        "to_status_code": "en_progreso",
        "label": "Reanudar atención",
        "allowed_role_codes": ["admin_global", "supervisor", "technician"],
        "required_fields": [],
        "sort_order": 11,
    },
    {
        "from_status_code": "espera_proveedor",
        "to_status_code": "resuelto",
        "label": "Resolver ticket",
        "allowed_role_codes": ["admin_global", "supervisor", "technician"],
        "required_fields": ["root_cause", "solution"],
        "sort_order": 12,
    },
    {
        "from_status_code": "resuelto",
        "to_status_code": "cerrado",
        "label": "Aprobar y cerrar",
        "allowed_role_codes": ["end_user", "admin_global"],
        "required_fields": [],
        "sort_order": 13,
    },
    {
        "from_status_code": "resuelto",
        "to_status_code": "reabierto",
        "label": "Reabrir ticket",
        "allowed_role_codes": ["end_user", "admin_global", "supervisor"],
        "required_fields": ["reopen_reason"],
        "sort_order": 14,
    },
    {
        "from_status_code": "reabierto",
        "to_status_code": "en_progreso",
        "label": "Retomar atención",
        "allowed_role_codes": ["admin_global", "supervisor", "technician"],
        "required_fields": [],
        "sort_order": 15,
    },
    {
        "from_status_code": "reabierto",
        "to_status_code": "resuelto",
        "label": "Resolver nuevamente",
        "allowed_role_codes": ["admin_global", "supervisor", "technician"],
        "required_fields": ["root_cause", "solution"],
        "sort_order": 16,
    },
    {
        "from_status_code": "cerrado",
        "to_status_code": "reabierto",
        "label": "Reabrir ticket cerrado",
        "allowed_role_codes": ["admin_global", "supervisor"],
        "required_fields": ["reopen_reason"],
        "sort_order": 17,
    },
]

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

DEFAULT_SLA_POLICIES: list[dict[str, Any]] = [
    {
        "name": "SLA Estándar (Horario Laboral)",
        "description": "Política predeterminada ITIL aplicada en horario laboral configurado.",
        "calendar_mode": "business_hours",
        "is_default": True,
        "apply_order": 100,
        "match_conditions": {},
        "targets_by_priority": {
            "critica": {"response_minutes": 15, "resolution_minutes": 120},
            "alta": {"response_minutes": 30, "resolution_minutes": 240},
            "media": {"response_minutes": 60, "resolution_minutes": 480},
            "baja": {"response_minutes": 120, "resolution_minutes": 1440},
        },
        "warning_threshold_pct": 75,
        "escalation_config": {},
    },
    {
        "name": "SLA Crítico 24x7",
        "description": "Atención continua 24x7 para servicios críticos o usuarios VIP.",
        "calendar_mode": "24x7",
        "is_default": False,
        "apply_order": 10,
        "match_conditions": {"vip_only": True},
        "targets_by_priority": {
            "critica": {"response_minutes": 10, "resolution_minutes": 60},
            "alta": {"response_minutes": 20, "resolution_minutes": 180},
            "media": {"response_minutes": 45, "resolution_minutes": 360},
            "baja": {"response_minutes": 90, "resolution_minutes": 720},
        },
        "warning_threshold_pct": 70,
        "escalation_config": {},
    },
]

DEFAULT_SUPPORT_GROUPS: list[dict[str, Any]] = [
    {
        "code": "mesa_ayuda",
        "name": "Mesa de Ayuda",
        "description": "Primer contacto L1: triage, soporte a usuario final y solicitudes estándar.",
        "support_level": "L1",
        "assignment_mode": "round_robin",
    },
    {
        "code": "infraestructura",
        "name": "Infraestructura",
        "description": "Soporte L2/L3 para servidores, nube, respaldos y directorio activo.",
        "support_level": "L2",
        "assignment_mode": "least_loaded",
    },
    {
        "code": "redes",
        "name": "Redes y Seguridad",
        "description": "Soporte L2/L3 para conectividad, firewalls, VPN y telefonía IP.",
        "support_level": "L2",
        "assignment_mode": "manual",
    },
]

DEFAULT_EMAIL_TEMPLATES: list[dict[str, Any]] = [
    {
        "template_code": "ticket_created",
        "name": "Confirmación de ticket creado",
        "event_trigger": "ticket.created",
        "subject_template": "[{{ticket_number}}] Recibimos tu solicitud: {{title}}",
        "body_template": (
            "Hola {{requester_name}},\n\n"
            "Tu ticket {{ticket_number}} ('{{title}}') ha sido registrado con prioridad {{priority}}.\n"
            "Puedes dar seguimiento en: {{ticket_url}}\n\n"
            "— {{organization_name}}"
        ),
        "available_variables": [
            "ticket_number",
            "title",
            "requester_name",
            "priority",
            "ticket_url",
            "organization_name",
        ],
    },
    {
        "template_code": "ticket_assigned",
        "name": "Ticket asignado a agente",
        "event_trigger": "ticket.assigned",
        "subject_template": "[{{ticket_number}}] Ticket asignado: {{title}}",
        "body_template": (
            "Hola {{assignee_name}},\n\n"
            "Se te ha asignado el ticket {{ticket_number}}: {{title}} (Prioridad: {{priority}}).\n"
            "Abrir ticket: {{ticket_url}}\n\n"
            "— {{organization_name}}"
        ),
        "available_variables": [
            "ticket_number",
            "title",
            "assignee_name",
            "priority",
            "ticket_url",
            "organization_name",
        ],
    },
    {
        "template_code": "ticket_resolved",
        "name": "Ticket resuelto (confirmación de usuario)",
        "event_trigger": "ticket.resolved",
        "subject_template": "[{{ticket_number}}] Tu ticket fue marcado como Resuelto",
        "body_template": (
            "Hola {{requester_name}},\n\n"
            "El ticket {{ticket_number}} ('{{title}}') fue marcado como Resuelto.\n"
            "Aprobar y cerrar: {{approve_close_url}}\n"
            "Reportar que no está resuelto: {{reject_resolve_url}}\n\n"
            "— {{organization_name}}"
        ),
        "available_variables": [
            "ticket_number",
            "title",
            "requester_name",
            "approve_close_url",
            "reject_resolve_url",
            "organization_name",
        ],
    },
    {
        "template_code": "sla_warning",
        "name": "Advertencia de SLA por vencer",
        "event_trigger": "sla.warning",
        "subject_template": "SLA Por Vencer ({{sla_percent}}%): {{ticket_number}}",
        "body_template": (
            "Alerta de SLA: El ticket {{ticket_number}} ('{{title}}') alcanzó el {{sla_percent}}% de su tiempo objetivo.\n"
            "Revisar en: {{ticket_url}}\n\n"
            "— {{organization_name}}"
        ),
        "available_variables": [
            "ticket_number",
            "title",
            "sla_percent",
            "ticket_url",
            "organization_name",
        ],
    },
    {
        "template_code": "sla_breached",
        "name": "Alerta de SLA vencido",
        "event_trigger": "sla.breached",
        "subject_template": "SLA Vencido (100%): {{ticket_number}}",
        "body_template": (
            "ALERTA CRÍTICA: El ticket {{ticket_number}} ('{{title}}') superó el 100% de su SLA.\n"
            "Revisar de inmediato: {{ticket_url}}\n\n"
            "— {{organization_name}}"
        ),
        "available_variables": [
            "ticket_number",
            "title",
            "sla_percent",
            "ticket_url",
            "organization_name",
        ],
    },
    {
        "template_code": "followup_trigger",
        "name": "Seguimiento por tiempo en espera",
        "event_trigger": "followup.triggered",
        "subject_template": "Seguimiento requerido ({{hours}}h): {{ticket_number}}",
        "body_template": (
            "El ticket {{ticket_number}} ('{{title}}') lleva más de {{hours}} horas hábiles en '{{status_name}}' sin respuesta.\n"
            "Revisar en: {{ticket_url}}\n\n"
            "— {{organization_name}}"
        ),
        "available_variables": [
            "ticket_number",
            "title",
            "hours",
            "status_name",
            "ticket_url",
            "organization_name",
        ],
    },
    {
        "template_code": "manager_approval_request",
        "name": "Solicitud de aprobación del gerente",
        "event_trigger": "approval.requested",
        "subject_template": "Aprobación requerida [{{ticket_number}}]: {{service_name}}",
        "body_template": (
            "{{requester_name}} solicitó '{{service_name}}'.\n\n"
            "Aprobar: {{approve_url}}\n"
            "Rechazar: {{reject_url}}\n\n"
            "— {{organization_name}}"
        ),
        "available_variables": [
            "ticket_number",
            "service_name",
            "requester_name",
            "approve_url",
            "reject_url",
            "organization_name",
        ],
    },
]


def apply_itil_statuses(db: Session, catalog_id: uuid.UUID) -> list[TicketStatus]:
    """Replaces statuses for a catalog with the complete 8-status ITIL set (including reabierto)."""
    db.execute(delete(TicketStatus).where(TicketStatus.catalog_id == catalog_id))
    created: list[TicketStatus] = []
    for item in ITIL_STATUSES:
        st = TicketStatus(catalog_id=catalog_id, **item)
        db.add(st)
        created.append(st)
    db.flush()
    return created


def apply_itil_transitions(db: Session, catalog_id: uuid.UUID) -> list[StatusTransition]:
    """Replaces transition graph for a catalog with ITIL default transitions."""
    db.execute(delete(StatusTransition).where(StatusTransition.catalog_id == catalog_id))
    created: list[StatusTransition] = []
    for item in ITIL_TRANSITIONS:
        tr = StatusTransition(catalog_id=catalog_id, **item)
        db.add(tr)
        created.append(tr)
    db.flush()
    return created


def apply_default_sla_policies(db: Session, catalog_id: uuid.UUID) -> list[SlaPolicy]:
    """Creates default business_hours + 24x7 SLA policies if none exist (or replaces if empty)."""
    existing = list(db.scalars(select(SlaPolicy).where(SlaPolicy.catalog_id == catalog_id)))
    if existing:
        return existing
    created: list[SlaPolicy] = []
    for item in DEFAULT_SLA_POLICIES:
        pol = SlaPolicy(catalog_id=catalog_id, **item)
        db.add(pol)
        created.append(pol)
    db.flush()
    return created


def apply_default_support_groups(db: Session, catalog_id: uuid.UUID) -> list[SupportGroup]:
    """Creates default L1/L2 support groups if they do not exist yet."""
    existing_codes = set(
        db.scalars(select(SupportGroup.code).where(SupportGroup.catalog_id == catalog_id))
    )
    created: list[SupportGroup] = []
    for item in DEFAULT_SUPPORT_GROUPS:
        if item["code"] not in existing_codes:
            grp = SupportGroup(catalog_id=catalog_id, **item)
            db.add(grp)
            created.append(grp)
    db.flush()
    return list(
        db.scalars(
            select(SupportGroup)
            .where(SupportGroup.catalog_id == catalog_id)
            .order_by(SupportGroup.support_level.asc(), SupportGroup.name.asc())
        )
    )


def apply_default_email_templates(
    db: Session, catalog_id: uuid.UUID | None = None
) -> list[EmailTemplate]:
    """Seeds default Spanish notification templates if missing."""
    cond = (
        EmailTemplate.catalog_id == catalog_id
        if catalog_id is not None
        else EmailTemplate.catalog_id.is_(None)
    )
    existing_codes = set(db.scalars(select(EmailTemplate.template_code).where(cond)))
    for item in DEFAULT_EMAIL_TEMPLATES:
        if item["template_code"] not in existing_codes:
            db.add(EmailTemplate(catalog_id=catalog_id, **item))
    db.flush()
    return list(
        db.scalars(select(EmailTemplate).where(cond).order_by(EmailTemplate.template_code.asc()))
    )


class SetupWizardService:
    """Orchestrates the resumable, skippable 10-step Phase 0 onboarding wizard."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.audit = ConfigAuditService(db)

    def get_or_create_state(self, actor: User | None = None) -> OnboardingWizardState:
        state = self.db.scalar(
            select(OnboardingWizardState).where(OnboardingWizardState.id == 1)
        )
        if state is None:
            first_catalog = self.db.scalar(
                select(ServiceCatalog).order_by(ServiceCatalog.created_at.asc())
            )
            sys_settings = CatalogService(self.db).get_or_create_system_settings()
            state = OnboardingWizardState(
                id=1,
                active_catalog_id=first_catalog.id if first_catalog else None,
                current_step=10 if sys_settings.setup_completed else 1,
                completed_steps=list(range(1, 11)) if sys_settings.setup_completed else [],
                skipped_steps=[],
                step_drafts={},
                status="completed" if sys_settings.setup_completed else "not_started",
                started_by_user_id=actor.id if actor else None,
            )
            self.db.add(state)
            self.db.flush()
        return state

    def ensure_active_catalog(
        self,
        *,
        name: str = "Mesa de Servicio TI",
        slug: str = "ti-soporte",
        department_code: str = "TI",
        actor: User | None = None,
    ) -> ServiceCatalog:
        state = self.get_or_create_state(actor=actor)
        if state.active_catalog_id is not None:
            existing = self.db.scalar(
                select(ServiceCatalog).where(ServiceCatalog.id == state.active_catalog_id)
            )
            if existing is not None:
                return existing

        first_catalog = self.db.scalar(
            select(ServiceCatalog).order_by(ServiceCatalog.created_at.asc())
        )
        if first_catalog is not None:
            state.active_catalog_id = first_catalog.id
            self.db.flush()
            return first_catalog

        cat = CatalogService(self.db).create_catalog(
            slug=slug,
            name=name,
            department_code=department_code,
            description="Catálogo inicial creado por el asistente de configuración.",
        )
        state.active_catalog_id = cat.id
        if state.status == "not_started":
            state.status = "in_progress"
        self.audit.record(
            section="organization",
            entity_type="service_catalog",
            entity_id=cat.id,
            catalog_id=cat.id,
            action="create",
            actor=actor,
            after_value={"slug": cat.slug, "name": cat.name, "department_code": cat.department_code},
            summary=f"Catálogo inicial '{cat.name}' creado desde el asistente",
        )
        self.db.flush()
        return cat

    def apply_itil_defaults(
        self, catalog_id: uuid.UUID, *, actor: User | None = None
    ) -> dict[str, Any]:
        param_svc = ParameterizationService(self.db)
        param_svc.get_catalog(catalog_id)
        sys_settings = CatalogService(self.db).get_or_create_system_settings()

        # Schedule if missing
        sched = self.db.scalar(
            select(CatalogSchedule).where(CatalogSchedule.catalog_id == catalog_id)
        )
        if sched is None:
            param_svc.upsert_schedule(
                catalog_id,
                timezone=sys_settings.timezone or "America/Panama",
                weekly_hours=DEFAULT_WEEKLY_HOURS,
                holidays=[],
            )

        statuses = apply_itil_statuses(self.db, catalog_id)
        transitions = apply_itil_transitions(self.db, catalog_id)

        # Priorities if empty
        existing_prios = list(
            self.db.scalars(select(TicketPriority).where(TicketPriority.catalog_id == catalog_id))
        )
        if not existing_prios:
            existing_prios = param_svc.apply_recommended_priorities(catalog_id)

        # Priority matrix if empty
        existing_matrix = list(
            self.db.scalars(
                select(PriorityMatrix).where(
                    PriorityMatrix.catalog_id == catalog_id,
                    PriorityMatrix.category_id.is_(None),
                )
            )
        )
        if not existing_matrix:
            for cell in DEFAULT_PRIORITY_MATRIX:
                self.db.add(PriorityMatrix(catalog_id=catalog_id, category_id=None, **cell))
            self.db.flush()

        policies = apply_default_sla_policies(self.db, catalog_id)
        groups = apply_default_support_groups(self.db, catalog_id)
        templates = apply_default_email_templates(self.db, None)
        RbacService(self.db).seed_system_roles()
        param_svc.apply_recommended_ad_fields(catalog_id)

        self.audit.record(
            section="wizard",
            entity_type="service_catalog",
            entity_id=catalog_id,
            catalog_id=catalog_id,
            action="apply_defaults",
            actor=actor,
            after_value={
                "statuses": len(statuses),
                "transitions": len(transitions),
                "priorities": len(existing_prios),
                "sla_policies": len(policies),
                "support_groups": len(groups),
                "email_templates": len(templates),
            },
            summary="Precarga de valores por defecto ITIL aplicada",
        )
        return {
            "catalog_id": str(catalog_id),
            "statuses_count": len(statuses),
            "transitions_count": len(transitions),
            "priorities_count": len(existing_prios),
            "sla_policies_count": len(policies),
            "support_groups_count": len(groups),
            "email_templates_count": len(templates),
        }

    def update_step(
        self,
        *,
        step_number: int,
        action: str,
        draft: dict[str, Any] | None = None,
        next_step: int | None = None,
        actor: User | None = None,
    ) -> OnboardingWizardState:
        state = self.get_or_create_state(actor=actor)
        before = {
            "current_step": state.current_step,
            "completed_steps": list(state.completed_steps or []),
            "skipped_steps": list(state.skipped_steps or []),
            "status": state.status,
        }
        completed = set(state.completed_steps or [])
        skipped = set(state.skipped_steps or [])

        if action == "complete":
            completed.add(step_number)
            skipped.discard(step_number)
        elif action == "skip":
            if step_number not in completed:
                skipped.add(step_number)
        # action == "draft" only saves draft & current_step

        state.completed_steps = sorted(completed)
        state.skipped_steps = sorted(skipped)
        if draft is not None:
            drafts = dict(state.step_drafts or {})
            drafts[str(step_number)] = draft
            state.step_drafts = drafts
        if next_step is not None and 1 <= next_step <= 10:
            state.current_step = next_step
        else:
            state.current_step = min(10, step_number + 1) if action in ("complete", "skip") else step_number
        if state.status == "not_started":
            state.status = "in_progress"
        if actor and state.started_by_user_id is None:
            state.started_by_user_id = actor.id

        self.db.flush()
        self.audit.record(
            section="wizard",
            entity_type="onboarding_wizard_state",
            entity_id="1",
            catalog_id=state.active_catalog_id,
            action="wizard_step",
            actor=actor,
            before_value=before,
            after_value={
                "current_step": state.current_step,
                "completed_steps": state.completed_steps,
                "skipped_steps": state.skipped_steps,
                "step_action": action,
                "step_number": step_number,
            },
            summary=f"Paso {step_number} del asistente: {action}",
        )
        return state

    def get_summary(self) -> dict[str, Any]:
        sys_settings = CatalogService(self.db).get_or_create_system_settings()
        state = self.get_or_create_state()
        catalog = (
            self.db.scalar(select(ServiceCatalog).where(ServiceCatalog.id == state.active_catalog_id))
            if state.active_catalog_id
            else self.db.scalar(select(ServiceCatalog).order_by(ServiceCatalog.created_at.asc()))
        )
        cat_id = catalog.id if catalog else None

        schedule = (
            self.db.scalar(select(CatalogSchedule).where(CatalogSchedule.catalog_id == cat_id))
            if cat_id
            else None
        )
        statuses_count = (
            self.db.scalar(
                select(func.count()).select_from(TicketStatus).where(TicketStatus.catalog_id == cat_id)
            )
            or 0
            if cat_id
            else 0
        )
        transitions_count = (
            self.db.scalar(
                select(func.count())
                .select_from(StatusTransition)
                .where(StatusTransition.catalog_id == cat_id)
            )
            or 0
            if cat_id
            else 0
        )
        priorities_count = (
            self.db.scalar(
                select(func.count())
                .select_from(TicketPriority)
                .where(TicketPriority.catalog_id == cat_id)
            )
            or 0
            if cat_id
            else 0
        )
        matrix_count = (
            self.db.scalar(
                select(func.count())
                .select_from(PriorityMatrix)
                .where(PriorityMatrix.catalog_id == cat_id, PriorityMatrix.category_id.is_(None))
            )
            or 0
            if cat_id
            else 0
        )
        sla_policies = (
            list(self.db.scalars(select(SlaPolicy).where(SlaPolicy.catalog_id == cat_id)))
            if cat_id
            else []
        )
        groups_count = (
            self.db.scalar(
                select(func.count()).select_from(SupportGroup).where(SupportGroup.catalog_id == cat_id)
            )
            or 0
            if cat_id
            else 0
        )
        users_count = self.db.scalar(select(func.count()).select_from(User)) or 0
        categories_count = (
            self.db.scalar(
                select(func.count())
                .select_from(TicketCategory)
                .where(TicketCategory.catalog_id == cat_id)
            )
            or 0
            if cat_id
            else 0
        )
        services_count = (
            self.db.scalar(
                select(func.count())
                .select_from(ServiceCatalogItem)
                .where(ServiceCatalogItem.catalog_id == cat_id, ServiceCatalogItem.is_active.is_(True))
            )
            or 0
            if cat_id
            else 0
        )
        email_channels_count = self.db.scalar(select(func.count()).select_from(EmailChannel)) or 0
        email_templates_count = self.db.scalar(select(func.count()).select_from(EmailTemplate)) or 0
        ad_domains_count = self.db.scalar(select(func.count()).select_from(AdDomain)) or 0

        return {
            "organization": {
                "organization_name": sys_settings.organization_name,
                "logo_media_id": str(sys_settings.logo_media_id) if sys_settings.logo_media_id else None,
                "timezone": sys_settings.timezone,
                "language_mode": sys_settings.language_mode,
                "default_language": sys_settings.default_language,
                "date_format": sys_settings.date_format,
                "time_format": sys_settings.time_format,
                "currency": sys_settings.currency,
                "base_url": sys_settings.base_url,
                "numbering_config": sys_settings.numbering_config,
            },
            "catalog": (
                {
                    "id": str(catalog.id),
                    "slug": catalog.slug,
                    "name": catalog.name,
                    "department_code": catalog.department_code,
                    "wizard_completed": catalog.wizard_completed,
                }
                if catalog
                else None
            ),
            "schedule": {
                "configured": schedule is not None,
                "timezone": schedule.timezone if schedule else sys_settings.timezone,
                "enabled_days": sum(
                    1 for v in (schedule.weekly_hours or {}).values() if isinstance(v, dict) and v.get("enabled")
                )
                if schedule
                else 0,
                "holidays_count": len(schedule.holidays or []) if schedule else 0,
            },
            "lifecycle": {
                "statuses_count": statuses_count,
                "transitions_count": transitions_count,
            },
            "priorities": {
                "priorities_count": priorities_count,
                "matrix_cells_count": matrix_count,
            },
            "sla_policies": {
                "count": len(sla_policies),
                "has_24x7": any(p.calendar_mode == "24x7" for p in sla_policies),
                "names": [p.name for p in sla_policies],
            },
            "groups_agents": {
                "groups_count": groups_count,
                "users_count": users_count,
            },
            "categories_catalog": {
                "categories_count": categories_count,
                "services_count": services_count,
            },
            "email": {
                "channels_count": email_channels_count,
                "templates_count": email_templates_count,
            },
            "directory": {
                "domains_count": ad_domains_count,
            },
            "sample_data_loaded": sys_settings.sample_data_loaded,
        }

    def load_sample_data(
        self, catalog_id: uuid.UUID, *, actor: User | None = None
    ) -> dict[str, int]:
        """Idempotently loads realistic Spanish ITSM sample data (agents, groups, categories, services, tickets)."""
        sys_settings = CatalogService(self.db).get_or_create_system_settings()
        if sys_settings.sample_data_loaded:
            return {"already_loaded": 1, "agents": 0, "categories": 0, "services": 0, "tickets": 0}

        rbac = RbacService(self.db)
        roles = {r.code: r for r in rbac.seed_system_roles()}

        # Sample agents + end user
        sample_users_spec = [
            ("ana.soporte@demo.local", "Ana Martínez", "Mesa de Ayuda", "technician", "mesa_ayuda"),
            ("carlos.infra@demo.local", "Carlos Gómez", "Infraestructura", "technician", "infraestructura"),
            ("laura.lider@demo.local", "Laura Ramírez", "Service Delivery", "supervisor", "mesa_ayuda"),
            ("usuario.demo@demo.local", "Sofía Herrera", "Finanzas", "end_user", None),
        ]
        groups_by_code = {
            g.code: g
            for g in self.db.scalars(
                select(SupportGroup).where(SupportGroup.catalog_id == catalog_id)
            )
        }
        created_users: dict[str, User] = {}
        agents_created = 0
        for upn, display_name, dept, role_code, group_code in sample_users_spec:
            u = self.db.scalar(select(User).where(User.upn == upn))
            if u is None:
                u = User(
                    username=upn.split("@")[0],
                    upn=upn,
                    email=upn,
                    display_name=display_name,
                    department=dept,
                    location="Sede Principal",
                    auth_source="local",
                    password_hash=hash_password("Demo1234!"),
                    is_active=True,
                )
                self.db.add(u)
                self.db.flush()
                agents_created += 1
            created_users[upn] = u
            if role_code in roles:
                rbac.assign_user_role(
                    user_id=u.id,
                    role_id=roles[role_code].id,
                    catalog_id=catalog_id,
                    assigned_via="sample_data",
                )
            if group_code and group_code in groups_by_code:
                grp = groups_by_code[group_code]
                exists_member = self.db.scalar(
                    select(SupportGroupMember).where(
                        SupportGroupMember.group_id == grp.id,
                        SupportGroupMember.user_id == u.id,
                    )
                )
                if exists_member is None:
                    self.db.add(
                        SupportGroupMember(
                            group_id=grp.id,
                            user_id=u.id,
                            is_lead=(role_code == "supervisor"),
                        )
                    )
        self.db.flush()

        # Sample categories & subcategories
        sample_tree = [
            (
                "Hardware y Equipos",
                [
                    ("Falla de laptop o estación", "incidente", "alta"),
                    ("Solicitud de monitor o periférico", "solicitud", "baja"),
                ],
            ),
            (
                "Accesos y Cuentas",
                [
                    ("Restablecimiento de contraseña", "solicitud", "media"),
                    ("Acceso a VPN corporativa", "solicitud", "alta"),
                ],
            ),
            (
                "Red y Conectividad",
                [
                    ("Caída de red / Wi-Fi", "incidente", "critica"),
                ],
            ),
        ]
        cats_created = 0
        subcats_by_name: dict[str, TicketCategory] = {}
        existing_roots = {
            c.name: c
            for c in self.db.scalars(
                select(TicketCategory).where(
                    TicketCategory.catalog_id == catalog_id, TicketCategory.parent_id.is_(None)
                )
            )
        }
        for root_name, children in sample_tree:
            root = existing_roots.get(root_name)
            if root is None:
                root = TicketCategory(
                    catalog_id=catalog_id,
                    name=root_name,
                    default_ticket_type="incidente",
                    default_priority_code="media",
                )
                self.db.add(root)
                self.db.flush()
                cats_created += 1
            for child_name, ttype, prio in children:
                child = self.db.scalar(
                    select(TicketCategory).where(
                        TicketCategory.catalog_id == catalog_id,
                        TicketCategory.parent_id == root.id,
                        TicketCategory.name == child_name,
                    )
                )
                if child is None:
                    child = TicketCategory(
                        catalog_id=catalog_id,
                        parent_id=root.id,
                        name=child_name,
                        default_ticket_type=ttype,
                        default_priority_code=prio,
                    )
                    self.db.add(child)
                    self.db.flush()
                    cats_created += 1
                subcats_by_name[child_name] = child

        # Sample Service Catalog items
        sample_services = [
            (
                "Solicitud de acceso VPN",
                "Habilitación de perfil VPN corporativo para trabajo remoto.",
                "Acceso a VPN corporativa",
                True,
                "alta",
                "4 horas",
            ),
            (
                "Nuevo equipo o periférico",
                "Solicitud de monitor adicional, teclado o reemplazo de laptop.",
                "Solicitud de monitor o periférico",
                True,
                "baja",
                "24 horas",
            ),
            (
                "Restablecer contraseña",
                "Desbloqueo de cuenta o cambio de contraseña de dominio.",
                "Restablecimiento de contraseña",
                False,
                "media",
                "1 hora",
            ),
        ]
        services_created = 0
        existing_svcs = set(
            self.db.scalars(
                select(ServiceCatalogItem.name).where(ServiceCatalogItem.catalog_id == catalog_id)
            )
        )
        for s_name, s_desc, cat_name, req_app, prio, sla_lbl in sample_services:
            if s_name not in existing_svcs:
                cat = subcats_by_name.get(cat_name)
                self.db.add(
                    ServiceCatalogItem(
                        catalog_id=catalog_id,
                        category_id=cat.id if cat else None,
                        name=s_name,
                        description=s_desc,
                        requires_approval=req_app,
                        default_priority_code=prio,
                        estimated_sla_label=sla_lbl,
                    )
                )
                services_created += 1
        self.db.flush()

        # Sample tickets
        requester = created_users["usuario.demo@demo.local"]
        tech = created_users["ana.soporte@demo.local"]
        ticket_svc = TicketService(self.db)
        tickets_created = 0
        sample_tickets = [
            (
                "incidente",
                "Intermitencia de Wi-Fi en sala de juntas piso 3",
                "Los equipos pierden conexión cada 10 minutos durante videollamadas.",
                "alta",
                "Caída de red / Wi-Fi",
                True,
            ),
            (
                "solicitud",
                "Habilitar acceso VPN para viaje de auditoría",
                "Requiero acceso VPN del lunes al viernes para conectarme al ERP.",
                "media",
                "Acceso a VPN corporativa",
                False,
            ),
        ]
        for ttype, title, desc, prio, subcat_name, do_assign in sample_tickets:
            cat = subcats_by_name.get(subcat_name)
            t = ticket_svc.create_ticket(
                catalog_id=catalog_id,
                ticket_type=ttype,
                title=title,
                description=desc,
                requester=requester,
                priority_code=prio,
                category_id=cat.id if cat else None,
            )
            if do_assign:
                ticket_svc.assign_ticket(t, assignee_id=tech.id, actor=actor or tech)
            tickets_created += 1

        sys_settings.sample_data_loaded = True
        self.db.flush()
        self.audit.record(
            section="wizard",
            entity_type="sample_data",
            entity_id=catalog_id,
            catalog_id=catalog_id,
            action="load_sample_data",
            actor=actor,
            after_value={
                "agents": agents_created,
                "categories": cats_created,
                "services": services_created,
                "tickets": tickets_created,
            },
            summary="Datos de ejemplo cargados al finalizar el asistente",
        )
        return {
            "already_loaded": 0,
            "agents": agents_created,
            "categories": cats_created,
            "services": services_created,
            "tickets": tickets_created,
        }

    def complete_wizard(
        self,
        *,
        load_sample_data: bool = False,
        apply_missing_defaults: bool = True,
        actor: User | None = None,
    ) -> dict[str, Any]:
        sys_settings = CatalogService(self.db).get_or_create_system_settings()
        catalog = self.ensure_active_catalog(actor=actor)
        state = self.get_or_create_state(actor=actor)

        if apply_missing_defaults:
            # Ensure minimum viable ITIL setup so the app never starts empty even if steps were skipped
            has_statuses = (
                self.db.scalar(
                    select(func.count())
                    .select_from(TicketStatus)
                    .where(TicketStatus.catalog_id == catalog.id)
                )
                or 0
            )
            has_transitions = (
                self.db.scalar(
                    select(func.count())
                    .select_from(StatusTransition)
                    .where(StatusTransition.catalog_id == catalog.id)
                )
                or 0
            )
            if has_statuses == 0 or has_transitions == 0:
                self.apply_itil_defaults(catalog.id, actor=actor)
            else:
                # Ensure schedule, priorities, SLA policies, groups, and templates exist
                sched = self.db.scalar(
                    select(CatalogSchedule).where(CatalogSchedule.catalog_id == catalog.id)
                )
                if sched is None:
                    ParameterizationService(self.db).upsert_schedule(
                        catalog.id,
                        timezone=sys_settings.timezone or "America/Panama",
                        weekly_hours=DEFAULT_WEEKLY_HOURS,
                        holidays=[],
                    )
                has_prios = (
                    self.db.scalar(
                        select(func.count())
                        .select_from(TicketPriority)
                        .where(TicketPriority.catalog_id == catalog.id)
                    )
                    or 0
                )
                if has_prios == 0:
                    ParameterizationService(self.db).apply_recommended_priorities(catalog.id)
                apply_default_sla_policies(self.db, catalog.id)
                apply_default_support_groups(self.db, catalog.id)
                apply_default_email_templates(self.db, None)

        # Ensure at least one category exists so catalog is usable immediately
        has_cats = (
            self.db.scalar(
                select(func.count())
                .select_from(TicketCategory)
                .where(TicketCategory.catalog_id == catalog.id)
            )
            or 0
        )
        if has_cats == 0 and not load_sample_data:
            self.db.add(
                TicketCategory(
                    catalog_id=catalog.id,
                    name="General",
                    default_ticket_type="incidente",
                    default_priority_code="media",
                )
            )
            self.db.flush()

        sample_res = None
        if load_sample_data:
            sample_res = self.load_sample_data(catalog.id, actor=actor)

        now = datetime.now(timezone.utc)
        catalog.wizard_completed = True
        catalog.is_active = True
        sys_settings.setup_completed = True

        # Keep legacy per-catalog WizardProgress synchronized
        wp = ParameterizationService(self.db).get_or_create_wizard(catalog.id)
        if wp.ldap_mode == "pending":
            has_ad = (self.db.scalar(select(func.count()).select_from(AdDomain)) or 0) > 0
            wp.ldap_mode = "tested" if has_ad else "deferred_local"
        wp.current_step = 6
        wp.completed_steps = [1, 2, 3, 4, 5, 6]

        completed_steps = sorted(set(state.completed_steps or []) | {10})
        state.current_step = 10
        state.completed_steps = completed_steps
        state.status = "completed"
        state.completed_by_user_id = actor.id if actor else None
        state.completed_at = now

        self.db.flush()
        self.audit.record(
            section="wizard",
            entity_type="system_settings",
            entity_id="1",
            catalog_id=catalog.id,
            action="wizard_complete",
            actor=actor,
            after_value={
                "setup_completed": True,
                "catalog_id": str(catalog.id),
                "load_sample_data": load_sample_data,
                "completed_steps": state.completed_steps,
                "skipped_steps": state.skipped_steps,
            },
            summary="Asistente de configuración inicial completado",
        )
        return {
            "setup_completed": True,
            "catalog_id": str(catalog.id),
            "sample_data": sample_res,
            "summary": self.get_summary(),
        }
