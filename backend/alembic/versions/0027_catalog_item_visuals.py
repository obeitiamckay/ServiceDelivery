"""Add visual customization columns to service_catalog_items.

Revision ID: 0027_catalog_item_visuals
Revises: 0026_comment_att_rel_notes
Create Date: 2026-12-15
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0027_catalog_item_visuals"
down_revision = "0026_comment_att_rel_notes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "service_catalog_items",
        sa.Column(
            "image_media_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("media_objects.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "service_catalog_items",
        sa.Column("visual_style", sa.String(length=24), nullable=False, server_default="icon"),
    )
    op.add_column(
        "service_catalog_items",
        sa.Column("accent_color", sa.String(length=16), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("service_catalog_items", "accent_color")
    op.drop_column("service_catalog_items", "visual_style")
    op.drop_column("service_catalog_items", "image_media_id")
