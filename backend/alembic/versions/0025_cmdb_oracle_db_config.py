"""Add cmdb_oracle_db_configs table for direct read-only Oracle DB CMDB synchronization.

Revision ID: 0025_cmdb_oracle_db_config
Revises: 0024_entra_sso_config
Create Date: 2026-12-11 16:30:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0025_cmdb_oracle_db_config"
down_revision = "0024_entra_sso_config"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cmdb_oracle_db_configs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False, server_default="Oracle Activo Fijo"),
        sa.Column("host", sa.String(length=255), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False, server_default="1521"),
        sa.Column("service_name", sa.String(length=120), nullable=True),
        sa.Column("sid", sa.String(length=120), nullable=True),
        sa.Column("use_thick_mode", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "instant_client_dir",
            sa.String(length=255),
            nullable=True,
            server_default="/opt/oracle/instantclient_19",
        ),
        sa.Column("username", sa.String(length=120), nullable=False),
        sa.Column("password", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("sql_query", sa.Text(), nullable=False),
        sa.Column(
            "column_mapping",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "status_mapping",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{\"A\": \"activo\", \"R\": \"mantenimiento\", \"F\": \"retirado\"}'::jsonb"),
        ),
        sa.Column("auto_sync_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("sync_interval_minutes", sa.Integer(), nullable=False, server_default="360"),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sync_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index(
        "ix_cmdb_oracle_db_configs_catalog_id", "cmdb_oracle_db_configs", ["catalog_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_cmdb_oracle_db_configs_catalog_id", table_name="cmdb_oracle_db_configs")
    op.drop_table("cmdb_oracle_db_configs")
