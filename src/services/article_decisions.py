"""Ask a decision model the same questions about many articles."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping

from src.config.models import ModelStep, get_model_config
from src.services.decisions import Decisions
from src.services.llm_router import LLMRouter
from src.utils.logging import get_logger

logger = get_logger(__name__)

_PARALLEL = 6


async def ask_about(
    step: ModelStep,
    texts: Mapping[int, str],
    questions: Mapping[str, str],
    router: LLMRouter | None = None,
) -> tuple[dict[int, Decisions], str | None]:
    """The complete answers by article ID, and one of the errors if there were any."""
    config = get_model_config()
    model = config.get_model_for_step(step)
    router = router or LLMRouter(config)
    slots = asyncio.Semaphore(_PARALLEL)

    async def ask(text: str) -> Decisions:
        async with slots:
            # Some provider clients block while they wait, which would stop the server.
            return await asyncio.to_thread(
                lambda: asyncio.run(router.decide(model, text, questions))
            )

    replies = await asyncio.gather(*map(ask, texts.values()), return_exceptions=True)

    answers: dict[int, Decisions] = {}
    error = None
    for content_id, reply in zip(texts, replies, strict=True):
        if isinstance(reply, Decisions) and not reply.unanswered:
            answers[content_id] = reply
            continue
        if isinstance(reply, BaseException) and not isinstance(reply, Exception):
            raise reply
        error = (
            "The model refused a question"
            if isinstance(reply, Decisions)
            else f"{type(reply).__name__}: {reply}"[:300]
        )
        logger.warning("No %s for article %s: %s", step.value, content_id, error)
    return answers, error
