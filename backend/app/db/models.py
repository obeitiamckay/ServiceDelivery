import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SystemSetting(Base):
    """Global platform parameterization (singleton row id=1)."""

    __tablename__ = "system_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    organization_name: Mapped[str] = mapped_column(String(200), nullable=False, default="Mi Empresa")
    language_mode: Mapped[str] = mapped_column(
        String(20), nullable=False, default="es_only"
    )  # 'es_only' | 'bilingual'
    default_language: Mapped[str] = mapped_column(String(5), nullable=False, default="es")
    max_catalogs: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    setup_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    logo_media_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("media_objects.id", ondelete="SET NULL"), nullable=True
    )
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="America/Panama")
    date_format: Mapped[str] = mapped_column(String(32), nullable=False, default="DD/MM/YYYY")
    time_format: Mapped[str] = mapped_column(String(16), nullable=False, default="24h")
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    base_url: Mapped[str] = mapped_column(
        String(512), nullable=False, default="https://service.mayszl.com"
    )
    default_notification_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    show_sla_to_end_user: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sso_config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    attachment_policy: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {
            "max_file_mb": 10,
            "max_files_per_request": 5,
            "allowed_extensions": [
                "png",
                "jpg",
                "jpeg",
                "webp",
                "gif",
                "pdf",
                "txt",
                "csv",
                "docx",
                "xlsx",
                "mp4",
                "webm",
            ],
            "blocked_extensions": [
                "exe",
                "msi",
                "bat",
                "cmd",
                "ps1",
                "sh",
                "js",
                "vbs",
                "html",
                "htm",
                "svg",
                "php",
                "jar",
                "scr",
            ],
        },
    )
    numbering_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {
            "incidente": {"prefix": "INC", "padding": 4},
            "solicitud": {"prefix": "SOL", "padding": 4},
            "problema": {"prefix": "PRB", "padding": 4},
            "cambio": {"prefix": "CHG", "padding": 4},
        },
    )
    sla_thresholds: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {"yellow_pct": 50, "orange_pct": 75, "red_pct": 100},
    )
    sample_data_loaded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    branding: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {
            "theme": "linear-light",
            "primary_gradient_from": "#7C3AED",
            "primary_gradient_to": "#F97316",
            "background": "#FFFFFF",
        },
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ServiceCatalog(Base):
    """Departmental service catalog / instance (hard-capped at 5)."""

    __tablename__ = "service_catalogs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    department_code: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    wizard_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    media_objects: Mapped[list["MediaObject"]] = relationship(back_populates="catalog")
    schedule: Mapped["CatalogSchedule | None"] = relationship(
        back_populates="catalog", uselist=False, cascade="all, delete-orphan"
    )
    statuses: Mapped[list["TicketStatus"]] = relationship(
        back_populates="catalog", cascade="all, delete-orphan"
    )
    priorities: Mapped[list["TicketPriority"]] = relationship(
        back_populates="catalog", cascade="all, delete-orphan"
    )
    categories: Mapped[list["TicketCategory"]] = relationship(
        back_populates="catalog", cascade="all, delete-orphan"
    )
    dynamic_fields: Mapped[list["DynamicField"]] = relationship(
        back_populates="catalog", cascade="all, delete-orphan"
    )
    wizard_progress: Mapped["WizardProgress | None"] = relationship(
        back_populates="catalog", uselist=False, cascade="all, delete-orphan"
    )


class MediaObject(Base):
    """Metadata for images, videos, and evidence stored in PostgreSQL Large Objects."""

    __tablename__ = "media_objects"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="SET NULL"), nullable=True
    )
    lo_oid: Mapped[int] = mapped_column(BigInteger, nullable=False, unique=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    catalog: Mapped["ServiceCatalog | None"] = relationship(back_populates="media_objects")


class LifecycleAuditEvent(Base):
    """Immutable append-only lifecycle & time-tracking audit log."""

    __tablename__ = "lifecycle_audit_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="SET NULL"), nullable=True
    )
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    actor_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actor_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    previous_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    new_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    elapsed_calendar_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    elapsed_working_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )


class CatalogSchedule(Base):
    """Weekly working hours and holiday calendar per service catalog."""

    __tablename__ = "catalog_schedules"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("service_catalogs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="America/Panama"
    )
    weekly_hours: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    holidays: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    daily_work_hours: Mapped[float] = mapped_column(Float, nullable=False, default=7.5)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    catalog: Mapped["ServiceCatalog"] = relationship(back_populates="schedule")


