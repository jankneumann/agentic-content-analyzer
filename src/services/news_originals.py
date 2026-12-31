"""Read news from roundups in the original: choose, take in, and pass on to the digest."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from src.models.article_type import COLLECTIONS
from src.models.content import Content, ContentStatus
from src.models.news_original import NewsOriginal
from src.models.query import ResolvedContentItem
from src.models.summary import Summary
from src.services.article_types import ArticleTypeService, latest_summaries
from src.services.link_lookup import site
from src.services.news_ranking import PER_DAY, WINDOW, News, rank_days
from src.services.roundups import collect, stored_articles
from src.utils.logging import get_logger

logger = get_logger(__name__)

MIN_WORDS = 100  # Shorter pages are a paywall, an error or a cookie notice
_EARLIER = WINDOW - timedelta(days=1)


async def choose(
    db: Session,
    start: datetime,
    end: datetime,
    per_day: int = PER_DAY,
    seconds: float | None = None,
) -> list[str]:
    """Choose what to read for the days of a period; the addresses still to fetch.

    Remembers the choice, so that a second run for a day doesn't choose more. Commits.
    """
    first, last = _days(start, end)
    _link_fetched(db, first)
    found = await collect(db, start - _EARLIER, end, seconds)
    chosen_before = _chosen_days(db)
    used = Counter(chosen_before.values())
    days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    stored = stored_articles(db)
    _, news = rank_days(
        found.items,
        found.vectors,
        found.interest,
        stored,
        per_day={day: max(0, per_day - used[day]) for day in days},
        chosen_before=chosen_before,
    )
    _remember(db, news, {*chosen_before, *stored})
    db.commit()
    waiting = db.query(NewsOriginal.address).filter(
        NewsOriginal.chosen_on.between(first, last), NewsOriginal.content_id.is_(None)
    )
    www = found.lookups.www
    return [www.get(address, address) for (address,) in waiting.order_by(NewsOriginal.id)]


def take_in(db: Session, start: datetime, end: datetime) -> list[int]:
    """Prepare fetched originals for their summary; the articles to summarize. Commits.

    Includes those of the days before that were fetched too late for their digest.
    """
    first, last = _days(start, end)
    _link_fetched(db, first)
    rows = (
        db.query(NewsOriginal, Content)
        .join(Content, NewsOriginal.content_id == Content.id)
        .filter(
            NewsOriginal.chosen_on.between(first - _EARLIER, last),
            Content.status == ContentStatus.PARSED,
        )
        .order_by(NewsOriginal.id)
    )
    ready = []
    for original, content in rows:
        if len((content.markdown_content or "").split()) < MIN_WORDS:
            content.status = ContentStatus.FAILED
            content.error_message = "The page has too little text to be the article"
            continue
        content.publication = content.publication or site(original.address)
        content.published_date = content.published_date or _published(content, original.chosen_on)
        ready.append(content.id)
    db.commit()
    return ready


def digest_items(
    db: Session, content_ids: Collection[int], start: datetime, end: datetime
) -> list[ResolvedContentItem]:
    """The originals to add to a digest of these articles.

    Only news of this period: other originals were in the digest of an earlier one.
    """
    first, last = _days(start, end)
    mentioned = _mentioned(
        db,
        content_ids,
        or_(
            NewsOriginal.chosen_on.between(first, last),
            and_(Content.published_date >= _naive(start), Content.published_date < _naive(end)),
        ),
    )
    summaries = _summaries(db, mentioned)
    return [
        ResolvedContentItem(
            content_id=content.id,
            summary_id=summary.id,
            source_type=content.source_type,
            title=content.title,
            publication=content.publication,
            selection_date=content.published_date,
        )
        for content_id in mentioned
        if content_id not in content_ids and content_id in summaries
        for summary, content in [summaries[content_id]]
        if content.published_date
    ]


def mentions(db: Session, content_ids: Collection[int]) -> dict[int, list[tuple[int, str]]]:
    """For each original among these articles, the roundups among them and their item."""
    found = _mentioned(db, content_ids, NewsOriginal.content_id.in_(content_ids))
    readable = _summaries(db, found)
    return {original: items for original, items in found.items() if original in readable}


def _days(start: datetime, end: datetime) -> tuple[date, date]:
    return _naive(start).date(), (_naive(end) - timedelta(microseconds=1)).date()


def _naive(moment: datetime) -> datetime:
    """As the publication dates are stored."""
    return moment.astimezone(UTC).replace(tzinfo=None) if moment.tzinfo else moment


def _chosen_days(db: Session) -> dict[str, date]:
    rows = db.query(NewsOriginal.address, NewsOriginal.chosen_on)
    return {address: day for address, day in rows.filter(NewsOriginal.chosen_on.is_not(None))}


def _link_fetched(db: Session, first: date) -> None:
    missing = (
        db.query(NewsOriginal)
        .filter(NewsOriginal.content_id.is_(None), NewsOriginal.chosen_on >= first - _EARLIER)
        .all()
    )
    if missing:
        stored = stored_articles(db)
        for original in missing:
            original.content_id = stored.get(original.address)
        db.flush()


def _remember(db: Session, news: Iterable[News], known: Collection[str]) -> None:
    """Store which news has an original, and what mentions it."""
    originals = {}
    for one in news:
        if not one.chosen_on and not one.stored_id:
            continue
        # Another item can link to a different article about the same news
        address = next((i.address for i in one.items if i.address in known), one.address)
        originals[address] = one
    rows = {
        row.address: row
        for row in db.query(NewsOriginal).filter(NewsOriginal.address.in_(originals))
    }
    for address, one in originals.items():
        row = rows.get(address)
        if row is None:
            row = NewsOriginal(address=address, chosen_on=one.chosen_on, mentions=[])
            db.add(row)
        row.content_id = row.content_id or one.stored_id
        new = [{"content_id": i.content_id, "title": i.title} for i in one.items]
        row.mentions = [*row.mentions, *(m for m in new if m not in row.mentions)]
    db.flush()


def _published(content: Content, chosen_on: date) -> datetime:
    """The date the page states, but not later than the news about it."""
    latest = datetime.combine(chosen_on, datetime.min.time())
    try:
        stated = datetime.fromisoformat((content.metadata_json or {})["page_date"])
    except (KeyError, TypeError, ValueError):
        return latest
    return min(_naive(stated), latest)


def _mentioned(
    db: Session, content_ids: Collection[int], condition: object
) -> dict[int, list[tuple[int, str]]]:
    """Originals and their mentions by the given articles."""
    rows = (
        db.query(NewsOriginal)
        .join(Content, NewsOriginal.content_id == Content.id)
        .filter(condition)
        .order_by(NewsOriginal.id)
    )
    found: dict[int, list[tuple[int, str]]] = {}
    for row in rows:
        items = [
            (m["content_id"], m["title"])
            for m in row.mentions
            if m["content_id"] in content_ids and m["content_id"] != row.content_id
        ]
        if items:
            found.setdefault(row.content_id, []).extend(items)
    return found


def _summaries(db: Session, content_ids: Collection[int]) -> dict[int, tuple[Summary, Content]]:
    """Summaries of articles that are one text; a roundup can't stand in for its items."""
    rows = (
        latest_summaries(db)
        .filter(Content.id.in_(content_ids), Content.status == ContentStatus.COMPLETED)
        .all()
    )
    types = ArticleTypeService(db).types(content for _, content in rows)
    return {c.id: (s, c) for s, c in rows if types[c.id] not in COLLECTIONS}
