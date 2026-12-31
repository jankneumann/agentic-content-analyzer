"""Store the reader's decision on a theme of an article.

Revision ID: c4f8a1d7e3b9
Revises: a9d3e6b2c8f5
Create Date: 2026-12-31 22:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c4f8a1d7e3b9"
down_revision: str | None = "a9d3e6b2c8f5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("theme_judgments", sa.Column("decision", sa.String(10), nullable=True))
    op.create_check_constraint(
        "ck_theme_judgments_decision", "theme_judgments", "decision IN ('accepted', 'rejected')"
    )


def downgrade() -> None:
    op.drop_column("theme_judgments", "decision")
