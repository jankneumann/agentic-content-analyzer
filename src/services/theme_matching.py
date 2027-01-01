"""Match articles to the themes on the list.

An original article behind the news of roundups is matched like any other. Roundups
aren't matched: their news belongs to different themes.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter, defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import func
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
from src.services.theme_labels import ThemeLabelService
from src.services.theme_list import ThemeListError, ThemeListService, ThemeNotFoundError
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


class MatchState(StrEnum):
    ACCEPTED = "accepted"  # By the reader
    ATTACHED = "attached"  # By the model
    UNSURE = "unsure"  # The reader decides
    REJECTED = "rejected"  # By the reader


_ANSWERS = {"yes": MatchState.ACCEPTED, "no": MatchState.REJECTED}  # In Theme Questions
_Judged = tuple[float | None, str | None]  # Probability and the reader's decision


@dataclass(frozen=True)
class Match:
    theme: Topic
    probability: float | None  # None if no model judged it
    state: MatchState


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


def themes_of(db: Session, content_ids: Collection[int]) -> dict[int, list[Match]]:
    """The themes of the matched articles among these, the most probable first."""
    contents = db.query(Content).filter(Content.id.in_(content_ids)).all()
    types = ArticleTypeService(db).types(contents)
    single = [i for i, kind in types.items() if kind is ArticleType.SINGLE]
    runs = db.query(ThemeMatchRun).filter(ThemeMatchRun.content_id.in_(single)).all()
    found: dict[int, dict[int, _Judged]] = {run.content_id: {} for run in runs}
    # The reader answered the same question there. If its theme was merged since, the answer
    # counts for the theme that took over.
    answered = (
        db.query(
            ThemeQuestion.content_id,
            func.coalesce(Topic.merged_into_id, Topic.id),
            ThemeQuestion.answer,
        )
        .join(Topic, ThemeQuestion.topic_id == Topic.id)
        .filter(ThemeQuestion.content_id.in_(found), ThemeQuestion.answer.in_(_ANSWERS))
        .order_by(ThemeQuestion.answer)  # "yes" last, so that it counts more than a "no"
    )
    for content_id, topic_id, reply in answered:
        found[content_id][topic_id] = (None, _ANSWERS[reply])
    for row in db.query(ThemeJudgment).filter(ThemeJudgment.content_id.in_(found)):
        themes = found[row.content_id]
        _, answer = themes.get(row.topic_id, (None, None))
        themes[row.topic_id] = (row.probability, row.decision or answer)
    listed = {theme.id: theme for theme in listed_themes(db)}
    proven = model_thresholds(db)
    return {
        run.content_id: _matches(found[run.content_id], listed, proven.get(run.model, UNPROVEN))
        for run in runs
    }


def _matches(
    judged: dict[int, _Judged], listed: dict[int, Topic], limit: Thresholds
) -> list[Match]:
    free = MAX_THEMES - sum(d == MatchState.ACCEPTED for i, (_, d) in judged.items() if i in listed)
    matches = []
    for topic_id, (probability, decision) in sorted(
        judged.items(), key=lambda item: (-(item[1][0] or 0), item[0])
    ):
        if topic_id not in listed:
            continue
        if decision:
            state = MatchState(decision)
        elif probability is None:  # A refused question is never a "no"
            state = MatchState.UNSURE
        elif probability >= limit.attach:
            if free <= 0:
                continue
            free -= 1
            state = MatchState.ATTACHED
        elif probability >= limit.review:
            state = MatchState.UNSURE
        else:
            continue
        matches.append(Match(listed[topic_id], probability, state))
    return matches


def decide(db: Session, content_id: int, slugs: Collection[str], state: MatchState) -> None:
    """The reader accepts or rejects themes of an article. New matches don't change that."""
    if db.get(ThemeMatchRun, content_id) is None:
        raise ThemeNotFoundError("This article isn't matched yet")
    service = ThemeListService(db)
    themes = {service.get_theme(slug).id for slug in slugs}
    if themes - {theme.id for theme in listed_themes(db)}:
        raise ThemeListError("Only themes on your approved list can be chosen")
    _upsert(db, [{"content_id": content_id, "topic_id": i, "decision": state} for i in themes])


def overview(db: Session, after: datetime, before: datetime) -> dict[str, Any]:
    """The articles summarized in a period with their themes, and how reading originals went."""
    rows = _single_articles(db, after, before)
    ids = [content.id for _, content in rows]
    shown = shown_themes(db, ids)
    mentions = mentioned_by(db, ids)
    return {
        "articles": [
            {
                "content_id": content.id,
                "title": content.title,
                "publication": content.publication,
                "summary": summary.executive_summary,
                "mentioned_by": mentions.get(content.id, []),
                **shown[content.id],
            }
            for summary, content in rows
        ],
        "websites": _websites(db, after, before),
        "compared": bool(model_thresholds(db)),
    }


