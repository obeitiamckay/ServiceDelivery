"""Phase 2: Multi-policy SLA matching, separate response/resolution SLA, VIP flag, and L1/L2/L3 escalation rules/logs.

Revision ID: 0014_phase2_sla_escalations
Revises: 0013_phase1_ticket_lifecycle
Create Date: 2026-12-09 08:35:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0014_phase2_sla_escalations"
down_revision = "0013_phase1_ticket_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. VIP flag on users for VIP SLA policy matching
    op.add_column(
        "users",
        sa.Column("is_vip", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )

    # 2. Dual SLA + Policy + Support Group/Level + Escalation counters on tickets
    op.add_column(
        "tickets",
        sa.Column(
            "sla_policy_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sla_policies.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("tickets", sa.Column("sla_policy_name", sa.String(length=150), nullable=True))
    op.add_column(
        "tickets",
        sa.Column(
            "sla_calendar_mode",
            sa.String(length=20),
            nullable=False,
            server_default="business_hours",
        ),
    )
    op.add_column(
        "tickets",
        sa.Column("sla_warning_pct", sa.Integer(), nullable=False, server_default="75"),
    )
    op.add_column(
        "tickets",
        sa.Column("sla_response_target_minutes", sa.Integer(), nullable=False, server_default="60"),
    )
    op.add_column(
        "tickets",
        sa.Column(
            "sla_response_elapsed_seconds", sa.Integer(), nullable=False, server_default="0"
        ),
    )
    op.add_column(
        "tickets",
        sa.Column("first_response_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "tickets",
        sa.Column(
            "sla_response_breached",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "tickets",
        sa.Column(
            "sla_resolution_breached",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "tickets",
        sa.Column(
            "support_group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("support_groups.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "tickets",
        sa.Column("support_level", sa.String(length=16), nullable=False, server_default="L1"),
    )
    op.add_column(
        "tickets",
        sa.Column(
            "service_item_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalog_items.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "tickets",
        sa.Column("escalation_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "tickets",
        sa.Column("last_escalated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_tickets_sla_policy_id", "tickets", ["sla_policy_id"])
    op.create_index("ix_tickets_support_group_id", "tickets", ["support_group_id"])

    # 3. Configurable L1/L2/L3 functional & hierarchical escalation rules
    op.create_table(
        "escalation_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("trigger_type", sa.String(length=32), nullable=False),
        sa.Column("trigger_status_code", sa.String(length=64), nullable=True),
        sa.Column("trigger_minutes", sa.Integer(), nullable=True),
        sa.Column("trigger_pct", sa.Integer(), nullable=True),
        sa.Column(
            "match_priority_codes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "match_support_levels",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "escalation_type", sa.String(length=24), nullable=False, server_default="functional"
        ),
        sa.Column(
            "target_group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("support_groups.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("target_support_level", sa.String(length=16), nullable=True),
        sa.Column(
            "target_supervisor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "notify_emails",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_escalation_rules_catalog_id", "escalation_rules", ["catalog_id"])

    # 4. Ticket escalation audit log
    op.create_table(
        "ticket_escalation_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "ticket_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("escalation_rules.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("escalation_type", sa.String(length=24), nullable=False),
        sa.Column("trigger_source", sa.String(length=32), nullable=False),
        sa.Column("from_level", sa.String(length=16), nullable=True),
        sa.Column("to_level", sa.String(length=16), nullable=True),
        sa.Column(
            "from_group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("support_groups.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "to_group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("support_groups.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "escalated_to_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "actor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("actor_name", sa.String(length=200), nullable=False, server_default="Motor SLA"),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_ticket_escalation_logs_ticket_id", "ticket_escalation_logs", ["ticket_id"])
    op.create_index(
        "ix_ticket_escalation_logs_catalog_id", "ticket_escalation_logs", ["catalog_id"]
    )
    op.create_index(
        "ix_ticket_escalation_logs_occurred_at", "ticket_escalation_logs", ["occurred_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_ticket_escalation_logs_occurred_at", table_name="ticket_escalation_logs")
    op.drop_index("ix_ticket_escalation_logs_catalog_id", table_name="ticket_escalation_logs")
    op.drop_index("ix_ticket_escalation_logs_ticket_id", table_name="ticket_escalation_logs")
    op.drop_table("ticket_escalation_logs")

    op.drop_index("ix_escalation_rules_catalog_id", table_name="escalation_rules")
    op.drop_table("escalation_rules")

    op.drop_index("ix_tickets_support_group_id", table_name="tickets")
    op.drop_index("ix_tickets_sla_policy_id", table_name="tickets")
    op.drop_column("tickets", "last_escalated_at")
    op.drop_column("tickets", "escalation_count")
    op.drop_column("tickets", "service_item_id")
    op.drop_column("tickets", "support_level")
    op.drop_column("tickets", "support_group_id")
    op.drop_column("tickets", "sla_resolution_breached")
    op.drop_column("tickets", "sla_response_breached")
    op.drop_column("tickets", "first_response_at")
    op.drop_column("tickets", "sla_response_elapsed_seconds")
    op.drop_column("tickets", "sla_response_target_minutes")
    op.drop_column("tickets", "sla_warning_pct")
    op.drop_column("tickets", "sla_calendar_mode")
    op.drop_column("tickets", "sla_policy_name")
    op.drop_column("tickets", "sla_policy_id")

    op.drop_column("users", "is_vip")
