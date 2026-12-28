"""Recognize whether an article has one subject or collects separate items.

A model answers two yes/no questions about an article. The reader can correct a
single article or set a type for all issues of a publication; both win over the
model, whose answer is kept so that its errors can be counted.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, defer

from src.config.models import ModelStep, get_model_config
from src.models.article_type import ArticleType, ContentType, PublicationType
from src.models.content import Content, ContentSource
from src.models.summary import Summary
from src.services.decisions import Decisions
from src.services.llm_router import LLMRouter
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

TO_CHECK = 40  # Articles the reader checks
BATCH = 24  # Articles in one request, so that it ends before a browser gives up
_PARALLEL = 6
_MAX_HEADINGS = 40
_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*$", re.MULTILINE)
_LINK = re.compile(r"https?://[^\s)>\"\]]+")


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

    @property
    def wrong(self) -> bool:
        return self.reader_type is not None and self.reader_type != self.model_type


def model_type(collects: float, own_article: float) -> ArticleType:
    if collects < 0.5:
        return ArticleType.SINGLE
    return ArticleType.MIXED if own_article >= 0.5 else ArticleType.AGGREGATOR


def type_input(content: Content, summary: Summary) -> str:
    """What the model reads of an article."""
    text = content.markdown_content or ""
    links = content.links_json or _LINK.findall(text)
    return json.dumps(
        {
            "title": content.title,
            "publication": content.publication,
            "summary": summary.executive_summary,
            "headings": [h[:200] for h in _HEADING.findall(text)[:_MAX_HEADINGS]],
            "number_of_links": len(set(links)),
            "number_of_words": len(text.split()),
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
    """The articles of a period that have a summary."""
    published = func.coalesce(Content.published_date, Content.ingested_at)
    rows = latest_summaries(db).filter(published >= after, published < before)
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
        return {c.id: _type(c, known.get(c.id), always) for c in contents}

    def read(self, after: datetime, before: datetime) -> dict[str, Any]:
        """What the reader needs to check the types of a period."""
        rows = summarized_articles(self.db, after, before)
        known = self._known(content for _, content in rows)
        always = self._always()

        publications: dict[str, dict[str, Any]] = {}
        rated: list[_Rated] = []
        still_open = 0
        for summary, content in rows:
            answer = known.get(content.id)
            kind = _type(content, answer, always)
            still_open += kind is None
            if content.source_type in SINGLE_SOURCES:
                continue
            said = _said(answer)
            article = None
            if answer is not None and said is not None:
                article = _Rated(summary, content, said, answer.reader_type)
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
            "checked": sum(r.reader_type is not None for r in rated),
            "wrong": sum(r.wrong for r in rated),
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

    def _known(self, contents: Iterable[Content]) -> dict[int, ContentType]:
        ids = [content.id for content in contents]
        rows = self.db.query(ContentType).filter(ContentType.content_id.in_(ids))
        return {row.content_id: row for row in rows}

    def _always(self) -> dict[str, ArticleType]:
        return {p.publication: ArticleType(p.type) for p in self.db.query(PublicationType)}


async def recognize_types(
    after: datetime, before: datetime, router: LLMRouter | None = None
) -> Recognized:
    """Ask the model about articles of a period without a type, ``BATCH`` at most.

    An article the model couldn't answer stays open, and the next call tries it again.
    """
    with get_db() as db:
        rows = summarized_articles(db, after, before)
        types = ArticleTypeService(db).types(content for _, content in rows)
        waiting = [(s, c) for s, c in rows if types[c.id] is None]
        inputs = {c.id: type_input(c, s) for s, c in waiting[:BATCH]}
    if not inputs:
        return Recognized(0, 0, 0, None)

    config = get_model_config()
    model = config.get_model_for_step(ModelStep.ARTICLE_TYPE)
    router = router or LLMRouter(config)
    slots = asyncio.Semaphore(_PARALLEL)

    async def ask(text: str) -> Decisions:
        async with slots:
            # Some provider clients block while they wait, which would stop the server.
            return await asyncio.to_thread(
                lambda: asyncio.run(router.decide(model, text, QUESTIONS))
            )

    replies = await asyncio.gather(*map(ask, inputs.values()), return_exceptions=True)

    answers = []
    error = None
    for content_id, reply in zip(inputs, replies, strict=True):
        if isinstance(reply, Decisions) and not reply.unanswered:
            answers.append({"content_id": content_id, "model": reply.model, **reply.probabilities})
            continue
        if isinstance(reply, BaseException) and not isinstance(reply, Exception):
            raise reply
        error = (
            "The model refused a question"
            if isinstance(reply, Decisions)
            else f"{type(reply).__name__}: {reply}"[:300]
        )
        logger.warning("No type for article %s: %s", content_id, error)
    if answers:
        with get_db() as db:
            _store(db, answers)
            db.commit()
    return Recognized(len(answers), len(inputs) - len(answers), len(waiting) - len(answers), error)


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


def _type(
    content: Content, answer: ContentType | None, always: dict[str, ArticleType]
) -> ArticleType | None:
    if answer is not None and answer.reader_type:
        return ArticleType(answer.reader_type)
    if content.publication in always:
        return always[content.publication]
    if content.source_type in SINGLE_SOURCES:
        return ArticleType.SINGLE
    return _said(answer)


def _sample(rated: Sequence[_Rated]) -> list[_Rated]:
    """The checked articles, filled up to ``TO_CHECK`` in an order that is random but fixed."""
    shuffled = sorted(rated, key=lambda r: hashlib.sha256(str(r.content.id).encode()).digest())
    room = max(TO_CHECK - sum(r.reader_type is not None for r in rated), 0)
    unchecked = [r.content.id for r in shuffled if r.reader_type is None][:room]
    return [r for r in shuffled if r.reader_type is not None or r.content.id in unchecked]
