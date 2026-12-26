"""Requests as they reach the Anthropic API, through the real SDK and tracing."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import anthropic
import pytest
from opentelemetry.instrumentation.anthropic import AnthropicInstrumentor

from src.config.models import (
    DEFAULT_MODELS,
    PROVIDER_MODEL_CONFIGS,
    ModelConfig,
    Provider,
    ProviderConfig,
)
from src.services.anthropic_messages import THINKING_HEADROOM_TOKENS
from src.services.llm_router import LLMRouter, ToolDefinition

THINKING = {"type": "thinking", "thinking": "", "signature": "sig"}
FALLBACK = {
    "type": "fallback",
    "from": {"model": "claude-sonnet-5-6"},
    "to": {"model": "claude-sonnet-5"},
    "trigger": {"type": "refusal", "category": "cyber"},
}


class _FakeAnthropic:
    """Rejects what Claude Sonnet 5.6 rejects and streams queued replies."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.headers: list[dict[str, str]] = []
        self.refusal_category: str | None = None
        self.replies: list[tuple[str, list[dict[str, Any]]]] = []

    def reply(self, stop_reason: str, *content: dict[str, Any]) -> None:
        self.replies.append((stop_reason, list(content)))

    def respond(self, body: dict[str, Any]) -> tuple[int, str, bytes]:
        self.requests.append(body)
        if body["model"] == "claude-sonnet-5-6" and "temperature" in body:
            error = {"type": "invalid_request_error", "message": "temperature"}
            return 400, "application/json", json.dumps({"error": error}).encode()
        stop_reason, content = self.replies.pop(0)
        message = {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": body["model"],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 5},
        }
        if not body.get("stream"):
            return 200, "application/json", json.dumps({**message, "content": content}).encode()
        events: list[dict[str, Any]] = [
            {"type": "message_start", "message": {**message, "content": [], "stop_reason": None}}
        ]
        for index, block in enumerate(content):
            start, deltas = dict(block), []
            if block["type"] == "text":
                start["text"] = ""
                deltas = [{"type": "text_delta", "text": block["text"]}]
            elif block["type"] == "tool_use":
                start["input"] = {}
                deltas = [{"type": "input_json_delta", "partial_json": json.dumps(block["input"])}]
            events.append({"type": "content_block_start", "index": index, "content_block": start})
            events += [
                {"type": "content_block_delta", "index": index, "delta": delta} for delta in deltas
            ]
            events.append({"type": "content_block_stop", "index": index})
        events.append(
            {
                "type": "message_delta",
                "delta": {
                    "stop_reason": stop_reason,
                    "stop_sequence": None,
                    "stop_details": {"type": "refusal", "category": self.refusal_category}
                    if stop_reason == "refusal"
                    else None,
                },
                "usage": {"output_tokens": 5},
            }
        )
        events.append({"type": "message_stop"})
        stream = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
        return 200, "text/event-stream", stream.encode()


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> Iterator[_FakeAnthropic]:
    fake = _FakeAnthropic()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            fake.headers.append({k.lower(): v for k, v in self.headers.items()})
            status, content_type, payload = fake.respond(body)
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = anthropic.Anthropic(
        api_key="test", base_url=f"http://127.0.0.1:{server.server_port}", max_retries=0
    )
    monkeypatch.setattr(LLMRouter, "_get_anthropic_client", lambda *_: client)
    instrumentor = AnthropicInstrumentor()
    already_instrumented = instrumentor.is_instrumented_by_opentelemetry
    if not already_instrumented:
        instrumentor.instrument()
    yield fake
    if not already_instrumented:
        instrumentor.uninstrument()
    server.shutdown()
    server.server_close()


@pytest.fixture
def router() -> LLMRouter:
    return LLMRouter(
        ModelConfig(providers=[ProviderConfig(provider=Provider.ANTHROPIC, api_key="test")])
    )


async def _generate(router: LLMRouter, model: str) -> Any:
    return await router.generate(
        model=model, system_prompt="s", user_prompt="u", max_tokens=12000, temperature=0.4
    )


@pytest.mark.asyncio
async def test_sonnet_5_6_gets_no_temperature_and_room_to_think(
    api: _FakeAnthropic, router: LLMRouter
) -> None:
    api.reply("end_turn", THINKING, {"type": "text", "text": "the digest"})

    response = await _generate(router, "claude-sonnet-5-6")

    assert response.text == "the digest"
    assert (response.input_tokens, response.output_tokens) == (10, 5)
    (request,) = api.requests
    assert request["max_tokens"] == 12000 + THINKING_HEADROOM_TOKENS
    assert request["output_config"] == {"effort": "medium"}
    assert request["stream"] is True
    assert request["fallbacks"] == "default"
    assert api.headers[0]["anthropic-beta"] == "server-side-fallback-2026-07-01"


