"""Let workflow_terminal_events hold alerts about rejected provider keys.

Revision ID: d4a7e1c9b6f3
Revises: c9f2a6d3b8e1
Create Date: 2026-12-29 16:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "d4a7e1c9b6f3"
down_revision: str | None = "c9f2a6d3b8e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_IDENTITY = """
(source_kind = 'operation' AND event_key =
  'operation:' || operation_id::text || ':claim:' ||
  claim_generation::text || ':status:' || terminal_status)
OR
(source_kind = 'reconciliation_action' AND event_key =
  'reconciliation-action:' || reconciliation_action_id::text)
OR
(source_kind = 'reconciliation_failure' AND event_key =
  'reconciliation-failure:' || reconciliation_run_id::text || ':content:' ||
  reconciliation_content_id::text || ':reason:apply_failed'
 AND event_key ~
  '^reconciliation-failure:[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}:content:[1-9][0-9]*:reason:apply_failed$')
OR
(source_kind = 'system_check' AND event_key ~ '^system_check:backup_freshness:[0-9]+$')
"""
_PROVIDER_KEY = """
OR
(source_kind = 'system_check' AND event_key ~ '^system_check:provider_key:[a-z_]+:[0-9]+$')
"""


def _replace_identity(expression: str) -> None:
    name = "ck_workflow_terminal_events_event_identity"
    op.execute(f"ALTER TABLE workflow_terminal_events DROP CONSTRAINT IF EXISTS {name}")
    op.execute(f"ALTER TABLE workflow_terminal_events ADD CONSTRAINT {name} CHECK ({expression})")


def upgrade() -> None:
    _replace_identity(_IDENTITY + _PROVIDER_KEY)


def downgrade() -> None:
    """Delete these alerts first: they don't fit the older constraint."""
    provider_key_alerts = "event_key LIKE 'system\\_check:provider\\_key:%'"
    op.execute(
        "DELETE FROM workflow_alert_deliveries WHERE event_id IN "
        f"(SELECT id FROM workflow_terminal_events WHERE {provider_key_alerts})"
    )
    op.execute(f"DELETE FROM workflow_terminal_events WHERE {provider_key_alerts}")
    _replace_identity(_IDENTITY)
