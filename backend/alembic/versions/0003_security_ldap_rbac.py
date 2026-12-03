"""Security, RBAC roles, multi-domain AD/LDAP, computers, and rooms

Revision ID: 0003_security_ldap_rbac
Revises: 0002_parameterization_and_wizard
Create Date: 2026-12-03

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_security_ldap_rbac"
down_revision: str | None = "0002_parameterization_and_wizard"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "roles",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_system", sa.Boolean(), nullable=False),
        sa.Column("is_technician_role", sa.Boolean(), nullable=False),
        sa.Column("permissions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("username", sa.String(length=120), nullable=False),
        sa.Column("upn", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("display_name", sa.String(length=200), nullable=False),
        sa.Column("department", sa.String(length=150), nullable=True),
        sa.Column("location", sa.String(length=200), nullable=True),
        sa.Column("ip_phone", sa.String(length=64), nullable=True),
        sa.Column("distinguished_name", sa.String(length=512), nullable=True),
        sa.Column("manager_dn", sa.String(length=512), nullable=True),
        sa.Column("manager_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("ad_attributes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("auth_source", sa.String(length=20), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["manager_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_users_upn", "users", ["upn"], unique=True)
    op.create_index("ix_users_email", "users", ["email"], unique=False)
    op.create_index("ix_users_distinguished_name", "users", ["distinguished_name"], unique=False)

    op.create_table(
        "ad_domains",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("domain_name", sa.String(length=150), nullable=False),
        sa.Column("ldap_url", sa.String(length=255), nullable=False),
        sa.Column("use_ssl", sa.Boolean(), nullable=False),
        sa.Column("base_dn", sa.String(length=255), nullable=False),
        sa.Column("bind_dn", sa.String(length=255), nullable=False),
        sa.Column("bind_password", sa.String(length=255), nullable=False),
        sa.Column("room_discovery_mode", sa.String(length=32), nullable=False),
        sa.Column("room_ou_dn", sa.String(length=255), nullable=True),
        sa.Column("room_attribute", sa.String(length=128), nullable=True),
        sa.Column("extra_attributes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("domain_name"),
    )

    op.create_table(
        "ad_group_role_mappings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ad_domain_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("group_dn", sa.String(length=512), nullable=False),
        sa.Column("group_name", sa.String(length=200), nullable=False),
        sa.Column("role_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("catalog_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(["ad_domain_id"], ["ad_domains.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["catalog_id"], ["service_catalogs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "user_catalog_roles",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("catalog_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("role_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("assigned_via", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["catalog_id"], ["service_catalogs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "catalog_id", "role_id", name="uq_user_catalog_role"),
    )

    op.create_table(
        "ad_computers",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ad_domain_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cn", sa.String(length=150), nullable=False),
        sa.Column("dns_hostname", sa.String(length=255), nullable=True),
        sa.Column("operating_system", sa.String(length=150), nullable=True),
        sa.Column("os_version", sa.String(length=64), nullable=True),
        sa.Column("distinguished_name", sa.String(length=512), nullable=False),
        sa.Column("location", sa.String(length=200), nullable=True),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["ad_domain_id"], ["ad_domains.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("distinguished_name"),
    )

    op.create_table(
        "ad_rooms",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ad_domain_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("source_mode", sa.String(length=32), nullable=False),
        sa.Column("distinguished_name", sa.String(length=512), nullable=True),
        sa.Column("location", sa.String(length=200), nullable=True),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["ad_domain_id"], ["ad_domains.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("ad_rooms")
    op.drop_table("ad_computers")
    op.drop_table("user_catalog_roles")
    op.drop_table("ad_group_role_mappings")
    op.drop_table("ad_domains")
    op.drop_index("ix_users_distinguished_name", table_name="users")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_index("ix_users_upn", table_name="users")
    op.drop_table("users")
    op.drop_table("roles")
