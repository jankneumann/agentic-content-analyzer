"""Send Anthropic requests with the options each Claude generation accepts."""

from __future__ import annotations

from typing import Any

from anthropic import BaseModel

from src.config.models import MODEL_REGISTRY
from src.services.model_errors import NoAnswerError
from src.utils.logging import get_logger

logger = get_logger(__name__)

# Thinking counts towards ``max_tokens``. Callers size that for the answer
# alone, so models that always think get this much on top of it.
THINKING_HEADROOM_TOKENS = 16_000

_FALLBACK_BETA = "server-side-fallback-2026-07-01"
# What a declined model leaves behind that must not be sent back to the API.
_DROPPED_BEFORE_FALLBACK = frozenset(
    {"thinking", "redacted_thinking", "connector_text", "tool_use", "server_tool_use"}
)


def always_thinks(model: str) -> bool:
    """Whether a model cannot turn thinking off, and so rejects ``temperature``."""
    info = MODEL_REGISTRY.get(model)
    return info is not None and info.always_thinks


def output_options(model: str, max_tokens: int) -> dict[str, Any]:
    """Return the output limit, plus the options this model's generation needs."""
    if not always_thinks(model):
        return {"max_tokens": max_tokens}
    # The pinned SDK predates both of these arguments.
    extra_body: dict[str, Any] = {"output_config": {"effort": "medium"}}
    options: dict[str, Any] = {
        "max_tokens": max_tokens + THINKING_HEADROOM_TOKENS,
        "extra_body": extra_body,
    }
    if MODEL_REGISTRY[model].refusal_fallback:
        extra_body["fallbacks"] = "default"
        options["extra_headers"] = {"anthropic-beta": _FALLBACK_BETA}
    return options


def answer_text(response: Any) -> str:
    """Return the whole answer.

    A model that takes over from one that declined continues its text in a new
    block, so the first block alone can be half an answer.
    """
    return "".join(block.text for block in response.content if hasattr(block, "text"))


def _settle_fallback(model: str, response: Any) -> None:
    """Log a takeover and drop the blocks that cannot be replayed after one."""
    last = max((i for i, b in enumerate(response.content) if b.type == "fallback"), default=None)
    if last is None:
        return
    switch = response.content[last].model_dump()
    logger.warning(
        "%s declined the request (category: %s); %s answered instead",
        model,
        (switch.get("trigger") or {}).get("category"),
        (switch.get("to") or {}).get("model"),
    )
    response.content = [
        # The pinned SDK takes this block for a text block and adds empty fields.
        BaseModel.construct(type="fallback", **(block.model_extra or {}))
        if block.type == "fallback"
        else block
        for index, block in enumerate(response.content)
        if index > last or block.type not in _DROPPED_BEFORE_FALLBACK
    ]


def create_message(
    client: Any, model: str, /, *, max_tokens: int, temperature: float, **request: Any
) -> Any:
    """Send one request and return the complete message.

    Raises:
        NoAnswerError: Every model declined, or the model used the whole limit without
            answering. Returning the empty text would pass for a finished answer.
    """
    options = output_options(model, max_tokens)
    if not always_thinks(model):
        return client.messages.create(temperature=temperature, **options, **request)

    # Streamed because the SDK refuses large limits on a plain request, and a
    # long silent one would hit the proxy's read timeout.
    stop_details: Any = None
    with client.messages.stream(**options, **request) as stream:
        for event in stream:
            if event.type == "message_delta":
                # The pinned SDK leaves this field out of the final message.
                stop_details = getattr(event.delta, "stop_details", None)
        response = stream.get_final_message()
    if response.stop_reason == "refusal":
        category = (stop_details or {}).get("category")
        raise NoAnswerError(f"{model} declined the request (category: {category})")
    _settle_fallback(model, response)
    if response.stop_reason == "max_tokens" and not any(
        block.type == "text" for block in response.content
    ):
        raise NoAnswerError(f"{model} reached its output limit before answering")
    return response
