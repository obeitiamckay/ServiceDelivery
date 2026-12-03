"""Initial schema: system_settings, service_catalogs (max 5), media_objects, lifecycle_audit_events

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-03

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "system_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_name", sa.String(length=200), nullable=False),
        sa.Column("language_mode", sa.String(length=20), nullable=False),
        sa.Column("default_language", sa.String(length=5), nullable=False),
        sa.Column("max_catalogs", sa.Integer(), nullable=False),
        sa.Column("setup_completed", sa.Boolean(), nullable=False),
        sa.Column("branding", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("id = 1", name="ck_system_settings_singleton"),
        sa.CheckConstraint(
            "language_mode IN ('es_only', 'bilingual')",
            name="ck_system_settings_language_mode",
        ),
        sa.CheckConstraint(
            "max_catalogs >= 1 AND max_catalogs <= 5",
            name="ck_system_settings_max_catalogs",
        ),
    )

    op.create_table(
        "service_catalogs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("department_code", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("wizard_completed", sa.Boolean(), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_service_catalogs_slug", "service_catalogs", ["slug"], unique=True)

    # Database-level enforcement of max 5 service catalogs
    op.execute(
        """
        CREATE OR REPLACE FUNCTION enforce_max_service_catalogs()
        RETURNS TRIGGER AS $$
        DECLARE
            current_count INTEGER;
            allowed_max INTEGER;
        BEGIN
            SELECT COUNT(*) INTO current_count FROM service_catalogs;
            SELECT COALESCE(MAX(max_catalogs), 5) INTO allowed_max FROM system_settings;
            IF current_count >= allowed_max THEN
                RAISE EXCEPTION 'Maximum number of service catalogs (%) reached', allowed_max
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;

        CREATE TRIGGER trg_enforce_max_service_catalogs
        BEFORE INSERT ON service_catalogs
        FOR EACH ROW
        EXECUTE FUNCTION enforce_max_service_catalogs();
        """
    )

    op.create_table(
        "media_objects",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("catalog_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("lo_oid", sa.BigInteger(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["catalog_id"], ["service_catalogs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("lo_oid"),
    )
    op.create_index("ix_media_objects_sha256", "media_objects", ["sha256"], unique=False)

    op.create_table(
        "lifecycle_audit_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("catalog_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("entity_id", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("actor_id", sa.String(length=128), nullable=True),
        sa.Column("actor_name", sa.String(length=200), nullable=True),
        sa.Column("previous_state", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("new_state", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("elapsed_calendar_seconds", sa.Integer(), nullable=False),
        sa.Column("elapsed_working_seconds", sa.Integer(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["catalog_id"], ["service_catalogs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_lifecycle_audit_events_entity_type",
        "lifecycle_audit_events",
        ["entity_type"],
        unique=False,
    )
    op.create_index(
        "ix_lifecycle_audit_events_entity_id",
        "lifecycle_audit_events",
        ["entity_id"],
        unique=False,
    )
    op.create_index(
        "ix_lifecycle_audit_events_event_type",
        "lifecycle_audit_events",
        ["event_type"],
        unique=False,
    )
    op.create_index(
        "ix_lifecycle_audit_events_occurred_at",
        "lifecycle_audit_events",
        ["occurred_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_lifecycle_audit_events_occurred_at", table_name="lifecycle_audit_events")
    op.drop_index("ix_lifecycle_audit_events_event_type", table_name="lifecycle_audit_events")
    op.drop_index("ix_lifecycle_audit_events_entity_id", table_name="lifecycle_audit_events")
    op.drop_index("ix_lifecycle_audit_events_entity_type", table_name="lifecycle_audit_events")
    op.drop_table("lifecycle_audit_events")

    op.drop_index("ix_media_objects_sha256", table_name="media_objects")
    op.drop_table("media_objects")

    op.execute("DROP TRIGGER IF EXISTS trg_enforce_max_service_catalogs ON service_catalogs;")
    op.execute("DROP FUNCTION IF EXISTS enforce_max_service_catalogs();")
    op.drop_index("ix_service_catalogs_slug", table_name="service_catalogs")
    op.drop_table("service_catalogs")

    op.drop_table("system_settings")
