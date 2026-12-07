"""Phase 1: Ticket lifecycle transition rules, captured fields, reopen counter, SLA pause tracking, and transition audit log.

Revision ID: 0013_phase1_ticket_lifecycle
Revises: 0012_phase0_config_wizard
Create Date: 2026-12-07 16:30:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0013_phase1_ticket_lifecycle"
down_revision = "0012_phase0_config_wizard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tickets", sa.Column("root_cause", sa.Text(), nullable=True))
    op.add_column("tickets", sa.Column("solution", sa.Text(), nullable=True))
    op.add_column("tickets", sa.Column("cancel_reason", sa.Text(), nullable=True))
    op.add_column("tickets", sa.Column("hold_reason", sa.Text(), nullable=True))
    op.add_column(
        "tickets", sa.Column("estimated_resume_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "tickets",
        sa.Column("reopen_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("tickets", sa.Column("last_reopen_reason", sa.Text(), nullable=True))
    op.add_column(
        "tickets", sa.Column("sla_paused_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "tickets",
        sa.Column("sla_paused_total_seconds", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "ticket_transition_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "ticket_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_status_code", sa.String(length=64), nullable=False),
        sa.Column("to_status_code", sa.String(length=64), nullable=False),
        sa.Column("transition_label", sa.String(length=120), nullable=True),
        sa.Column(
            "actor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("actor_name", sa.String(length=200), nullable=False, server_default="Sistema"),
        sa.Column("actor_upn", sa.String(length=255), nullable=True),
        sa.Column(
            "captured_fields",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("sla_was_paused", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("elapsed_calendar_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("elapsed_working_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_ticket_transition_logs_ticket_id", "ticket_transition_logs", ["ticket_id"])
    op.create_index("ix_ticket_transition_logs_catalog_id", "ticket_transition_logs", ["catalog_id"])
    op.create_index("ix_ticket_transition_logs_occurred_at", "ticket_transition_logs", ["occurred_at"])


def downgrade() -> None:
    op.drop_index("ix_ticket_transition_logs_occurred_at", table_name="ticket_transition_logs")
    op.drop_index("ix_ticket_transition_logs_catalog_id", table_name="ticket_transition_logs")
    op.drop_index("ix_ticket_transition_logs_ticket_id", table_name="ticket_transition_logs")
    op.drop_table("ticket_transition_logs")

    op.drop_column("tickets", "sla_paused_total_seconds")
    op.drop_column("tickets", "sla_paused_at")
    op.drop_column("tickets", "last_reopen_reason")
    op.drop_column("tickets", "reopen_count")
    op.drop_column("tickets", "estimated_resume_at")
    op.drop_column("tickets", "hold_reason")
    op.drop_column("tickets", "cancel_reason")
    op.drop_column("tickets", "solution")
    op.drop_column("tickets", "root_cause")
