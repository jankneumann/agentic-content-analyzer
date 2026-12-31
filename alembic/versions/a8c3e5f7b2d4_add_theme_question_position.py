"""Let the reader order the themes that fit an article by importance.

Revision ID: a8c3e5f7b2d4
Revises: d4a7e1c9b6f3
Create Date: 2026-12-31 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a8c3e5f7b2d4"
down_revision: str | None = "d4a7e1c9b6f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("theme_questions", sa.Column("position", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("theme_questions", "position")
