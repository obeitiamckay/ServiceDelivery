"""Add comment_id & is_internal to ticket_attachments and notes to ticket_relations."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0026_comment_att_rel_notes"
down_revision: Union[str, None] = "0025_cmdb_oracle_db_config"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "ticket_attachments",
        sa.Column(
            "comment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ticket_comments.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.add_column(
        "ticket_attachments",
        sa.Column(
            "is_internal",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.create_index(
        "ix_ticket_attachments_comment_id",
        "ticket_attachments",
        ["comment_id"],
    )
    op.add_column(
        "ticket_relations",
        sa.Column("notes", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ticket_relations", "notes")
    op.drop_index("ix_ticket_attachments_comment_id", table_name="ticket_attachments")
    op.drop_column("ticket_attachments", "is_internal")
    op.drop_column("ticket_attachments", "comment_id")
