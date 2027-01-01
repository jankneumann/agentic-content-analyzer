"""Pairs of articles the reader judges, so that models that find links can be compared.

As in the theme questions, no model has answered any of them when the reader does.
"""

from __future__ import annotations

import random
from collections.abc import Collection, Sequence
from datetime import UTC, datetime
from typing import Any

import numpy as np
from sqlalchemy.orm import Session

from src.models.article_link import LinkKind, LinkQuestion
from src.models.article_type import ArticleType
from src.models.content import Content
from src.models.summary import Summary
from src.services.article_types import ArticleTypeService, latest_summaries, summarized_articles
from src.services.theme_candidates import embed_texts
from src.services.theme_list import ThemeConflictError, ThemeListError, ThemeNotFoundError

PAIRS = 60
# A daily run would compare a new article with the closest older ones only
NEAREST = 3
CLOSEST = 0.25  # This share of the pairs gets half of the questions: most links are there


class LinkQuestionService:
    """Draw, read and answer the questions. Methods flush but don't commit."""

    def __init__(self, db: Session) -> None:
        self.db = db

    async def prepare(self, after: datetime, before: datetime) -> int:
        """Draw pairs from the single articles of a period. Returns how many there are.

        Roundups are left out, because their items have different links.
        Unanswered questions from before are replaced.
        """
        if self.db.query(LinkQuestion.id).filter(LinkQuestion.answered_at.isnot(None)).first():
            raise ThemeConflictError("Some pairs are answered already, so they can't be redrawn")
        rows = summarized_articles(self.db, after, before)
        types = ArticleTypeService(self.db).types(content for _, content in rows)
        single = [(s, content) for s, content in rows if types[content.id] is ArticleType.SINGLE]
        if len(single) <= NEAREST:
            raise ThemeListError("There are too few single articles in this period")

        single.sort(key=lambda row: (published_at(row[1]), row[1].id))
        vectors = await embed_texts(
            [f"{content.title}\n{summary.executive_summary}" for summary, content in single]
        )
        ids = [content.id for _, content in single]
        drawn = _draw(nearest_older(ids, vectors))

        self.db.query(LinkQuestion).delete()
        self.db.add_all(drawn)
        self.db.flush()
        return len(drawn)

    def read(self) -> dict[str, Any]:
        """All pairs in the order they were drawn."""
        pairs = [
            {
                "id": question.id,
                "older": _shown(*older),
                "newer": _shown(*newer),
                "links": question.links,
                "answered": question.answered_at is not None,
            }
            for question, older, newer in self.pairs()
        ]
        return {
            "pairs": pairs,
            "total": len(pairs),
            "answered": sum(pair["answered"] for pair in pairs),
        }

    def pairs(
        self,
    ) -> list[tuple[LinkQuestion, tuple[Summary, Content], tuple[Summary, Content]]]:
        """Each question with its older and its newer article."""
        questions = self.db.query(LinkQuestion).order_by(LinkQuestion.id).all()
        ids = {i for question in questions for i in (question.older_id, question.newer_id)}
        articles = {
            content.id: (summary, content)
            for summary, content in latest_summaries(self.db).filter(Content.id.in_(ids))
        }
        return [
            (question, articles[question.older_id], articles[question.newer_id])
            for question in questions
            if question.older_id in articles and question.newer_id in articles
        ]

    def answer(self, question_id: int, links: Collection[LinkKind] | None) -> None:
        """Store the links the reader sees, none of them, or that the reader isn't sure."""
        question = self.db.get(LinkQuestion, question_id)
        if question is None:
            raise ThemeNotFoundError("This question doesn't exist any more; reload the page")
        question.links = None if links is None else [kind for kind in LinkKind if kind in links]
        question.answered_at = datetime.now(UTC)
        self.db.flush()


def nearest_older(ids: Sequence[int], vectors: Any) -> list[tuple[int, int, float]]:
    """Each article with its closest older ones, as (older, newer, similarity).

    ``ids`` and ``vectors`` are in the order of publication.
    """
    found = []
    for newer in range(1, len(ids)):
        similarity = vectors[:newer] @ vectors[newer]
        for older in np.argsort(-similarity, kind="stable")[:NEAREST]:
            found.append((ids[older], ids[newer], float(similarity[older])))
    return found


def _draw(candidates: list[tuple[int, int, float]]) -> list[LinkQuestion]:
    draw = random.Random(0)  # noqa: S311 - drawing a sample, not a secret
    candidates = sorted(candidates, key=lambda pair: -pair[2])
    cut = max(round(CLOSEST * len(candidates)), min(PAIRS // 2, len(candidates)))
    drawn = []
    for group in (candidates[:cut], candidates[cut:]):
        sample = draw.sample(group, min(PAIRS // 2, len(group)))
        drawn += [
            LinkQuestion(
                older_id=older,
                newer_id=newer,
                similarity=similarity,
                stands_for=round(len(group) / len(sample)),
            )
            for older, newer, similarity in sample
        ]
    draw.shuffle(drawn)  # The order must not give away which ones are close
    return drawn


def published_at(content: Content) -> datetime:
    published: datetime = content.published_date or content.ingested_at
    return published


def _shown(summary: Summary, content: Content) -> dict[str, Any]:
    return {
        "content_id": content.id,
        "title": content.title,
        "publication": content.publication,
        "published_on": published_at(content).date(),
        "executive_summary": summary.executive_summary,
        "structure": summary.structure,
        "points": summary.points or [],
    }
