import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text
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
        String(64), nullable=False, default="America/Mexico_City"
    )
    weekly_hours: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    holidays: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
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

