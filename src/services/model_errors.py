"""Failures that say another model may still be able to answer."""

from __future__ import annotations

import re

import anthropic
import httpx
import openai
from google.genai import errors as google_errors

# Google and xAI answer a bad key with 400 or 403 instead of 401
_REJECTED_KEY = re.compile(
    r"API_KEY_INVALID|API key (not valid|expired|was reported as leaked)|incorrect API key",
    re.IGNORECASE,
)


class NoAnswerError(RuntimeError):
    """The model declined the request or stopped without giving an answer."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def another_model_may_answer(error: Exception) -> bool:
    """Whether a failure came from the model or its provider.

    Errors in our own code would only repeat, at another provider's cost.
    """
    return isinstance(
        error, NoAnswerError | anthropic.APIError | openai.APIError | httpx.TransportError
    )


def key_was_rejected(error: Exception) -> bool:
    """Whether the provider refused the API key, so every request fails until it's replaced."""
    if isinstance(error, google_errors.APIError):
        status = error.code
    elif isinstance(error, NoAnswerError | anthropic.APIStatusError | openai.APIStatusError):
        status = error.status_code
    else:
        return False
    return status == 401 or (status in (400, 403) and bool(_REJECTED_KEY.search(str(error))))
