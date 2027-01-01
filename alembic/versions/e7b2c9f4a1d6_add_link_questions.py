"""Store questions about links between articles.

Revision ID: e7b2c9f4a1d6
Revises: c4f8a1d7e3b9
Create Date: 2027-01-01 02:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e7b2c9f4a1d6"
down_revision: str | None = "c4f8a1d7e3b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "link_questions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "older_id",
            sa.Integer(),
            sa.ForeignKey("contents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "newer_id",
            sa.Integer(),
            sa.ForeignKey("contents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("similarity", sa.Float(), nullable=False),
        sa.Column("stands_for", sa.Integer(), nullable=False),
        sa.Column("links", sa.JSON(), nullable=True),
        sa.Column("answered_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("older_id", "newer_id", name="uq_link_questions_pair"),
    )
    op.create_index("ix_link_questions_newer_id", "link_questions", ["newer_id"])


def downgrade() -> None:
    op.drop_table("link_questions")
