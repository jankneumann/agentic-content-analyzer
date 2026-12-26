"""Unit tests for queue setup functions."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import asyncpg
import pytest

from src.models.jobs import JobRecord, JobStatus
from src.queue.setup import (
    REQUIRED_CORRELATION_COLUMNS,
    REQUIRED_QUEUE_COLUMNS,
    REQUIRED_QUEUE_TABLES,
    enqueue_queue_job,
    enqueue_summarization_job,
    ensure_queue_schema_compatible,
    get_job_status,
    init_queue_schema,
    update_job_progress,
)


def _current_schema_connection(*, triggers: list[tuple[str, str]]) -> MagicMock:
    """Answer each compatibility query as a fully migrated schema would, except triggers."""

    async def fetch(query: str, *args: object) -> list[dict[str, str]]:
        if "information_schema.tables" in query:
            return [{"table_name": table} for table in REQUIRED_QUEUE_TABLES]
        if "information_schema.columns" in query:
            columns = REQUIRED_CORRELATION_COLUMNS[args[0]] if args else REQUIRED_QUEUE_COLUMNS
            return [{"column_name": column} for column in columns]
        if "pg_trigger" in query:
            return [{"table_name": table, "trigger_name": name} for table, name in triggers]
        raise AssertionError(f"unexpected compatibility query: {query}")

    connection = MagicMock()
    connection.fetch = AsyncMock(side_effect=fetch)
    return connection


@pytest.fixture
def mock_connection():
    class Transaction:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    conn = MagicMock()
    conn.fetchrow = AsyncMock()
    conn.fetchval = AsyncMock()
    conn.execute = AsyncMock()
    conn.close = AsyncMock()
    conn.transaction.return_value = Transaction()
    return conn


def _job_row(status: str = "queued") -> dict:
    return {
        "id": 42,
        "entrypoint": "summarize_content",
        "status": status,
        "payload": {"content_id": 123, "progress": 0, "message": "Queued"},
        "priority": 0,
        "error": None,
        "retry_count": 0,
        "claim_generation": 3,
        "claim_protocol_version": 2,
        "parent_job_id": None,
        "heartbeat_at": datetime(2025, 2, 5, 10, 0, 0, tzinfo=UTC),
        "created_at": datetime(2025, 2, 5, 10, 0, 0, tzinfo=UTC),
        "started_at": None,
        "completed_at": None,
    }


class TestGetJobStatus:
    @pytest.mark.asyncio
    async def test_get_job_status_returns_job_record(self, mock_connection):
        mock_connection.fetchrow.return_value = _job_row()
        with patch("src.queue.setup._connection", mock_connection):
            result = await get_job_status(42)

        assert isinstance(result, JobRecord)
        assert result.id == 42
        assert result.status == JobStatus.QUEUED
        assert result.parent_job_id is None
        assert result.claim_generation == 3
        assert result.claim_protocol_version == 2

    @pytest.mark.asyncio
    async def test_get_job_status_handles_missing_new_columns_for_backward_compat(
        self, mock_connection
    ):
        row = _job_row()
        row.pop("parent_job_id")
        row.pop("heartbeat_at")
        row.pop("claim_generation")
        row.pop("claim_protocol_version")
        mock_connection.fetchrow.return_value = row

        with patch("src.queue.setup._connection", mock_connection):
            result = await get_job_status(42)

        assert result is not None
        assert result.parent_job_id is None
        assert result.heartbeat_at is None
        assert result.claim_generation == 0
        assert result.claim_protocol_version == 1


class TestQueueOwnershipBootstrap:
    def test_required_queue_columns_include_claim_fence(self):
        assert {"claim_generation", "claim_protocol_version"} <= REQUIRED_QUEUE_COLUMNS

    @pytest.mark.asyncio
    async def test_bootstrap_installs_claim_defaults_and_triggers(self):
        connection = AsyncMock()
        connection.close = AsyncMock()
        with (
            patch("src.queue.setup.get_queue_connection_string", return_value="postgresql://db"),
            patch("src.queue.setup.asyncpg.connect", AsyncMock(return_value=connection)),
        ):
            await init_queue_schema()

        ddl = "\n".join(call.args[0] for call in connection.execute.await_args_list)
        assert "claim_generation BIGINT NOT NULL DEFAULT 0" in ddl
        assert "claim_protocol_version SMALLINT NOT NULL DEFAULT 1" in ddl
        assert "pgqueuer_jobs_advance_claim_generation" in ddl
        assert "pgqueuer_jobs_reset_claim_protocol" in ddl

    @pytest.mark.asyncio
    async def test_bootstrap_installs_workflow_alert_tables_indexes_and_triggers(self):
        connection = AsyncMock()
        connection.close = AsyncMock()
        with (
            patch("src.queue.setup.get_queue_connection_string", return_value="postgresql://db"),
            patch("src.queue.setup.asyncpg.connect", AsyncMock(return_value=connection)),
        ):
            await init_queue_schema()

        ddl = "\n".join(call.args[0] for call in connection.execute.await_args_list)
        assert "CREATE TABLE IF NOT EXISTS workflow_terminal_events" in ddl
        assert "CREATE TABLE IF NOT EXISTS workflow_alert_deliveries" in ddl
        assert "capture_pgqueuer_terminal_event" in ddl
        assert "pgqueuer_jobs_capture_terminal_event" in ddl
        assert "capture_content_reconciliation_terminal_event" in ddl
        assert "content_reconciliation_actions_capture_terminal_event" in ddl
        assert "operation:%s:claim:%s:status:%s" in ddl
        assert "workflow_terminal_events_source_identity_immutable" in ddl
        assert "ck_workflow_alert_deliveries_state" in ddl
        assert "ix_workflow_alert_deliveries_pending_due" in ddl
        assert "ix_workflow_alert_deliveries_lease_expiry" in ddl
        assert "workflow alert bootstrap requires content_reconciliation_actions" in ddl

    @pytest.mark.asyncio
    async def test_compatibility_requires_alert_tables(self):
        connection = MagicMock()
        connection.fetch = AsyncMock(
            side_effect=[
                [
                    {"table_name": "pgqueuer_jobs"},
                    {"table_name": "content_reconciliation_actions"},
                    {"table_name": "workflow_terminal_events"},
                ]
            ]
        )
        with patch("src.queue.setup._connection", connection):
            with pytest.raises(RuntimeError, match="workflow_alert_deliveries"):
                await ensure_queue_schema_compatible()

    @pytest.mark.asyncio
    async def test_compatibility_requires_terminal_capture_triggers(self):
        connection = _current_schema_connection(
            triggers=[("pgqueuer_jobs", "pgqueuer_jobs_capture_terminal_event")]
        )
        with patch("src.queue.setup._connection", connection):
            with pytest.raises(
                RuntimeError,
                match="content_reconciliation_actions_capture_terminal_event",
            ):
                await ensure_queue_schema_compatible()

    @pytest.mark.asyncio
    async def test_compatibility_accepts_alert_tables_and_both_capture_triggers(self):
        connection = _current_schema_connection(
            triggers=[
                ("pgqueuer_jobs", "pgqueuer_jobs_capture_terminal_event"),
                (
                    "content_reconciliation_actions",
                    "content_reconciliation_actions_capture_terminal_event",
                ),
            ]
        )
        with patch("src.queue.setup._connection", connection):
            await ensure_queue_schema_compatible()

    @pytest.mark.asyncio
    async def test_get_job_status_returns_none_when_missing(self, mock_connection):
        mock_connection.fetchrow.return_value = None
        with patch("src.queue.setup._connection", mock_connection):
            result = await get_job_status(999)
        assert result is None

    @pytest.mark.asyncio
    async def test_get_job_status_parses_string_payload(self, mock_connection):
        row = _job_row()
        row["payload"] = '{"content_id": 123, "progress": 33}'
        mock_connection.fetchrow.return_value = row

        with patch("src.queue.setup._connection", mock_connection):
            result = await get_job_status(42)

        assert result is not None
        assert result.payload["progress"] == 33


class TestUpdateJobProgress:
    @pytest.mark.asyncio
    async def test_update_job_progress_requires_exact_claim_generation(self, mock_connection):
        mock_connection.fetchval.return_value = 42
        with patch("src.queue.setup._connection", mock_connection):
            updated = await update_job_progress(
                42,
                50,
                "Processing",
                claim_generation=3,
            )

        sql, progress_data, job_id, claim_generation = mock_connection.fetchval.call_args[0]
        assert "UPDATE pgqueuer_jobs" in sql
        assert "heartbeat_at = NOW()" in sql
        assert "status = 'in_progress'" in sql
        assert "claim_generation = $3" in sql
        assert job_id == 42
        assert claim_generation == 3
        assert json.loads(progress_data) == {"progress": 50, "message": "Processing"}
        assert updated is True


class TestEnqueueQueueJob:
    @pytest.mark.asyncio
    async def test_enqueue_queue_job_creates_job(self, mock_connection):
        mock_connection.fetchrow.return_value = {"id": 77}

        with patch("src.queue.setup._connection", mock_connection):
            job_id, created = await enqueue_queue_job("summarize_content", {"content_id": 123})

        assert (job_id, created) == (77, True)
        insert_call = mock_connection.fetchrow.call_args
        assert "ON CONFLICT (entrypoint, idempotency_key)" in insert_call[0][0]
        payload = json.loads(insert_call[0][2])
        assert payload["content_id"] == 123
        assert payload["schema_version"] == 1

    @pytest.mark.asyncio
    async def test_enqueue_queue_job_returns_existing_active_duplicate(self, mock_connection):
        mock_connection.fetchrow.return_value = None
        mock_connection.fetchval.return_value = 88

        with patch("src.queue.setup._connection", mock_connection):
            job_id, created = await enqueue_queue_job("summarize_content", {"content_id": 123})

        assert (job_id, created) == (88, False)

    @pytest.mark.asyncio
    async def test_enqueue_queue_job_rejects_invalid_payload(self, mock_connection):
        with patch("src.queue.setup._connection", mock_connection):
            with pytest.raises(ValueError):
                await enqueue_queue_job("summarize_content", {})

    @pytest.mark.asyncio
    async def test_child_enqueue_locks_and_revalidates_its_graph_root(self, mock_connection):
        mock_connection.fetchval.side_effect = [41, None, 41]
        mock_connection.fetchrow.return_value = {"id": 77}

        with patch("src.queue.setup._connection", mock_connection):
            result = await enqueue_queue_job(
                "summarize_content",
                {"content_id": 123},
                parent_job_id=43,
            )

        assert result == (77, True)
        assert mock_connection.fetchval.await_count == 3
        first_query = mock_connection.fetchval.await_args_list[0].args[0]
        lock_query = mock_connection.fetchval.await_args_list[1].args[0]
        recheck_query = mock_connection.fetchval.await_args_list[2].args[0]
        assert "WITH RECURSIVE lineage" in first_query
        assert "pg_advisory_xact_lock" in lock_query
        assert "WITH RECURSIVE lineage" in recheck_query
        assert mock_connection.fetchrow.await_args.args[4] == 43

    @pytest.mark.asyncio
    async def test_child_enqueue_rejects_lineage_removed_while_waiting(self, mock_connection):
        mock_connection.fetchval.side_effect = [41, None, None]

        with patch("src.queue.setup._connection", mock_connection):
            with pytest.raises(RuntimeError, match="live operation graph"):
                await enqueue_queue_job(
                    "summarize_content",
                    {"content_id": 123},
                    parent_job_id=43,
                )

        mock_connection.fetchrow.assert_not_awaited()


class TestEnqueueSummarizationJob:
    @pytest.mark.asyncio
    async def test_enqueue_summarization_job_returns_none_for_duplicate(self, mock_connection):
        mock_connection.fetchrow.return_value = None
        mock_connection.fetchval.return_value = 55

        with patch("src.queue.setup._connection", mock_connection):
            result = await enqueue_summarization_job(123)

        assert result is None

    @pytest.mark.asyncio
    async def test_enqueue_summarization_job_returns_job_id_for_new_job(self, mock_connection):
        mock_connection.fetchrow.return_value = {"id": 66}

        with patch("src.queue.setup._connection", mock_connection):
            result = await enqueue_summarization_job(123)

        assert result == 66


class TestQueueSetupEdgeCases:
    @pytest.mark.asyncio
    async def test_get_job_status_handles_all_statuses(self, mock_connection):
        for status in JobStatus:
            row = _job_row(status=status.value)
            mock_connection.fetchrow.return_value = row
            with patch("src.queue.setup._connection", mock_connection):
                result = await get_job_status(42)
            assert result is not None
            assert result.status == status

    @pytest.mark.asyncio
    async def test_job_record_terminal_state_detection(self, mock_connection):
        for status, expected in [
            ("queued", False),
            ("in_progress", False),
            ("completed", True),
            ("failed", True),
        ]:
            mock_connection.fetchrow.return_value = _job_row(status=status)
            with patch("src.queue.setup._connection", mock_connection):
                result = await get_job_status(42)
            assert result is not None
            assert result.is_terminal is expected


class TestSharedConnectionLoopAffinity:
    """The shared connection is reused only on the loop that opened it."""

    @pytest.mark.asyncio
    async def test_reuses_the_shared_connection_on_its_own_loop(self, monkeypatch):
        from src.queue import setup as queue_setup

        shared = MagicMock()
        monkeypatch.setattr(queue_setup, "_connection", shared)
        monkeypatch.setattr(queue_setup, "_connection_loop", asyncio.get_running_loop())

        async with queue_setup._queue_connection() as conn:
            assert conn is shared

    @pytest.mark.asyncio
    async def test_opens_its_own_connection_from_another_loop(self, monkeypatch):
        from src.queue import setup as queue_setup

        other_loop = asyncio.new_event_loop()
        temp = MagicMock()
        temp.close = AsyncMock()
        monkeypatch.setattr(queue_setup, "_connection", MagicMock())
        monkeypatch.setattr(queue_setup, "_connection_loop", other_loop)
        monkeypatch.setattr(queue_setup, "_open_queue_connection", AsyncMock(return_value=temp))
        try:
            async with queue_setup._queue_connection() as conn:
                assert conn is temp
        finally:
            other_loop.close()
        temp.close.assert_awaited_once()


class TestConnectWithRetry:
    @pytest.fixture(autouse=True)
    def no_waiting(self, monkeypatch):
        from src.queue import setup as queue_setup

        monkeypatch.setattr(queue_setup, "_CONNECT_RETRY_DELAYS", (0, 0))

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "hiccup", [TimeoutError(), ConnectionRefusedError(), asyncpg.CannotConnectNowError()]
    )
    async def test_a_brief_hiccup_is_survived(self, monkeypatch, hiccup):
        from src.queue import setup as queue_setup

        connection = MagicMock()
        connect = AsyncMock(side_effect=[hiccup, connection])
        monkeypatch.setattr(queue_setup.asyncpg, "connect", connect)

        assert await queue_setup.connect_with_retry("postgres://db") is connection
        assert connect.await_count == 2

    @pytest.mark.asyncio
    async def test_gives_up_when_the_database_stays_away(self, monkeypatch):
        from src.queue import setup as queue_setup

        connect = AsyncMock(side_effect=TimeoutError)
        monkeypatch.setattr(queue_setup.asyncpg, "connect", connect)

        with pytest.raises(TimeoutError):
            await queue_setup.connect_with_retry("postgres://db")
        assert connect.await_count == 3

    @pytest.mark.asyncio
    async def test_a_wrong_password_is_not_retried(self, monkeypatch):
        from src.queue import setup as queue_setup

        connect = AsyncMock(side_effect=asyncpg.InvalidPasswordError)
        monkeypatch.setattr(queue_setup.asyncpg, "connect", connect)

        with pytest.raises(asyncpg.InvalidPasswordError):
            await queue_setup.connect_with_retry("postgres://db")
        connect.assert_awaited_once()
