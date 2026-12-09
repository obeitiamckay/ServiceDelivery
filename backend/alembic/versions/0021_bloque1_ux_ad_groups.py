"""Bloque 1: AD group link on support_groups, show_sla_to_end_user, attachment_policy & data cleanup.

Revision ID: 0021_bloque1_ux_ad_groups
Revises: 0020_kpi_work_hours
Create Date: 2026-12-09 15:42:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0021_bloque1_ux_ad_groups"
down_revision = "0020_kpi_work_hours"
branch_labels = None
depends_on = None

DEFAULT_ATTACHMENT_POLICY_JSON = (
    '{"max_file_mb": 10, "max_files_per_request": 5, '
    '"allowed_extensions": ["png", "jpg", "jpeg", "webp", "gif", "pdf", "txt", "csv", "docx", "xlsx", "mp4", "webm"], '
    '"blocked_extensions": ["exe", "msi", "bat", "cmd", "ps1", "sh", "js", "vbs", "html", "htm", "svg", "php", "jar", "scr"]}'
)


def upgrade() -> None:
    # 1. Link SupportGroup to AD Security Group (read-only membership sync)
    op.add_column("support_groups", sa.Column("ad_group_dn", sa.String(length=512), nullable=True))
    op.add_column("support_groups", sa.Column("ad_group_name", sa.String(length=200), nullable=True))

    # 2. End-user SLA visibility toggle (hidden by default) + attachment security policy
    op.add_column(
        "system_settings",
        sa.Column(
            "show_sla_to_end_user",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "system_settings",
        sa.Column(
            "attachment_policy",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=DEFAULT_ATTACHMENT_POLICY_JSON,
        ),
    )

    # 3. Idempotent data cleanup:
    #    - Reopen/terminal statuses must never be is_initial=true; restore 'nuevo' as initial
    op.execute(
        """
        UPDATE ticket_statuses
        SET is_initial = false
        WHERE is_initial = true AND (is_reopen_status = true OR is_terminal = true OR code = 'reabierto')
        """
    )
    op.execute(
        """
        UPDATE ticket_statuses ts
        SET is_initial = true
        WHERE ts.code = 'nuevo'
          AND NOT EXISTS (
            SELECT 1 FROM ticket_statuses ts2
            WHERE ts2.catalog_id = ts.catalog_id AND ts2.is_initial = true
          )
        """
    )
    #    - Fix tickets erroneously created with status_code='reabierto' and reopen_count=0
    op.execute(
        """
        UPDATE tickets
        SET status_code = 'nuevo'
        WHERE status_code = 'reabierto' AND reopen_count = 0
        """
    )
    #    - Clean legacy dev :5173 port in system_settings.base_url
    op.execute(
        sa.text(
            "UPDATE system_settings SET base_url = :new_url WHERE base_url LIKE :legacy_pat"
        ).bindparams(new_url="https://service.mayszl.com", legacy_pat="%:5173%")
    )


def downgrade() -> None:
    op.drop_column("system_settings", "attachment_policy")
    op.drop_column("system_settings", "show_sla_to_end_user")
    op.drop_column("support_groups", "ad_group_name")
    op.drop_column("support_groups", "ad_group_dn")
