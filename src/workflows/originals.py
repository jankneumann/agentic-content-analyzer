"""Pipeline stage that adds the original articles behind the news of roundups."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from src.config.settings import get_settings
from src.contracts.workflow_models import (
    PipelineRequest,
    SummarizationRequest,
    UrlIngestCommand,
)
from src.models.jobs import OperationType
from src.models.query import ResolvedContentSet, compute_selection_fingerprint
from src.queue.execution_claim import ClaimRejected
from src.services import news_originals
from src.services.operation_service import OperationService
from src.storage.database import get_db
from src.utils.logging import get_logger

logger = get_logger(__name__)

TIME = timedelta(minutes=20)  # How long the digest waits at most
LOOKUPS = timedelta(minutes=6)  # Of this, for finding out where links lead
SUMMARIES = timedelta(minutes=8)  # Of this, kept for the summaries


class OriginalsStage:
    """Add originals before the digest is written. A failure leaves the digest without them."""

    def __init__(
        self,
        operations: OperationService | Any,
        session_factory: Callable[[], AbstractContextManager[Session]] = get_db,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        per_day: int | None = None,
    ) -> None:
        self.operations = operations
        self.session_factory = session_factory
        self.now = now
        self.per_day = get_settings().news_originals_per_day if per_day is None else per_day

    async def waits(
        self, operation_id: str | int, request: PipelineRequest, checkpoint: dict[str, Any]
    ) -> bool:
        """Start what comes next. True while the digest should wait for it."""
        if not self.per_day:
            return False
        try:
            return await self._advance(operation_id, request, checkpoint)
        except ClaimRejected:
            raise
        except Exception:
            logger.exception("Adding original articles failed; the digest uses the roundups")
            return False

    def add_to(self, resolved: ResolvedContentSet, request: PipelineRequest) -> ResolvedContentSet:
        """The articles for the digest, with the originals that are ready."""
        if not self.per_day:
            return resolved
        try:
            with self.session_factory() as db:
                originals = news_originals.digest_items(
                    db, resolved.content_ids, request.period_start, request.period_end
                )
        except Exception:
            logger.exception("Reading original articles failed; the digest uses the roundups")
            return resolved
        logger.info(f"The digest uses {len(originals)} original articles")
        items = (*resolved.items, *originals)
        return ResolvedContentSet(
            policy=resolved.policy,
            items=items,
            exclusions=resolved.exclusions,
            fingerprint=compute_selection_fingerprint(
                resolved.policy,
                [item.content_id for item in items],
                [item.summary_id for item in items],
            ),
        )

    async def _advance(
        self, operation_id: str | int, request: PipelineRequest, checkpoint: dict[str, Any]
    ) -> bool:
        period = request.period_start, request.period_end
        state = checkpoint.get("originals")
        if state is None:
            state = {"deadline": (self.now() + TIME).isoformat()}
            checkpoint["originals"] = state
            await self.operations.attach_result(operation_id, checkpoint)
        left = self._left(state)

        if "operation_ids" not in state:
            if left <= SUMMARIES:
                return False
            with self.session_factory() as db:
                async with asyncio.timeout((left - SUMMARIES).total_seconds()):
                    addresses = await news_originals.choose(
                        db, *period, self.per_day, LOOKUPS.total_seconds()
                    )
            state["operation_ids"] = [
                await self._fetch(operation_id, command)
                for address in addresses
                if (command := _command(address))
            ]
            await self.operations.attach_result(operation_id, checkpoint)
            left = self._left(state)

        if "summary_operation_id" not in state:
            fetches = await self.operations.get_many(state["operation_ids"])
            if left > SUMMARIES and any(not fetch.is_terminal for fetch in fetches):
                return True
            with self.session_factory() as db:
                content_ids = news_originals.take_in(db, *period)
            state["summary_operation_id"] = None
            if content_ids:
                summaries = await self.operations.submit_child(
                    operation_id,
                    OperationType.SUMMARIZATION_RUN,
                    SummarizationRequest(content_ids=content_ids).model_dump(mode="json"),
                    idempotency_key=f"pipeline:{operation_id}:originals:summarization",
                )
                state["summary_operation_id"] = int(summaries.operation_id)
            await self.operations.attach_result(operation_id, checkpoint)

        if state["summary_operation_id"] is None or left <= timedelta(0):
            return False
        summaries = await self.operations.get(state["summary_operation_id"])
        return not summaries.is_terminal

    def _left(self, state: dict[str, Any]) -> timedelta:
        return datetime.fromisoformat(state["deadline"]) - self.now()

    async def _fetch(self, operation_id: str | int, command: UrlIngestCommand) -> int:
        name = hashlib.sha256(str(command.url).encode()).hexdigest()
        fetch = await self.operations.submit_child(
            operation_id,
            OperationType.INGESTION_EXECUTE,
            command.model_dump(mode="json"),
            idempotency_key=f"pipeline:{operation_id}:original:{name}",
        )
        return int(fetch.operation_id)


def _command(address: str) -> UrlIngestCommand | None:
    try:
        return UrlIngestCommand.model_validate({"url": address})
    except ValidationError:
        logger.warning("Skipping an original article with an unusable address")
        return None
