import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Role, UserCatalogRole


class TechnicianLimitReachedError(ValueError):
    pass


ALL_PERMISSIONS: list[dict[str, str]] = [
    {
        "key": "tickets.create",
        "label": "Crear tickets y solicitudes",
        "group": "Tickets",
    },
    {
        "key": "tickets.view_own",
        "label": "Ver sus propios tickets",
        "group": "Tickets",
    },
    {
        "key": "tickets.view_catalog",
        "label": "Ver todos los tickets del catálogo",
        "group": "Tickets",
    },
    {
        "key": "tickets.assign",
        "label": "Asignar y reasignar tickets",
        "group": "Tickets",
    },
    {
        "key": "tickets.work",
        "label": "Atender tickets, cambiar estado (hasta Resuelto) y subir evidencias",
        "group": "Tickets",
    },
    {
        "key": "tickets.approve_close",
        "label": "Aprobar y cerrar / rechazar tickets propios resueltos",
        "group": "Tickets",
    },
    {
        "key": "tickets.cancel",
        "label": "Cancelar tickets",
        "group": "Tickets",
    },
    {
        "key": "catalog.manage_schedules",
        "label": "Configurar horarios y días festivos del catálogo",
        "group": "Administración de Catálogo",
    },
    {
        "key": "catalog.manage_params",
        "label": "Parametrizar estados, prioridades, categorías y campos AD",
        "group": "Administración de Catálogo",
    },
    {
        "key": "wizard.access",
        "label": "Ejecutar Asistente de Configuración (Wizard)",
        "group": "Administración de Catálogo",
    },
    {
        "key": "reports.view_catalog",
        "label": "Ver métricas (Eficiencia, Utilización, Carga y SLA) del catálogo",
        "group": "Analítica",
    },
    {
        "key": "ad.sync",
        "label": "Configurar y sincronizar Active Directory / LDAP",
        "group": "Seguridad y Directorio",
    },
    {
        "key": "rbac.manage",
        "label": "Crear roles intermedios y asignar permisos",
        "group": "Seguridad y Directorio",
    },
    {
        "key": "system.admin",
        "label": "Administración global de plataforma y hasta 5 catálogos",
        "group": "Plataforma",
    },
]

SYSTEM_ROLES: list[dict[str, Any]] = [
    {
        "code": "admin_global",
        "name": "Administrador Global",
        "description": "Control total de los hasta 5 catálogos, AD/LDAP, RBAC y parámetros globales.",
        "is_system": True,
        "is_technician_role": False,
        "permissions": ["*"],
    },
    {
        "code": "supervisor",
        "name": "Supervisor / Service Delivery",
        "description": "Administra su catálogo, recibe triggers 3h/8h, reasigna casos y ve KPIs.",
        "is_system": True,
        "is_technician_role": True,
        "permissions": [
            "tickets.create",
            "tickets.view_own",
            "tickets.view_catalog",
            "tickets.assign",
            "tickets.work",
            "tickets.cancel",
            "catalog.manage_schedules",
            "catalog.manage_params",
            "reports.view_catalog",
        ],
    },
    {
        "code": "technician",
        "name": "Técnico / Ingeniero",
        "description": "Atiende tickets asignados, cambia estados hasta Resuelto y registra evidencias.",
        "is_system": True,
        "is_technician_role": True,
        "permissions": [
            "tickets.create",
            "tickets.view_own",
            "tickets.view_catalog",
            "tickets.work",
        ],
    },
    {
        "code": "end_user",
        "name": "Usuario Final",
        "description": "Portal de autoservicio: crea solicitudes y aprueba/cierra tickets resueltos.",
        "is_system": True,
        "is_technician_role": False,
        "permissions": [
            "tickets.create",
            "tickets.view_own",
            "tickets.approve_close",
        ],
    },
]


class RbacService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.settings = get_settings()

    def seed_system_roles(self) -> list[Role]:
        existing = {r.code: r for r in self.db.scalars(select(Role))}
        result: list[Role] = []
        for spec in SYSTEM_ROLES:
            if spec["code"] in existing:
                result.append(existing[spec["code"]])
            else:
                role = Role(**spec)
                self.db.add(role)
                result.append(role)
        self.db.flush()
        return result

    def create_custom_role(
        self,
        *,
        code: str,
        name: str,
        description: str | None,
        is_technician_role: bool,
        permissions: list[str],
    ) -> Role:
        valid_keys = {p["key"] for p in ALL_PERMISSIONS}
        invalid = [p for p in permissions if p not in valid_keys]
        if invalid:
            raise ValueError(f"Permisos inválidos: {invalid}")

        role = Role(
            code=code,
            name=name,
            description=description,
            is_system=False,
            is_technician_role=is_technician_role,
            permissions=sorted(set(permissions)),
        )
        self.db.add(role)
        self.db.flush()
        return role

    def assign_user_role(
        self,
        *,
        user_id: uuid.UUID,
        role_id: uuid.UUID,
        catalog_id: uuid.UUID | None,
        assigned_via: str = "manual",
    ) -> UserCatalogRole:
        role = self.db.scalar(select(Role).where(Role.id == role_id))
        if role is None:
            raise LookupError("Rol no encontrado")

        existing = self.db.scalar(
            select(UserCatalogRole).where(
                UserCatalogRole.user_id == user_id,
                UserCatalogRole.catalog_id == catalog_id,
                UserCatalogRole.role_id == role_id,
            )
        )
        if existing is not None:
            return existing

        # Enforce max 50 technicians per catalog
        if role.is_technician_role and catalog_id is not None:
            tech_count = (
                self.db.scalar(
                    select(func.count(func.distinct(UserCatalogRole.user_id)))
                    .join(Role, Role.id == UserCatalogRole.role_id)
                    .where(
                        UserCatalogRole.catalog_id == catalog_id,
                        Role.is_technician_role.is_(True),
                    )
                )
                or 0
            )
            already_tech_in_catalog = self.db.scalar(
                select(UserCatalogRole.id)
                .join(Role, Role.id == UserCatalogRole.role_id)
                .where(
                    UserCatalogRole.user_id == user_id,
                    UserCatalogRole.catalog_id == catalog_id,
                    Role.is_technician_role.is_(True),
                )
            )
            if not already_tech_in_catalog and tech_count >= self.settings.max_technicians_per_catalog:
                raise TechnicianLimitReachedError(
                    f"Se alcanzó el límite de {self.settings.max_technicians_per_catalog} "
                    "técnicos para este catálogo"
                )

        assignment = UserCatalogRole(
            user_id=user_id,
            catalog_id=catalog_id,
            role_id=role_id,
            assigned_via=assigned_via,
        )
        self.db.add(assignment)
        self.db.flush()
        return assignment
