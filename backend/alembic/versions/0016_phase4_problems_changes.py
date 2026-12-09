"""Phase 4: Full Problem & Change lifecycles, configurable change-type workflows, CAB approvals, windows, and CI/ticket links.

Revision ID: 0016_phase4_problems_changes
Revises: 0015_phase3_queues_assignment
Create Date: 2026-12-09 10:05:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0016_phase4_problems_changes"
down_revision = "0015_phase3_queues_assignment"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Extend problem_records for full ITIL lifecycle
    op.add_column("problem_records", sa.Column("description", sa.Text(), nullable=True))
    op.add_column(
        "problem_records",
        sa.Column("priority_code", sa.String(length=32), nullable=False, server_default="media"),
    )
    op.add_column("problem_records", sa.Column("impact", sa.String(length=24), nullable=True))
    op.add_column(
        "problem_records", sa.Column("known_error_code", sa.String(length=64), nullable=True)
    )
    op.add_column("problem_records", sa.Column("solution", sa.Text(), nullable=True))
    op.add_column(
        "problem_records",
        sa.Column(
            "assignee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "problem_records",
        sa.Column(
            "support_group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("support_groups.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "problem_records",
        sa.Column(
            "created_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "problem_records", sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "problem_records", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "problem_records",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_problem_records_catalog_id", "problem_records", ["catalog_id"])
    op.create_index("ix_problem_records_status", "problem_records", ["status"])

    # 2. Configurable change workflows per type (estandar, normal, emergencia)
    op.create_table(
        "change_type_configs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("change_type", sa.String(length=32), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "requires_evaluation", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "requires_approval", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column("min_approvals_required", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "approver_user_ids", postgresql.JSONB(), nullable=False, server_default="[]"
        ),
        sa.Column(
            "approver_role_codes", postgresql.JSONB(), nullable=False, server_default="[]"
        ),
        sa.Column("min_lead_time_hours", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "require_change_window", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "allow_conflict_override", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "requires_post_impl_review",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column("default_duration_minutes", sa.Integer(), nullable=False, server_default="60"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("catalog_id", "change_type", name="uq_change_type_config_catalog"),
    )
    op.create_index("ix_change_type_configs_catalog_id", "change_type_configs", ["catalog_id"])

    # 3. Change windows (maintenance / blackout)
    op.create_table(
        "change_windows",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column(
            "window_type", sa.String(length=24), nullable=False, server_default="maintenance"
        ),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_change_windows_catalog_id", "change_windows", ["catalog_id"])
    op.create_index("ix_change_windows_range", "change_windows", ["start_at", "end_at"])

    # 4. Extend change_requests for full lifecycle, scheduling, rejection & PIR
    op.add_column("change_requests", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("change_requests", sa.Column("risk_level", sa.String(length=24), nullable=True))
    op.add_column(
        "change_requests", sa.Column("impact_level", sa.String(length=24), nullable=True)
    )
    op.add_column("change_requests", sa.Column("risk_assessment", sa.Text(), nullable=True))
    op.add_column("change_requests", sa.Column("justification", sa.Text(), nullable=True))
    op.add_column(
        "change_requests",
        sa.Column(
            "requester_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "change_requests",
        sa.Column(
            "assignee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "change_requests",
        sa.Column(
            "support_group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("support_groups.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "change_requests",
        sa.Column(
            "change_window_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("change_windows.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "change_requests", sa.Column("scheduled_start", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "change_requests", sa.Column("scheduled_end", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "change_requests", sa.Column("actual_start", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "change_requests", sa.Column("actual_end", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("change_requests", sa.Column("rejection_reason", sa.Text(), nullable=True))
    op.add_column("change_requests", sa.Column("post_impl_review", sa.Text(), nullable=True))
    op.add_column(
        "change_requests", sa.Column("post_impl_result", sa.String(length=32), nullable=True)
    )
    op.add_column(
        "change_requests", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "change_requests",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_change_requests_catalog_id", "change_requests", ["catalog_id"])
    op.create_index("ix_change_requests_status", "change_requests", ["status"])
    op.create_index(
        "ix_change_requests_schedule", "change_requests", ["scheduled_start", "scheduled_end"]
    )

    # 5. Individual CAB / approver votes & rejections
    op.create_table(
        "change_approvals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "change_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("change_requests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "approver_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_change_approvals_change_id", "change_approvals", ["change_id"])

    # 6. Change <-> Ticket and Change <-> CMDB Asset links
    op.create_table(
        "change_ticket_links",
        sa.Column(
            "change_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("change_requests.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "ticket_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("relation_type", sa.String(length=32), nullable=False, server_default="resuelve"),
    )
    op.create_table(
        "change_asset_links",
        sa.Column(
            "change_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("change_requests.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "asset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("cmdb_assets.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("impact_note", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("change_asset_links")
    op.drop_table("change_ticket_links")

    op.drop_index("ix_change_approvals_change_id", table_name="change_approvals")
    op.drop_table("change_approvals")

    op.drop_index("ix_change_requests_schedule", table_name="change_requests")
    op.drop_index("ix_change_requests_status", table_name="change_requests")
    op.drop_index("ix_change_requests_catalog_id", table_name="change_requests")
    op.drop_column("change_requests", "updated_at")
    op.drop_column("change_requests", "closed_at")
    op.drop_column("change_requests", "post_impl_result")
    op.drop_column("change_requests", "post_impl_review")
    op.drop_column("change_requests", "rejection_reason")
    op.drop_column("change_requests", "actual_end")
    op.drop_column("change_requests", "actual_start")
    op.drop_column("change_requests", "scheduled_end")
    op.drop_column("change_requests", "scheduled_start")
    op.drop_column("change_requests", "change_window_id")
    op.drop_column("change_requests", "support_group_id")
    op.drop_column("change_requests", "assignee_id")
    op.drop_column("change_requests", "requester_id")
    op.drop_column("change_requests", "justification")
    op.drop_column("change_requests", "risk_assessment")
    op.drop_column("change_requests", "impact_level")
    op.drop_column("change_requests", "risk_level")
    op.drop_column("change_requests", "description")

    op.drop_index("ix_change_windows_range", table_name="change_windows")
    op.drop_index("ix_change_windows_catalog_id", table_name="change_windows")
    op.drop_table("change_windows")

    op.drop_index("ix_change_type_configs_catalog_id", table_name="change_type_configs")
    op.drop_table("change_type_configs")

    op.drop_index("ix_problem_records_status", table_name="problem_records")
    op.drop_index("ix_problem_records_catalog_id", table_name="problem_records")
    op.drop_column("problem_records", "updated_at")
    op.drop_column("problem_records", "closed_at")
    op.drop_column("problem_records", "resolved_at")
    op.drop_column("problem_records", "created_by_id")
    op.drop_column("problem_records", "support_group_id")
    op.drop_column("problem_records", "assignee_id")
    op.drop_column("problem_records", "solution")
    op.drop_column("problem_records", "known_error_code")
    op.drop_column("problem_records", "impact")
    op.drop_column("problem_records", "priority_code")
    op.drop_column("problem_records", "description")
