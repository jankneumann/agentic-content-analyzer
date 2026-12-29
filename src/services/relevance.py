"""Keep articles out that don't belong to the reader's themes or aren't in English.

A model compares each article of a newsletter or feed with the areas of the theme
list. That alone rejects nothing: the reader decides per publication whether to keep
it, check each article, or reject it. A mail label can ask for that check as well.
Articles in another language are left out unless the reader keeps the publication.

An article that is left out has the status ``filtered_out`` and comes back when the
decision changes. Articles the reader saved themselves are never touched.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, func, or_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Query, Session, defer

from src.config.models import ModelStep
from src.models.content import Content, ContentSource, ContentStatus
from src.models.relevance import (
    ContentRelevance,
    PublicationRelevance,
    PublicationRule,
    RejectReason,
)
from src.models.summary import Summary
from src.models.topic import TopicStatus
from src.services.article_decisions import ask_about
from src.services.article_types import BATCH, Recognized, type_input
from src.services.llm_router import LLMRouter
from src.services.mail_labels import MailLabels
from src.services.theme_list import ThemeListService, ThemeNotFoundError
from src.storage.database import get_db
from src.utils.language import is_english
from src.utils.logging import get_logger

logger = get_logger(__name__)

# What arrives by subscription. The rest was picked by the reader or by a search.
SOURCES = (ContentSource.GMAIL, ContentSource.RSS, ContentSource.SUBSTACK, ContentSource.BLOG)

FILTER_TIER = "publication"  # Marks articles left out here, in ``Content.filter_tier``
RELEVANT = 0.5
UNRELATED = 0.2  # Below this an article is left out; between the two it stays
ENOUGH = 3  # Articles needed before suggesting to reject a publication
_MAX_CHARACTERS = 12_000  # The subject shows early
_EXAMPLES = 5

_REASONS = {
    RejectReason.UNRELATED: "Publication rejected: unrelated subject",
    RejectReason.MARKETING: "Publication rejected: mostly advertising",
    RejectReason.LANGUAGE: "Publication rejected: not in English",
    RejectReason.QUALITY: "Publication rejected: low quality",
}


def area_questions(db: Session) -> dict[str, tuple[str, str]]:
    """One question per area of the approved theme list: ID to area name and question."""
    questions = {}
    for area in ThemeListService(db).read()["areas"]:
        covers = []
        for group in area["groups"]:
            themes = [t["name"] for t in group["themes"] if t["status"] != TopicStatus.PROPOSED]
            if themes:
                covers.append(f"{group['name']} ({', '.join(themes)})")
        if covers:
            questions[f"area_{area['id']}"] = (
                area["name"],
                f'Is a substantial part of this about "{area["name"]}"? That covers: '
                f"{'; '.join(covers)}. A passing mention or an advertisement is not enough.",
            )
    return questions


class RelevanceService:
    """Read and change what is left out. Methods flush but don't commit."""

    def __init__(self, db: Session) -> None:
        self.db = db

    # -- Reading ---------------------------------------------------------- #

    def period(self, after: datetime, before: datetime) -> list[int]:
        """Newsletter and feed articles of a period, newest first."""
        published = func.coalesce(Content.published_date, Content.ingested_at)
        rows = (
            self.db.query(Content.id)
            .filter(Content.source_type.in_(SOURCES), published >= after, published < before)
            .order_by(published.desc(), Content.id.desc())
        )
        return [row.id for row in rows]

    def waiting(self, ids: Sequence[int]) -> list[int]:
        """Articles a model still has to judge."""
        rows = (
            self.db.query(Content.id)
            .outerjoin(ContentRelevance, ContentRelevance.content_id == Content.id)
            .outerjoin(
                PublicationRelevance, PublicationRelevance.publication == Content.publication
            )
            .filter(
                Content.id.in_(ids),
                Content.source_type.in_(SOURCES),
                ContentRelevance.model.is_(None),
                ContentRelevance.english.isnot(False),
                or_(
                    PublicationRelevance.rule.is_(None),
                    PublicationRelevance.rule == PublicationRule.CHECK,
                ),
            )
        )
        found = {row.id for row in rows}
        return [content_id for content_id in ids if content_id in found]

    def read(self, after: datetime, before: datetime) -> dict[str, Any]:
        """The publications of a period, and those with a decision."""
        ids = self.period(after, before)
        mail_labels = MailLabels.load()
        rules = {rule.publication: rule for rule in self.db.query(PublicationRelevance)}
        publications = {name: _row(name) for name in rules}
        articles = {
            row.id: row
            for row in self.db.query(
                Content.id,
                Content.title,
                Content.publication,
                Content.metadata_json,
                ContentRelevance.english,
                ContentRelevance.relevance,
                ContentRelevance.area,
            )
            .outerjoin(ContentRelevance, ContentRelevance.content_id == Content.id)
            .filter(Content.id.in_(ids), Content.publication.isnot(None))
        }
        for article in (articles[i] for i in ids if i in articles):
            row = publications.setdefault(article.publication, _row(article.publication))
            row["articles"] += 1
            for label in mail_labels.names(article.metadata_json):
                if label not in row["labels"]:
                    row["labels"].append(label)
            row["not_english"] += article.english is False
            row["judged"] += article.relevance is not None
            relevant = article.relevance is not None and article.relevance >= RELEVANT
            row["relevant"] += relevant
            if len(row["examples"]) < _EXAMPLES:
                row["examples"].append(
                    {
                        "content_id": article.id,
                        "title": article.title,
                        "english": article.english,
                        "relevance": article.relevance,
                        "area": article.area if relevant else None,
                    }
                )
        for name, row in publications.items():
            if name in rules:
                row["rule"], row["reason"] = rules[name].rule, rules[name].reason
            row["suggestion"] = _suggestion(row["judged"], row["relevant"])
        return {
            "open": len(self.waiting(ids)),
            "has_themes": bool(area_questions(self.db)),
            "publications": sorted(
                publications.values(), key=lambda p: (-p["articles"], p["publication"].lower())
            ),
        }

    # -- Changing --------------------------------------------------------- #

    def set_rule(
        self, publication: str, rule: PublicationRule | None, reason: RejectReason | None = None
    ) -> None:
        """Decide about a publication, for its old articles too; None takes it back."""
        if rule is None:
            self.db.query(PublicationRelevance).filter_by(publication=publication).delete()
        elif not self.db.query(Content.id).filter_by(publication=publication).first():
            raise ThemeNotFoundError("There is no such publication")
        else:
            if rule is PublicationRule.REJECT:
                reason = reason or RejectReason.UNRELATED
            else:
                reason = None
            self.db.merge(PublicationRelevance(publication=publication, rule=rule, reason=reason))
        self.db.flush()
        self._apply(Content.publication == publication)

    def note_languages(self, ids: Sequence[int]) -> None:
        """Recognize the language of articles not seen before."""
        rows = (
            self.db.query(Content.id, Content.markdown_content)
            .outerjoin(ContentRelevance, ContentRelevance.content_id == Content.id)
            .filter(
                Content.id.in_(ids),
                Content.source_type.in_(SOURCES),
                ContentRelevance.content_id.is_(None),
            )
        )
        found = [
            {"content_id": row.id, "english": is_english(row.markdown_content or "")}
            for row in rows.yield_per(50)
        ]
        if found:
            self.db.execute(insert(ContentRelevance).values(found).on_conflict_do_nothing())

    def forget_answers(self, ids: Sequence[int]) -> None:
        """Drop what was found about articles, so that they are checked again."""
        self.db.query(ContentRelevance).filter(ContentRelevance.content_id.in_(ids)).delete(
            synchronize_session=False
        )
        self.db.expire_all()

    def apply(self, ids: Sequence[int]) -> None:
        """Leave articles out, or bring them back, as the decisions say now."""
        self._apply(Content.id.in_(ids))

    def _apply(self, which: Any) -> None:
        # Articles that are being processed right now are left alone; so are those
        # the ingestion filter left out.
        rows: Query[Any] = (
            self.db.query(Content)
            .filter(
                which,
                Content.source_type.in_(SOURCES),
                or_(
                    Content.status.in_(
                        [ContentStatus.PENDING, ContentStatus.PARSED, ContentStatus.COMPLETED]
                    ),
                    and_(
                        Content.status == ContentStatus.FILTERED_OUT,
                        Content.filter_tier == FILTER_TIER,
                    ),
                ),
            )
            .options(defer(Content.markdown_content), defer(Content.raw_content))
            .order_by(Content.id)
            .populate_existing()
            .with_for_update()
        )
        contents = rows.all()
        ids = [content.id for content in contents]
        answers = {
            answer.content_id: answer
            for answer in self.db.query(ContentRelevance).filter(
                ContentRelevance.content_id.in_(ids)
            )
        }
        names = {content.publication for content in contents if content.publication}
        rules = {
            rule.publication: rule
            for rule in self.db.query(PublicationRelevance).filter(
                PublicationRelevance.publication.in_(names)
            )
        }
        mail_labels = MailLabels.load()
        back = []
        for content in contents:
            answer = answers.get(content.id)
            only_fitting = mail_labels.only_fitting(content.metadata_json)
            why = _why_not(rules.get(content.publication), answer, only_fitting)
            if why:
                if content.status != ContentStatus.FILTERED_OUT:
                    content.status = ContentStatus.FILTERED_OUT
                    content.filtered_at = datetime.now(UTC).replace(tzinfo=None)
                content.filter_tier = FILTER_TIER
                content.filter_decision = "skip"
                content.filter_reason = why
                content.filter_score = answer.relevance if answer else None
            elif content.status == ContentStatus.FILTERED_OUT:
                back.append(content)
        summarized = {
            row.content_id
            for row in self.db.query(Summary.content_id).filter(
                Summary.content_id.in_([content.id for content in back])
            )
        }
        for content in back:
            content.status = (
                ContentStatus.COMPLETED if content.id in summarized else ContentStatus.PARSED
            )
            content.filter_tier = content.filter_decision = content.filter_reason = None
            content.filter_score = content.filtered_at = None
        self.db.flush()


