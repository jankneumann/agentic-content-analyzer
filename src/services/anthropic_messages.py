"""Send Anthropic requests with the options each Claude generation accepts."""

from __future__ import annotations

from typing import Any

from src.config.models import MODEL_REGISTRY

# Thinking counts towards ``max_tokens``. Callers size that for the answer
# alone, so models that always think get this much on top of it.
THINKING_HEADROOM_TOKENS = 16_000


def always_thinks(model: str) -> bool:
    """Whether a model cannot turn thinking off, and so rejects ``temperature``."""
    info = MODEL_REGISTRY.get(model)
    return info is not None and info.always_thinks


def output_options(model: str, max_tokens: int) -> dict[str, Any]:
    """Return the output limit, plus the effort for models that always think."""
    if not always_thinks(model):
        return {"max_tokens": max_tokens}
    return {
        "max_tokens": max_tokens + THINKING_HEADROOM_TOKENS,
        # The pinned SDK predates the ``output_config`` argument.
        "extra_body": {"output_config": {"effort": "medium"}},
    }


def create_message(
    client: Any, model: str, /, *, max_tokens: int, temperature: float, **request: Any
) -> Any:
    """Send one request and return the complete message.

    Raises:
        RuntimeError: The model declined, or used the whole limit without
            answering. Returning the empty text would pass for a finished answer.
    """
    options = output_options(model, max_tokens)
    if not always_thinks(model):
        return client.messages.create(temperature=temperature, **options, **request)

    # Streamed because the SDK refuses large limits on a plain request, and a
    # long silent one would hit the proxy's read timeout.
    with client.messages.stream(**options, **request) as stream:
        response = stream.get_final_message()
    if response.stop_reason == "refusal":
        raise RuntimeError(f"{model} declined the request")
    if response.stop_reason == "max_tokens" and not any(
        block.type == "text" for block in response.content
    ):
        raise RuntimeError(f"{model} reached its output limit before answering")
    return response
