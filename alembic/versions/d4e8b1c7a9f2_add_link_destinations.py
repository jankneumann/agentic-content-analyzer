"""Remember where the tracking links of newsletters lead.

Revision ID: d4e8b1c7a9f2
Revises: c1d7f4a9e6b3
Create Date: 2026-12-31 18:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d4e8b1c7a9f2"
down_revision: str | None = "c1d7f4a9e6b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "link_destinations",
        sa.Column("address_hash", sa.String(64), primary_key=True),
        sa.Column("destination", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("looked_up_at", sa.DateTime(timezone=True), nullable=False),
    )
    # Counts the lookups of a day
    op.create_index("ix_link_destinations_looked_up_at", "link_destinations", ["looked_up_at"])


def downgrade() -> None:
    op.drop_table("link_destinations")
