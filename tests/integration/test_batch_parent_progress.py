"""PostgreSQL evidence that batch progress never makes a parent operation unreadable."""

from __future__ import annotations

import json

import asyncpg
import pytest
import pytest_asyncio

from src.models.jobs import normalize_operation_payload
from src.queue.setup import _reconcile_batch_parent_status

PARENT_ID = 9_730_000


@pytest_asyncio.fixture
async def pg_conn(test_engine):
    conn = await asyncpg.connect(test_engine.url.render_as_string(hide_password=False))
    transaction = conn.transaction()
    await transaction.start()
    try:
        yield conn
    finally:
        await transaction.rollback()
        await conn.close()


async def _job(
    conn: asyncpg.Connection,
    job_id: int,
    entrypoint: str,
    status: str,
    payload: dict,
    parent_id: int | None = None,
) -> None:
    await conn.execute(
        """
        INSERT INTO pgqueuer_jobs (
            id, entrypoint, payload, status, started_at, heartbeat_at,
            claim_generation, parent_job_id
        )
        VALUES ($1, $2, $3::jsonb, $4, NOW(), NOW(), 0, $5)
        """,
        job_id,
        entrypoint,
        json.dumps(payload),
        status,
        parent_id,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("last_child", ["in_progress", "failed"])
async def test_child_progress_keeps_a_canonical_parent_readable(pg_conn, last_child) -> None:
    """A child can finish while the parent is briefly claimed to poll its children.

    The counters written then used to land at the payload root, which schema v2
    forbids, so one failed summary made the whole batch and its pipeline fail.
    """
    child_ids = [PARENT_ID + 1, PARENT_ID + 2, PARENT_ID + 3]
    await _job(
        pg_conn,
        PARENT_ID,
        "summarization.run",
        "in_progress",
        {
            "schema_version": 2,
            "operation_type": "summarization.run",
            "input": {"content_ids": [1, 2, 3]},
            "result": {"deferred": True, "child_operation_ids": child_ids},
        },
    )
    for child_id, status in zip(child_ids, ["completed", "failed", last_child], strict=True):
        await _job(pg_conn, child_id, "summarize_content", status, {}, PARENT_ID)

    await _reconcile_batch_parent_status(pg_conn, PARENT_ID)

    stored = json.loads(
        await pg_conn.fetchval("SELECT payload FROM pgqueuer_jobs WHERE id = $1", PARENT_ID)
    )
    assert not {"completed", "failed", "cancelled", "total", "processed"} & stored.keys()
    payload = normalize_operation_payload("summarization.run", stored)
    done = 2 if last_child == "in_progress" else 3
    assert payload.message == f"Processed {done}/3"
    assert payload.result == {"deferred": True, "child_operation_ids": child_ids}


@pytest.mark.asyncio
async def test_child_progress_keeps_counters_on_a_legacy_parent(pg_conn) -> None:
    """The task-status stream reads the counters from schema-v1 batch payloads."""
    await _job(pg_conn, PARENT_ID, "summarize_batch", "in_progress", {})
    await _job(pg_conn, PARENT_ID + 1, "summarize_content", "completed", {}, PARENT_ID)
    await _job(pg_conn, PARENT_ID + 2, "summarize_content", "in_progress", {}, PARENT_ID)

    await _reconcile_batch_parent_status(pg_conn, PARENT_ID)

    stored = json.loads(
        await pg_conn.fetchval("SELECT payload FROM pgqueuer_jobs WHERE id = $1", PARENT_ID)
    )
    assert (stored["processed"], stored["total"]) == (1, 2)


def test_an_operation_already_stored_with_counters_can_still_be_read() -> None:
    payload = normalize_operation_payload(
        "summarization.run",
        {
            "schema_version": 2,
            "operation_type": "summarization.run",
            "completed": 100,
            "failed": 5,
            "cancelled": 0,
            "total": 106,
            "processed": 105,
        },
    )
    assert payload.operation_type.value == "summarization.run"
