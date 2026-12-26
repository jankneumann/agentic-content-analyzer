"""Send Responses API requests to OpenAI and xAI models that always reason.

These models accept function tools only through this API.
"""

from __future__ import annotations

from typing import Any

from src.config.models import MODEL_REGISTRY
from src.services.anthropic_messages import THINKING_HEADROOM_TOKENS
from src.services.model_errors import NoAnswerError

XAI_BASE_URL = "https://api.grok.com/v1"


def uses_responses_api(model: str) -> bool:
    """Whether a model is reached through the Responses API."""
    info = MODEL_REGISTRY.get(model)
    return info is not None and info.always_thinks


def request_options(max_tokens: int) -> dict[str, Any]:
    """Return the options every request needs. ``temperature`` is left out on purpose."""
    return {
        # Reasoning counts towards the limit, which callers size for the answer alone.
        "max_output_tokens": max_tokens + THINKING_HEADROOM_TOKENS,
        "reasoning": {"effort": "medium"},
        # Keep nothing at the provider, so reasoning has to travel with the conversation.
        "store": False,
        "include": ["reasoning.encrypted_content"],
    }


def check_answered(model: str, response: Any) -> None:
    """Raise unless the response holds text or tool calls.

    Raises:
        NoAnswerError: The model declined, failed, or stopped before answering.
    """
    reason = response.incomplete_details.reason if response.incomplete_details else None
    refused = any(
        part.type == "refusal"
        for item in response.output
        if item.type == "message"
        for part in item.content
    )
    if refused or reason == "content_filter":
        raise NoAnswerError(f"{model} declined the request")
    if response.status == "failed":
        detail = response.error.message if response.error else "no reason given"
        raise NoAnswerError(f"{model} failed: {detail}")
    if not response.output_text and not any(i.type == "function_call" for i in response.output):
        raise NoAnswerError(f"{model} stopped before answering (reason: {reason})")