class TicketStatus(Base):
    """Parameterizable lifecycle status with SLA clock behavior and follow-up thresholds."""

    __tablename__ = "ticket_statuses"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    color: Mapped[str] = mapped_column(String(20), nullable=False, default="#7C3AED")
    # 'running' | 'paused' | 'stopped' | 'excluded'
    clock_behavior: Mapped[str] = mapped_column(String(20), nullable=False)
    # 'time_to_assign' | 'active_handling' | 'wait_user' | 'wait_vendor' | 'resolution_pending' | 'none'
    tracks_metric: Mapped[str] = mapped_column(String(32), nullable=False, default="none")
    followup_trigger_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    auto_close_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    require_end_user_close: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_terminal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_initial: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_reopen_status: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    catalog: Mapped["ServiceCatalog"] = relationship(back_populates="statuses")


class TicketPriority(Base):
    """Parameterizable priority levels with response/resolution targets per catalog."""

    __tablename__ = "ticket_priorities"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    level: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    color: Mapped[str] = mapped_column(String(20), nullable=False, default="#F97316")
    response_target_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    resolution_target_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=480)

    catalog: Mapped["ServiceCatalog"] = relationship(back_populates="priorities")


class TicketCategory(Base):
    """Parameterizable category/subcategory tree per catalog."""

    __tablename__ = "ticket_categories"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ticket_categories.id", ondelete="CASCADE"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_ticket_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="incidente"
    )  # 'incidente' | 'solicitud'
    default_priority_code: Mapped[str] = mapped_column(String(64), nullable=False, default="media")
    default_sla_policy_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sla_policies.id", ondelete="SET NULL"), nullable=True
    )
    default_sla_response_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_sla_resolution_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_support_group_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("support_groups.id", ondelete="SET NULL"), nullable=True
    )
    script_template: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    catalog: Mapped["ServiceCatalog"] = relationship(back_populates="categories")


class DynamicField(Base):
    """Parameterizable custom fields & Active Directory attribute mappings per catalog."""

    __tablename__ = "dynamic_fields"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False
    )
    field_key: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(150), nullable=False)
    # 'text' | 'textarea' | 'number' | 'select' | 'multiselect' | 'date' | 'checkbox' | 'media' | 'ad_attribute'
    field_type: Mapped[str] = mapped_column(String(32), nullable=False)
    ad_attribute_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    options: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    is_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    show_on_portal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    catalog: Mapped["ServiceCatalog"] = relationship(back_populates="dynamic_fields")


class WizardProgress(Base):
    """Tracks foolproof 6-step setup wizard state per service catalog."""

    __tablename__ = "wizard_progress"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("service_catalogs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    current_step: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    completed_steps: Mapped[list[int]] = mapped_column(JSONB, nullable=False, default=list)
    ldap_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )  # 'pending' | 'tested' | 'deferred_local'
    ldap_config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    catalog: Mapped["ServiceCatalog"] = relationship(back_populates="wizard_progress")