async def check_articles(
    ids: Sequence[int],
    router: LLMRouter | None = None,
    limit: int | None = None,
    again: bool = False,
) -> Recognized:
    """Judge articles not judged before, ``limit`` at most, and leave out what doesn't belong."""
    with get_db() as db:
        service = RelevanceService(db)
        if again:
            service.forget_answers(ids)
        service.note_languages(ids)
        db.commit()
        areas = area_questions(db)
        waiting = service.waiting(ids)
        asked = db.query(Content).filter(Content.id.in_(waiting[:limit] if areas else []))
        texts = {content.id: type_input(content, _MAX_CHARACTERS) for content in asked}

    error = None if areas or not waiting else "The theme list has no approved themes"
    answers = {}
    if texts:
        questions = {name: question for name, (_, question) in areas.items()}
        answers, error = await ask_about(ModelStep.RELEVANCE, texts, questions, router)

    with get_db() as db:
        for content_id, reply in answers.items():
            best = max(reply.probabilities, key=lambda name: reply.probabilities[name])
            db.query(ContentRelevance).filter_by(content_id=content_id).update(
                {
                    "relevance": reply.probabilities[best],
                    "area": areas[best][0],
                    "model": reply.model,
                }
            )
        db.expire_all()
        RelevanceService(db).apply(ids)
        db.commit()
    return Recognized(len(answers), len(texts) - len(answers), len(waiting) - len(answers), error)


