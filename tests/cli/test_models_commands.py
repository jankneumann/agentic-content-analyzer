"""Tests for the model registry CLI commands."""

from __future__ import annotations

from typing import Any

import pytest
from typer.testing import CliRunner

from src.cli.app import app
from src.config.models import Provider
from src.services.decisions import Decisions
from src.services.llm_router import LLMRouter
from src.services.model_errors import NoAnswerError


def test_check_decisions_reports_every_model(monkeypatch: pytest.MonkeyPatch) -> None:
    async def decide(_: Any, model: str, text: str, questions: Any, **options: Any) -> Decisions:
        assert options == {"allow_fallback": False}
        if model == "clef-2":
            raise NoAnswerError("cloudflare gave no answer (HTTP 403: bad token)")
        answers = {"retrieval": 0.97, "chips": 0.01}
        return Decisions(answers, frozenset(), model, Provider.OPENAI, 80, 0, 0.0)

    monkeypatch.setattr(LLMRouter, "decide", decide)
    result = CliRunner().invoke(app, ["models", "check-decisions"])

    assert result.exit_code == 1
    assert "jev-1.16: retrieval 97%, chips 1% (80 tokens)" in result.output
    assert "clef-2: failed - cloudflare gave no answer (HTTP 403: bad token)" in result.output
