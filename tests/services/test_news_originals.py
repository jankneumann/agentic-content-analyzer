"""Choosing originals, taking them in and passing them on, on real PostgreSQL."""

from datetime import UTC, date, datetime
from unittest.mock import MagicMock

import pytest

from src.models.article_type import ContentType
from src.models.content import ContentSource, ContentStatus
from src.models.news_original import NewsOriginal
from src.services.news_originals import choose, digest_items, mentions, take_in
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

DAY = datetime(2026, 12, 11, tzinfo=UTC), datetime(2026, 12, 12, tzinfo=UTC)
NEXT = datetime(2026, 12, 12, tzinfo=UTC), datetime(2026, 12, 13, tzinfo=UTC)
LONG = "word " * 200


@pytest.fixture(autouse=True)
def embeddings(db_session, monkeypatch):
    """Every text points its own way, except that "Model" is always the same news."""
    db_session.autoflush = False  # as in production
    seen: list[str] = []

    async def embed(texts):
        rows = []
        for text in texts:
            name = "Model" if text.startswith("Model") else text
            if name not in seen:
                seen.append(name)
            rows.append([float(i == seen.index(name)) for i in range(50)])
        return rows

    provider = MagicMock(embed_batch=embed)
    monkeypatch.setattr("src.services.embedding.get_embedding_provider", lambda: provider)


def roundup(db, publication, *points, day=11):
    content = ContentFactory(
        publication=publication,
        published_date=datetime(2026, 12, day, 8),
        source_type=ContentSource.GMAIL,
        source_url=None,
        markdown_content="",
        status=ContentStatus.COMPLETED,
    )
    points = [{"title": title, "url": url} for title, url in points]
    SummaryFactory(content=content, structure="news", points=points)
    db.add(ContentType(content_id=content.id, reader_type="aggregator"))
    db.flush()
    return content


def fetched(url, text=LONG, **values):
    """An article as the ingestion of an address leaves it."""
    return ContentFactory(
        **{
            "source_type": ContentSource.WEBPAGE,
            "source_url": url,
            "publication": None,
            "published_date": None,
            "markdown_content": text,
            "status": ContentStatus.PARSED,
            "metadata_json": None,
            **values,
        }
    )


def summarized(content):
    content.status = ContentStatus.COMPLETED
    return SummaryFactory(content=content)


def rows(db):
    return {row.address: row for row in db.query(NewsOriginal)}


@pytest.mark.asyncio
async def test_choice_is_remembered_and_the_limit_counts_all_runs(db_session):
    daily = roundup(
        db_session,
        "Daily",
        ("Model", "https://www.lab.example/model?utm_source=x"),
        ("Second", "https://blog.example/2"),
        ("Feed", "https://blog.example/feed.xml"),
        ("Text only", None),
    )
    weekly = roundup(db_session, "Weekly", ("Model again", "https://press.example/model"))

    # News in two publications comes first, with the "www." its link had
    assert await choose(db_session, *DAY, per_day=1) == ["https://www.lab.example/model"]
    row = rows(db_session)["https://lab.example/model"]
    assert (row.chosen_on, row.content_id) == (date(2026, 12, 11), None)
    assert row.mentions == [
        {"content_id": daily.id, "title": "Model"},
        {"content_id": weekly.id, "title": "Model again"},
    ]

    assert await choose(db_session, *DAY, per_day=1) == ["https://www.lab.example/model"]
    assert len(rows(db_session)) == 1
    assert len(rows(db_session)["https://lab.example/model"].mentions) == 2

    # What was left over can still be chosen the next day
    late = roundup(db_session, "Late", ("Model, more", "https://late.example/model"), day=12)
    assert await choose(db_session, *NEXT, per_day=5) == ["https://blog.example/2"]
    assert rows(db_session)["https://lab.example/model"].mentions[-1]["content_id"] == late.id