def article_themes(db: Session, content_id: int) -> dict[str, Any] | None:
    """The themes of one article. None if it is of a kind that isn't matched."""
    if not singles(db, _summarized(db).filter(Content.id == content_id)):
        return None
    return shown_themes(db, [content_id])[content_id]


def shown_themes(db: Session, content_ids: Collection[int]) -> dict[int, dict[str, Any]]:
    """What the reader sees of the matches of these articles."""
    themes = themes_of(db, content_ids)
    unanswered = set()
    if not model_thresholds(db):
        # The reader's answers are only a fair test of the models if they don't know what
        # a model said. Voluntary answers count in the comparison too.
        questions = ThemeLabelService(db).questions()
        unanswered = {question.content_id for question, _ in questions if question.answer is None}
    shown = {}
    for content_id in content_ids:
        found = themes.get(content_id, [])
        state = "matched" if content_id in themes else "open"
        if content_id in unanswered:
            found, state = [], "hidden"
        shown[content_id] = {
            "state": state,
            "themes": [
                {
                    "slug": match.theme.slug,
                    "name": match.theme.name,
                    "probability": match.probability,
                    "state": match.state,
                }
                for match in found
            ],
        }
    return shown


def overview_lines(result: dict[str, Any]) -> list[str]:
    """The overview as text for the terminal."""

    def named(themes: list[dict[str, Any]], *states: MatchState) -> str:
        return ", ".join(
            f"{t['name']} {_weight(t['probability'], t['state'])}"
            for t in themes
            if t["state"] in states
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
            themes = article["themes"]
            attached = named(themes, MatchState.ACCEPTED, MatchState.ATTACHED)
            lines.append(f"    Themes: {attached or 'none'}")
            if unsure := named(themes, MatchState.UNSURE):
                lines.append(f"    To check: {unsure}")
    if result["websites"]:
        lines += ["", "Originals by website:"]
        lines += [
            f"    {w['website']}: {w['read']} read, {w['not_read']} not read, "
            f"{w['left_out']} left out"
            for w in result["websites"]
        ]
    return lines


def _weight(probability: float | None, state: MatchState) -> str:
    if state is MatchState.ACCEPTED:
        return "(your choice)"
    return "?" if probability is None else f"{probability:.0%}"


def _naive(moment: datetime) -> datetime:
    """As the dates are stored."""
    return moment.astimezone(UTC).replace(tzinfo=None) if moment.tzinfo else moment


def _single_articles(
    db: Session, after: datetime, before: datetime | None
) -> list[tuple[Summary, Content]]:
    rows = _summarized(db).filter(Summary.created_at >= _naive(after))
    if before:
        rows = rows.filter(Summary.created_at < _naive(before))
    return singles(db, rows)


def _summarized(db: Session) -> Any:
    return latest_summaries(db).filter(Content.status == ContentStatus.COMPLETED)


def singles(db: Session, rows: Any) -> list[tuple[Summary, Content]]:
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
        themes = {t.id: Theme(t.id, t.name, t.definition) for t in listed_themes(db)}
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
    """Replace what was stored about an article before, except the reader's decisions."""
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
        db.query(ThemeJudgment).filter_by(content_id=article.content_id, decision=None).delete()
        _upsert(
            db,
            [
                {
                    "content_id": article.content_id,
                    "topic_id": int(topic_id),
                    "probability": reply.probabilities.get(topic_id),
                }
                for topic_id in article.questions
            ],
        )
        db.commit()


def _upsert(db: Session, rows: list[dict[str, Any]]) -> None:
    """Add judgments, or change only the given columns of those that exist."""
    if not rows:
        return
    added = insert(ThemeJudgment).values(rows)
    keys = ["content_id", "topic_id"]
    changed = {column: added.excluded[column] for column in rows[0] if column not in keys}
    db.execute(added.on_conflict_do_update(index_elements=keys, set_=changed))


def listed_themes(db: Session) -> list[Topic]:
    return (
        db.query(Topic)
        .filter(Topic.on_theme_list.is_(True), Topic.status.not_in(HIDDEN_TOPIC_STATUSES))
        .all()
    )


def model_thresholds(db: Session) -> dict[str, Thresholds]:
    """By model, as the comparison stored them."""
    stored = SettingsService(db).get(THRESHOLDS_KEY)
    return {model: Thresholds(**values) for model, values in json.loads(stored or "{}").items()}


def mentioned_by(db: Session, content_ids: Collection[int]) -> dict[int, list[str]]:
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
            # The day of the last moment that still belongs to the period
            NewsOriginal.chosen_on <= (_naive(before) - timedelta.resolution).date(),
        )
    )
    for address, status in rows:
        state = {ContentStatus.COMPLETED: "read", ContentStatus.FILTERED_OUT: "left_out"}
        states[site(address)][state.get(status, "not_read")] += 1
    return [
        {"website": website, **{s: count[s] for s in ("read", "not_read", "left_out")}}
        for website, count in sorted(states.items(), key=lambda item: (-item[1].total(), item[0]))
    ]
