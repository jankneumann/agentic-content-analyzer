"""Let a summary list the separate points, ideas or news items of an article.

Revision ID: c1d7f4a9e6b3
Revises: a8c3e5f7b2d4
Create Date: 2026-12-31 16:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c1d7f4a9e6b3"
down_revision: str | None = "a8c3e5f7b2d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Both stay empty for the summaries written before
    op.add_column("summaries", sa.Column("structure", sa.String(10), nullable=True))
    op.add_column("summaries", sa.Column("points", sa.JSON(), nullable=True))
    op.create_check_constraint(
        "ck_summaries_structure", "summaries", "structure IN ('article', 'points', 'ideas', 'news')"
    )


def downgrade() -> None:
    op.drop_constraint("ck_summaries_structure", "summaries")
    op.drop_column("summaries", "points")
    op.drop_column("summaries", "structure")
