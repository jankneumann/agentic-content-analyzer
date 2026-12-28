"""The application judges the gx-10 host backup by the runs that backup records."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import text

from src.services.backup.manifest_reader import (
    GX10_BACKUP_ENTRYPOINT,
    BackupFreshnessStatus,
    read_freshness,
)

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 28, 4, 0, tzinfo=UTC)
SETTINGS = SimpleNamespace(
    gx10_runtime_enabled=True, backup_monitoring_enabled=True, backup_staleness_hours=48
)


def _record(db_session, *, hours_ago: float, outcome: str | None, entrypoint: str) -> None:
    """Write what `PostgresDurableOperationStore` leaves behind for one run."""
    finished = NOW - timedelta(hours=hours_ago)
    job_id = db_session.execute(
        text(
            "INSERT INTO pgqueuer_jobs (entrypoint, payload, status) "
            "VALUES (:entrypoint, '{}'::jsonb, 'completed') RETURNING id"
        ),
        {"entrypoint": entrypoint},
    ).scalar_one()
    db_session.execute(
        text(
            """
            INSERT INTO operation_observation_attempts (
                operation_id, claim_generation, attempt_number, trace_id, service_name,
                service_instance_id, environment, release_revision, started_at,
                completed_at, outcome
            )
            VALUES (:job, 0, 1, :trace, 'aca-gx10-backup', 'host', 'production', 'r',
                    :started, :completed, :outcome)
            """
        ),
        {
            "job": job_id,
            "trace": "a" * 32,
            "started": finished - timedelta(minutes=1),
            "completed": finished if outcome else None,
            "outcome": outcome,
        },
    )


@pytest.mark.parametrize(
    ("runs", "expected"),
    [
        ([], BackupFreshnessStatus.NO_HISTORY),
        ([(2, "permanent_failure")], BackupFreshnessStatus.NO_HISTORY),
        ([(26, "succeeded"), (2, "succeeded")], BackupFreshnessStatus.OK),
        ([(26, "succeeded"), (2, "permanent_failure")], BackupFreshnessStatus.PARTIAL),
        ([(26, "permanent_failure"), (2, "succeeded")], BackupFreshnessStatus.OK),
        ([(49, "succeeded")], BackupFreshnessStatus.STALE),
        ([(49, "succeeded"), (2, "permanent_failure")], BackupFreshnessStatus.STALE),
        # A run still going, or killed before it could finish, says nothing yet.
        ([(26, "succeeded"), (0, None)], BackupFreshnessStatus.OK),
    ],
)
def test_status_follows_the_recorded_runs(db_session, runs, expected) -> None:
    for hours_ago, outcome in runs:
        _record(db_session, hours_ago=hours_ago, outcome=outcome, entrypoint=GX10_BACKUP_ENTRYPOINT)
    # Another operation's success must never count as a backup.
    _record(db_session, hours_ago=1, outcome="succeeded", entrypoint="gx10.backup.offsite")

    @contextmanager
    def session():
        yield db_session

    with patch("src.storage.database.get_db", session):
        freshness = read_freshness(SETTINGS, now=NOW, use_cache=False)

    assert freshness.status is expected
    successes = [hours for hours, outcome in runs if outcome == "succeeded"]
    if successes:
        assert freshness.manifest_age_seconds == min(successes) * 3600


def test_an_unreadable_database_is_unknown_rather_than_an_error() -> None:
    with patch("src.storage.database.get_db", side_effect=RuntimeError("down")):
        freshness = read_freshness(SETTINGS, now=NOW, use_cache=False)
    assert freshness.status is BackupFreshnessStatus.UNKNOWN


def test_the_host_backup_records_itself_under_the_name_read_here() -> None:
    from scripts.gx10.backup import runtime

    assert runtime._scheduled_backup.__aca_operational_entrypoint__[0] == GX10_BACKUP_ENTRYPOINT
