"""Phase 7: Workflow rule engine enhancements (description, stop_on_match, updated_at, index).

Revision ID: 0019_phase7_workflow_seq
Revises: 0018_phase6_kb_cmdb
Create Date: 2026-12-09 11:48:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "0019_phase7_workflow_seq"
down_revision = "0018_phase6_kb_cmdb"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("automation_rules", sa.Column("description", sa.Text(), nullable=True))
    op.add_column(
        "automation_rules",
        sa.Column("stop_on_match", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "automation_rules",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_automation_rules_catalog_order",
        "automation_rules",
        ["catalog_id", "trigger_event", "sort_order"],
    )


def downgrade() -> None:
    op.drop_index("ix_automation_rules_catalog_order", table_name="automation_rules")
    op.drop_column("automation_rules", "updated_at")
    op.drop_column("automation_rules", "stop_on_match")
    op.drop_column("automation_rules", "description")
