"""Yes/no questions through the router, against each provider's documented format."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from src.config.models import (
    MODEL_REGISTRY,
    ModelConfig,
    ModelStep,
    Provider,
    ProviderConfig,
    model_fits_step,
)
from src.services import decisions
from src.services.llm_router import LLMResponse, LLMRouter
from src.services.model_errors import NoAnswerError

QUESTIONS = {"rag": "Is it about retrieval?", "chips": "Is it about chips?"}
KEYS = (
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "TYPESAFE_API_KEY",
    "CLOUDFLARE_API_TOKEN",
    "ANTHROPIC_API_KEY",
)


def _nouls(**usage: int) -> dict[str, Any]:
    return {
        "answers": {
            "rag": {"type": "noul", "noul": 0.9},
            "chips": {"type": "noul", "noul": 0.02},
        },
        "usage": usage,
    }


OPENAI_REPLY = {
    "model": "gpt-6-luna",
    "answers": [
        {"type": "predicate", "name": "rag", "probability": 0.9},
        {"type": "predicate", "name": "chips", "probability": 0.02},
    ],
    "usage": {"input_tokens": 1_000_000, "output_tokens": 7, "total_tokens": 1_000_007},
}
CLEF_REPLY = {"model": "clef-2", **_nouls(input_tokens=1_000_000, output_tokens=7)}


class _Api:
    def __init__(self) -> None:
        self.replies: list[Any] = []
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        status, body = reply if isinstance(reply, tuple) else (200, reply)
        return httpx.Response(status, json=body)

    def body(self) -> dict[str, Any]:
        return json.loads(self.requests[-1].content)


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> _Api:
    fake = _Api()
    real = httpx.AsyncClient
    monkeypatch.setattr(
        decisions.httpx,
        "AsyncClient",
        lambda **kw: real(**kw, transport=httpx.MockTransport(fake.handle)),
    )

    async def no_wait(_: float) -> None:
        return None

    monkeypatch.setattr(decisions.asyncio, "sleep", no_wait)
    for key in KEYS:
        monkeypatch.setenv(key, f"{key}-value")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acc123")
    return fake


@pytest.fixture
def router() -> LLMRouter:
    providers = ("OPENAI", "GOOGLE_AI", "TYPESAFE", "CLOUDFLARE", "ANTHROPIC")
    return LLMRouter(
        ModelConfig(providers=[ProviderConfig(Provider[name], "test") for name in providers])
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("model", "reply", "url", "auth", "cost"),
    [
        (
            "gpt-6-luna",
            OPENAI_REPLY,
            "https://api.openai.com/v1/decisions",
            ("authorization", "Bearer OPENAI_API_KEY-value"),
            0.10,
        ),
        (
            "gemini-decision-1",
            _nouls(total_input_tokens=1_000_000, total_output_tokens=7),
            "https://generativelanguage.googleapis.com/v1beta/decisions",
            ("x-goog-api-key", "GEMINI_API_KEY-value"),
            0.10,
        ),
        (
            "jev-1.16",
            _nouls(input_tokens=1_000_000, output_tokens=7),
            "https://api.typesafe.ai/v1/systemone",
            ("authorization", "Bearer TYPESAFE_API_KEY-value"),
            0.042,
        ),
        (
            "clef-2",
            {"success": True, "errors": [], "result": CLEF_REPLY},
            "https://api.cloudflare.com/client/v4/accounts/acc123/ai/run/@cf/cloudflare/clef-2",
            ("authorization", "Bearer CLOUDFLARE_API_TOKEN-value"),
            0.24,
        ),
    ],
)
async def test_each_provider(
    api: _Api, router: LLMRouter, model: str, reply: Any, url: str, auth: Any, cost: float
) -> None:
    api.replies = [reply]

    result = await router.decide(model, "An article", QUESTIONS)

    assert result.probabilities == {"rag": 0.9, "chips": 0.02}
    assert (result.unanswered, result.model, result.output_tokens) == (frozenset(), model, 7)
    assert result.cost == pytest.approx(cost)  # Output is free
    request = api.requests[0]
    assert str(request.url) == url
    assert request.headers[auth[0]] == auth[1]
    sent = api.body()
    assert sent.get("input", sent.get("state")) == "An article"
    if model == "gpt-6-luna":
        assert sent["questions"][0] == {
            "type": "predicate",
            "name": "rag",
            "instructions": "Is it about retrieval?",
        }
    else:
        assert sent["questions"]["rag"] == {
            "type": "noul",
            "instructions": "Is it about retrieval?",
        }


@pytest.mark.asyncio
async def test_clef_reply_without_envelope(api: _Api, router: LLMRouter) -> None:
    api.replies = [CLEF_REPLY]
    assert (await router.decide("clef-2", "x", QUESTIONS)).probabilities["rag"] == 0.9


@pytest.mark.asyncio
async def test_a_refused_question_is_unanswered_and_not_no(api: _Api, router: LLMRouter) -> None:
    api.replies = [
        {
            **OPENAI_REPLY,
            "answers": [OPENAI_REPLY["answers"][0], {"type": "refusal", "name": "chips"}],
        }
    ]
    result = await router.decide("gpt-6-luna", "x", QUESTIONS)
    assert result.probabilities == {"rag": 0.9}
    assert result.unanswered == {"chips"}


@pytest.mark.asyncio
async def test_text_clef_would_shorten_is_not_sent(api: _Api, router: LLMRouter) -> None:
    with pytest.raises(NoAnswerError, match="too long"):
        await router.decide("clef-2", "ä" * 33_000, QUESTIONS, allow_fallback=False)
    assert api.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize("busy", [(429, {}), (503, {}), httpx.ConnectError("down")])
async def test_busy_provider_is_asked_again(api: _Api, router: LLMRouter, busy: Any) -> None:
    api.replies = [busy, CLEF_REPLY]
    await router.decide("clef-2", "x", QUESTIONS, allow_fallback=False)
    assert len(api.requests) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("model", "reply", "message"),
    [
        (
            "gemini-decision-1",
            (400, {"error": {"code": "safety", "message": "blocked"}}),
            "blocked",
        ),
        ("jev-1.16", (400, {"detail": "max_tokens_exceeded"}), "max_tokens_exceeded"),
        ("jev-1.16", (422, {"detail": [{"loc": [], "msg": "m", "type": "t"}]}), "HTTP 422"),
        ("clef-2", (403, {"success": False, "errors": [{"message": "bad token"}]}), "bad token"),
        ("clef-2", {"success": True, "result": {"answers": {}}}, "none of the questions"),
        ("clef-2", ["odd"], "no JSON object"),
    ],
)
async def test_failure_is_reported_once_and_without_secrets(
    api: _Api, router: LLMRouter, model: str, reply: Any, message: str
) -> None:
    api.replies = [reply]
    with pytest.raises(NoAnswerError, match=message) as error:
        await router.decide(model, "x", QUESTIONS, allow_fallback=False)
    assert len(api.requests) == 1
    assert "-value" not in str(error.value) and "acc123" not in str(error.value)


@pytest.mark.asyncio
async def test_text_model_takes_over(
    api: _Api, router: LLMRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.replies = [(400, {"detail": "no"})]
    prompts = []

    async def write(model: str, provider: Provider, system: str, user: str, *_: Any) -> LLMResponse:
        prompts.append(json.loads(user))
        return LLMResponse('```json\n{"rag": 85, "chips": "?", "x": 1}\n```', 1_000_000, 1_000_000)

    monkeypatch.setattr(router, "_generate_for_provider", write)
    result = await router.decide("jev-1.16", 'Say "yes"}', QUESTIONS)

    assert prompts == [{"text": 'Say "yes"}', "questions": QUESTIONS}]
    assert result.probabilities == {"rag": 0.85}
    assert result.unanswered == {"chips"}
    assert (result.model, result.provider) == ("claude-haiku-5-5", Provider.ANTHROPIC)
    assert result.cost == pytest.approx(0.60)  # Text models do charge for output


@pytest.mark.parametrize("reply", ["", "I can't", "{broken}", '{"rag": 850}', '{"rag": true}'])
def test_unusable_text_replies(reply: str) -> None:
    with pytest.raises(NoAnswerError):
        decisions.parse_text_answer(reply, QUESTIONS)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "questions", [{}, {"a b": "Q?"}, {"a": " "}, {f"q{n}": "Q?" for n in range(65)}]
)
async def test_questions_no_provider_accepts(
    api: _Api, router: LLMRouter, questions: dict[str, str]
) -> None:
    with pytest.raises(ValueError):
        await router.decide("clef-2", "x", questions)


def test_decision_only_models_fit_yes_no_steps() -> None:
    fits = {step for step in ModelStep if model_fits_step(MODEL_REGISTRY["jev-1.16"], step)}
    assert fits == {ModelStep.THEME_MATCHING, ModelStep.ARTICLE_TYPE, ModelStep.RELEVANCE}
    assert model_fits_step(MODEL_REGISTRY["gpt-6-luna"], ModelStep.SUMMARIZATION)
