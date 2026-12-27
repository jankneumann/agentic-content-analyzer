"""Add the managed theme list: groups, definitions and other names of topics.

Revision ID: e4b7c2d9a6f1
Revises: 7b80d3af5afa
Create Date: 2026-12-27 00:00:00.000000
"""

from __future__ import annotations

import re
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e4b7c2d9a6f1"
down_revision: str | None = "7b80d3af5afa"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _name_key(name: str) -> str:
    """Copy of ``src.models.topic.theme_name_key`` as of this revision."""
    return " ".join(re.sub(r"[^\w+#]|_", " ", name.lower()).split())


def upgrade() -> None:
    # Only added here: PostgreSQL can't use a new enum value in the same transaction.
    op.execute("ALTER TYPE topicstatus ADD VALUE IF NOT EXISTS 'proposed'")

    op.create_table(
        "theme_groups",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column(
            "area_id",
            sa.Integer(),
            sa.ForeignKey("theme_groups.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_theme_groups_area_id", "theme_groups", ["area_id"])

    op.add_column(
        "topics",
        sa.Column("on_theme_list", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("topics", sa.Column("definition", sa.Text(), nullable=True))
    op.add_column("topics", sa.Column("group_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_topics_group_id", "topics", "theme_groups", ["group_id"], ["id"], ondelete="RESTRICT"
    )
    op.create_index("ix_topics_group_id", "topics", ["group_id"])

    aliases = op.create_table(
        "topic_aliases",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name_key", sa.String(500), nullable=False, unique=True),
        sa.Column("name", sa.String(500), nullable=False),
        sa.Column(
            "topic_id",
            sa.Integer(),
            sa.ForeignKey("topics.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_topic_aliases_topic_id", "topic_aliases", ["topic_id"])

    # Existing topics keep their name. Where two share one, the older topic gets it.
    rows = op.get_bind().execute(
        sa.text(
            "SELECT id, name FROM topics WHERE status::text NOT IN ('archived', 'merged') "
            "ORDER BY id"
        )
    )
    names: dict[str, dict[str, object]] = {}
    for topic_id, name in rows:
        key = _name_key(name)
        if key:
            names.setdefault(key, {"name_key": key, "name": name, "topic_id": topic_id})
    if names:
        op.bulk_insert(aliases, list(names.values()))


def downgrade() -> None:
    """Remove the list. The enum value stays: PostgreSQL can't remove one in place."""
    # The previous code doesn't know this status and couldn't load the rows.
    op.execute("UPDATE topics SET status = 'archived' WHERE status::text = 'proposed'")
    op.drop_table("topic_aliases")
    op.drop_index("ix_topics_group_id", table_name="topics")
    op.drop_constraint("fk_topics_group_id", "topics", type_="foreignkey")
    op.drop_column("topics", "group_id")
    op.drop_column("topics", "definition")
    op.drop_column("topics", "on_theme_list")
    op.drop_table("theme_groups")
