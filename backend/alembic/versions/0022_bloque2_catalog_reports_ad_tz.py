"""Bloque 2: unified category->catalog SLA/queue, AD device/IP enrichment, custom report templates.

Revision ID: 0022_bloque2_catalog_reports
Revises: 0021_bloque1_ux_ad_groups
Create Date: 2026-12-10 10:10:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0022_bloque2_catalog_reports"
down_revision = "0021_bloque1_ux_ad_groups"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Unified Categories & Subcategories: default SLA policy/targets + target queue
    op.add_column(
        "ticket_categories",
        sa.Column(
            "default_sla_policy_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sla_policies.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "ticket_categories",
        sa.Column("default_sla_response_minutes", sa.Integer(), nullable=True),
    )
    op.add_column(
        "ticket_categories",
        sa.Column("default_sla_resolution_minutes", sa.Integer(), nullable=True),
    )
    op.add_column(
        "ticket_categories",
        sa.Column(
            "default_support_group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("support_groups.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )

    # 2. AD read-only enrichment on users, ad_computers & ad_domains portal access group
    op.add_column("ad_domains", sa.Column("allowed_access_group_dn", sa.String(length=512), nullable=True))
    op.add_column("ad_domains", sa.Column("allowed_access_group_name", sa.String(length=200), nullable=True))

    op.add_column("users", sa.Column("device_name", sa.String(length=255), nullable=True))
    op.add_column("users", sa.Column("device_ip", sa.String(length=64), nullable=True))

    op.add_column("ad_computers", sa.Column("ip_address", sa.String(length=64), nullable=True))
    op.add_column("ad_computers", sa.Column("managed_by_dn", sa.String(length=512), nullable=True))
    op.add_column(
        "ad_computers",
        sa.Column(
            "owner_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )

    # 3. Requester AD snapshot columns on tickets for fast custom reports & historical accuracy
    op.add_column("tickets", sa.Column("requester_department", sa.String(length=150), nullable=True))
    op.add_column("tickets", sa.Column("requester_location", sa.String(length=200), nullable=True))
    op.add_column("tickets", sa.Column("requester_email", sa.String(length=255), nullable=True))
    op.add_column("tickets", sa.Column("requester_ip_phone", sa.String(length=64), nullable=True))
    op.add_column("tickets", sa.Column("requester_manager_name", sa.String(length=200), nullable=True))

    # Idempotent backfill of existing tickets from requester user profile
    op.execute(
        """
        UPDATE tickets t
        SET
            requester_department = COALESCE(t.requester_department, u.department),
            requester_location = COALESCE(t.requester_location, u.location),
            requester_email = COALESCE(t.requester_email, u.email),
            requester_ip_phone = COALESCE(t.requester_ip_phone, u.ip_phone),
            requester_manager_name = COALESCE(t.requester_manager_name, m.display_name)
        FROM users u
        LEFT JOIN users m ON m.id = u.manager_user_id
        WHERE t.requester_id = u.id
        """
    )

    # 4. Custom Report Builder templates
    op.create_table(
        "custom_report_templates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("dimension_1", sa.String(length=64), nullable=False, server_default="department"),
        sa.Column("dimension_2", sa.String(length=64), nullable=True),
        sa.Column(
            "metrics",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default='["total", "open", "resolved", "sla_resolution_pct", "mttr_hours"]',
        ),
        sa.Column(
            "filters",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "created_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_custom_report_templates_catalog_id",
        "custom_report_templates",
        ["catalog_id"],
    )

    # 5. Link ScheduledReport to custom report templates or ad-hoc custom report config
    op.add_column(
        "scheduled_reports",
        sa.Column(
            "custom_template_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("custom_report_templates.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "scheduled_reports",
        sa.Column("report_config", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("scheduled_reports", "report_config")
    op.drop_column("scheduled_reports", "custom_template_id")

    op.drop_index("ix_custom_report_templates_catalog_id", table_name="custom_report_templates")
    op.drop_table("custom_report_templates")

    op.drop_column("tickets", "requester_manager_name")
    op.drop_column("tickets", "requester_ip_phone")
    op.drop_column("tickets", "requester_email")
    op.drop_column("tickets", "requester_location")
    op.drop_column("tickets", "requester_department")

    op.drop_column("ad_computers", "owner_user_id")
    op.drop_column("ad_computers", "managed_by_dn")
    op.drop_column("ad_computers", "ip_address")

    op.drop_column("users", "device_ip")
    op.drop_column("users", "device_name")

    op.drop_column("ad_domains", "allowed_access_group_name")
    op.drop_column("ad_domains", "allowed_access_group_dn")

    op.drop_column("ticket_categories", "default_support_group_id")
    op.drop_column("ticket_categories", "default_sla_resolution_minutes")
    op.drop_column("ticket_categories", "default_sla_response_minutes")
    op.drop_column("ticket_categories", "default_sla_policy_id")
