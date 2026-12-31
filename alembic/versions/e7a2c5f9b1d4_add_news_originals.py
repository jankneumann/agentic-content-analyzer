"""Remember the original articles of news from roundups.

Revision ID: e7a2c5f9b1d4
Revises: d4e8b1c7a9f2
Create Date: 2026-12-31 20:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e7a2c5f9b1d4"
down_revision: str | None = "d4e8b1c7a9f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "news_originals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("address", sa.Text(), nullable=False, unique=True),
        sa.Column(
            "content_id",
            sa.Integer(),
            sa.ForeignKey("contents.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("chosen_on", sa.Date(), nullable=True),
        sa.Column("mentions", sa.JSON(), nullable=False),
    )
    op.create_index("ix_news_originals_content_id", "news_originals", ["content_id"])
    op.create_index("ix_news_originals_chosen_on", "news_originals", ["chosen_on"])


def downgrade() -> None:
    op.drop_table("news_originals")
