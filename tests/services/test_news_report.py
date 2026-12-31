"""The report on news from roundups, on real PostgreSQL with stubbed embeddings."""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.models.article_type import ContentType
from src.models.content import Content, ContentSource
from src.models.topic import TopicStatus
from src.services import news_report
from src.services.link_lookup import Lookups
from src.services.news_report import build_report, report_text
from src.services.theme_list import ThemeListService
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

PERIOD = datetime(2026, 12, 10), datetime(2026, 12, 12)


@pytest.fixture(autouse=True)
def embeddings(db_session, monkeypatch):
    """Texts about a model point one way, all others another."""
    db_session.autoflush = False  # as in production

    async def embed(texts):
        return [[1, 0] if "model" in text.lower() else [0, 1] for text in texts]

    provider = MagicMock(embed_batch=embed)
    monkeypatch.setattr("src.services.embedding.get_embedding_provider", lambda: provider)


def roundup(db, publication, *points, structure="news", text="", kind="aggregator"):
    content = ContentFactory(
        publication=publication,
        published_date=datetime(2026, 12, 11),
        source_type=ContentSource.GMAIL,
        source_url=None,
        markdown_content=text,
    )
    points = [{"title": title, "url": url} for title, url in points]
    SummaryFactory(content=content, structure=structure, points=points)
    if kind:
        db.add(ContentType(content_id=content.id, reader_type=kind))
    db.flush()
    return content


@pytest.mark.asyncio
async def test_report(db_session):
    ThemeListService(db_session).create_theme("Models", definition="", status=TopicStatus.ACTIVE)
    stored = ContentFactory(
        source_url="https://www.blog.example/stored?utm_source=x", source_type=ContentSource.WEBPAGE
    )
    roundup(
        db_session,
        "Daily",
        ("New model", "https://lab.example/model"),
        ("Prices", "https://blog.example/stored"),
        ("Share", "https://blog.example/other"),
        text="[Share this](https://blog.example/other)",
    )
    roundup(db_session, "Weekly", ("A model appears", "https://press.example/model"))
    old = roundup(db_session, "Old", structure=None, text="https://a.example", kind="mixed")
    unlinked = roundup(db_session, "Old", ("No link stored", None), text="https://a.example")
    roundup(db_session, "Essay", kind="single")
    roundup(db_session, "Unknown", kind=None)
    before = db_session.query(Content).count()

    report = await build_report(db_session, *PERIOD)

    assert (report.roundups, report.outdated) == (4, [old.id, unlinked.id])
    assert report.without_type == 1
    (day,) = report.days
    assert (day.issues, day.items, day.news, day.stored, day.without_link) == (2, 4, 3, 1, 1)
    assert [(n.title, n.publications, n.interest) for n in day.chosen] == [
        ("New model", ["Daily", "Weekly"], 1.0)
    ]
    assert db_session.query(Content).count() == before

    text = report_text(report)
    assert "4 roundups, 4 items, 3 different news, 1 of them in several publications." in text
    assert f"summarize run --content-id {old.id} --content-id {unlinked.id} --force" in text
    assert "| 2026-12-11 | 2 | 4 | 3 | 1 | 1 | 1 | 1 | 1 |" in text
    assert f"already stored as {stored.id}" not in text  # Only one publication has it
    assert "not looked up yet" not in text


@pytest.mark.asyncio
async def test_report_says_what_is_missing(db_session, monkeypatch):
    roundup(db_session, "Daily", ("News", "https://click.mail.example/1"))
    monkeypatch.setattr(news_report, "find_articles", AsyncMock(return_value=Lookups({}, 0, 1)))
    text = report_text(await build_report(db_session, *PERIOD))
    assert "**1 links are not looked up yet**" in text


@pytest.mark.asyncio
async def test_report_without_roundups(db_session):
    assert "0 roundups, 0 items" in report_text(await build_report(db_session, *PERIOD))