def test_the_synchronous_path_works_with_sonnet_5_6(api: _FakeAnthropic, router: LLMRouter) -> None:
    api.reply("end_turn", THINKING, {"type": "text", "text": "ok"})

    response = router.generate_sync(
        model="claude-sonnet-5-6", system_prompt="s", user_prompt="u", max_tokens=100
    )

    assert response.text == "ok"


@pytest.mark.asyncio
async def test_haiku_4_5_requests_are_unchanged(api: _FakeAnthropic, router: LLMRouter) -> None:
    api.reply("end_turn", {"type": "text", "text": "ok"})

    await _generate(router, "claude-haiku-4-5")

    (request,) = api.requests
    assert request["temperature"] == 0.4
    assert request["max_tokens"] == 12000
    assert "output_config" not in request
    assert "stream" not in request
    assert "fallbacks" not in request
    assert "anthropic-beta" not in api.headers[0]


@pytest.mark.asyncio
async def test_a_refusal_or_an_answer_lost_to_thinking_is_an_error(
    api: _FakeAnthropic, router: LLMRouter
) -> None:
    api.refusal_category = "general_harms"
    api.reply("refusal", {"type": "text", "text": "half an ans"})
    with pytest.raises(Exception, match=r"declined the request \(category: general_harms\)"):
        await _generate(router, "claude-sonnet-5-6")

    api.reply("max_tokens", THINKING)
    with pytest.raises(Exception, match="output limit"):
        await _generate(router, "claude-sonnet-5-6")


@pytest.mark.asyncio
async def test_tool_loop_returns_thinking_blocks_unchanged(
    api: _FakeAnthropic, router: LLMRouter
) -> None:
    call = {"type": "tool_use", "id": "toolu_1", "name": "look_up", "input": {"q": "x"}}
    api.reply("tool_use", THINKING, call)
    api.reply("end_turn", THINKING, {"type": "text", "text": "found"})

    async def execute(name: str, arguments: dict[str, Any]) -> str:
        return f"{name}:{arguments['q']}"

    response = await router.generate_with_tools(
        model="claude-sonnet-5-6",
        system_prompt="s",
        user_prompt="u",
        tools=[ToolDefinition(name="look_up", description="d", parameters={"type": "object"})],
        tool_executor=execute,
    )

    assert response.text == "found"
    assistant, results = api.requests[1]["messages"][1:]
    assert assistant["content"][0] == THINKING
    assert assistant["content"][1]["input"] == {"q": "x"}
    assert results["content"][0]["content"] == "look_up:x"


@pytest.mark.asyncio
async def test_a_declined_request_is_finished_by_the_fallback_model(
    api: _FakeAnthropic, router: LLMRouter, caplog: pytest.LogCaptureFixture
) -> None:
    before, after = {"type": "text", "text": '{"a": '}, {"type": "text", "text": "1}"}
    api.reply("end_turn", THINKING, before, FALLBACK, after)

    response = await _generate(router, "claude-sonnet-5-6")

    assert response.text == '{"a": 1}'
    assert "(category: cyber); claude-sonnet-5 answered instead" in caplog.text


@pytest.mark.asyncio
async def test_tool_loop_replays_only_what_the_api_accepts_after_a_fallback(
    api: _FakeAnthropic, router: LLMRouter
) -> None:
    def call(call_id: str) -> dict[str, Any]:
        return {"type": "tool_use", "id": call_id, "name": "look_up", "input": {}}

    before = {"type": "text", "text": "I will look"}
    api.reply("tool_use", THINKING, before, call("declined"), FALLBACK, THINKING, call("accepted"))
    api.reply("end_turn", {"type": "text", "text": "found"})

    async def execute(name: str, arguments: dict[str, Any]) -> str:
        return "result"

    response = await router.generate_with_tools(
        model="claude-sonnet-5-6",
        system_prompt="s",
        user_prompt="u",
        tools=[ToolDefinition(name="look_up", description="d", parameters={"type": "object"})],
        tool_executor=execute,
    )

    assert response.text == "found"
    assistant, results = api.requests[1]["messages"][1:]
    assert [block["type"] for block in assistant["content"]] == [
        "text",
        "fallback",
        "thinking",
        "tool_use",
    ]
    assert assistant["content"][1] == FALLBACK
    assert [block["tool_use_id"] for block in results["content"]] == ["accepted"]


def test_no_step_defaults_to_a_retired_model() -> None:
    """Anthropic retired it on 2026-11-30; every request returns 404."""
    assert "claude-sonnet-4-5" not in DEFAULT_MODELS.values()
    for model in DEFAULT_MODELS.values():
        assert any(model == configured for configured, _ in PROVIDER_MODEL_CONFIGS)