class Role(Base):
    """Parameterizable RBAC role (4 system roles + unlimited custom intermediate roles)."""

    __tablename__ = "roles"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_technician_role: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    permissions: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class User(Base):
    """Local break-glass admin or Active Directory synced user (UPN login)."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(120), nullable=False)
    upn: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    department: Mapped[str | None] = mapped_column(String(150), nullable=True)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ip_phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    device_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    device_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    distinguished_name: Mapped[str | None] = mapped_column(String(512), nullable=True, index=True)
    manager_dn: Mapped[str | None] = mapped_column(String(512), nullable=True)
    manager_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    ad_attributes: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    auth_source: Mapped[str] = mapped_column(
        String(20), nullable=False, default="ldap"
    )  # 'local' | 'ldap'
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_vip: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AdDomain(Base):
    """Multi-domain Active Directory LDAP configuration."""

    __tablename__ = "ad_domains"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    domain_name: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    ldap_url: Mapped[str] = mapped_column(String(255), nullable=False)
    use_ssl: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    base_dn: Mapped[str] = mapped_column(String(255), nullable=False)
    bind_dn: Mapped[str] = mapped_column(String(255), nullable=False)
    bind_password: Mapped[str] = mapped_column(String(255), nullable=False)
    # Supports all 3 room discovery modes: 'resource_mailbox' | 'ou_objects' | 'user_attribute' | 'all'
    room_discovery_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="all")
    room_ou_dn: Mapped[str | None] = mapped_column(String(255), nullable=True)
    room_attribute: Mapped[str | None] = mapped_column(String(128), nullable=True)
    extra_attributes: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    allowed_access_group_dn: Mapped[str | None] = mapped_column(String(512), nullable=True)
    allowed_access_group_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AdGroupRoleMapping(Base):
    """Maps an AD Security Group DN to an application Role within a Service Catalog."""

    __tablename__ = "ad_group_role_mappings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ad_domain_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ad_domains.id", ondelete="CASCADE"), nullable=False
    )
    group_dn: Mapped[str] = mapped_column(String(512), nullable=False)
    group_name: Mapped[str] = mapped_column(String(200), nullable=False)
    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("roles.id", ondelete="CASCADE"), nullable=False
    )
    catalog_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=True
    )


class UserCatalogRole(Base):
    """Effective role assignment per user and catalog (max 50 technicians per catalog)."""

    __tablename__ = "user_catalog_roles"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    catalog_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=True
    )
    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("roles.id", ondelete="CASCADE"), nullable=False
    )
    assigned_via: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AdComputer(Base):
    """Computer / workstation objects synced from Active Directory."""

    __tablename__ = "ad_computers"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ad_domain_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ad_domains.id", ondelete="CASCADE"), nullable=False
    )
    cn: Mapped[str] = mapped_column(String(150), nullable=False)
    dns_hostname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    operating_system: Mapped[str | None] = mapped_column(String(150), nullable=True)
    os_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    distinguished_name: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    managed_by_dn: Mapped[str | None] = mapped_column(String(512), nullable=True)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AdRoom(Base):
    """Rooms / meeting spaces synced from AD via resource mailbox, OU, or user attribute."""

    __tablename__ = "ad_rooms"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ad_domain_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ad_domains.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    distinguished_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TicketSequence(Base):
    """Atomic per-catalog, per-type counter for INC-0001 and SOL-0001 numbering."""

    __tablename__ = "ticket_sequences"

    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), primary_key=True
    )
    ticket_type: Mapped[str] = mapped_column(String(20), primary_key=True)  # 'incidente' | 'solicitud'
    last_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Ticket(Base):
    """Core incident/request ticket with full lifecycle time-tracking accumulators."""

    __tablename__ = "tickets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ticket_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    ticket_type: Mapped[str] = mapped_column(String(20), nullable=False)  # 'incidente' | 'solicitud'
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)

    status_code: Mapped[str] = mapped_column(String(64), nullable=False, default="nuevo", index=True)
    priority_code: Mapped[str] = mapped_column(String(64), nullable=False, default="media")
    impact: Mapped[str] = mapped_column(String(20), nullable=False, default="medio")
    urgency: Mapped[str] = mapped_column(String(20), nullable=False, default="moderada")
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ticket_categories.id", ondelete="SET NULL"), nullable=True
    )

    requester_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    approver_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    client_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    device_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    requester_department: Mapped[str | None] = mapped_column(String(150), nullable=True)
    requester_location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    requester_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    requester_ip_phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    requester_manager_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    computer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ad_computers.id", ondelete="SET NULL"), nullable=True
    )
    room_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ad_rooms.id", ondelete="SET NULL"), nullable=True
    )
    custom_fields: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    # Lifecycle timing accumulators (in seconds)
    time_to_assign_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active_handling_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    wait_user_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    wait_vendor_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sla_elapsed_working_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sla_target_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=480)
    sla_policy_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sla_policies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    sla_policy_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    sla_calendar_mode: Mapped[str] = mapped_column(
        String(20), nullable=False, default="business_hours"
    )
    sla_warning_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=75)
    sla_response_target_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    sla_response_elapsed_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_response_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    sla_response_breached: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sla_resolution_breached: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    support_group_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("support_groups.id", ondelete="SET NULL"), nullable=True, index=True
    )
    support_level: Mapped[str] = mapped_column(String(16), nullable=False, default="L1")
    service_item_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalog_items.id", ondelete="SET NULL"), nullable=True
    )
    escalation_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_escalated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    assignment_rule_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("assignment_rules.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    assignment_method: Mapped[str | None] = mapped_column(String(24), nullable=True)
    parent_ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tickets.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    merged_into_ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tickets.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    worklog_total_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sla_paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sla_paused_total_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    excluded_from_stats: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Lifecycle captured fields & reopen counter (Phase 1)
    root_cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    solution: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    hold_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    estimated_resume_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reopen_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_reopen_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    resolution_token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    last_state_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class TicketComment(Base):
    """Public or internal technician note on a ticket."""

    __tablename__ = "ticket_comments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    author_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_internal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TicketAttachment(Base):
    """Links image/video evidence stored in PostgreSQL Large Objects to a ticket or comment."""

    __tablename__ = "ticket_attachments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    comment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ticket_comments.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    is_internal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("media_objects.id", ondelete="CASCADE"), nullable=False
    )
    uploaded_by_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class InAppNotification(Base):
    """Real-time pop-up / toast alerts shown inside the web app."""

    __tablename__ = "in_app_notifications"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False
    )
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=True
    )
    recipient_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    recipient_role_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    alert_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(
        String(20), nullable=False, default="warning"
    )  # 'info' | 'warning' | 'critical'
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    cycle_key: Mapped[str] = mapped_column(String(128), nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EmailOutbox(Base):
    """Queued email notifications generated by SLA triggers, escalations, and ticket events."""

    __tablename__ = "email_outbox"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=True
    )
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=True
    )
    to_addresses: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    template_code: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending"
    )  # 'pending' | 'sent' | 'failed'
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AutomationRule(Base):
    """Parameterizable on_create / on_update automation rules per catalog."""

    __tablename__ = "automation_rules"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    trigger_event: Mapped[str] = mapped_column(String(32), nullable=False)  # 'on_create' | 'on_update'
    conditions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    actions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    stop_on_match: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class EmailChannel(Base):
    """SMTP/IMAP configuration per catalog (or global) for bidirectional email."""

    __tablename__ = "email_channels"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    smtp_host: Mapped[str] = mapped_column(String(255), nullable=False)
    smtp_port: Mapped[int] = mapped_column(Integer, nullable=False, default=587)
    smtp_use_tls: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    smtp_username: Mapped[str] = mapped_column(String(255), nullable=False)
    smtp_password: Mapped[str] = mapped_column(String(255), nullable=False)
    from_address: Mapped[str] = mapped_column(String(255), nullable=False)

    imap_host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    imap_port: Mapped[int] = mapped_column(Integer, nullable=False, default=993)
    imap_use_ssl: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    imap_username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    imap_password: Mapped[str | None] = mapped_column(String(255), nullable=True)
    imap_folder: Mapped[str] = mapped_column(String(120), nullable=False, default="INBOX")

    # Inbound protocol: 'none' | 'imap' | 'm365_graph'
    inbound_protocol: Mapped[str] = mapped_column(String(24), nullable=False, default="imap")
    oauth_tenant_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    oauth_client_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    oauth_client_secret: Mapped[str | None] = mapped_column(String(512), nullable=True)
    oauth_mailbox: Mapped[str | None] = mapped_column(String(255), nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EmailTemplate(Base):
    """Parameterizable notification email templates in Spanish."""

    __tablename__ = "email_templates"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=True
    )
    template_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    event_trigger: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    subject_template: Mapped[str] = mapped_column(String(255), nullable=False)
    body_template: Mapped[str] = mapped_column(Text, nullable=False)
    available_variables: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ServiceCatalogItem(Base):
    """Requestable service item inside a departmental catalog (up to 5 catalogs)."""

    __tablename__ = "service_catalog_items"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ticket_categories.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    icon_name: Mapped[str] = mapped_column(String(64), nullable=False, default="laptop")
    image_media_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("media_objects.id", ondelete="SET NULL"), nullable=True
    )
    visual_style: Mapped[str] = mapped_column(String(24), nullable=False, default="icon")
    accent_color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    default_priority_code: Mapped[str] = mapped_column(String(64), nullable=False, default="media")
    estimated_sla_label: Mapped[str] = mapped_column(String(64), nullable=False, default="4 horas")
    form_schema: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    approval_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {
            "mode": "manager_ad",
            "approver_user_ids": [],
            "approver_role_code": None,
            "auto_approve_without_manager": False,
        },
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TicketApproval(Base):
    """Manager approval record with one-click email token."""

    __tablename__ = "ticket_approvals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    approver_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending"
    )  # 'pending' | 'approved' | 'rejected'
    approval_token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    decision_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SharepointLink(Base):
    """Lightweight external SharePoint knowledge base links per catalog."""

    __tablename__ = "sharepoint_links"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    url: Mapped[str] = mapped_column(String(512), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CmdbAssetType(Base):
    """Parameterizable CMDB asset type with dynamic field schema (red, licencia, etc.)."""

    __tablename__ = "cmdb_asset_types"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    fields_schema: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)


class CmdbAsset(Base):
    """CMDB Configuration Item linked to AD computers/rooms and Oracle ERP REST."""

    __tablename__ = "cmdb_assets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False
    )
    asset_tag: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    asset_type_code: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="activo"
    )  # 'activo' | 'mantenimiento' | 'retirado'
    serial_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    erp_external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    ad_computer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ad_computers.id", ondelete="SET NULL"), nullable=True
    )
    ad_room_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ad_rooms.id", ondelete="SET NULL"), nullable=True
    )
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    criticality: Mapped[str] = mapped_column(String(24), nullable=False, default="media")
    is_business_service: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    vendor: Mapped[str | None] = mapped_column(String(150), nullable=True)
    location: Mapped[str | None] = mapped_column(String(150), nullable=True)
    purchase_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    warranty_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class AssetTicketLink(Base):
    __tablename__ = "asset_ticket_links"

    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cmdb_assets.id", ondelete="CASCADE"), primary_key=True
    )
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), primary_key=True
    )


class ErpRestConfig(Base):
    """Oracle ERP REST API configuration for syncing CMDB asset statuses."""

    __tablename__ = "erp_rest_configs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="Oracle ERP REST")
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    auth_type: Mapped[str] = mapped_column(String(32), nullable=False, default="bearer")
    auth_token: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status_mapping: Mapped[dict[str, str]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {
            "activo": "IN_SERVICE",
            "mantenimiento": "IN_MAINTENANCE",
            "retirado": "RETIRED",
        },
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class CmdbOracleDbConfig(Base):
    """Configurable read-only direct Oracle Database connector (11g/12c/19c+) for CMDB asset sync."""

    __tablename__ = "cmdb_oracle_db_configs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="Oracle Activo Fijo")
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False, default=1521)
    service_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    sid: Mapped[str | None] = mapped_column(String(120), nullable=True)
    use_thick_mode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    instant_client_dir: Mapped[str | None] = mapped_column(
        String(255), nullable=True, default="/opt/oracle/instantclient_19"
    )
    username: Mapped[str] = mapped_column(String(120), nullable=False)
    password: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    sql_query: Mapped[str] = mapped_column(Text, nullable=False)
    column_mapping: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    status_mapping: Mapped[dict[str, str]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {"A": "activo", "R": "mantenimiento", "F": "retirado"},
    )
    auto_sync_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sync_interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=360)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ProblemRecord(Base):
    """Problem management record (PRB-0001) with full ITIL lifecycle & incident linkage."""

    __tablename__ = "problem_records"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    problem_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority_code: Mapped[str] = mapped_column(String(32), nullable=False, default="media")
    impact: Mapped[str | None] = mapped_column(String(24), nullable=True)
    root_cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    workaround: Mapped[str | None] = mapped_column(Text, nullable=True)
    known_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    solution: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 'registrado' | 'investigando' | 'causa_raiz_conocida' | 'resuelto' | 'cerrado'
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="registrado", index=True)
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    support_group_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("support_groups.id", ondelete="SET NULL"), nullable=True
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ProblemTicketLink(Base):
    __tablename__ = "problem_ticket_links"

    problem_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("problem_records.id", ondelete="CASCADE"), primary_key=True
    )
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), primary_key=True
    )


class ChangeTypeConfig(Base):
    """Configurable workflow, CAB approvals, lead times, and window rules per change type."""

    __tablename__ = "change_type_configs"
    __table_args__ = (
        UniqueConstraint("catalog_id", "change_type", name="uq_change_type_config_catalog"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    change_type: Mapped[str] = mapped_column(String(32), nullable=False)  # 'estandar' | 'normal' | 'emergencia'
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    requires_evaluation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    min_approvals_required: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    approver_user_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    approver_role_codes: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    min_lead_time_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    require_change_window: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allow_conflict_override: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_post_impl_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    default_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ChangeWindow(Base):
    """Scheduled maintenance (allowed) or blackout (freeze) change calendar window."""

    __tablename__ = "change_windows"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    window_type: Mapped[str] = mapped_column(
        String(24), nullable=False, default="maintenance"
    )  # 'maintenance' | 'blackout'
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ChangeRequest(Base):
    """Change management record (CHG-0001) with configurable CAB lifecycle, calendar & CI links."""

    __tablename__ = "change_requests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    change_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    change_type: Mapped[str] = mapped_column(String(32), nullable=False, default="normal")
    implementation_plan: Mapped[str] = mapped_column(Text, nullable=False)
    rollback_plan: Mapped[str] = mapped_column(Text, nullable=False)
    risk_level: Mapped[str | None] = mapped_column(String(24), nullable=True)
    impact_level: Mapped[str | None] = mapped_column(String(24), nullable=True)
    risk_assessment: Mapped[str | None] = mapped_column(Text, nullable=True)
    justification: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 'borrador' | 'evaluacion' | 'aprobacion' | 'aprobado' | 'programado' | 'implementacion' | 'revision_post' | 'cerrado' | 'rechazado' (+ legacy 'solicitado' | 'aprobado_cab')
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="borrador", index=True)
    requester_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    support_group_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("support_groups.id", ondelete="SET NULL"), nullable=True
    )
    approved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    change_window_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("change_windows.id", ondelete="SET NULL"), nullable=True
    )
    scheduled_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scheduled_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    actual_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    actual_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    post_impl_review: Mapped[str | None] = mapped_column(Text, nullable=True)
    post_impl_result: Mapped[str | None] = mapped_column(String(32), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ChangeApproval(Base):
    """Individual CAB / approver decision on a ChangeRequest."""

    __tablename__ = "change_approvals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    change_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("change_requests.id", ondelete="CASCADE"), nullable=False, index=True
    )
    approver_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ChangeTicketLink(Base):
    __tablename__ = "change_ticket_links"

    change_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("change_requests.id", ondelete="CASCADE"), primary_key=True
    )
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), primary_key=True
    )
    relation_type: Mapped[str] = mapped_column(String(32), nullable=False, default="resuelve")


class ChangeAssetLink(Base):
    __tablename__ = "change_asset_links"

    change_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("change_requests.id", ondelete="CASCADE"), primary_key=True
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cmdb_assets.id", ondelete="CASCADE"), primary_key=True
    )
    impact_note: Mapped[str | None] = mapped_column(String(255), nullable=True)


class CustomReportTemplate(Base):
    """Saved custom cross-tab / pivot report configuration per catalog."""

    __tablename__ = "custom_report_templates"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    dimension_1: Mapped[str] = mapped_column(String(64), nullable=False, default="department")
    dimension_2: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metrics: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: ["total", "open", "resolved", "sla_resolution_pct", "mttr_hours"],
    )
    filters: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ScheduledReport(Base):
    """Parameterizable scheduled KPI or custom reports sent automatically by email."""

    __tablename__ = "scheduled_reports"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    frequency: Mapped[str] = mapped_column(
        String(32), nullable=False, default="weekly"
    )  # 'daily' | 'weekly' | 'monthly'
    export_format: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pdf"
    )  # 'pdf' | 'xlsx'
    recipients: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    filters: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    custom_template_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("custom_report_templates.id", ondelete="SET NULL"),
        nullable=True,
    )
    report_config: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PriorityMatrix(Base):
    """Parameterizable Impact x Urgency -> Priority + SLA matrix per catalog."""

    __tablename__ = "priority_matrix"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ticket_categories.id", ondelete="CASCADE"), nullable=True
    )
    impact: Mapped[str] = mapped_column(String(20), nullable=False)  # 'alto' | 'medio' | 'bajo'
    urgency: Mapped[str] = mapped_column(String(20), nullable=False)  # 'critica' | 'moderada' | 'nula'
    priority_code: Mapped[str] = mapped_column(String(64), nullable=False)
    sla_response_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    sla_resolution_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=480)


class OnboardingWizardState(Base):
    """Global 10-step onboarding wizard state (singleton row id=1), resumable & skippable."""

    __tablename__ = "onboarding_wizard_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    active_catalog_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="SET NULL"), nullable=True
    )
    current_step: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    completed_steps: Mapped[list[int]] = mapped_column(JSONB, nullable=False, default=list)
    skipped_steps: Mapped[list[int]] = mapped_column(JSONB, nullable=False, default=list)
    step_drafts: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    # 'not_started' | 'in_progress' | 'completed'
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="not_started")
    started_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    completed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class StatusTransition(Base):
    """Configurable directed lifecycle transition graph per catalog."""

    __tablename__ = "status_transitions"
    __table_args__ = (
        UniqueConstraint(
            "catalog_id", "from_status_code", "to_status_code", name="uq_status_transition_pair"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_status_code: Mapped[str] = mapped_column(String(64), nullable=False)
    to_status_code: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    allowed_role_codes: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    required_fields: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class SlaPolicy(Base):
    """Configurable SLA policy per catalog (business_hours or 24x7, multi-policy ready)."""

    __tablename__ = "sla_policies"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    calendar_mode: Mapped[str] = mapped_column(
        String(20), nullable=False, default="business_hours"
    )  # 'business_hours' | '24x7'
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    apply_order: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    match_conditions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    targets_by_priority: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    warning_threshold_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=75)
    escalation_config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class SupportGroup(Base):
    """Support queue / group (L1/L2/L3) with assignment mode and supervisor."""

    __tablename__ = "support_groups"
    __table_args__ = (
        UniqueConstraint("catalog_id", "code", name="uq_support_group_catalog_code"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    support_level: Mapped[str] = mapped_column(String(16), nullable=False, default="L1")
    supervisor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    assignment_mode: Mapped[str] = mapped_column(
        String(24), nullable=False, default="manual"
    )  # 'manual' | 'round_robin' | 'least_loaded'
    round_robin_cursor: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_assigned_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ad_group_dn: Mapped[str | None] = mapped_column(String(512), nullable=True)
    ad_group_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class SupportGroupMember(Base):
    """Membership linking an agent User to a SupportGroup."""

    __tablename__ = "support_group_members"

    group_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("support_groups.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    is_lead: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ConfigAuditLog(Base):
    """Immutable audit log of every administrative configuration change."""

    __tablename__ = "config_audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    section: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_name: Mapped[str] = mapped_column(String(200), nullable=False, default="Sistema")
    actor_upn: Mapped[str | None] = mapped_column(String(255), nullable=True)
    before_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    after_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    summary: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class TicketTransitionLog(Base):
    """Structured audit log of every ticket status transition and captured fields."""

    __tablename__ = "ticket_transition_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_status_code: Mapped[str] = mapped_column(String(64), nullable=False)
    to_status_code: Mapped[str] = mapped_column(String(64), nullable=False)
    transition_label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_name: Mapped[str] = mapped_column(String(200), nullable=False, default="Sistema")
    actor_upn: Mapped[str | None] = mapped_column(String(255), nullable=True)
    captured_fields: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    sla_was_paused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    elapsed_calendar_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    elapsed_working_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )


class EscalationRule(Base):
    """Configurable functional (group L1/L2/L3) or hierarchical (supervisor) escalation rule."""

    __tablename__ = "escalation_rules"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 'sla_response_warning' | 'sla_response_breach' | 'sla_resolution_warning' | 'sla_resolution_breach' | 'time_in_status'
    trigger_type: Mapped[str] = mapped_column(String(32), nullable=False)
    trigger_status_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    trigger_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trigger_pct: Mapped[int | None] = mapped_column(Integer, nullable=True)
    match_priority_codes: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    match_support_levels: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    # 'functional' | 'hierarchical'
    escalation_type: Mapped[str] = mapped_column(String(24), nullable=False, default="functional")
    target_group_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("support_groups.id", ondelete="SET NULL"), nullable=True
    )
    target_support_level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    target_supervisor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    notify_emails: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TicketEscalationLog(Base):
    """Immutable audit log of automatic and manual ticket escalations."""

    __tablename__ = "ticket_escalation_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rule_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("escalation_rules.id", ondelete="SET NULL"), nullable=True
    )
    escalation_type: Mapped[str] = mapped_column(String(24), nullable=False)
    trigger_source: Mapped[str] = mapped_column(String(32), nullable=False)
    from_level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    to_level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    from_group_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("support_groups.id", ondelete="SET NULL"), nullable=True
    )
    to_group_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("support_groups.id", ondelete="SET NULL"), nullable=True
    )
    escalated_to_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_name: Mapped[str] = mapped_column(String(200), nullable=False, default="Motor SLA")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )


class AssignmentRule(Base):
    """Configurable business rule routing tickets by category, service, site, or requester."""

    __tablename__ = "assignment_rules"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    apply_order: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    match_ticket_types: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    match_category_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    match_service_item_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    match_locations: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    match_departments: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    match_requester_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    match_vip_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    target_group_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("support_groups.id", ondelete="SET NULL"), nullable=True
    )
    target_assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    assignment_mode_override: Mapped[str | None] = mapped_column(String(24), nullable=True)
    auto_transition_on_assign: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class TicketRelation(Base):
    """Links between related or duplicate tickets."""

    __tablename__ = "ticket_relations"
    __table_args__ = (
        UniqueConstraint(
            "source_ticket_id",
            "target_ticket_id",
            "relation_type",
            name="uq_ticket_relation_pair_type",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    relation_type: Mapped[str] = mapped_column(String(24), nullable=False, default="related")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TicketTask(Base):
    """Subtask inside a ticket with assignee and status (optionally blocks resolution)."""

    __tablename__ = "ticket_tasks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 'pendiente' | 'en_progreso' | 'completada' | 'cancelada'
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pendiente")
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class TicketWorklog(Base):
    """Time worked entry per agent on a ticket."""

    __tablename__ = "ticket_worklogs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    minutes_spent: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    is_billable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    worked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CannedResponse(Base):
    """Administrable canned reply template for agents."""

    __tablename__ = "canned_responses"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    shortcut: Mapped[str | None] = mapped_column(String(64), nullable=True)
    category_tag: Mapped[str | None] = mapped_column(String(64), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_internal_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class TicketTemplate(Base):
    """Administrable ticket template with default metadata and preset subtasks."""

    __tablename__ = "ticket_templates"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    ticket_type: Mapped[str] = mapped_column(String(20), nullable=False, default="incidente")
    default_title: Mapped[str] = mapped_column(String(255), nullable=False)
    default_description: Mapped[str] = mapped_column(Text, nullable=False)
    default_priority_code: Mapped[str] = mapped_column(String(32), nullable=False, default="media")
    default_category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ticket_categories.id", ondelete="SET NULL"), nullable=True
    )
    default_support_group_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("support_groups.id", ondelete="SET NULL"), nullable=True
    )
    default_tasks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class CsatSurveyConfig(Base):
    """Per-catalog configurable CSAT scale/prompt and ticket task-resolution policy."""

    __tablename__ = "csat_survey_configs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("service_catalogs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    scale_max: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    scale_labels: Mapped[dict[str, str]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {"1": "Muy insatisfecho", "5": "Muy satisfecho"},
    )
    question_text: Mapped[str] = mapped_column(
        String(300),
        nullable=False,
        default="¿Qué tan satisfecho estás con la atención recibida en este ticket?",
    )
    comment_prompt: Mapped[str] = mapped_column(
        String(300), nullable=False, default="Comentarios adicionales (opcional)"
    )
    block_resolve_with_open_tasks: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class TicketCsatResponse(Base):
    """Submitted end-user satisfaction rating for a resolved/closed ticket."""

    __tablename__ = "ticket_csat_responses"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    respondent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    scale_max: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class KbArticle(Base):
    """Native Knowledge Base article with public (portal) or internal (agent) visibility."""

    __tablename__ = "kb_articles"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    article_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    category_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ticket_category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ticket_categories.id", ondelete="SET NULL"), nullable=True, index=True
    )
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    visibility: Mapped[str] = mapped_column(
        String(16), nullable=False, default="public", index=True
    )  # 'public' | 'internal'
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="publicado"
    )  # 'borrador' | 'publicado' | 'archivado'
    source_ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="SET NULL"), nullable=True
    )
    author_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    view_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    helpful_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class CmdbCiRelation(Base):
    """Directed relationship between two CMDB Configuration Items (depende_de, conecta_con, aloja_a, respalda_a)."""

    __tablename__ = "cmdb_ci_relations"
    __table_args__ = (
        UniqueConstraint(
            "source_asset_id",
            "target_asset_id",
            "relation_type",
            name="uq_cmdb_ci_relation_pair_type",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cmdb_assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cmdb_assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    relation_type: Mapped[str] = mapped_column(String(32), nullable=False, default="depende_de")
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CmdbLicense(Base):
    """Software license pool linked to the CMDB with seat tracking & expiration."""

    __tablename__ = "cmdb_licenses"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_catalogs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    vendor: Mapped[str | None] = mapped_column(String(150), nullable=True)
    license_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    license_type: Mapped[str] = mapped_column(String(32), nullable=False, default="por_usuario")
    total_seats: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    cost_annual: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    linked_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cmdb_assets.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="activa")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class CmdbLicenseAssignment(Base):
    """Individual seat assignment of a software license to a User or CMDB Asset."""

    __tablename__ = "cmdb_license_assignments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    license_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cmdb_licenses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cmdb_assets.id", ondelete="SET NULL"), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)












