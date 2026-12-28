"""Add article types: one subject, or a collection of separate items.

Revision ID: b5e8c1a4d7f2
Revises: a8d2f5c7e913
Create Date: 2026-12-28 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b5e8c1a4d7f2"
down_revision: str | None = "a8d2f5c7e913"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TYPES = "('single', 'aggregator', 'mixed')"


def upgrade() -> None:
    op.create_table(
        "content_types",
        sa.Column(
            "content_id",
            sa.Integer(),
            sa.ForeignKey("contents.id", ondelete="CASCADE"),
            primary_key=True,
            autoincrement=False,
        ),
        sa.Column("collects", sa.Float(), nullable=True),
        sa.Column("own_article", sa.Float(), nullable=True),
        sa.Column("model", sa.String(100), nullable=True),
        sa.Column("reader_type", sa.String(10), nullable=True),
        sa.CheckConstraint(f"reader_type IN {_TYPES}", name="ck_content_types_reader_type"),
        sa.CheckConstraint(
            "(collects IS NULL) = (own_article IS NULL) AND (collects IS NULL) = (model IS NULL)",
            name="ck_content_types_model_answer",
        ),
    )
    op.create_table(
        "publication_types",
        sa.Column("publication", sa.String(500), primary_key=True),
        sa.Column("type", sa.String(10), nullable=False),
        sa.CheckConstraint(f"type IN {_TYPES}", name="ck_publication_types_type"),
    )


def downgrade() -> None:
    op.drop_table("publication_types")
    op.drop_table("content_types")
