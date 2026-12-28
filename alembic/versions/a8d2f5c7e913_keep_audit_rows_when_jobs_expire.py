"""Let job retention delete jobs that audit rows still point at.

The key was created with ON DELETE RESTRICT, so a single audited submission
made every retention batch containing its job fail. The audit row has to stay;
only its pointer to the expired job is cleared.

Revision ID: a8d2f5c7e913
Revises: f3a9d1c6b8e2
Create Date: 2026-12-27 23:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "a8d2f5c7e913"
down_revision: str | None = "f3a9d1c6b8e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "fk_audit_log_submitted_operation_id"


def _replace_key(ondelete: str) -> None:
    op.drop_constraint(_NAME, "audit_log", type_="foreignkey")
    op.create_foreign_key(
        _NAME,
        "audit_log",
        "pgqueuer_jobs",
        ["submitted_operation_id"],
        ["id"],
        ondelete=ondelete,
    )


def upgrade() -> None:
    _replace_key("SET NULL")


def downgrade() -> None:
    _replace_key("RESTRICT")
