"""Phase 3: Queues, Round-Robin / Least-Loaded auto-assignment, and business assignment rules.

Revision ID: 0015_phase3_queues_assignment
Revises: 0014_phase2_sla_escalations
Create Date: 2026-12-09 09:30:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0015_phase3_queues_assignment"
down_revision = "0014_phase2_sla_escalations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Persistent round-robin cursor & last assigned agent on support_groups (multi-worker safe)
    op.add_column(
        "support_groups",
        sa.Column("round_robin_cursor", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "support_groups",
        sa.Column(
            "last_assigned_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )

    # 2. Configurable business assignment rules table
    op.create_table(
        "assignment_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("apply_order", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "match_ticket_types",
            postgresql.JSONB(),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "match_category_ids",
            postgresql.JSONB(),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "match_service_item_ids",
            postgresql.JSONB(),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "match_locations",
            postgresql.JSONB(),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "match_departments",
            postgresql.JSONB(),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "match_requester_ids",
            postgresql.JSONB(),
            nullable=False,
            server_default="[]",
        ),
        sa.Column("match_vip_only", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "target_group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("support_groups.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "target_assignee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("assignment_mode_override", sa.String(length=24), nullable=True),
        sa.Column(
            "auto_transition_on_assign",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_assignment_rules_catalog_id", "assignment_rules", ["catalog_id"])
    op.create_index(
        "ix_assignment_rules_catalog_order",
        "assignment_rules",
        ["catalog_id", "apply_order"],
    )

    # 3. Assignment traceability fields on tickets
    op.add_column(
        "tickets",
        sa.Column(
            "assignment_rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("assignment_rules.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "tickets",
        sa.Column("assignment_method", sa.String(length=24), nullable=True),
    )
    op.create_index("ix_tickets_assignment_rule_id", "tickets", ["assignment_rule_id"])


def downgrade() -> None:
    op.drop_index("ix_tickets_assignment_rule_id", table_name="tickets")
    op.drop_column("tickets", "assignment_method")
    op.drop_column("tickets", "assignment_rule_id")

    op.drop_index("ix_assignment_rules_catalog_order", table_name="assignment_rules")
    op.drop_index("ix_assignment_rules_catalog_id", table_name="assignment_rules")
    op.drop_table("assignment_rules")

    op.drop_column("support_groups", "last_assigned_user_id")
    op.drop_column("support_groups", "round_robin_cursor")
