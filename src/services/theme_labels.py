"""Questions the reader answers so that matching models can be compared.

Two kinds: does a theme fit an article, and which theme means the same as a
free-text name. No model has answered any of them when the reader does.

About two themes per article are drawn, some of them unlikely on purpose. The reader
can also judge all themes the search suggests, add others and order those that fit.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.dialects.postgresql import insert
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
        suggested: list[dict[str, Any]] = []
        unknown: dict[str, tuple[int, str]] = {}
        for number, (summary, content) in enumerate(chosen):
            found = await index.candidates(summary, mail_labels.areas(content.metadata_json))
            questions += _pairs(summary.content_id, found, number, draw)
            suggested += _suggested(summary.content_id, found)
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
        self._add(suggested)
        return len(questions)

    async def suggest_all(self) -> int:
        """Add all themes the search suggests to a set drawn without them. Keeps all answers."""
        ids = [content_id for (content_id,) in self.db.query(ThemeQuestion.content_id).distinct()]
        if not ids:
            return 0
        mail_labels = MailLabels.load()
        index = await ThemeIndex.build(self.db, include_proposed=False)
        suggested: list[dict[str, Any]] = []
        for summary, content in latest_summaries(self.db).filter(Content.id.in_(ids)).all():
            found = await index.candidates(summary, mail_labels.areas(content.metadata_json))
            suggested += _suggested(content.id, found)
        return self._add(suggested)

    def _add(self, rows: list[dict[str, Any]]) -> int:
        """Add themes to articles, except where they are asked about already."""
        if not rows:
            return 0
        added = self.db.scalars(
            insert(ThemeQuestion)
            .values(rows)
            .on_conflict_do_nothing(constraint="uq_theme_questions_pair")
            .returning(ThemeQuestion.id)
        )
        return len(added.all())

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
                    "theme": theme
                    and {"slug": theme.slug, "name": theme.name, "definition": theme.definition},
                    "name": question.name,
                    "drawn": drawn(question),
                    "answer": question.answer,
                    "answer_theme": slugs.get(question.answer_topic_id),
                }
            )
        for questions in by_article.values():
            # Drawn ones first, in their random order; the others by name. Neither
            # may give away how likely the search thinks a theme is.
            questions.sort(
                key=lambda q: (not q["drawn"], "" if q["drawn"] else q["theme"]["name"].lower())
            )
        fitting = _fitting(question for question, _ in rows)
        articles = [
            {
                "content_id": content.id,
                "title": content.title,
                "publication": content.publication,
                "executive_summary": summary.executive_summary,
                "structure": summary.structure,
                "points": summary.points or [],
                "insights": [i for i in summary.strategic_insights or [] if isinstance(i, str)],
                "questions": by_article[content.id],
                "fitting": [question.id for question in fitting[content.id]],
            }
            for summary, content in latest_summaries(self.db)
            .filter(Content.id.in_(by_article))
            .order_by(Content.id)
        ]
        needed = [q for article in articles for q in article["questions"] if q["drawn"]]
        return {
            "articles": articles,
            "total": len(needed),
            "answered": sum(question["answer"] is not None for question in needed),
            "all_suggested": any(suggested_only(question) for question, _ in rows),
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
        if answer == question.answer == "yes":
            return  # Keeps its place among the fitting themes
        question.answer = answer
        question.answer_topic_id = theme.id if theme else None
        question.answered_at = datetime.now(UTC)
        question.position = None
        self.db.flush()

    def add_theme(self, content_id: int, theme_slug: str) -> None:
        """The reader names a theme that fits an article, whether it was suggested or not."""
        self._questions_of(content_id)
        theme = ThemeListService(self.db).get_theme(theme_slug)
        self._add([{"content_id": content_id, "topic_id": theme.id}])
        question = self.db.query(ThemeQuestion).filter_by(content_id=content_id, topic_id=theme.id)
        self.answer(question.one().id, "yes")

    def reject_remaining(self, content_id: int) -> None:
        """Answer no to all themes of an article that are still open."""
        for question in self._questions_of(content_id):
            if question.topic_id and question.answer is None:
                self.answer(question.id, "no")

    def order(self, content_id: int, question_ids: list[int]) -> None:
        """Store the order of the fitting themes, the most important first."""
        fitting = {q.id: q for q in _fitting(self._questions_of(content_id))[content_id]}
        if len(question_ids) != len(fitting) or set(question_ids) != set(fitting):
            raise ThemeConflictError("The themes of this article have changed; reload the page")
        for position, question_id in enumerate(question_ids):
            fitting[question_id].position = position
        self.db.flush()

    def _questions_of(self, content_id: int) -> list[ThemeQuestion]:
        mine = [question for question, _ in self.questions() if question.content_id == content_id]
        if not mine:
            raise ThemeNotFoundError("There are no questions about this article")
        return mine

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


def suggested_only(question: ThemeQuestion) -> bool:
    """A theme the search suggests that wasn't drawn."""
    return question.similarity is not None and question.stands_for is None


def drawn(question: ThemeQuestion) -> bool:
    """Whether the comparison needs an answer. The others are up to the reader."""
    return question.name is not None or question.stands_for is not None


def fully_judged(questions: Iterable[ThemeQuestion]) -> bool:
    """Whether the reader judged every theme the search suggests for an article.

    Until then the undrawn answers can't be used: whoever ticks only the themes that
    fit leaves out the others, and nearly every theme would seem to fit.
    """
    suggested = [q for q in questions if q.similarity is not None]
    return any(suggested_only(q) for q in suggested) and all(q.answer for q in suggested)


def _fitting(questions: Iterable[ThemeQuestion]) -> dict[int, list[ThemeQuestion]]:
    """The themes that fit each article: those the reader ordered, then in order of answering."""
    fitting: dict[int, list[ThemeQuestion]] = defaultdict(list)
    for question in questions:
        if question.topic_id and question.answer == "yes":
            fitting[question.content_id].append(question)
    for mine in fitting.values():
        mine.sort(key=lambda q: (q.position is None, q.position or 0, q.answered_at, q.id))
    return fitting


def _suggested(content_id: int, candidates: list[Candidate]) -> list[dict[str, Any]]:
    return [
        {"content_id": content_id, "topic_id": c.topic_id, "similarity": c.similarity}
        for c in candidates
    ]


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
