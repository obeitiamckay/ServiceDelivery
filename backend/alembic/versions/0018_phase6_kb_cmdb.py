"""Phase 6: Knowledge Base (public/internal, suggestions, from-ticket) & Advanced CMDB (CI relations, impact, licenses).

Revision ID: 0018_phase6_kb_cmdb
Revises: 0017_phase5_agent_productivity
Create Date: 2026-12-09 11:28:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0018_phase6_kb_cmdb"
down_revision = "0017_phase5_agent_productivity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Native Knowledge Base articles
    op.create_table(
        "kb_articles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("article_number", sa.String(length=32), nullable=False, unique=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("category_name", sa.String(length=120), nullable=True),
        sa.Column(
            "ticket_category_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ticket_categories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("tags", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("visibility", sa.String(length=16), nullable=False, server_default="public"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="publicado"),
        sa.Column(
            "source_ticket_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tickets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "author_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("view_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("helpful_count", sa.Integer(), nullable=False, server_default="0"),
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
    op.create_index("ix_kb_articles_catalog_id", "kb_articles", ["catalog_id"])
    op.create_index("ix_kb_articles_visibility", "kb_articles", ["visibility"])
    op.create_index("ix_kb_articles_ticket_category_id", "kb_articles", ["ticket_category_id"])

    # 2. Extend cmdb_assets with service/lifecycle fields
    op.add_column(
        "cmdb_assets",
        sa.Column("criticality", sa.String(length=24), nullable=False, server_default="media"),
    )
    op.add_column(
        "cmdb_assets",
        sa.Column(
            "is_business_service", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )
    op.add_column("cmdb_assets", sa.Column("vendor", sa.String(length=150), nullable=True))
    op.add_column("cmdb_assets", sa.Column("location", sa.String(length=150), nullable=True))
    op.add_column(
        "cmdb_assets", sa.Column("purchase_date", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "cmdb_assets", sa.Column("warranty_expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("cmdb_assets", sa.Column("notes", sa.Text(), nullable=True))

    # 3. CMDB CI-to-CI relationships (depende_de, conecta_con, aloja_a, respalda_a)
    op.create_table(
        "cmdb_ci_relations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_asset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("cmdb_assets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "target_asset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("cmdb_assets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("relation_type", sa.String(length=32), nullable=False, server_default="depende_de"),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "source_asset_id",
            "target_asset_id",
            "relation_type",
            name="uq_cmdb_ci_relation_pair_type",
        ),
    )
    op.create_index("ix_cmdb_ci_relations_catalog_id", "cmdb_ci_relations", ["catalog_id"])
    op.create_index("ix_cmdb_ci_relations_source", "cmdb_ci_relations", ["source_asset_id"])
    op.create_index("ix_cmdb_ci_relations_target", "cmdb_ci_relations", ["target_asset_id"])

    # 4. Software licenses & seat assignments tied to CMDB
    op.create_table(
        "cmdb_licenses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=180), nullable=False),
        sa.Column("vendor", sa.String(length=150), nullable=True),
        sa.Column("license_key", sa.String(length=255), nullable=True),
        sa.Column("license_type", sa.String(length=32), nullable=False, server_default="por_usuario"),
        sa.Column("total_seats", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("cost_annual", sa.String(length=64), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "linked_asset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("cmdb_assets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="activa"),
        sa.Column("notes", sa.Text(), nullable=True),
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
    op.create_index("ix_cmdb_licenses_catalog_id", "cmdb_licenses", ["catalog_id"])

    op.create_table(
        "cmdb_license_assignments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "license_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("cmdb_licenses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "asset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("cmdb_assets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("notes", sa.String(length=255), nullable=True),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_cmdb_license_assignments_license_id", "cmdb_license_assignments", ["license_id"]
    )


def downgrade() -> None:
    op.drop_index(
        "ix_cmdb_license_assignments_license_id", table_name="cmdb_license_assignments"
    )
    op.drop_table("cmdb_license_assignments")

    op.drop_index("ix_cmdb_licenses_catalog_id", table_name="cmdb_licenses")
    op.drop_table("cmdb_licenses")

    op.drop_index("ix_cmdb_ci_relations_target", table_name="cmdb_ci_relations")
    op.drop_index("ix_cmdb_ci_relations_source", table_name="cmdb_ci_relations")
    op.drop_index("ix_cmdb_ci_relations_catalog_id", table_name="cmdb_ci_relations")
    op.drop_table("cmdb_ci_relations")

    op.drop_column("cmdb_assets", "notes")
    op.drop_column("cmdb_assets", "warranty_expires_at")
    op.drop_column("cmdb_assets", "purchase_date")
    op.drop_column("cmdb_assets", "location")
    op.drop_column("cmdb_assets", "vendor")
    op.drop_column("cmdb_assets", "is_business_service")
    op.drop_column("cmdb_assets", "criticality")

    op.drop_index("ix_kb_articles_ticket_category_id", table_name="kb_articles")
    op.drop_index("ix_kb_articles_visibility", table_name="kb_articles")
    op.drop_index("ix_kb_articles_catalog_id", table_name="kb_articles")
    op.drop_table("kb_articles")
