"""Matching articles to themes, on real PostgreSQL."""

import json
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.config.models import Provider
from src.models.article_type import ContentType
from src.models.content import ContentStatus
from src.models.news_original import NewsOriginal
from src.models.summary import Summary
from src.models.theme_label import ThemeQuestion
from src.models.theme_match import ThemeJudgment, ThemeMatchRun
from src.models.topic import TopicStatus
from src.services import theme_matching as tm
from src.services.decisions import Decisions
from src.services.settings_service import SettingsService
from src.services.theme_candidates import ThemeIndex
from src.services.theme_comparison import THRESHOLDS_KEY
from src.services.theme_list import ThemeListError, ThemeListService, ThemeNotFoundError
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

AFTER, BEFORE = datetime(2026, 12, 11), datetime(2026, 12, 12)


class Router:
    """Gives every theme the probability set for it; fails for the titles in ``broken``."""

    def __init__(self, **said):
        self.said = said
        self.model = "m"
        self.broken = set()
        self.asked = []

    async def decide(self, model, text, questions):
        title = json.loads(text)["title"]
        self.asked.append(title)
        if title in self.broken:
            raise RuntimeError("down")
        said = {
            key: p
            for key, question in questions.items()
            for name, p in self.said.items()
            if f'"{name}"' in question and p is not None
        }
        refused = frozenset(questions) - said.keys()
        return Decisions(said, refused, self.model, Provider.OPENAI, 100, 0, 0.001)


@pytest.fixture
def db(db_session, monkeypatch):
    db_session.autoflush = False  # as in production

    @contextmanager
    def get_db():
        yield db_session

    async def embed(texts):
        return [[1.0, 0.0] for _ in texts]

    provider = MagicMock(embed_batch=embed)
    monkeypatch.setattr("src.services.embedding.get_embedding_provider", lambda: provider)
    monkeypatch.setattr(tm, "get_db", get_db)
    return db_session


@pytest.fixture
def themes(db):
    service = ThemeListService(db)
    made = {n: service.create_theme(n, status=TopicStatus.ACTIVE) for n in ("Agents", "Chips")}
    db.flush()
    return made


def article(db, title, kind="single", summarized=datetime(2026, 12, 11, 8), **values):
    content = ContentFactory(title=title, status=ContentStatus.COMPLETED, **values)
    SummaryFactory(content=content, key_themes=[], created_at=summarized)
    if kind:
        db.add(ContentType(content_id=content.id, reader_type=kind))
    db.flush()
    return content


def proven(db, **models):
    SettingsService(db).set(THRESHOLDS_KEY, json.dumps(models))
    db.flush()


def states(db, content):
    found = tm.themes_of(db, [content.id])[content.id]
    return [(match.theme.name, match.probability, match.state.value) for match in found]


@pytest.mark.asyncio
async def test_only_single_articles_are_matched_and_only_once(db, themes):
    original = article(db, "Original")
    roundup = article(db, "Roundup", kind="aggregator")
    article(db, "Mixed", kind="mixed")
    article(db, "No type yet", kind=None)
    article(db, "Earlier", summarized=datetime(2026, 12, 10))
    router = Router(Agents=0.9, Chips=0.1)

    assert await tm.match_articles(AFTER, BEFORE, router) == tm.Matched(1, 0)
    assert router.asked == ["Original"]
    stored = {(j.content_id, j.topic_id): j.probability for j in db.query(ThemeJudgment)}
    assert stored == {
        (original.id, themes["Agents"].id): 0.9,
        (original.id, themes["Chips"].id): 0.1,
    }
    assert roundup.id not in tm.themes_of(db, [original.id, roundup.id])

    assert await tm.match_articles(AFTER, BEFORE, router) == tm.Matched(0, 0)
    assert router.asked == ["Original"]


@pytest.mark.asyncio
async def test_a_failed_article_is_tried_again_and_the_others_are_kept(db, themes):
    article(db, "Good")
    article(db, "Bad")
    router = Router(Agents=0.9, Chips=0.1)
    router.broken = {"Bad"}
    assert await tm.match_articles(AFTER, BEFORE, router) == tm.Matched(1, 1, "RuntimeError: down")
    router.broken = set()
    assert await tm.match_articles(AFTER, BEFORE, router) == tm.Matched(1, 0)
    assert sorted(router.asked) == ["Bad", "Bad", "Good"]


@pytest.mark.asyncio
async def test_a_failed_theme_search_does_not_stop_the_others(db, themes, monkeypatch):
    article(db, "Bad", metadata_json={"broken": True})
    article(db, "Good")
    search = ThemeIndex.candidates

    async def candidates(self, summary, areas):
        if (summary.content.metadata_json or {}).get("broken"):
            raise OSError("no embedding")
        return await search(self, summary, areas)

    monkeypatch.setattr(ThemeIndex, "candidates", candidates)
    router = Router(Agents=0.9, Chips=0.1)
    done = await tm.match_articles(AFTER, BEFORE, router)
    assert done == tm.Matched(1, 1, "OSError: no embedding")
    assert router.asked == ["Good"]


