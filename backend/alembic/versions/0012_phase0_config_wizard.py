"""Phase 0 configuration model, 10-step onboarding wizard, transitions, SLA policies, groups, and config audit.

Revision ID: 0012_phase0_config_wizard
Revises: 0011_subcat_script_matrix
Create Date: 2026-12-07 15:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0012_phase0_config_wizard"
down_revision = "0011_subcat_script_matrix"
branch_labels = None
depends_on = None


DEFAULT_NUMBERING_JSON = (
    '{"incidente":{"prefix":"INC","padding":4},'
    '"solicitud":{"prefix":"SOL","padding":4},'
    '"problema":{"prefix":"PRB","padding":4},'
    '"cambio":{"prefix":"CHG","padding":4}}'
)

DEFAULT_SLA_THRESHOLDS_JSON = '{"yellow_pct":50,"orange_pct":75,"red_pct":100}'

DEFAULT_APPROVAL_CONFIG_JSON = (
    '{"mode":"manager_ad","approver_user_ids":[],'
    '"approver_role_code":null,"auto_approve_without_manager":false}'
)


def upgrade() -> None:
    # 1. Extend system_settings with full organization, formatting, numbering, and SLA thresholds
    op.add_column(
        "system_settings",
        sa.Column(
            "logo_media_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("media_objects.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "system_settings",
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="America/Panama"),
    )
    op.add_column(
        "system_settings",
        sa.Column("date_format", sa.String(length=32), nullable=False, server_default="DD/MM/YYYY"),
    )
    op.add_column(
        "system_settings",
        sa.Column("time_format", sa.String(length=16), nullable=False, server_default="24h"),
    )
    op.add_column(
        "system_settings",
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="USD"),
    )
    op.add_column(
        "system_settings",
        sa.Column(
            "base_url",
            sa.String(length=512),
            nullable=False,
            server_default="http://localhost:5173",
        ),
    )
    op.add_column(
        "system_settings",
        sa.Column("default_notification_email", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "system_settings",
        sa.Column(
            "numbering_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text(f"'{DEFAULT_NUMBERING_JSON}'::jsonb"),
        ),
    )
    op.add_column(
        "system_settings",
        sa.Column(
            "sla_thresholds",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text(f"'{DEFAULT_SLA_THRESHOLDS_JSON}'::jsonb"),
        ),
    )
    op.add_column(
        "system_settings",
        sa.Column("sample_data_loaded", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )

    # 2. Extend ticket_statuses with lifecycle flags
    op.add_column(
        "ticket_statuses",
        sa.Column("is_initial", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "ticket_statuses",
        sa.Column("is_reopen_status", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "ticket_statuses",
        sa.Column("description", sa.Text(), nullable=True),
    )

    # 3. Extend service_catalog_items with configurable approval workflow
    op.add_column(
        "service_catalog_items",
        sa.Column(
            "approval_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text(f"'{DEFAULT_APPROVAL_CONFIG_JSON}'::jsonb"),
        ),
    )

    # 4. Extend email_templates with UI metadata
    op.add_column(
        "email_templates",
        sa.Column("name", sa.String(length=150), nullable=False, server_default=""),
    )
    op.add_column(
        "email_templates",
        sa.Column("event_trigger", sa.String(length=64), nullable=False, server_default=""),
    )
    op.add_column(
        "email_templates",
        sa.Column(
            "available_variables",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "email_templates",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    # 5. Global 10-step onboarding wizard state (singleton id=1)
    op.create_table(
        "onboarding_wizard_state",
        sa.Column("id", sa.Integer(), primary_key=True, server_default="1"),
        sa.Column(
            "active_catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("current_step", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "completed_steps",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "skipped_steps",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "step_drafts",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="not_started"),
        sa.Column(
            "started_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "completed_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    # 6. Configurable status transition graph
    op.create_table(
        "status_transitions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_status_code", sa.String(length=64), nullable=False),
        sa.Column("to_status_code", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column(
            "allowed_role_codes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "required_fields",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint(
            "catalog_id", "from_status_code", "to_status_code", name="uq_status_transition_pair"
        ),
    )
    op.create_index("ix_status_transitions_catalog_id", "status_transitions", ["catalog_id"])

    # 7. Configurable SLA policies (business_hours vs 24x7, multi-policy foundation)
    op.create_table(
        "sla_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "calendar_mode",
            sa.String(length=20),
            nullable=False,
            server_default="business_hours",
        ),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("apply_order", sa.Integer(), nullable=False, server_default="100"),
        sa.Column(
            "match_conditions",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "targets_by_priority",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("warning_threshold_pct", sa.Integer(), nullable=False, server_default="75"),
        sa.Column(
            "escalation_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_sla_policies_catalog_id", "sla_policies", ["catalog_id"])

    # 8. Support groups / queues and group memberships
    op.create_table(
        "support_groups",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("support_level", sa.String(length=16), nullable=False, server_default="L1"),
        sa.Column(
            "supervisor_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("assignment_mode", sa.String(length=24), nullable=False, server_default="manual"),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("catalog_id", "code", name="uq_support_group_catalog_code"),
    )
    op.create_index("ix_support_groups_catalog_id", "support_groups", ["catalog_id"])

    op.create_table(
        "support_group_members",
        sa.Column(
            "group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("support_groups.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("is_lead", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    # 9. Immutable configuration change audit log
    op.create_table(
        "config_audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("section", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("entity_id", sa.String(length=128), nullable=True),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column(
            "actor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("actor_name", sa.String(length=200), nullable=False, server_default="Sistema"),
        sa.Column("actor_upn", sa.String(length=255), nullable=True),
        sa.Column("before_value", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("after_value", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("summary", sa.String(length=300), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_config_audit_logs_catalog_id", "config_audit_logs", ["catalog_id"])
    op.create_index("ix_config_audit_logs_section", "config_audit_logs", ["section"])
    op.create_index("ix_config_audit_logs_created_at", "config_audit_logs", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_config_audit_logs_created_at", table_name="config_audit_logs")
    op.drop_index("ix_config_audit_logs_section", table_name="config_audit_logs")
    op.drop_index("ix_config_audit_logs_catalog_id", table_name="config_audit_logs")
    op.drop_table("config_audit_logs")

    op.drop_table("support_group_members")

    op.drop_index("ix_support_groups_catalog_id", table_name="support_groups")
    op.drop_table("support_groups")

    op.drop_index("ix_sla_policies_catalog_id", table_name="sla_policies")
    op.drop_table("sla_policies")

    op.drop_index("ix_status_transitions_catalog_id", table_name="status_transitions")
    op.drop_table("status_transitions")

    op.drop_table("onboarding_wizard_state")

    op.drop_column("email_templates", "updated_at")
    op.drop_column("email_templates", "available_variables")
    op.drop_column("email_templates", "event_trigger")
    op.drop_column("email_templates", "name")

    op.drop_column("service_catalog_items", "approval_config")

    op.drop_column("ticket_statuses", "description")
    op.drop_column("ticket_statuses", "is_reopen_status")
    op.drop_column("ticket_statuses", "is_initial")

    op.drop_column("system_settings", "sample_data_loaded")
    op.drop_column("system_settings", "sla_thresholds")
    op.drop_column("system_settings", "numbering_config")
    op.drop_column("system_settings", "default_notification_email")
    op.drop_column("system_settings", "base_url")
    op.drop_column("system_settings", "currency")
    op.drop_column("system_settings", "time_format")
    op.drop_column("system_settings", "date_format")
    op.drop_column("system_settings", "timezone")
    op.drop_column("system_settings", "logo_media_id")
