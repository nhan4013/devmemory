"""sources.last_synced_commit for incremental sync + lessons table

Revision ID: 0004
Revises: 0003
Create Date: 2026-07-28

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sources", sa.Column("last_synced_commit", sa.Text()))

    op.create_table(
        "lessons",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("scope", sa.Text()),
        sa.Column("error_id", UUID(as_uuid=True), sa.ForeignKey("errors.id")),
        sa.Column("confirmed_by_human", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("superseded_by", UUID(as_uuid=True)),
        sa.Column("times_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    # the retrieval path only ever wants live, confirmed lessons
    op.create_index(
        "lessons_active_idx",
        "lessons",
        ["scope"],
        postgresql_where=sa.text("confirmed_by_human AND superseded_by IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("lessons")
    op.drop_column("sources", "last_synced_commit")
