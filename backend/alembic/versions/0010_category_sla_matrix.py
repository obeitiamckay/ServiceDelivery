"""Category ticket_type, Ticket impact/urgency, ServiceCatalogItem category_id, and priority_matrix

Revision ID: 0010_category_sla_matrix
Revises: 0009_scheduled_reports
Create Date: 2026-12-04

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_category_sla_matrix"
down_revision: str | None = "0009_scheduled_reports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ticket_categories",
        sa.Column(
            "default_ticket_type",
            sa.String(length=20),
            nullable=False,
            server_default="incidente",
        ),
    )
    op.add_column(
        "ticket_categories",
        sa.Column(
            "default_priority_code",
            sa.String(length=64),
            nullable=False,
            server_default="media",
        ),
    )
    op.add_column(
        "tickets",
        sa.Column("impact", sa.String(length=20), nullable=False, server_default="medio"),
    )
    op.add_column(
        "tickets",
        sa.Column("urgency", sa.String(length=20), nullable=False, server_default="moderada"),
    )
    op.add_column(
        "service_catalog_items",
        sa.Column("category_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_service_catalog_items_category_id",
        "service_catalog_items",
        "ticket_categories",
        ["category_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "priority_matrix",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("catalog_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("impact", sa.String(length=20), nullable=False),
        sa.Column("urgency", sa.String(length=20), nullable=False),
        sa.Column("priority_code", sa.String(length=64), nullable=False),
        sa.Column("sla_response_minutes", sa.Integer(), nullable=False),
        sa.Column("sla_resolution_minutes", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["catalog_id"], ["service_catalogs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("catalog_id", "impact", "urgency", name="uq_priority_matrix_cell"),
    )


def downgrade() -> None:
    op.drop_table("priority_matrix")
    op.drop_constraint(
        "fk_service_catalog_items_category_id", "service_catalog_items", type_="foreignkey"
    )
    op.drop_column("service_catalog_items", "category_id")
    op.drop_column("tickets", "urgency")
    op.drop_column("tickets", "impact")
    op.drop_column("ticket_categories", "default_priority_code")
    op.drop_column("ticket_categories", "default_ticket_type")
