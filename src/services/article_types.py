"""Recognize whether an article has one subject or collects separate items.

A model answers two yes/no questions about an article. The reader can correct a
single article or set a type for all issues of a publication; both win over the
model, whose answer is kept so that its errors can be counted. A mail label can set
the type too, and then no model is asked.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import zip_longest
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, defer

from src.config.models import ModelStep
from src.models.article_type import ArticleType, ContentType, PublicationType
from src.models.content import Content, ContentSource, ContentStatus
from src.models.summary import Summary
from src.services.article_decisions import ask_about
from src.services.llm_router import LLMRouter
from src.services.mail_labels import MailLabels
from src.services.theme_list import ThemeNotFoundError
from src.storage.database import get_db
from src.utils.logging import get_logger

logger = get_logger(__name__)

# These are never collections, so no model is asked.
SINGLE_SOURCES = frozenset(
    {
        ContentSource.YOUTUBE,
        ContentSource.PODCAST,
        ContentSource.SCHOLAR,
        ContentSource.ARXIV,
        ContentSource.HUGGINGFACE_PAPERS,
        ContentSource.XSEARCH,
        ContentSource.X_BOOKMARKS,
    }
)

QUESTIONS = {
    "collects": (
        "Does this consist mainly of separate items on different subjects, "
        "each pointing to a source elsewhere?"
    ),
    "own_article": ("Does this contain a developed article or analysis of its own on one subject?"),
}

# Articles the reader checks: drawn by how unsure the model is, and any others
UNCLEAR = 30
OTHERS = 10
SURE = 0.8  # From this probability of either answer, the model counts as sure
BATCH = 24  # Articles in one request, so that it ends before a browser gives up
_MAX_CHARACTERS = 40_000  # Enough to see how an issue is built
_LINK = re.compile(r"(https?://[^\s/)>\"\]]+)[^\s)>\"\]]*")


@dataclass(frozen=True)
class Recognized:
    recognized: int
    failed: int
    open: int  # Articles that still have no type, the failed ones included
    error: str | None  # One of the failures


@dataclass(frozen=True)
class _Rated:
    """An article the model gave a type, and what the reader made of it."""

    summary: Summary
    content: Content
    model_type: ArticleType
    reader_type: str | None
    doubt: float  # 0 when the model is certain, 1 when it can't tell

    @property
    def sure(self) -> bool:
        return self.doubt <= 2 * (1 - SURE) + 1e-9

    @property
    def wrong(self) -> bool:
        return self.reader_type is not None and self.reader_type != self.model_type


def model_type(collects: float, own_article: float) -> ArticleType:
    if collects < 0.5:
        return ArticleType.SINGLE
    return ArticleType.MIXED if own_article >= 0.5 else ArticleType.AGGREGATOR


def doubt(collects: float, own_article: float) -> float:
    """How close the answers that decide the type are to 50%."""
    deciding = [collects] if collects < 0.5 else [collects, own_article]
    return max(1 - 2 * abs(probability - 0.5) for probability in deciding)


def type_input(content: Content, max_characters: int = _MAX_CHARACTERS) -> str:
    """What the model reads of an article: the text, because a summary hides how it is built."""
    text = content.markdown_content or ""
    return json.dumps(
        {
            "title": content.title,
            "publication": content.publication,
            "number_of_links": len({link[0] for link in _LINK.finditer(text)}),
            "number_of_words": len(text.split()),
            # Tracking addresses can be longer than the text around them
            "text": _LINK.sub(r"\1", text)[:max_characters],
        },
        ensure_ascii=False,
    )


def latest_summaries(db: Session) -> Any:
    """Query for the newest summary of each article, with the article."""
    latest = db.query(func.max(Summary.id)).group_by(Summary.content_id)
    return (
        db.query(Summary, Content)
        .join(Content, Summary.content_id == Content.id)
        .filter(Summary.id.in_(latest))
        # Long, and rarely needed; loaded when read
        .options(defer(Content.markdown_content), defer(Content.raw_content))
    )


def summarized_articles(
    db: Session, after: datetime, before: datetime
) -> list[tuple[Summary, Content]]:
    """The articles of a period that have a summary and weren't left out."""
    published = func.coalesce(Content.published_date, Content.ingested_at)
    rows = latest_summaries(db).filter(
        published >= after, published < before, Content.status != ContentStatus.FILTERED_OUT
    )
    return [(summary, content) for summary, content in rows.order_by(Summary.id)]


