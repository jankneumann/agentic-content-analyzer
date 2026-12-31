"""When the digest waits for original articles, and that it never waits too long."""

import asyncio
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.contracts.workflow_models import PipelineRequest
from src.models.jobs import OperationType
from src.models.query import (
    ResolvedContentItem,
    ResolvedContentSet,
    SelectionPolicy,
    compute_selection_fingerprint,
)
from src.queue.execution_claim import ClaimSuperseded
from src.workflows import originals
from src.workflows.originals import OriginalsStage

START = datetime(2026, 12, 30, tzinfo=UTC)
REQUEST = PipelineRequest(
    period="daily", period_start=START, period_end=START + timedelta(days=1), sources=None
)


class Operations:
    def __init__(self):
        self.done: set[int] = set()
        self.submitted: list[tuple] = []
        self.attach_result = AsyncMock()

    async def submit_child(self, parent, kind, command, *, idempotency_key):
        self.submitted.append((kind, command, idempotency_key))
        return SimpleNamespace(operation_id=str(len(self.submitted)))

    async def get(self, operation_id):
        return SimpleNamespace(is_terminal=operation_id in self.done)

    async def get_many(self, ids):
        return [await self.get(i) for i in ids]


class Run:
    """One pipeline run with a clock."""

    def __init__(self, monkeypatch, addresses=("https://a.example/1", "https://a.example/2")):
        self.time = START
        self.checkpoint: dict = {}
        self.operations = Operations()
        self.choose = AsyncMock(return_value=list(addresses))
        self.take_in = Mock(return_value=[7, 8])
        monkeypatch.setattr(originals.news_originals, "choose", self.choose)
        monkeypatch.setattr(originals.news_originals, "take_in", self.take_in)

    async def waits(self, minutes=0, per_day=50):
        self.time += timedelta(minutes=minutes)
        # A new stage each time, as after a restart
        stage = OriginalsStage(self.operations, nullcontext, lambda: self.time, per_day)
        return await stage.waits("10", REQUEST, self.checkpoint)


@pytest.mark.asyncio
async def test_fetches_then_summarizes_then_lets_the_digest_start(monkeypatch):
    run = Run(monkeypatch)
    assert await run.waits()
    assert await run.waits(minutes=1)
    assert [(kind, command["url"]) for kind, command, _ in run.operations.submitted] == [
        (OperationType.INGESTION_EXECUTE, "https://a.example/1"),
        (OperationType.INGESTION_EXECUTE, "https://a.example/2"),
    ]
    run.choose.assert_awaited_once()
    run.take_in.assert_not_called()

    run.operations.done = {1, 2}
    assert await run.waits(minutes=1)
    assert await run.waits(minutes=1)
    kind, command, _ = run.operations.submitted[2]
    assert (kind, command["content_ids"]) == (OperationType.SUMMARIZATION_RUN, [7, 8])
    assert len({key for *_, key in run.operations.submitted}) == 3

    run.operations.done.add(3)
    assert not await run.waits(minutes=1)
    assert len(run.operations.submitted) == 3


@pytest.mark.asyncio
async def test_slow_websites_and_slow_summaries_do_not_hold_up_the_digest(monkeypatch):
    run = Run(monkeypatch)
    assert await run.waits()
    assert await run.waits(minutes=11)
    run.take_in.assert_not_called()
    assert await run.waits(minutes=1)  # Time to summarize what there is
    run.take_in.assert_called_once()
    assert await run.waits(minutes=7)
    assert not await run.waits(minutes=1)


@pytest.mark.asyncio
async def test_a_restart_during_the_choice_keeps_the_deadline(monkeypatch):
    run = Run(monkeypatch)
    run.choose.side_effect = KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        await run.waits()
    run.operations.attach_result.assert_awaited_once_with("10", run.checkpoint)
    assert not await run.waits(minutes=20)
    assert run.operations.submitted == []


@pytest.mark.asyncio
async def test_a_choice_that_hangs_does_not_hold_up_the_digest(monkeypatch):
    run = Run(monkeypatch)

    async def hang(*_):
        await asyncio.sleep(60)

    run.choose.side_effect = hang
    deadline = START + originals.SUMMARIES + timedelta(milliseconds=50)
    run.checkpoint["originals"] = {"deadline": deadline.isoformat()}
    assert not await asyncio.wait_for(run.waits(), timeout=5)
    assert run.operations.submitted == []


@pytest.mark.asyncio
async def test_nothing_to_read(monkeypatch):
    run = Run(monkeypatch, addresses=())
    run.take_in.return_value = []
    assert not await run.waits()
    assert not await run.waits()
    run.choose.assert_awaited_once()


@pytest.mark.asyncio
async def test_unusable_address_is_skipped(monkeypatch):
    run = Run(monkeypatch, addresses=("https://[broken", "https://a.example/1"))
    assert await run.waits()
    assert len(run.operations.submitted) == 1


@pytest.mark.asyncio
async def test_switched_off(monkeypatch):
    run = Run(monkeypatch)
    assert not await run.waits(per_day=0)
    assert run.checkpoint == {}


@pytest.mark.asyncio
async def test_a_failure_does_not_fail_the_pipeline_but_a_lost_claim_does(monkeypatch):
    run = Run(monkeypatch)
    run.choose.side_effect = RuntimeError("embeddings are down")
    assert not await run.waits()
    run.choose.side_effect = ClaimSuperseded("another worker has it")
    with pytest.raises(ClaimSuperseded):
        await run.waits()


def test_originals_are_added_to_the_articles_of_the_digest(monkeypatch):
    def item(content_id):
        return ResolvedContentItem(
            content_id=content_id,
            summary_id=content_id + 100,
            source_type="webpage",
            title="A",
            selection_date=START,
        )

    policy = SelectionPolicy()
    before = ResolvedContentSet(
        policy=policy,
        items=(item(1),),
        fingerprint=compute_selection_fingerprint(policy, [1], [101]),
    )
    items = Mock(return_value=[item(2)])
    monkeypatch.setattr(originals.news_originals, "digest_items", items)
    stage = OriginalsStage(Operations(), nullcontext, per_day=50)

    after = stage.add_to(before, REQUEST)
    assert after.content_ids == (1, 2)
    assert after.fingerprint == compute_selection_fingerprint(policy, [1, 2], [101, 102])

    items.side_effect = RuntimeError("database is down")
    assert stage.add_to(before, REQUEST) is before
