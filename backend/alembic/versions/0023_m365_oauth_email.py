"""Add Microsoft 365 Graph API (OAuth2) inbound mail columns to email_channels.

Revision ID: 0023_m365_oauth_email
Revises: 0022_bloque2_catalog_reports
Create Date: 2026-12-10 12:00:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "0023_m365_oauth_email"
down_revision = "0022_bloque2_catalog_reports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "email_channels",
        sa.Column(
            "inbound_protocol",
            sa.String(length=24),
            nullable=False,
            server_default="imap",
        ),
    )
    op.add_column(
        "email_channels",
        sa.Column("oauth_tenant_id", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "email_channels",
        sa.Column("oauth_client_id", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "email_channels",
        sa.Column("oauth_client_secret", sa.String(length=512), nullable=True),
    )
    op.add_column(
        "email_channels",
        sa.Column("oauth_mailbox", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("email_channels", "oauth_mailbox")
    op.drop_column("email_channels", "oauth_client_secret")
    op.drop_column("email_channels", "oauth_client_id")
    op.drop_column("email_channels", "oauth_tenant_id")
    op.drop_column("email_channels", "inbound_protocol")
