"""Match articles to the themes on the list.

An original article behind the news of roundups is matched like any other. Roundups
aren't matched: their news belongs to different themes.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter, defaultdict
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.config.models import ModelStep, get_model_config
from src.models.article_type import ArticleType
from src.models.content import Content, ContentStatus
from src.models.news_original import NewsOriginal
from src.models.summary import Summary
from src.models.theme_label import ThemeQuestion
from src.models.theme_match import ThemeJudgment, ThemeMatchRun
from src.models.topic import HIDDEN_TOPIC_STATUSES, Topic
from src.services.article_types import ArticleTypeService, latest_summaries
from src.services.decisions import Decisions
from src.services.link_lookup import site
from src.services.llm_router import LLMRouter
from src.services.mail_labels import MailLabels
from src.services.settings_service import SettingsService
from src.services.theme_candidates import ThemeIndex
from src.services.theme_comparison import NEVER, THRESHOLDS_KEY, Thresholds
from src.services.theme_judge import Theme, article_text, fit_question
from src.storage.database import get_db
from src.utils.logging import get_logger

logger = get_logger(__name__)

MAX_THEMES = 10  # For each article
RETRY = timedelta(days=3)  # How long an article that couldn't be matched is tried again
# Until the comparison has set thresholds for a model, the reader decides
UNPROVEN = Thresholds(review=0.3, attach=NEVER)

_PARALLEL = 6


@dataclass(frozen=True)
class Matched:
    matched: int
    failed: int
    error: str | None = None  # One of the failures


@dataclass
class ArticleThemes:
    """The most probable themes first."""

    attached: list[tuple[Topic, float]] = field(default_factory=list)
    unsure: list[tuple[Topic, float | None]] = field(default_factory=list)


@dataclass(frozen=True)
class _Article:
    content_id: int
    summary_id: int
    text: str
    questions: dict[str, str]  # Theme ID to question


async def match_new() -> Matched:
    """Match what was summarized lately, and what failed before."""
    return await match_articles(datetime.now(UTC) - RETRY)


async def match_articles(
    after: datetime, before: datetime | None = None, router: LLMRouter | None = None
) -> Matched:
    """Match the articles summarized in a period, except those whose summary already was."""
    articles, errors = await _prepare(after, before)
    config = get_model_config()
    model = config.get_model_for_step(ModelStep.THEME_MATCHING)
    router = router or LLMRouter(config)
    slots = asyncio.Semaphore(_PARALLEL)

    async def match(article: _Article) -> str | None:
        async with slots:
            try:
                # Some provider clients block while they wait, which would stop the worker.
                reply = await asyncio.to_thread(
                    lambda: asyncio.run(router.decide(model, article.text, article.questions))
                )
                _store(article, reply)
            except Exception as error:
                return _failure(article.content_id, error)
        return None

    unanswered = [error for error in await asyncio.gather(*map(match, articles)) if error]
    errors += unanswered
    return Matched(len(articles) - len(unanswered), len(errors), errors[0] if errors else None)


def _failure(content_id: int, error: Exception) -> str:
    logger.warning("Article %s not matched", content_id, exc_info=error)
    return f"{type(error).__name__}: {error}"[:300]


def themes_of(db: Session, content_ids: Collection[int]) -> dict[int, ArticleThemes]:
    """The themes of the matched articles among these."""
    contents = db.query(Content).filter(Content.id.in_(content_ids)).all()
    types = ArticleTypeService(db).types(contents)
    single = [i for i, kind in types.items() if kind is ArticleType.SINGLE]
    runs = db.query(ThemeMatchRun).filter(ThemeMatchRun.content_id.in_(single)).all()
    found: dict[int, ArticleThemes] = {run.content_id: ArticleThemes() for run in runs}
    proven = _thresholds(db)
    limits = {run.content_id: proven.get(run.model, UNPROVEN) for run in runs}
    rows = (
        db.query(ThemeJudgment, Topic)
        .join(Topic, ThemeJudgment.topic_id == Topic.id)
        .filter(
            ThemeJudgment.content_id.in_(found),
            Topic.on_theme_list.is_(True),
            Topic.status.not_in(HIDDEN_TOPIC_STATUSES),
        )
        .order_by(ThemeJudgment.probability.desc().nulls_last(), Topic.id)
    )
    for judgment, theme in rows:
        themes, limit = found[judgment.content_id], limits[judgment.content_id]
        probability = judgment.probability
        if probability is None:  # A refused question is never a "no"
            themes.unsure.append((theme, None))
        elif probability >= limit.attach:
            if len(themes.attached) < MAX_THEMES:
                themes.attached.append((theme, probability))
        elif probability >= limit.review:
            themes.unsure.append((theme, probability))
    return found


def overview(db: Session, after: datetime, before: datetime) -> dict[str, Any]:
    """The articles summarized in a period with their themes, and how reading originals went."""
    rows = _single_articles(db, after, before)
    ids = [content.id for _, content in rows]
    themes = themes_of(db, ids)
    unanswered = set()
    if not _thresholds(db):
        # The reader's answers are only a fair test of the models if they don't know what
        # a model said. Voluntary answers count in the comparison too.
        open_questions = db.query(ThemeQuestion.content_id).filter(
            ThemeQuestion.content_id.in_(ids), ThemeQuestion.answer.is_(None)
        )
        unanswered = {content_id for (content_id,) in open_questions}
    mentioned = _mentioned_by(db, ids)
    articles = []
    for _, content in rows:
        found = themes.get(content.id, ArticleThemes())
        state = "matched" if content.id in themes else "open"
        if content.id in unanswered:
            found, state = ArticleThemes(), "hidden"
        articles.append(
            {
                "content_id": content.id,
                "title": content.title,
                "publication": content.publication,
                "mentioned_by": mentioned.get(content.id, []),
                "state": state,
                "themes": _shown(found.attached),
                "unsure": _shown(found.unsure),
            }
        )
    return {"articles": articles, "websites": _websites(db, after, before)}


def overview_lines(result: dict[str, Any]) -> list[str]:
    """The overview as text for the terminal."""

    def named(themes: list[dict[str, Any]]) -> str:
        return ", ".join(
            f"{t['name']} {'?' if t['probability'] is None else format(t['probability'], '.0%')}"
            for t in themes
        )

    lines = []
    for article in result["articles"]:
        lines.append(f"[{article['content_id']}] {article['title']} ({article['publication']})")
        if article["mentioned_by"]:
            lines.append(f"    Mentioned by: {', '.join(article['mentioned_by'])}")
        if article["state"] == "hidden":
            lines.append("    Hidden until you have answered all its Theme Questions")
        elif article["state"] == "open":
            lines.append("    Not matched yet")
        else:
            lines.append(f"    Themes: {named(article['themes']) or 'none'}")
            if article["unsure"]:
                lines.append(f"    To check: {named(article['unsure'])}")
    if result["websites"]:
        lines += ["", "Originals by website:"]
        lines += [
            f"    {w['website']}: {w['read']} read, {w['not_read']} not read, "
            f"{w['left_out']} left out"
            for w in result["websites"]
        ]
    return lines


def _naive(moment: datetime) -> datetime:
    """As the dates are stored."""
    return moment.astimezone(UTC).replace(tzinfo=None) if moment.tzinfo else moment


def _single_articles(
    db: Session, after: datetime, before: datetime | None
) -> list[tuple[Summary, Content]]:
    rows = latest_summaries(db).filter(
        Summary.created_at >= _naive(after), Content.status == ContentStatus.COMPLETED
    )
    if before:
        rows = rows.filter(Summary.created_at < _naive(before))
    found = [(summary, content) for summary, content in rows.order_by(Summary.id)]
    types = ArticleTypeService(db).types(content for _, content in found)
    return [(s, content) for s, content in found if types[content.id] is ArticleType.SINGLE]


async def _prepare(after: datetime, before: datetime | None) -> tuple[list[_Article], list[str]]:
    """The questions about each article that still has to be matched, and the errors."""
    articles: list[_Article] = []
    errors: list[str] = []
    with get_db() as db:
        rows = _single_articles(db, after, before)
        done = {
            summary_id
            for (summary_id,) in db.query(ThemeMatchRun.summary_id).filter(
                ThemeMatchRun.summary_id.in_([summary.id for summary, _ in rows])
            )
        }
        waiting = [(summary, content) for summary, content in rows if summary.id not in done]
        themes = {
            t.id: Theme(t.id, t.name, t.definition)
            for t in db.query(Topic).filter(
                Topic.on_theme_list.is_(True), Topic.status.not_in(HIDDEN_TOPIC_STATUSES)
            )
        }
        if not waiting or not themes:
            return articles, errors
        index = await ThemeIndex.build(db, include_proposed=False)
        labels = MailLabels.load()
        for summary, content in waiting:
            try:
                found = await index.candidates(summary, labels.areas(content.metadata_json))
            except Exception as error:
                errors.append(_failure(content.id, error))
                continue
            questions = {str(c.topic_id): fit_question(themes[c.topic_id]) for c in found}
            text = article_text(content.title, summary)
            articles.append(_Article(content.id, summary.id, text, questions))
    return articles, errors


def _store(article: _Article, reply: Decisions) -> None:
    """Replace what was stored about an article before."""
    run = {
        "summary_id": article.summary_id,
        "model": reply.model,
        "matched_at": _naive(datetime.now(UTC)),
    }
    with get_db() as db:
        # First, because it makes another run about the same article wait
        db.execute(
            insert(ThemeMatchRun)
            .values(content_id=article.content_id, **run)
            .on_conflict_do_update(index_elements=["content_id"], set_=run)
        )
        db.query(ThemeJudgment).filter_by(content_id=article.content_id).delete()
        db.add_all(
            ThemeJudgment(
                content_id=article.content_id,
                topic_id=int(topic_id),
                probability=reply.probabilities.get(topic_id),
            )
            for topic_id in article.questions
        )
        db.commit()


def _thresholds(db: Session) -> dict[str, Thresholds]:
    """By model, as the comparison stored them."""
    stored = SettingsService(db).get(THRESHOLDS_KEY)
    return {model: Thresholds(**values) for model, values in json.loads(stored or "{}").items()}


def _shown(themes: Collection[tuple[Topic, float | None]]) -> list[dict[str, Any]]:
    return [
        {"slug": theme.slug, "name": theme.name, "probability": probability}
        for theme, probability in themes
    ]


def _mentioned_by(db: Session, content_ids: Collection[int]) -> dict[int, list[str]]:
    """The publications whose roundups mention an original."""
    originals = db.query(NewsOriginal).filter(NewsOriginal.content_id.in_(content_ids)).all()
    roundups = {m["content_id"] for original in originals for m in original.mentions}
    names = {
        i: publication or title
        for i, publication, title in db.query(
            Content.id, Content.publication, Content.title
        ).filter(Content.id.in_(roundups))
    }
    found: dict[int, set[str]] = defaultdict(set)
    for original in originals:
        mentions = {m["content_id"] for m in original.mentions} - {original.content_id}
        found[original.content_id] |= {names[i] for i in mentions if i in names}
    return {content_id: sorted(publications) for content_id, publications in found.items()}


def _websites(db: Session, after: datetime, before: datetime) -> list[dict[str, Any]]:
    """For each website, what became of the originals chosen for these days."""
    states: dict[str, Counter[str]] = defaultdict(Counter)
    rows = (
        db.query(NewsOriginal.address, Content.status)
        .outerjoin(Content, NewsOriginal.content_id == Content.id)
        .filter(
            NewsOriginal.chosen_on >= _naive(after).date(),
            NewsOriginal.chosen_on < _naive(before).date(),
        )
    )
    for address, status in rows:
        state = {ContentStatus.COMPLETED: "read", ContentStatus.FILTERED_OUT: "left_out"}
        states[site(address)][state.get(status, "not_read")] += 1
    return [
        {"website": website, **{s: count[s] for s in ("read", "not_read", "left_out")}}
        for website, count in sorted(states.items(), key=lambda item: (-item[1].total(), item[0]))
    ]
