"""Add questions for comparing the models that match themes.

Revision ID: f3a9d1c6b8e2
Revises: e4b7c2d9a6f1
Create Date: 2026-12-27 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f3a9d1c6b8e2"
down_revision: str | None = "e4b7c2d9a6f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _reference(name: str, target: str, nullable: bool) -> sa.Column:
    return sa.Column(
        name, sa.Integer(), sa.ForeignKey(target, ondelete="CASCADE"), nullable=nullable
    )


def upgrade() -> None:
    op.create_table(
        "theme_questions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        _reference("content_id", "contents.id", nullable=False),
        _reference("topic_id", "topics.id", nullable=True),
        sa.Column("name", sa.String(500), nullable=True),
        sa.Column("similarity", sa.Float(), nullable=True),
        sa.Column("stands_for", sa.Integer(), nullable=True),
        sa.Column("answer", sa.String(10), nullable=True),
        _reference("answer_topic_id", "topics.id", nullable=True),
        sa.Column("answered_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("(topic_id IS NULL) <> (name IS NULL)", name="ck_theme_questions_kind"),
        sa.UniqueConstraint("content_id", "topic_id", name="uq_theme_questions_pair"),
    )
    op.create_index("ix_theme_questions_content_id", "theme_questions", ["content_id"])


def downgrade() -> None:
    op.drop_table("theme_questions")
