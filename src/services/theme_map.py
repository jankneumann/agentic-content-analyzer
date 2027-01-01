"""What the map of the reader's themes is drawn from: articles with their themes and dates."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from src.models.content import Content, ContentStatus
from src.services.article_types import latest_summaries
from src.services.reader_themes import list_with_areas
from src.services.theme_matching import (
    MatchState,
    mentioned_by,
    model_thresholds,
    shown_themes,
    singles,
)

LIKELY = 0.5  # From this probability, an undecided theme is offered as a suggestion


def theme_map(db: Session, weeks: int, today: date | None = None) -> dict[str, Any]:
    """The list and the articles published in the last weeks, this one included.

    Weeks start on Monday. Which themes appear together, and where and when they are
    written about, follows from the articles, so the page works that out.
    """
    today = today or datetime.now(UTC).date()
    start = today - timedelta(days=today.weekday(), weeks=weeks - 1)
    published = func.coalesce(Content.published_date, Content.ingested_at)
    rows = latest_summaries(db).filter(
        Content.status == ContentStatus.COMPLETED,
        published >= datetime.combine(start, time.min),
        published < datetime.combine(today + timedelta(days=1), time.min),
    )
    contents = [content for _, content in singles(db, rows)]
    ids = [content.id for content in contents]
    shown = shown_themes(db, ids)
    mentions = mentioned_by(db, ids)
    articles = []
    for content in contents:
        found = shown[content.id]["themes"]
        decided = [
            t["slug"] for t in found if t["state"] in (MatchState.ACCEPTED, MatchState.ATTACHED)
        ]
        suggested = [
            t["slug"]
            for t in found
            if t["state"] == MatchState.UNSURE and (t["probability"] or 0) >= LIKELY
        ]
        if decided or suggested:
            articles.append(
                {
                    "content_id": content.id,
                    "title": content.title,
                    "publication": content.publication,
                    "published_on": (content.published_date or content.ingested_at).date(),
                    "mentioned_by": mentions.get(content.id, []),
                    "themes": decided,
                    "suggested": suggested,
                }
            )
    states = [shown[i]["state"] for i in ids]
    return {
        "start": start,
        "weeks": weeks,
        "themes": [
            {"slug": theme.slug, "name": theme.name, "area": theme.area}
            for theme in list_with_areas(db).values()
        ],
        "articles": articles,
        "single_articles": len(ids),
        "not_matched": states.count("open"),
        "hidden": states.count("hidden"),
        "compared": bool(model_thresholds(db)),
    }
