"""Questions the reader answers so that matching models can be compared.

Two kinds: does a theme fit an article, and which theme means the same as a
free-text name. No model has answered any of them when the reader does.
"""

from __future__ import annotations

import random
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from src.models.article_type import ArticleType
from src.models.content import Content
from src.models.summary import Summary
from src.models.theme_label import ThemeQuestion
from src.models.topic import HIDDEN_TOPIC_STATUSES, Topic, theme_name_key
from src.services.article_types import (
    ArticleTypeService,
    latest_summaries,
    summarized_articles,
)
from src.services.mail_labels import MailLabels
from src.services.theme_candidates import Candidate, ThemeIndex, free_text_themes
from src.services.theme_list import (
    ThemeConflictError,
    ThemeListError,
    ThemeListService,
    ThemeNotFoundError,
)

ARTICLES = 50
NAMES = 40
MAX_OPEN = 0.1  # Share of the articles that may still lack a type
# Ranks among the candidates: likely, unclear and unlikely themes. Each article
# gets a question from two of the three. Themes further away would be a "no"
# that every model gets right.
BANDS = ((0, 3), (3, 10), (10, 20))

PAIR_ANSWERS = ("yes", "no", "unsure")
NAME_ANSWERS = ("theme", "none", "unsure")


class ThemeLabelService:
    """Prepare, read and answer the questions. Methods flush but don't commit."""

    def __init__(self, db: Session) -> None:
        self.db = db

    async def prepare(self, after: datetime, before: datetime) -> int:
        """Draw questions from single articles of a period. Returns how many there are.

        Collections are matched by section later, so they would teach nothing here.
        Unanswered questions from before are replaced.
        """
        if self.db.query(ThemeQuestion.id).filter(ThemeQuestion.answer.isnot(None)).first():
            raise ThemeConflictError(
                "Some questions are answered already, so they can't be redrawn"
            )
        if not ThemeListService(self.db).has_approved_themes():
            raise ThemeConflictError(
                "Approve the theme list first; the questions are about its themes"
            )
        articles = self._single_articles(after, before)

        draw = random.Random(0)  # noqa: S311 - drawing a sample, not a secret
        chosen = draw.sample(articles, min(ARTICLES, len(articles)))
        mail_labels = MailLabels.load()
        index = await ThemeIndex.build(self.db, include_proposed=False)
        questions: list[ThemeQuestion] = []
        unknown: dict[str, tuple[int, str]] = {}
        for number, (summary, content) in enumerate(chosen):
            found = await index.candidates(summary, mail_labels.areas(content.metadata_json))
            questions += _pairs(summary.content_id, found, number, draw)
            for name in free_text_themes(summary):
                # A name on the list is found by looking it up, which proves nothing.
                if (key := theme_name_key(name)) not in index.known:
                    unknown.setdefault(key, (summary.content_id, name))
        names = list(unknown.values())
        questions += [
            ThemeQuestion(content_id=content_id, name=name)
            for content_id, name in draw.sample(names, min(NAMES, len(names)))
        ]

        self.db.query(ThemeQuestion).delete()
        self.db.add_all(questions)
        self.db.flush()
        return len(questions)

    def questions(self) -> list[tuple[ThemeQuestion, Topic | None]]:
        """The questions that still make sense, each with the theme it asks about."""
        rows = (
            self.db.query(ThemeQuestion, Topic)
            .outerjoin(Topic, ThemeQuestion.topic_id == Topic.id)
            # A theme that was merged or retired since can't be judged any more
            .filter(ThemeQuestion.topic_id.is_(None) | Topic.status.not_in(HIDDEN_TOPIC_STATUSES))
            .order_by(ThemeQuestion.id)
            .all()
        )
        return [(question, theme) for question, theme in rows]

    def read(self) -> dict[str, Any]:
        """All questions, grouped by article."""
        rows = self.questions()
        by_article: dict[int, list[dict[str, Any]]] = defaultdict(list)
        chosen = {q.answer_topic_id for q, _ in rows if q.answer_topic_id}
        slugs = {
            t.id: t.slug for t in self.db.query(Topic.id, Topic.slug).filter(Topic.id.in_(chosen))
        }
        for question, theme in rows:
            by_article[question.content_id].append(
                {
                    "id": question.id,
                    "theme": theme and {"name": theme.name, "definition": theme.definition},
                    "name": question.name,
                    "answer": question.answer,
                    "answer_theme": slugs.get(question.answer_topic_id),
                }
            )
        articles = [
            {
                "content_id": content.id,
                "title": content.title,
                "publication": content.publication,
                "executive_summary": summary.executive_summary,
                "insights": [i for i in summary.strategic_insights or [] if isinstance(i, str)],
                "questions": by_article[content.id],
            }
            for summary, content in latest_summaries(self.db)
            .filter(Content.id.in_(by_article))
            .order_by(Content.id)
        ]
        shown = [question for article in articles for question in article["questions"]]
        return {
            "articles": articles,
            "total": len(shown),
            "answered": sum(question["answer"] is not None for question in shown),
        }

    def answer(self, question_id: int, answer: str, theme_slug: str | None = None) -> None:
        question = self.db.get(ThemeQuestion, question_id)
        if question is None:
            raise ThemeNotFoundError("This question doesn't exist any more; reload the page")
        allowed = PAIR_ANSWERS if question.name is None else NAME_ANSWERS
        if answer not in allowed:
            raise ThemeListError(f"Answer this question with {', '.join(allowed)}")
        if (answer == "theme") != (theme_slug is not None):
            raise ThemeListError("Name a theme with the answer 'theme', and only then")
        theme = ThemeListService(self.db).get_theme(theme_slug) if theme_slug else None
        question.answer = answer
        question.answer_topic_id = theme.id if theme else None
        question.answered_at = datetime.now(UTC)
        self.db.flush()

    def _single_articles(self, after: datetime, before: datetime) -> list[tuple[Summary, Content]]:
        rows = summarized_articles(self.db, after, before)
        if not rows:
            raise ThemeListError("There are no summaries in this period")
        types = ArticleTypeService(self.db).types(content for _, content in rows)
        still_open = sum(kind is None for kind in types.values())
        if still_open > MAX_OPEN * len(rows):
            raise ThemeConflictError(
                f"Recognize the article types first; {still_open} of {len(rows)} are open"
            )
        single = [(s, content) for s, content in rows if types[content.id] is ArticleType.SINGLE]
        if not single:
            raise ThemeListError("There are no single articles in this period")
        return single


def _pairs(
    content_id: int, candidates: list[Candidate], number: int, draw: random.Random
) -> list[ThemeQuestion]:
    """One question from each band but one; the band left out rotates."""
    pairs = []
    for band, (first, last) in enumerate(BANDS):
        members = candidates[first:last]
        if band == number % len(BANDS) or not members:
            continue
        candidate = draw.choice(members)
        pairs.append(
            ThemeQuestion(
                content_id=content_id,
                topic_id=candidate.topic_id,
                similarity=candidate.similarity,
                stands_for=len(members),
            )
        )
    draw.shuffle(pairs)  # The order must not give away which one is likely
    return pairs