@pytest.mark.asyncio
async def test_a_new_summary_replaces_the_judgments(db, themes):
    content = article(db, "Article")
    await tm.match_articles(AFTER, BEFORE, Router(Agents=0.9, Chips=0.1))
    db.query(Summary).filter_by(content_id=content.id).delete()
    SummaryFactory(content=content, key_themes=[], created_at=datetime(2026, 12, 11, 9))
    db.flush()
    db.expire_all()
    router = Router(Agents=0.2, Chips=0.8)
    router.model = "other"
    assert (await tm.match_articles(AFTER, BEFORE, router)).matched == 1
    db.expire_all()
    assert db.query(ThemeMatchRun).one().model == "other"
    assert {j.topic_id: j.probability for j in db.query(ThemeJudgment)} == {
        themes["Agents"].id: 0.2,
        themes["Chips"].id: 0.8,
    }


@pytest.mark.asyncio
async def test_thresholds_count_when_reading(db, themes, monkeypatch):
    content = article(db, "Article")
    ThemeListService(db).create_theme("Robots", status=TopicStatus.ACTIVE)
    db.flush()
    await tm.match_articles(AFTER, BEFORE, Router(Agents=0.9, Chips=0.6, Robots=None))

    # Without a comparison the reader decides. A refused question isn't a "no".
    agents, chips = ("Agents", 0.9, "attached"), ("Chips", 0.6, "attached")
    robots = ("Robots", None, "unsure")
    assert states(db, content) == [("Agents", 0.9, "unsure"), ("Chips", 0.6, "unsure"), robots]

    proven(db, m={"review": 0.7, "attach": 0.8}, other={"review": 0, "attach": 0})
    assert states(db, content) == [agents, robots]

    proven(db, m={"review": 0.3, "attach": 0.5})
    assert states(db, content) == [agents, chips, robots]
    monkeypatch.setattr(tm, "MAX_THEMES", 1)
    assert states(db, content) == [agents, robots]

    ThemeListService(db).retire(themes["Agents"])
    db.flush()
    assert states(db, content) == [chips, robots]


@pytest.mark.asyncio
async def test_the_readers_decisions_win_and_stay(db, themes, monkeypatch):
    content = article(db, "Article")
    ThemeListService(db).create_theme("Robots", status=TopicStatus.ACTIVE)
    with pytest.raises(ThemeNotFoundError, match="isn't matched yet"):
        tm.decide(db, content.id, ["agents"], tm.MatchState.ACCEPTED)
    await tm.match_articles(AFTER, BEFORE, Router(Agents=0.9, Chips=0.1, Robots=0.8))
    proven(db, m={"review": 0.3, "attach": 0.7})

    tm.decide(db, content.id, ["agents"], tm.MatchState.REJECTED)
    tm.decide(db, content.id, ["chips"], tm.MatchState.ACCEPTED)
    robots, chips = ("Robots", 0.8, "attached"), ("Chips", 0.1, "accepted")
    assert states(db, content) == [("Agents", 0.9, "rejected"), robots, chips]

    # What the reader accepted takes up places first
    with monkeypatch.context() as patch:
        patch.setattr(tm, "MAX_THEMES", 1)
        assert states(db, content) == [("Agents", 0.9, "rejected"), chips]

    SummaryFactory(content=content, key_themes=[], created_at=datetime(2026, 12, 11, 9))
    db.flush()
    again = Router(Agents=0.95, Chips=0.2, Robots=0.4)
    assert (await tm.match_articles(AFTER, BEFORE, again)).matched == 1
    db.expire_all()
    assert states(db, content) == [
        ("Agents", 0.95, "rejected"),
        ("Robots", 0.4, "unsure"),
        ("Chips", 0.2, "accepted"),
    ]


@pytest.mark.asyncio
async def test_answers_to_theme_questions_count_as_decisions(db, themes):
    content = article(db, "Article")
    robots = ThemeListService(db).create_theme("Robots", status=TopicStatus.PROPOSED)
    await tm.match_articles(AFTER, BEFORE, Router(Agents=0.9, Chips=0.6))
    db.flush()
    robots.status = TopicStatus.ACTIVE  # Never judged by a model
    answers = {themes["Agents"]: "no", themes["Chips"]: "unsure", robots: "yes"}
    for theme, answer in answers.items():
        db.add(ThemeQuestion(content_id=content.id, topic_id=theme.id, answer=answer))
    db.flush()
    chips, added = ("Chips", 0.6, "unsure"), ("Robots", None, "accepted")
    assert states(db, content) == [("Agents", 0.9, "rejected"), chips, added]

    # A later decision here counts more
    tm.decide(db, content.id, ["agents", "chips"], tm.MatchState.ACCEPTED)
    tm.decide(db, content.id, ["robots"], tm.MatchState.REJECTED)
    assert states(db, content) == [
        ("Agents", 0.9, "accepted"),
        ("Chips", 0.6, "accepted"),
        ("Robots", None, "rejected"),
    ]


