"""Recognizing a rejected API key in the router and recording one alert per day."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, get_args

import anthropic
import httpx
import openai
import pytest
from google.genai import errors as google_errors

from src.config.models import ModelConfig, Provider, ProviderConfig
from src.contracts.workflow_alert_models import WorkflowAlertDiagnosticCode
from src.services import provider_key_alert
from src.services.alert_sinks import _KEY_OWNERS
from src.services.llm_router import LLMResponse, LLMRouter, ToolDefinition
from src.services.model_errors import NoAnswerError, key_was_rejected

CLAUDE = "claude-sonnet-5-6"


def _status_error(package: Any, status: int, message: str = "no") -> Exception:
    response = httpx.Response(status, request=httpx.Request("POST", "https://example.com"))
    return package.APIStatusError(message, response=response, body=None)


def _google_error(status: int, message: str, reason: str = "") -> Exception:
    body = {"error": {"code": status, "message": message, "details": [{"reason": reason}]}}
    return google_errors.ClientError(status, body)


@pytest.mark.parametrize(
    "error",
    [
        _status_error(anthropic, 401, "invalid x-api-key"),
        _status_error(openai, 401, "Incorrect API key provided"),
        _status_error(openai, 400, "Incorrect API key provided: xa***"),
        _google_error(400, "API key not valid. Please pass a valid API key."),
        _google_error(400, "API key expired. Please renew the API key.", "API_KEY_INVALID"),
        _google_error(403, "Your API key was reported as leaked."),
        NoAnswerError("typesafe gave no answer", 401),
    ],
)
def test_recognizes_a_rejected_key(error: Exception) -> None:
    assert key_was_rejected(error)


@pytest.mark.parametrize(
    "error",
    [
        _status_error(anthropic, 400, "Your credit balance is too low"),
        _status_error(anthropic, 403, "Your account may not use this model"),
        _status_error(openai, 429),
        _status_error(anthropic, 529),
        _google_error(400, "The input is too long"),
        NoAnswerError("declined"),
        RuntimeError("401 invalid x-api-key"),
    ],
)
def test_other_failures_are_not_a_rejected_key(error: Exception) -> None:
    assert not key_was_rejected(error)


@pytest.fixture
def recorded(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    keys: list[str] = []
    monkeypatch.setattr(provider_key_alert, "_recorded", set())
    monkeypatch.setattr(provider_key_alert, "_record", lambda key, moment: keys.append(key))
    return keys


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["async", "sync", "tools"])
async def test_the_router_records_one_alert_while_another_model_answers(
    recorded: list[str], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    def refuse(*_: Any, **__: Any) -> Any:
        raise _status_error(anthropic, 401, "invalid x-api-key")

    async def answer_async(*_: Any, **__: Any) -> LLMResponse:
        return LLMResponse(text="done")

    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.setenv(name, "test")
    monkeypatch.setattr("src.services.llm_router.create_message", refuse)
    monkeypatch.setattr(
        LLMRouter, "_generate_responses_sync", lambda *_, **__: LLMResponse(text="done")
    )
    monkeypatch.setattr(LLMRouter, "_generate_responses", answer_async)
    monkeypatch.setattr(LLMRouter, "_generate_responses_with_tools", answer_async)
    router = LLMRouter(ModelConfig(providers=[ProviderConfig(Provider.ANTHROPIC, "test")]))
    request = {"model": CLAUDE, "system_prompt": "sys", "user_prompt": "hi"}

    for _ in range(2):
        if mode == "sync":
            response = router.generate_sync(**request)
        elif mode == "tools":
            tool = ToolDefinition("look", "Look up", {"type": "object", "properties": {}})
            response = await router.generate_with_tools(
                **request, tools=[tool], tool_executor=answer_async
            )
        else:
            response = await router.generate(**request)
        assert response.text == "done"

    (key,) = recorded
    assert key.startswith("system_check:provider_key:anthropic:")


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["video", "grounding"])
async def test_gemini_only_calls_record_an_alert_and_still_fail(
    recorded: list[str], monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    async def refuse(*_: Any, **__: Any) -> Any:
        raise _google_error(400, "API key expired. Please renew the API key.")

    monkeypatch.setattr(LLMRouter, f"_generate_gemini_with_{kind}", refuse)
    router = LLMRouter(ModelConfig(providers=[ProviderConfig(Provider.GOOGLE_AI, "test")]))
    options = {"video_url": "https://youtu.be/x"} if kind == "video" else {}

    with pytest.raises(google_errors.ClientError):
        await getattr(router, f"generate_with_{kind}")(
            model="gemini-2.5-flash", system_prompt="sys", user_prompt="hi", **options
        )

    (key,) = recorded
    assert key.startswith("system_check:provider_key:google_ai:")


def test_a_database_failure_is_not_raised_and_is_tried_again(
    recorded: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    error = _status_error(anthropic, 401)
    record = provider_key_alert._record

    def fail(*_: Any) -> None:
        raise OSError("database is down")

    monkeypatch.setattr(provider_key_alert, "_record", fail)
    provider_key_alert.alert_if_key_rejected_sync(Provider.ANTHROPIC, error)
    monkeypatch.setattr(provider_key_alert, "_record", record)
    provider_key_alert.alert_if_key_rejected_sync(Provider.ANTHROPIC, error)

    assert len(recorded) == 1


def test_event_key_changes_once_a_day() -> None:
    keys = [
        provider_key_alert.event_key_for(Provider.XAI, moment)
        for moment in (
            datetime(2026, 12, 29, 0, 0, tzinfo=UTC),
            datetime(2026, 12, 29, 23, 59, tzinfo=UTC),
            datetime(2026, 12, 30, 0, 0, tzinfo=UTC),
        )
    ]
    assert keys[0] == keys[1] != keys[2]
    assert provider_key_alert.provider_from_event_key(keys[0]) == "xai"
    assert provider_key_alert.provider_from_event_key("system_check:backup_freshness:1") is None


def test_every_alerted_provider_has_a_code_and_a_name() -> None:
    def literals(annotation: Any) -> set[Any]:
        args = get_args(annotation)
        return set().union(*map(literals, args)) if args else {annotation}

    codes = {f"{provider.value}_key_rejected" for provider in provider_key_alert.ALERTED_PROVIDERS}
    admitted = literals(WorkflowAlertDiagnosticCode)
    assert codes == {code for code in admitted if code.endswith("_key_rejected")}
    assert codes == set(_KEY_OWNERS)
