"""The items of the roundups of a period, with the articles they link to."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from src.ingestion.x_bookmarks import expansion_skip_reason
from src.models.article_type import COLLECTIONS
from src.models.content import Content
from src.models.news_original import NewsOriginal
from src.models.summary import Summary, SummaryPoint, SummaryStructure
from src.services.article_types import ArticleTypeService, summarized_articles
from src.services.link_lookup import Lookups, article_address, find_articles, may_open
from src.services.news_ranking import Item
from src.services.theme_candidates import ThemeIndex, embed_texts
from src.utils.numbered_links import number_links

_LINK = re.compile(r"\[([^\]]*)\]\((https?://[^\s<>()\"'\]]+)")


@dataclass(frozen=True)
class Roundups:
    roundups: int
    outdated: list[int]  # Roundups whose summary doesn't have linked items yet
    without_type: int
    links: int
    lookups: Lookups
    items: list[Item]
    vectors: Any  # A row for each item
    interest: Any  # Similarity of each item to the closest theme


async def collect(
    db: Session, after: datetime, before: datetime, seconds: float | None = None
) -> Roundups:
    """Read the items and look up their links, for at most ``seconds``."""
    # A roundup that another one led to isn't followed further
    fetched = {
        content_id
        for (content_id,) in db.query(NewsOriginal.content_id).filter(
            NewsOriginal.content_id.is_not(None), NewsOriginal.chosen_on.is_not(None)
        )
    }
    rows = [(s, c) for s, c in summarized_articles(db, after, before) if c.id not in fetched]
    types = ArticleTypeService(db).types(content for _, content in rows)
    roundups = [(s, c) for s, c in rows if types[c.id] in COLLECTIONS]
    outdated = [content.id for summary, content in roundups if _outdated(summary, content)]
    ready = sorted(
        ((s, c) for s, c in roundups if c.id not in set(outdated)),
        key=lambda row: (row[1].published_date or row[1].ingested_at, row[1].id),
    )

    points = [(point, content) for summary, content in ready for point in _points(summary, content)]
    links = [point.url for point, _ in points if point.url]
    lookups = await find_articles(db, links, seconds=seconds)
    articles = {url: to for url, to in lookups.found.items() if not expansion_skip_reason(to)}
    items = [
        Item(
            content_id=content.id,
            publication=content.publication or content.author or "Unknown",
            day=(content.published_date or content.ingested_at).date(),
            title=point.title,
            detail=point.detail,
            address=articles.get(point.url) if point.url else None,
        )
        for point, content in points
    ]
    vectors = await embed_texts([item.text for item in items])
    themes = await ThemeIndex.build(db)
    return Roundups(
        roundups=len(roundups),
        outdated=outdated,
        without_type=sum(kind is None for kind in types.values()),
        links=len(set(links)),
        lookups=lookups,
        items=items,
        vectors=vectors,
        interest=themes.closeness(vectors),
    )


def stored_articles(db: Session) -> dict[str, int]:
    """The address of every stored article that has one."""
    article = func.coalesce(Content.canonical_id, Content.id)
    rows = db.query(article, Content.source_url).filter(Content.source_url.is_not(None))
    return {
        address: content_id
        for content_id, url in rows.order_by(Content.id.desc())
        if (address := article_address(url))
    }


def _outdated(summary: Summary, content: Content) -> bool:
    if summary.structure != SummaryStructure.NEWS:
        return True
    if any(point.get("url") for point in summary.points or []):
        return False
    return bool(number_links(content.markdown_content or "")[1])


def _points(summary: Summary, content: Content) -> list[SummaryPoint]:
    """The items of a roundup, without the links that must not be opened."""
    names: dict[str, list[str]] = defaultdict(list)
    for text, url in _LINK.findall(content.markdown_content or ""):
        names[url.rstrip(".,;:")].append(text)
    points = [SummaryPoint.model_validate(point) for point in summary.points or []]
    for point in points:
        if point.url and not may_open(point.url, names[point.url]):
            point.url = None
    return points
