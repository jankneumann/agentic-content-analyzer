"""The questions a model answers to match one article to themes."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from src.models.summary import Summary
from src.services.decisions import MAX_QUESTIONS
from src.services.theme_candidates import free_text_themes
from src.utils.summary_markdown import point_lines


@dataclass(frozen=True)
class Theme:
    id: int
    name: str
    definition: str | None

    @property
    def described(self) -> str:
        return f'"{self.name}" ({self.definition})' if self.definition else f'"{self.name}"'


def article_text(title: str, summary: Summary) -> str:
    """What the model reads of an article."""
    return json.dumps(
        {
            "title": title,
            "summary": summary.executive_summary,
            "points": point_lines(summary.points),
            "insights": summary.strategic_insights or [],
            "themes_named_in_summary": free_text_themes(summary),
        },
        ensure_ascii=False,
    )


def fit_question(theme: Theme) -> str:
    return (
        f"Is a substantial part of this article about the theme {theme.described}? "
        "A passing mention is not enough."
    )


def same_question(name: str, theme: Theme) -> str:
    return (
        f'As used in this article, does "{name}" mean the same subject as the theme '
        f"{theme.described}? A related, broader or narrower subject is not the same."
    )


def batches(questions: Mapping[str, str]) -> Iterator[dict[str, str]]:
    """Split questions into requests that every provider accepts."""
    items = list(questions.items())
    for start in range(0, len(items), MAX_QUESTIONS):
        yield dict(items[start : start + MAX_QUESTIONS])