@pytest.mark.asyncio
async def test_a_stored_article_is_used_and_not_fetched(db_session):
    issue = roundup(db_session, "Daily", ("Known", "https://blog.example/known"))
    stored = fetched("https://www.blog.example/known/", published_date=datetime(2026, 12, 11))
    summarized(stored)
    db_session.flush()

    assert await choose(db_session, *DAY) == []
    row = rows(db_session)["https://blog.example/known"]
    assert (row.content_id, row.chosen_on) == (stored.id, None)
    assert [i.content_id for i in digest_items(db_session, [issue.id], *DAY)] == [stored.id]
    # It was in the digest of its own day
    assert digest_items(db_session, [issue.id], *NEXT) == []


@pytest.mark.asyncio
async def test_an_original_that_is_a_roundup_is_not_followed_or_used(db_session):
    issue = roundup(db_session, "Daily", ("List of links", "https://list.example/1"))
    await choose(db_session, *DAY)
    original = roundup(db_session, "List", ("Deeper", "https://deep.example/1"))
    original.source_url = "https://list.example/1"
    db_session.flush()

    assert await choose(db_session, *DAY) == []
    assert list(rows(db_session)) == ["https://list.example/1"]
    assert digest_items(db_session, [issue.id], *DAY) == []
    assert mentions(db_session, [issue.id, original.id]) == {}


@pytest.mark.asyncio
async def test_take_in_gives_a_date_and_a_name_and_rejects_empty_pages(db_session):
    roundup(
        db_session,
        "Daily",
        *((name, f"https://blog.example/{name}") for name in ("dated", "undated", "later", "wall")),
        ("Missing", "https://blog.example/missing"),
    )
    await choose(db_session, *DAY)
    dated = fetched("https://blog.example/dated", metadata_json={"page_date": "2026-12-09"})
    undated = fetched("https://blog.example/undated", metadata_json={"page_date": "unclear"})
    later = fetched("https://blog.example/later", metadata_json={"page_date": "2026-12-30"})
    wall = fetched("https://blog.example/wall", text="Subscribe to read this")
    db_session.flush()

    expected = [dated.id, undated.id, later.id]
    assert sorted(take_in(db_session, *DAY)) == expected
    assert dated.published_date == datetime(2026, 12, 9)
    assert undated.published_date == later.published_date == datetime(2026, 12, 11)
    assert dated.publication == "blog.example"
    assert wall.status == ContentStatus.FAILED
    assert rows(db_session)["https://blog.example/missing"].content_id is None

    # Fetched too late for their digest, they get a summary with the next day's
    assert sorted(take_in(db_session, *NEXT)) == expected
    for content in (dated, undated, later):
        summarized(content)
    db_session.flush()
    assert take_in(db_session, *NEXT) == []


@pytest.mark.asyncio
async def test_digest_gets_ready_originals_of_its_own_articles(db_session):
    issue = roundup(
        db_session,
        "Daily",
        ("Ready", "https://blog.example/ready"),
        ("Not ready", "https://blog.example/slow"),
        ("Own", "https://blog.example/own"),
    )
    other = roundup(db_session, "Other", ("Elsewhere", "https://blog.example/other"))
    await choose(db_session, *DAY)
    ready, slow, own, elsewhere = (
        fetched(f"https://blog.example/{name}") for name in ("ready", "slow", "own", "other")
    )
    db_session.flush()
    take_in(db_session, *DAY)
    summary = summarized(ready)
    summarized(own)
    summarized(elsewhere)
    db_session.flush()

    (item,) = digest_items(db_session, [issue.id, own.id], *DAY)
    assert (item.content_id, item.summary_id) == (ready.id, summary.id)
    assert item.selection_date == datetime(2026, 12, 11)
    # Mentioned again the next day: it was in the digest before
    assert digest_items(db_session, [issue.id], *NEXT) == []

    everything = [issue.id, ready.id, slow.id, own.id, elsewhere.id]
    assert mentions(db_session, everything) == {
        ready.id: [(issue.id, "Ready")],
        own.id: [(issue.id, "Own")],
    }
    assert other.id not in everything
