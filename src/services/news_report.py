"""Show which news from roundups would be read in the original, without adding anything."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from src.config.sources import load_sources_config
from src.models.article_type import COLLECTIONS
from src.models.content import Content, ContentSource
from src.models.summary import Summary, SummaryPoint, SummaryStructure
from src.services.article_types import ArticleTypeService, summarized_articles
from src.services.link_lookup import (
    LOOKUPS_PER_DAY,
    Lookups,
    article_address,
    find_articles,
    may_open,
    site,
)
from src.services.news_ranking import (
    PER_DAY,
    SAME_NEWS,
    Day,
    Item,
    News,
    Website,
    rank_days,
    suggest_websites,
)
from src.services.theme_candidates import ThemeIndex, embed_texts
from src.utils.numbered_links import number_links

_LINK = re.compile(r"\[([^\]]*)\]\((https?://[^\s<>()\"'\]]+)")
_SUBSCRIBED = (ContentSource.RSS, ContentSource.GMAIL, ContentSource.SUBSTACK, ContentSource.BLOG)
_PAIRS = 20


@dataclass(frozen=True)
class Report:
    roundups: int
    outdated: list[int]  # Roundups whose summary doesn't have linked items yet
    without_type: int
    links: int
    lookups: Lookups
    days: list[Day]
    news: list[News]
    websites: list[Website]
    same_news: float


async def build_report(
    db: Session, after: datetime, before: datetime, same_news: float = SAME_NEWS
) -> Report:
    rows = summarized_articles(db, after, before)
    types = ArticleTypeService(db).types(content for _, content in rows)
    roundups = [(s, c) for s, c in rows if types[c.id] in COLLECTIONS]
    outdated = [content.id for summary, content in roundups if _outdated(summary, content)]
    ready = sorted(
        ((s, c) for s, c in roundups if c.id not in set(outdated)),
        key=lambda row: (row[1].published_date or row[1].ingested_at, row[1].id),
    )

    points = [(point, content) for summary, content in ready for point in _points(summary, content)]
    links = [point.url for point, _ in points if point.url]
    lookups = await find_articles(db, links)
    items = [
        Item(
            content_id=content.id,
            publication=content.publication or content.author or "Unknown",
            day=(content.published_date or content.ingested_at).date(),
            title=point.title,
            detail=point.detail,
            address=lookups.found.get(point.url) if point.url else None,
        )
        for point, content in points
    ]
    vectors = await embed_texts([item.text for item in items])
    themes = await ThemeIndex.build(db)
    days, news = rank_days(
        items, vectors, themes.closeness(vectors), _stored(db), same_news=same_news
    )
    return Report(
        roundups=len(roundups),
        outdated=outdated,
        without_type=sum(kind is None for kind in types.values()),
        links=len(set(links)),
        lookups=lookups,
        days=days,
        news=news,
        websites=suggest_websites(items, _sources(db)),
        same_news=same_news,
    )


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


def _stored(db: Session) -> dict[str, int]:
    rows = db.query(Content.id, Content.source_url).filter(Content.source_url.is_not(None))
    return {
        address: content_id
        for content_id, url in rows.order_by(Content.id.desc())
        if (address := article_address(url))
    }


def _sources(db: Session) -> set[str]:
    """The websites articles already come from, other than those saved one by one."""
    urls = [getattr(source, "url", None) for source in load_sources_config().sources]
    rows = (
        db.query(Content.source_url)
        .filter(
            Content.source_url.is_not(None),
            Content.source_type.in_(_SUBSCRIBED),
        )
        .distinct()
    )
    return {name for url in [*urls, *(url for (url,) in rows)] if url and (name := site(url))}


def report_text(report: Report) -> str:
    """The report as Markdown."""
    chosen = sum(len(day.chosen) for day in report.days)
    repeated = [news for news in report.news if len(news.publications) > 1]
    lines = [
        "# News from roundups",
        "",
        f"{report.roundups} roundups, {sum(day.items for day in report.days)} items, "
        f"{len(report.news)} different news, {len(repeated)} of them in several publications. "
        f"{chosen} would be opened, at most {PER_DAY} a day.",
        "",
        f"The items have {report.links} links. {report.lookups.failed} lead nowhere.",
    ]
    if report.lookups.waiting:
        lines += [
            "",
            f"**{report.lookups.waiting} links are not looked up yet**, because only "
            f"{LOOKUPS_PER_DAY} a day are opened. Run this again tomorrow. Until then their "
            "items count as having no link.",
        ]
    if report.without_type:
        lines += [
            "",
            f"**{report.without_type} articles have no type yet**, so roundups can be missing. "
            "Recognize them in the web app under Article Types.",
        ]
    if report.outdated:
        ids = " ".join(f"--content-id {content_id}" for content_id in report.outdated)
        lines += [
            "",
            f"**{len(report.outdated)} roundups are missing here**, because their summaries don't "
            "have linked items yet. Summarize them again:",
            "",
            f"    aca summarize run {ids} --force-reprocess --wait --timeout 3600",
        ]

    lines += [
        "",
        "## Days",
        "",
        "| Day | Roundups | Items | News | In several publications | Already stored | No link "
        "| To choose from | Opened |",
        "|---|---|---|---|---|---|---|---|---|",
        *(
            f"| {d.day} | {d.issues} | {d.items} | {d.news} | {d.repeated} | {d.stored} "
            f"| {d.without_link} | {d.candidates} | {len(d.chosen)} |"
            for d in report.days
        ),
        "",
        "## News in several publications",
        "",
        *(_news_line(n) for n in sorted(repeated, key=lambda n: -len(n.publications))),
        "",
        "## Are the right items joined?",
        "",
        f"Items with other links are joined from a similarity of {report.same_news:.2f}. "
        "Joined, the least similar first:",
        "",
        *_joined(report.news),
        "",
        "Kept apart, the most similar first:",
        "",
        *_apart(report.news),
        "",
        "## Websites to consider as sources",
        "",
        *(
            f"- {w.site}: {w.articles} articles, linked by {', '.join(w.publications)} "
            f"([example]({w.example}))"
            for w in report.websites
        ),
        "",
        "## What would be opened",
    ]
    for day in report.days:
        lines += ["", f"### {day.day}", "", *(_news_line(news) for news in day.chosen)]
    return "\n".join(lines)


def _news_line(news: News) -> str:
    title = f"[{news.title}]({news.address})" if news.address else news.title
    stored = f", already stored as {news.stored_id}" if news.stored_id else ""
    return (
        f"- {title}: {', '.join(news.publications)} (theme similarity {news.interest:.2f}{stored})"
    )


def _joined(all_news: list[News]) -> list[str]:
    pairs = [(value, item, news) for news in all_news for value, item in news.joined_at]
    pairs.sort(key=lambda pair: pair[0])
    return [f"- {value:.2f}: {item.title} + {news.title}" for value, item, news in pairs[:_PAIRS]]


def _apart(all_news: list[News]) -> list[str]:
    pairs = [(*news.closest, news) for news in all_news if news.closest]
    pairs.sort(key=lambda pair: -pair[0])
    return [f"- {value:.2f}: {news.title} / {near.title}" for value, near, news in pairs[:_PAIRS]]
