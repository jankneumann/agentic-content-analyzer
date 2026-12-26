"""Falling back to another provider's model, through the real OpenAI SDK."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import openai
import pytest

from src.agents.claude.summarizer import LLMSummarizationAgent
from src.config.models import (
    MODEL_REGISTRY,
    PROVIDER_MODEL_CONFIGS,
    ModelConfig,
    Provider,
    ProviderConfig,
)
from src.models.content import Content, ContentSource
from src.services.llm_router import LLMRouter, ToolDefinition
from src.services.model_errors import NoAnswerError

CLAUDE = "claude-sonnet-5-6"
SOL = "gpt-6.2-sol"
GROK = "grok-4.7"
REASONING = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "enc"}


def _message(**part: Any) -> dict[str, Any]:
    return {
        "type": "message",
        "id": "msg_1",
        "role": "assistant",
        "status": "completed",
        "content": [part],
    }


def _text(text: str) -> dict[str, Any]:
    return _message(type="output_text", text=text, annotations=[])


REFUSAL = _message(type="refusal", refusal="I can't help with that.")


def _reply(*output: dict[str, Any], **fields: Any) -> dict[str, Any]:
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 0,
        "model": "test",
        "status": "completed",
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "output": list(output),
        "usage": {
            "input_tokens": 10,
            "output_tokens": 5,
            "total_tokens": 15,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens_details": {"reasoning_tokens": 0},
        },
        **fields,
    }


class _Providers:
    """Answers for OpenAI and xAI, while Claude always declines."""

    def __init__(self) -> None:
        self.replies: list[dict[str, Any] | int] = []
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.claude_error: Exception = NoAnswerError(f"{CLAUDE} declined the request")
        self.claude_calls = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((str(request.url), json.loads(request.content)))
        reply = self.replies.pop(0)
        if isinstance(reply, int):
            return httpx.Response(reply, json={"error": {"message": "nope", "code": "nope"}})
        return httpx.Response(200, json=reply)

    def decline(self, *_: Any, **__: Any) -> Any:
        self.claude_calls += 1
        raise self.claude_error


@pytest.fixture
def providers(monkeypatch: pytest.MonkeyPatch) -> _Providers:
    fake = _Providers()
    transport = httpx.MockTransport(fake.handle)
    real_sync, real_async = openai.OpenAI, openai.AsyncOpenAI
    monkeypatch.setattr(
        openai,
        "OpenAI",
        lambda **kw: real_sync(**kw, max_retries=0, http_client=httpx.Client(transport=transport)),
    )
    monkeypatch.setattr(
        openai,
        "AsyncOpenAI",
        lambda **kw: real_async(
            **kw, max_retries=0, http_client=httpx.AsyncClient(transport=transport)
        ),
    )
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "XAI_API_KEY"):
        monkeypatch.setenv(key, "test")
    monkeypatch.setattr("src.services.llm_router.create_message", fake.decline)
    return fake


@pytest.fixture
def router() -> LLMRouter:
    return LLMRouter(ModelConfig(providers=[ProviderConfig(Provider.ANTHROPIC, "test")]))


async def _generate(router: LLMRouter, mode: str, **options: Any) -> Any:
    request = {"model": CLAUDE, "system_prompt": "sys", "user_prompt": "hi", **options}
    if mode == "sync":
        return router.generate_sync(**request)
    if mode == "tools":

        async def execute(name: str, args: dict[str, Any]) -> str:
            return f"{name}:{args['q']}"

        tool = ToolDefinition("look", "Look up", {"type": "object", "properties": {}})
        return await router.generate_with_tools(**request, tools=[tool], tool_executor=execute)
    return await router.generate(**request)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["async", "sync", "tools"])
async def test_openai_answers_when_claude_declines(
    router: LLMRouter, providers: _Providers, mode: str
) -> None:
    providers.replies = [_reply(REASONING, _text("done"))]

    response = await _generate(router, mode, max_tokens=1000)

    assert (response.text, response.selected_model) == ("done", SOL)
    assert response.provider == Provider.OPENAI
    ((url, body),) = providers.requests
    assert url == "https://api.openai.com/v1/responses"
    assert body["model"] == SOL
    assert body["max_output_tokens"] > 1000
    assert body["store"] is False
    assert "temperature" not in body


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["async", "sync", "tools"])
@pytest.mark.parametrize(
    "openai_reply",
    [
        _reply(REFUSAL),
        _reply(status="incomplete", incomplete_details={"reason": "content_filter"}),
        _reply(REASONING, status="incomplete", incomplete_details={"reason": "max_output_tokens"}),
        429,
    ],
    ids=["refusal", "filtered", "cut-off", "out-of-credits"],
)
async def test_grok_is_the_last_resort(
    router: LLMRouter, providers: _Providers, openai_reply: Any, mode: str
) -> None:
    providers.replies = [openai_reply, _reply(_text("grok"))]

    response = await _generate(router, mode)

    assert (response.text, response.selected_model) == ("grok", GROK)
    assert response.provider == Provider.XAI
    assert providers.requests[1][0] == "https://api.grok.com/v1/responses"


@pytest.mark.asyncio
async def test_error_names_every_model_that_failed(
    router: LLMRouter, providers: _Providers
) -> None:
    providers.replies = [_reply(REFUSAL), 500]

    with pytest.raises(NoAnswerError) as failure:
        await _generate(router, "async")

    assert all(model in str(failure.value) for model in (CLAUDE, SOL, GROK))


@pytest.mark.asyncio
async def test_provider_without_a_key_is_skipped(
    router: LLMRouter, providers: _Providers, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY")
    providers.replies = [_reply(_text("grok"))]

    assert (await _generate(router, "async")).selected_model == GROK


@pytest.mark.asyncio
@pytest.mark.parametrize("options", [{"provider": Provider.ANTHROPIC}, {"allow_fallback": False}])
async def test_caller_can_insist_on_one_model(
    router: LLMRouter, providers: _Providers, options: dict[str, Any]
) -> None:
    with pytest.raises(NoAnswerError, match="declined"):
        await _generate(router, "async", **options)
    assert providers.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["async", "sync", "tools"])
async def test_our_own_errors_do_not_reach_another_model(
    router: LLMRouter, providers: _Providers, mode: str
) -> None:
    providers.claude_error = TypeError("bug")

    with pytest.raises(TypeError, match="bug"):
        await _generate(router, mode)
    assert providers.requests == []


@pytest.mark.asyncio
async def test_tool_results_go_back_with_the_reasoning(
    router: LLMRouter, providers: _Providers
) -> None:
    call = {
        "type": "function_call",
        "id": "fc_1",
        "call_id": "call_1",
        "name": "look",
        "arguments": '{"q": "x"}',
        "status": "completed",
    }
    providers.replies = [_reply(REASONING, call), _reply(_text("done"))]

    response = await _generate(router, "tools")

    assert (response.text, response.input_tokens, response.output_tokens) == ("done", 20, 10)
    _, reasoning, sent_call, result = providers.requests[1][1]["input"]
    assert reasoning["encrypted_content"] == "enc"
    assert sent_call["call_id"] == "call_1"
    assert result == {"type": "function_call_output", "call_id": "call_1", "output": "look:x"}


def test_summary_records_the_model_that_wrote_it(providers: _Providers) -> None:
    providers.replies = [_reply(_text('{"executive_summary": "short"}'))]
    config = ModelConfig(
        summarization="claude-haiku-5-5",
        providers=[ProviderConfig(Provider.ANTHROPIC, "test")],
    )
    content = Content(
        id=1,
        source_type=ContentSource.GMAIL,
        title="News",
        markdown_content="text",
        published_date=datetime(2026, 12, 17, tzinfo=UTC),
    )

    result = LLMSummarizationAgent(model_config=config).summarize_content(content)

    assert result.success, result.error
    assert result.data.model_used == "gpt-6-luna"
    assert result.metadata["cost_usd"] == pytest.approx((10 * 0.1 + 5 * 0.5) / 1e6)


def test_configured_fallbacks_are_usable() -> None:
    for model in MODEL_REGISTRY.values():
        for fallback in model.fallback_models:
            provider = LLMRouter.DEFAULT_PROVIDERS[MODEL_REGISTRY[fallback].family]
            assert (fallback, provider) in PROVIDER_MODEL_CONFIGS
            assert provider in LLMRouter._FALLBACK_KEYS
