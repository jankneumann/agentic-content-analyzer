"""Store how well themes fit articles.

Revision ID: a9d3e6b2c8f5
Revises: e7a2c5f9b1d4
Create Date: 2026-12-31 21:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a9d3e6b2c8f5"
down_revision: str | None = "e7a2c5f9b1d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "theme_match_runs",
        sa.Column(
            "content_id",
            sa.Integer(),
            sa.ForeignKey("contents.id", ondelete="CASCADE"),
            primary_key=True,
            autoincrement=False,
        ),
        sa.Column(
            "summary_id",
            sa.Integer(),
            sa.ForeignKey("summaries.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("matched_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "theme_judgments",
        sa.Column(
            "content_id",
            sa.Integer(),
            sa.ForeignKey("theme_match_runs.content_id", ondelete="CASCADE"),
            primary_key=True,
            autoincrement=False,
        ),
        sa.Column(
            "topic_id",
            sa.Integer(),
            sa.ForeignKey("topics.id", ondelete="CASCADE"),
            primary_key=True,
            autoincrement=False,
        ),
        sa.Column("probability", sa.Float(), nullable=True),
    )
    op.create_index("ix_theme_judgments_topic_id", "theme_judgments", ["topic_id"])


def downgrade() -> None:
    op.drop_table("theme_judgments")
    op.drop_table("theme_match_runs")
