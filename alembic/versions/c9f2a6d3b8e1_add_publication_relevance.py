"""Add relevance of articles to the theme list, and the reader's rule per publication.

Revision ID: c9f2a6d3b8e1
Revises: b5e8c1a4d7f2
Create Date: 2026-12-28 15:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c9f2a6d3b8e1"
down_revision: str | None = "b5e8c1a4d7f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "content_relevance",
        sa.Column(
            "content_id",
            sa.Integer(),
            sa.ForeignKey("contents.id", ondelete="CASCADE"),
            primary_key=True,
            autoincrement=False,
        ),
        sa.Column("english", sa.Boolean(), nullable=False),
        sa.Column("relevance", sa.Float(), nullable=True),
        sa.Column("area", sa.String(200), nullable=True),
        sa.Column("model", sa.String(100), nullable=True),
        sa.CheckConstraint(
            "(relevance IS NULL) = (model IS NULL)", name="ck_content_relevance_model_answer"
        ),
    )
    op.create_table(
        "publication_relevance",
        sa.Column("publication", sa.String(500), primary_key=True),
        sa.Column("rule", sa.String(10), nullable=False),
        sa.Column("reason", sa.String(20), nullable=True),
        sa.CheckConstraint(
            "rule IN ('keep', 'check', 'reject')", name="ck_publication_relevance_rule"
        ),
        sa.CheckConstraint(
            "reason IN ('unrelated', 'marketing', 'language', 'quality')",
            name="ck_publication_relevance_reason",
        ),
        sa.CheckConstraint(
            "(reason IS NOT NULL) = (rule = 'reject')",
            name="ck_publication_relevance_reason_for_reject",
        ),
    )


def downgrade() -> None:
    # Articles this feature took out would otherwise stay out with nothing to bring them back
    op.execute(
        "UPDATE contents SET status = CASE WHEN EXISTS "
        "(SELECT 1 FROM summaries WHERE summaries.content_id = contents.id) "
        "THEN 'completed'::contentstatus ELSE 'parsed'::contentstatus END, "
        "filter_score = NULL, filter_decision = NULL, filter_tier = NULL, "
        "filter_reason = NULL, filtered_at = NULL "
        "WHERE status = 'filtered_out' AND filter_tier = 'publication'"
    )
    op.drop_table("publication_relevance")
    op.drop_table("content_relevance")