async def check_period(after: datetime, before: datetime, again: bool = False) -> Recognized:
    """Judge the next articles of a period, few enough for one request."""
    with get_db() as db:
        ids = RelevanceService(db).period(after, before)
    return await check_articles(ids, limit=BATCH, again=again)


async def without_rejected(content_ids: Iterable[int]) -> list[int]:
    """The articles worth a summary. A failing check must not stop the others."""
    ids = list(content_ids)
    try:
        await check_articles(ids)
    except Exception:
        logger.exception("Relevance check failed; articles not judged stay in")
    with get_db() as db:
        rows = db.query(Content.id).filter(
            Content.id.in_(ids), Content.status == ContentStatus.FILTERED_OUT
        )
        rejected = {row.id for row in rows}
    if rejected:
        logger.info("Not summarizing %d of %d articles: left out", len(rejected), len(ids))
    return [content_id for content_id in ids if content_id not in rejected]


def _row(publication: str) -> dict[str, Any]:
    return {
        "publication": publication,
        "labels": [],
        "rule": None,
        "reason": None,
        "articles": 0,
        "judged": 0,
        "relevant": 0,
        "not_english": 0,
        "examples": [],
    }


def _suggestion(judged: int, relevant: int) -> PublicationRule | None:
    if not judged:
        return None
    share = relevant / judged
    if share >= 0.8:
        return PublicationRule.KEEP
    if share <= 0.2 and judged >= ENOUGH:
        return PublicationRule.REJECT
    return PublicationRule.CHECK


def _why_not(
    rule: PublicationRelevance | None, answer: ContentRelevance | None, only_fitting: bool
) -> str | None:
    """Why an article is left out, or None if it stays.

    ``only_fitting`` is the rule of a mail label: the article has to belong to an area,
    so a doubtful one is left out too.
    """
    if rule is not None and rule.rule == PublicationRule.KEEP:
        return None
    if rule is not None and rule.rule == PublicationRule.REJECT:
        return _REASONS[RejectReason(rule.reason)]
    if answer is None:
        return None
    if not answer.english:
        return "Not in English"
    if rule is None and not only_fitting:
        return None
    needed = RELEVANT if only_fitting else UNRELATED
    if answer.relevance is not None and answer.relevance < needed:
        return "Not about any area of the theme list"
    return None
