"""Failures that say another model may still be able to answer."""

from __future__ import annotations

import anthropic
import httpx
import openai


class NoAnswerError(RuntimeError):
    """The model declined the request or stopped without giving an answer."""


def another_model_may_answer(error: Exception) -> bool:
    """Whether a failure came from the model or its provider.

    Errors in our own code would only repeat, at another provider's cost.
    """
    return isinstance(
        error, NoAnswerError | anthropic.APIError | openai.APIError | httpx.TransportError
    )
