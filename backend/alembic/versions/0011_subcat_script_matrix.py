"""Subcategory script_template and per-subcategory priority_matrix.

Revision ID: 0011_subcat_script_matrix
Revises: 0010_category_sla_matrix
Create Date: 2026-12-04 08:22:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0011_subcat_script_matrix"
down_revision = "0010_category_sla_matrix"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ticket_categories", sa.Column("script_template", sa.Text(), nullable=True))
    op.add_column(
        "priority_matrix",
        sa.Column(
            "category_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ticket_categories.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.drop_constraint("uq_priority_matrix_cell", "priority_matrix", type_="unique")
    op.create_unique_constraint(
        "uq_priority_matrix_cat_cell",
        "priority_matrix",
        ["catalog_id", "category_id", "impact", "urgency"],
        postgresql_nulls_not_distinct=True,
    )


def downgrade() -> None:
    op.drop_constraint("uq_priority_matrix_cat_cell", "priority_matrix", type_="unique")
    op.create_unique_constraint(
        "uq_priority_matrix_cell",
        "priority_matrix",
        ["catalog_id", "impact", "urgency"],
    )
    op.drop_column("priority_matrix", "category_id")
    op.drop_column("ticket_categories", "script_template")
