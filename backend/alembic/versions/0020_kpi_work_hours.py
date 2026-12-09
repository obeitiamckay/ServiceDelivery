"""Add configurable daily_work_hours (default 7.5h) to catalog_schedules for KPI formulas.

Revision ID: 0020_kpi_work_hours
Revises: 0019_phase7_workflow_seq
Create Date: 2026-12-09 12:18:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "0020_kpi_work_hours"
down_revision = "0019_phase7_workflow_seq"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "catalog_schedules",
        sa.Column(
            "daily_work_hours",
            sa.Float(),
            nullable=False,
            server_default=sa.text("7.5"),
        ),
    )


def downgrade() -> None:
    op.drop_column("catalog_schedules", "daily_work_hours")
