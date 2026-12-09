"""Phase 5: Agent productivity — parent/child/merge, subtasks, worklog, canned responses, templates, CSAT.

Revision ID: 0017_phase5_agent_productivity
Revises: 0016_phase4_problems_changes
Create Date: 2026-12-09 11:12:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0017_phase5_agent_productivity"
down_revision = "0016_phase4_problems_changes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Parent/child, duplicate merge & worklog total on tickets
    op.add_column(
        "tickets",
        sa.Column(
            "parent_ticket_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tickets.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "tickets",
        sa.Column(
            "merged_into_ticket_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tickets.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "tickets",
        sa.Column("worklog_total_minutes", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_tickets_parent_ticket_id", "tickets", ["parent_ticket_id"])
    op.create_index("ix_tickets_merged_into_ticket_id", "tickets", ["merged_into_ticket_id"])

    # 2. Ticket relations (related / duplicate_of / blocks / caused_by)
    op.create_table(
        "ticket_relations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "source_ticket_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "target_ticket_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("relation_type", sa.String(length=24), nullable=False, server_default="related"),
        sa.Column(
            "created_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "source_ticket_id",
            "target_ticket_id",
            "relation_type",
            name="uq_ticket_relation_pair_type",
        ),
    )
    op.create_index("ix_ticket_relations_source", "ticket_relations", ["source_ticket_id"])
    op.create_index("ix_ticket_relations_target", "ticket_relations", ["target_ticket_id"])

    # 3. Subtasks inside a ticket
    op.create_table(
        "ticket_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "ticket_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pendiente"),
        sa.Column(
            "assignee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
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
    op.create_index("ix_ticket_tasks_ticket_id", "ticket_tasks", ["ticket_id"])

    # 4. Agent time tracking (worklogs)
    op.create_table(
        "ticket_worklogs",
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
        sa.Column(
            "agent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("minutes_spent", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("is_billable", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "worked_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_ticket_worklogs_ticket_id", "ticket_worklogs", ["ticket_id"])
    op.create_index("ix_ticket_worklogs_catalog_id", "ticket_worklogs", ["catalog_id"])
    op.create_index("ix_ticket_worklogs_agent_id", "ticket_worklogs", ["agent_id"])

    # 5. Administrable canned responses
    op.create_table(
        "canned_responses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=150), nullable=False),
        sa.Column("shortcut", sa.String(length=64), nullable=True),
        sa.Column("category_tag", sa.String(length=64), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "is_internal_default", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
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
    op.create_index("ix_canned_responses_catalog_id", "canned_responses", ["catalog_id"])

    # 6. Administrable ticket templates
    op.create_table(
        "ticket_templates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("ticket_type", sa.String(length=20), nullable=False, server_default="incidente"),
        sa.Column("default_title", sa.String(length=255), nullable=False),
        sa.Column("default_description", sa.Text(), nullable=False),
        sa.Column(
            "default_priority_code", sa.String(length=32), nullable=False, server_default="media"
        ),
        sa.Column(
            "default_category_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ticket_categories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "default_support_group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("support_groups.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("default_tasks", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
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
    op.create_index("ix_ticket_templates_catalog_id", "ticket_templates", ["catalog_id"])

    # 7. Per-catalog productivity & CSAT survey configuration
    op.create_table(
        "csat_survey_configs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("scale_max", sa.Integer(), nullable=False, server_default="5"),
        sa.Column(
            "scale_labels",
            postgresql.JSONB(),
            nullable=False,
            server_default='{"1":"Muy insatisfecho","5":"Muy satisfecho"}',
        ),
        sa.Column(
            "question_text",
            sa.String(length=300),
            nullable=False,
            server_default="¿Qué tan satisfecho estás con la atención recibida en este ticket?",
        ),
        sa.Column(
            "comment_prompt",
            sa.String(length=300),
            nullable=False,
            server_default="Comentarios adicionales (opcional)",
        ),
        sa.Column(
            "block_resolve_with_open_tasks",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    # 8. Submitted CSAT responses
    op.create_table(
        "ticket_csat_responses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "ticket_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_catalogs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "respondent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "assignee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("scale_max", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "submitted_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_ticket_csat_catalog_id", "ticket_csat_responses", ["catalog_id"])
    op.create_index("ix_ticket_csat_assignee_id", "ticket_csat_responses", ["assignee_id"])


def downgrade() -> None:
    op.drop_index("ix_ticket_csat_assignee_id", table_name="ticket_csat_responses")
    op.drop_index("ix_ticket_csat_catalog_id", table_name="ticket_csat_responses")
    op.drop_table("ticket_csat_responses")

    op.drop_table("csat_survey_configs")

    op.drop_index("ix_ticket_templates_catalog_id", table_name="ticket_templates")
    op.drop_table("ticket_templates")

    op.drop_index("ix_canned_responses_catalog_id", table_name="canned_responses")
    op.drop_table("canned_responses")

    op.drop_index("ix_ticket_worklogs_agent_id", table_name="ticket_worklogs")
    op.drop_index("ix_ticket_worklogs_catalog_id", table_name="ticket_worklogs")
    op.drop_index("ix_ticket_worklogs_ticket_id", table_name="ticket_worklogs")
    op.drop_table("ticket_worklogs")

    op.drop_index("ix_ticket_tasks_ticket_id", table_name="ticket_tasks")
    op.drop_table("ticket_tasks")

    op.drop_index("ix_ticket_relations_target", table_name="ticket_relations")
    op.drop_index("ix_ticket_relations_source", table_name="ticket_relations")
    op.drop_table("ticket_relations")

    op.drop_index("ix_tickets_merged_into_ticket_id", table_name="tickets")
    op.drop_index("ix_tickets_parent_ticket_id", table_name="tickets")
    op.drop_column("tickets", "worklog_total_minutes")
    op.drop_column("tickets", "merged_into_ticket_id")
    op.drop_column("tickets", "parent_ticket_id")
