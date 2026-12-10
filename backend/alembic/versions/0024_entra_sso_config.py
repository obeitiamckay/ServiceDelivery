"""Add sso_config JSONB column to system_settings for Microsoft Entra ID OIDC SSO.

Revision ID: 0024_entra_sso_config
Revises: 0023_m365_oauth_email
Create Date: 2026-12-10 13:35:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0024_entra_sso_config"
down_revision = "0023_m365_oauth_email"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "system_settings",
        sa.Column(
            "sso_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("system_settings", "sso_config")