class ArticleTypeService:
    """Read and correct article types. Methods flush but don't commit."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def types(self, contents: Iterable[Content]) -> dict[int, ArticleType | None]:
        """The type that counts for each article, or None where no one has said."""
        contents = list(contents)
        known = self._known(contents)
        always = self._always()
        labels = MailLabels.load()
        return {c.id: _type(c, known.get(c.id), always, labels) for c in contents}

    def read(self, after: datetime, before: datetime) -> dict[str, Any]:
        """What the reader needs to check the types of a period."""
        rows = summarized_articles(self.db, after, before)
        known = self._known(content for _, content in rows)
        always = self._always()
        labels = MailLabels.load()

        publications: dict[str, dict[str, Any]] = {}
        rated: list[_Rated] = []
        still_open = 0
        for summary, content in rows:
            answer = known.get(content.id)
            kind = _type(content, answer, always, labels)
            still_open += _needs_model(content, answer, always, labels)
            if content.source_type in SINGLE_SOURCES:
                continue
            said = _said(answer)
            article = None
            if answer is not None and said is not None:
                article = _Rated(
                    summary,
                    content,
                    said,
                    answer.reader_type,
                    doubt(answer.collects, answer.own_article),
                )
                rated.append(article)
            if not content.publication:
                continue
            row = publications.setdefault(
                content.publication,
                {
                    "publication": content.publication,
                    "always": always.get(content.publication),
                    "articles": 0,
                    "types": defaultdict(int),
                    "checked": 0,
                    "wrong": 0,
                },
            )
            row["articles"] += 1
            if article:
                row["checked"] += article.reader_type is not None
                row["wrong"] += article.wrong
            if kind:
                row["types"][kind.value] += 1

        return {
            "articles": len(rows),
            "open": still_open,
            "model_types": Counter(r.model_type.value for r in rated),
            "sure": _errors(r for r in rated if r.sure),
            "unsure": _errors(r for r in rated if not r.sure),
            "to_check": [
                {
                    "content_id": r.content.id,
                    "title": r.content.title,
                    "publication": r.content.publication,
                    "executive_summary": r.summary.executive_summary,
                    "model_type": r.model_type,
                    "reader_type": r.reader_type,
                }
                for r in _sample(rated)
            ],
            "publications": sorted(
                publications.values(), key=lambda p: (-p["articles"], p["publication"])
            ),
        }

    def set_type(self, content_id: int, kind: ArticleType | None) -> None:
        """Store the reader's type for one article; None takes it back."""
        if self.db.get(Content, content_id) is None:
            raise ThemeNotFoundError("This article doesn't exist any more")
        value = kind.value if kind else None
        self.db.execute(
            insert(ContentType)
            .values(content_id=content_id, reader_type=value)
            .on_conflict_do_update(index_elements=["content_id"], set_={"reader_type": value})
        )
        self.db.expire_all()

    def set_publication(self, publication: str, kind: ArticleType | None) -> None:
        """Set a type for all issues of a publication; None decides each issue again."""
        if kind is None:
            self.db.query(PublicationType).filter_by(publication=publication).delete()
            return
        if not self.db.query(Content.id).filter_by(publication=publication).first():
            raise ThemeNotFoundError("There is no such publication")
        self.db.merge(PublicationType(publication=publication, type=kind.value))
        self.db.flush()

    def forget_answers(self, after: datetime, before: datetime) -> None:
        """Drop what a model said about a period, so that it is asked again."""
        ids = [content.id for _, content in summarized_articles(self.db, after, before)]
        self.db.query(ContentType).filter(ContentType.content_id.in_(ids)).update(
            {"collects": None, "own_article": None, "model": None}, synchronize_session=False
        )
        self.db.expire_all()

    def waiting(self, after: datetime, before: datetime) -> list[Content]:
        """The articles of a period a model still has to answer."""
        return self.without_answer(
            [content for _, content in summarized_articles(self.db, after, before)]
        )

    def without_answer(self, contents: Sequence[Content]) -> list[Content]:
        """Those of the articles a model still has to answer."""
        known = self._known(contents)
        always = self._always()
        labels = MailLabels.load()
        return [c for c in contents if _needs_model(c, known.get(c.id), always, labels)]

    def _known(self, contents: Iterable[Content]) -> dict[int, ContentType]:
        ids = [content.id for content in contents]
        rows = self.db.query(ContentType).filter(ContentType.content_id.in_(ids))
        return {row.content_id: row for row in rows}

    def _always(self) -> dict[str, ArticleType]:
        return {p.publication: ArticleType(p.type) for p in self.db.query(PublicationType)}