@pytest.mark.asyncio
async def test_answers_stay_when_their_theme_is_merged(db, themes):
    first, second = article(db, "First"), article(db, "Second")
    service = ThemeListService(db)
    robots = service.create_theme("Robots", status=TopicStatus.ACTIVE)
    drones = service.create_theme("Drones", status=TopicStatus.ACTIVE)
    await tm.match_articles(AFTER, BEFORE, Router(Agents=0.9))
    for content, theme, answer in (
        (first, robots, "no"),
        (second, robots, "yes"),
        (second, drones, "no"),
    ):
        db.add(ThemeQuestion(content_id=content.id, topic_id=theme.id, answer=answer))
    service.merge(robots, drones)
    service.merge(drones, themes["Agents"])
    assert ("Agents", 0.9, "rejected") in states(db, first)
    assert ("Agents", 0.9, "accepted") in states(db, second)


def test_only_approved_themes_can_be_chosen(db, themes):
    content = article(db, "Article")
    db.add(ThemeMatchRun(content_id=content.id, model="m"))
    ThemeListService(db).create_theme("Robots", status=TopicStatus.PROPOSED)
    db.flush()
    with pytest.raises(ThemeListError, match="approved list"):
        tm.decide(db, content.id, ["agents", "robots"], tm.MatchState.ACCEPTED)
    assert db.query(ThemeJudgment).count() == 0


@pytest.mark.asyncio
async def test_without_a_theme_list_no_model_is_asked(db):
    article(db, "Article")
    router = Router()
    assert await tm.match_articles(AFTER, BEFORE, router) == tm.Matched(0, 0)
    assert router.asked == []


@pytest.mark.asyncio
async def test_daily_job_covers_the_last_three_days(monkeypatch):
    match = AsyncMock(return_value=tm.Matched(0, 0))
    monkeypatch.setattr(tm, "match_articles", match)
    await tm.match_new()
    age = datetime.now(UTC) - match.await_args.args[0]
    assert timedelta(days=3) <= age < timedelta(days=3, minutes=1)


@pytest.mark.asyncio
async def test_a_failure_does_not_fail_the_job(monkeypatch):
    from src.queue import worker

    monkeypatch.setattr(worker, "_handlers", {})
    worker._register_theme_handlers()
    monkeypatch.setattr(tm, "match_new", AsyncMock(side_effect=OSError("no embeddings")))
    await worker._handlers["match_themes"](1, {})


@pytest.mark.asyncio
async def test_overview(db, themes):
    daily = article(db, "Issue", kind="aggregator", publication="Daily")
    original = article(db, "Original", publication="lab.example")
    asked = article(db, "Question", publication="Blog")
    db.add_all(
        [
            NewsOriginal(
                address=f"https://{address}",
                content_id=content_id,
                chosen_on=date(2026, 12, 11),
                mentions=[{"content_id": daily.id, "title": "Item"}],
            )
            for address, content_id in (
                ("www.lab.example/1", original.id),
                ("lab.example/2", None),
                ("paper.example/3", None),
            )
        ]
    )
    asked_about = {"content_id": asked.id, "similarity": 0.5}
    needed = ThemeQuestion(**asked_about, topic_id=themes["Agents"].id, stands_for=3)
    voluntary = ThemeQuestion(**asked_about, topic_id=themes["Chips"].id)
    db.add_all([needed, voluntary])
    db.flush()
    await tm.match_articles(AFTER, BEFORE, Router(Agents=0.9, Chips=0.4))

    result = tm.overview(db, AFTER, BEFORE)
    assert [a["state"] for a in result["articles"]] == ["matched", "hidden"]
    assert result["websites"] == [
        {"website": "lab.example", "read": 1, "not_read": 1, "left_out": 0},
        {"website": "paper.example", "read": 0, "not_read": 1, "left_out": 0},
    ]
    assert (
        "\n".join(tm.overview_lines(result))
        == f"""\
[{original.id}] Original (lab.example)
    Mentioned by: Daily
    Themes: none
    To check: Agents 90%, Chips 40%
[{asked.id}] Question (Blog)
    Hidden until you have answered all its Theme Questions

Originals by website:
    lab.example: 1 read, 1 not read, 0 left out
    paper.example: 0 read, 1 not read, 0 left out"""
    )

    # A period that ends during the day includes the originals of that day
    assert tm.overview(db, AFTER, BEFORE - timedelta(hours=1))["websites"] == result["websites"]

    def state():
        db.flush()
        return tm.overview(db, AFTER, BEFORE)["articles"][1]["state"]

    # Voluntary answers count in the comparison too
    needed.answer = "yes"
    assert state() == "hidden"
    # Nobody can answer a question about a theme that was merged or retired
    themes["Chips"].status = TopicStatus.ARCHIVED
    assert state() == "matched"
    themes["Chips"].status = TopicStatus.ACTIVE
    voluntary.answer = "no"
    assert state() == "matched"
    assert "    Themes: Agents (your choice)" in tm.overview_lines(tm.overview(db, AFTER, BEFORE))

    # Once the comparison is done, a question left open doesn't hide the article for good
    voluntary.answer = None
    proven(db, m={"review": 0.3, "attach": 0.8})
    assert state() == "matched"
