"""errors + resolutions: stack-trace triage storage

Revision ID: 0003
Revises: 0002
Create Date: 2026-07-27

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "errors",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("raw_trace", sa.Text(), nullable=False),
        sa.Column("normalized_trace", sa.Text(), nullable=False),
        sa.Column("exception_type", sa.Text(), nullable=False),
        sa.Column("top_frame", sa.Text(), nullable=False),
        sa.Column("cluster_id", sa.Integer()),
        sa.Column(
            "first_seen", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("occurrences", sa.Integer(), nullable=False, server_default="1"),
    )

    op.create_table(
        "resolutions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("error_id", UUID(as_uuid=True), sa.ForeignKey("errors.id"), nullable=False),
        sa.Column("diagnosis", sa.Text(), nullable=False),
        sa.Column("fix_text", sa.Text()),
        sa.Column("source_chunk_id", UUID(as_uuid=True)),
        sa.Column("confirmed_by_human", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table("resolutions")
    op.drop_table("errors")
