"""Where the links of newsletters lead."""

import base64
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from src.models.link_destination import LinkDestination
from src.services import link_lookup
from src.services.link_lookup import (
    article_address,
    contained_address,
    find_articles,
    is_redirect,
    may_open,
)

ARTICLE = "https://news.example/story"


def encoded(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


@pytest.mark.parametrize(
    ("url", "address"),
    [
        ("http://www.News.example/story/?utm_source=a&ref=b#top", ARTICLE),
        ("https://news.example/item?id=7&mc_cid=x", "https://news.example/item?id=7"),
        ("https://arxiv.org/pdf/2612.01234v2", "https://arxiv.org/abs/2612.01234"),
        ("https://open.substack.com/pub/Ada/p/essay?r=1", "https://ada.substack.com/p/essay"),
        ("https://ada.substack.com/p/essay?r=1", "https://ada.substack.com/p/essay"),
        ("mailto:ada@news.example", None),
    ],
)
def test_one_address_for_every_link_to_an_article(url, address):
    assert article_address(url) == address


@pytest.mark.parametrize(
    ("url", "inner"),
    [
        (
            "https://tracking.mail.example/CL0/https:%2F%2Fnews.example%2Fstory/1/01-0/sig=4",
            ARTICLE,
        ),
        (
            f"https://substack.com/redirect/2/{encoded(json.dumps({'e': ARTICLE}))}.c2lnbmF0dXJl",
            ARTICLE,
        ),
        (f"https://click.kit-mail3.com/abc/def/{encoded(ARTICLE)}", ARTICLE),
        ("https://www.google.com/url?q=https%3A%2F%2Fnews.example%2Fstory&sa=D", ARTICLE),
        ("https://link.mail.beehiiv.com/ss/c/u001.Zm9vYmFyYmF6cXV4Zm9v", None),
    ],
)
def test_addresses_inside_tracking_links(url, inner):
    assert is_redirect(url)
    assert contained_address(url) == inner


def test_ordinary_websites_are_not_opened():
    for url in (ARTICLE, "https://go.dev/blog", "https://links.example", "https://openai.com/url"):
        assert not is_redirect(url)


@pytest.mark.parametrize(
    ("url", "text", "allowed"),
    [
        (ARTICLE, "Subscribe to cable? Fewer people than ever do", True),
        ("https://news.example/shareholders-sue", "Shareholders sue", True),
        ("https://click.mail.example/x", "Unsubscribe", False),
        ("https://click.mail.example/x", "Manage your subscription", False),
        ("https://mail.example/unsubscribe?id=1", "here", False),
        ("https://x.com/intent/tweet?url=a", "Tweet", False),
        ("https://news.example/login", "Read", False),
    ],
)
def test_links_that_are_never_opened(url, text, allowed):
    assert may_open(url, [text]) is allowed


@pytest.fixture
def web(monkeypatch):
    """Answers requests by path and records them; ``pages`` maps a path to a redirect."""
    pages, opened = {}, []

    def handle(request):
        opened.append(str(request.url))
        target = pages.get(request.url.path)
        return httpx.Response(302, headers={"Location": target}) if target else httpx.Response(404)

    client = httpx.AsyncClient

    async def public(url):
        if "internal" in url:
            raise ValueError("private")

    monkeypatch.setattr(
        link_lookup.httpx,
        "AsyncClient",
        lambda **kwargs: client(transport=httpx.MockTransport(handle), **kwargs),
    )
    monkeypatch.setattr(link_lookup, "validate_url", public)
    return pages, opened


@pytest.mark.asyncio
async def test_only_tracking_links_are_opened(db_session, web):
    pages, opened = web
    pages["/a"] = "https://click.mail.example/b"
    pages["/b"] = f"{ARTICLE}?utm_source=x"
    pages["/leave"] = "https://mail.example/unsubscribe"
    links = [f"http://click.mail.example/{name}" for name in ("a", "leave", "gone")]

    result = await find_articles(db_session, [*links, ARTICLE])

    assert result.found == {links[0]: ARTICLE, ARTICLE: ARTICLE}
    assert (result.failed, result.waiting) == (1, 0)
    assert sorted(opened) == [
        f"https://click.mail.example/{name}" for name in ("a", "b", "gone", "leave")
    ]

    # Nothing is opened twice, not even what failed today
    again = await find_articles(db_session, links)
    assert again.found == {links[0]: ARTICLE}
    assert len(opened) == 4


@pytest.mark.asyncio
async def test_private_addresses_are_not_opened(db_session, web):
    _, opened = web
    result = await find_articles(db_session, ["https://click.internal.example/a"])
    assert (result.found, result.failed, opened) == ({}, 1, [])


@pytest.mark.asyncio
async def test_the_limit_counts_all_runs_of_a_day(db_session, web):
    pages, opened = web
    links = [f"https://click.mail.example/{i}" for i in range(5)]
    pages.update({f"/{i}": f"{ARTICLE}/{i}" for i in range(5)})

    assert (await find_articles(db_session, links, limit=3)).waiting == 2
    assert (await find_articles(db_session, links, limit=3)).waiting == 2
    assert len(opened) == 3

    db_session.query(LinkDestination).update(
        {"looked_up_at": datetime.now(UTC) - timedelta(days=1)}
    )
    result = await find_articles(db_session, links, limit=3)
    assert (len(result.found), result.waiting, len(opened)) == (5, 0, 5)


@pytest.mark.asyncio
async def test_failures_are_tried_on_three_days(db_session, web):
    _, opened = web
    for _ in range(5):
        result = await find_articles(db_session, ["https://click.mail.example/gone"])
        assert (result.failed, result.waiting) == (1, 0)
        db_session.query(LinkDestination).update(
            {"looked_up_at": datetime.now(UTC) - timedelta(days=1)}
        )
    assert len(opened) == 3


@pytest.mark.parametrize(
    "url",
    [
        "https://youtu.be/dQw4w9WgXcQ?t=3",
        "https://www.youtube.com/watch?feature=share&v=dQw4w9WgXcQ",
        "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
    ],
)
def test_a_video_has_one_address(url):
    assert article_address(url) == "https://youtube.com/watch?v=dQw4w9WgXcQ"


@pytest.mark.asyncio
async def test_remembers_where_www_is_needed(db_session):
    lookups = await find_articles(
        db_session, ["https://www.lab.example/a?utm_source=x", "https://blog.example/b"]
    )
    assert lookups.www == {"https://lab.example/a": "https://www.lab.example/a"}


@pytest.mark.asyncio
async def test_stops_when_the_time_is_over(db_session):
    lookups = await find_articles(db_session, ["https://click.mail.example/1"], seconds=0)
    assert (lookups.found, lookups.failed, lookups.waiting) == ({}, 0, 1)