async def recognize_types(
    after: datetime,
    before: datetime,
    router: LLMRouter | None = None,
    again: bool = False,
) -> Recognized:
    """Ask the model about articles of a period it hasn't answered yet, ``BATCH`` at most.

    An article the model couldn't answer stays open, and the next call tries it again.
    ``again`` first drops all answers of the period. The reader's types always stay.
    """
    with get_db() as db:
        service = ArticleTypeService(db)
        if again:
            service.forget_answers(after, before)
            db.commit()
        waiting = service.waiting(after, before)
        inputs = {content.id: type_input(content) for content in waiting[:BATCH]}
    answered, error = await _ask(inputs, router)
    return Recognized(answered, len(inputs) - answered, len(waiting) - answered, error)


async def recognize_before_summary(ids: Sequence[int], router: LLMRouter | None = None) -> None:
    """Find out how articles are built, because their summaries depend on it.

    An article without an answer is summarized all the same: a failing model must not
    stop the others.
    """
    try:
        with get_db() as db:
            contents = db.query(Content).filter(Content.id.in_(ids)).order_by(Content.id).all()
            waiting = ArticleTypeService(db).without_answer(contents)
            inputs = {content.id: type_input(content) for content in waiting}
        await _ask(inputs, router)
    except Exception:
        logger.exception("Article types not recognized; summarizing without them")


async def _ask(inputs: dict[int, str], router: LLMRouter | None) -> tuple[int, str | None]:
    """Store the model's answers; returns how many there were, and one of the errors."""
    if not inputs:
        return 0, None
    replies, error = await ask_about(ModelStep.ARTICLE_TYPE, inputs, QUESTIONS, router)
    answers = [
        {"content_id": content_id, "model": reply.model, **reply.probabilities}
        for content_id, reply in replies.items()
    ]
    if answers:
        with get_db() as db:
            _store(db, answers)
            db.commit()
    return len(answers), error


def _store(db: Session, answers: list[dict[str, Any]]) -> None:
    """Save what the model said, without touching the reader's types."""
    ids = [answer["content_id"] for answer in answers]
    # An article can be deleted while the model is thinking
    existing = {row.id for row in db.query(Content.id).filter(Content.id.in_(ids))}
    for answer in answers:
        if answer["content_id"] in existing:
            said = {name: value for name, value in answer.items() if name != "content_id"}
            db.execute(
                insert(ContentType)
                .values(answer)
                .on_conflict_do_update(index_elements=["content_id"], set_=said)
            )


def _said(answer: ContentType | None) -> ArticleType | None:
    if answer is None or answer.model is None:
        return None
    return model_type(answer.collects, answer.own_article)


def _needs_model(
    content: Content,
    answer: ContentType | None,
    always: dict[str, ArticleType],
    labels: MailLabels,
) -> bool:
    """Also true for an article the reader decided: the model's errors are counted by it."""
    return (
        content.source_type not in SINGLE_SOURCES
        and content.publication not in always
        and labels.article_type(content.metadata_json) is None
        and _said(answer) is None
    )


def _errors(rated: Iterable[_Rated]) -> dict[str, int]:
    checked = [r for r in rated if r.reader_type is not None]
    return {"checked": len(checked), "wrong": sum(r.wrong for r in checked)}


def _type(
    content: Content,
    answer: ContentType | None,
    always: dict[str, ArticleType],
    labels: MailLabels,
) -> ArticleType | None:
    if answer is not None and answer.reader_type:
        return ArticleType(answer.reader_type)
    if content.publication in always:
        return always[content.publication]
    if content.source_type in SINGLE_SOURCES:
        return ArticleType.SINGLE
    return labels.article_type(content.metadata_json) or _said(answer)


def _sample(rated: Sequence[_Rated]) -> list[_Rated]:
    """What the reader should check: mostly unclear articles, with some others between them.

    The choice depends on the articles and the model's answers only, so checking an
    article doesn't change it. Articles checked earlier are added at the end.
    """

    def chance(r: _Rated) -> float:  # Random, but the same every time
        digest = hashlib.sha256(str(r.content.id).encode()).digest()
        return (int.from_bytes(digest[:8]) + 1) / (2**64 + 1)

    # Weighted drawing without replacement: the more unsure, the more likely
    by_doubt = sorted(rated, key=lambda r: math.log(chance(r)) / max(r.doubt, 1e-6), reverse=True)
    unclear, rest = by_doubt[:UNCLEAR], sorted(by_doubt[UNCLEAR:], key=chance)
    of_each_type = [[r for r in rest if r.model_type is kind] for kind in ArticleType]
    others = [r for row in zip_longest(*of_each_type) for r in row if r][:OTHERS]

    shown = []
    every = UNCLEAR // OTHERS
    for number, article in enumerate(unclear, start=1):
        shown.append(article)
        if number % every == 0 and others:
            shown.append(others.pop(0))
    ids = {r.content.id for r in shown}
    return shown + [r for r in rated if r.reader_type and r.content.id not in ids]
