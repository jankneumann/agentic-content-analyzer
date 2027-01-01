"""The data behind the map of themes, on real PostgreSQL."""

import json
from datetime import date, datetime

import pytest

from src.models.article_type import ContentType
from src.models.content import ContentStatus
from src.models.news_original import NewsOriginal
from src.models.theme_label import ThemeQuestion
from src.models.theme_match import ThemeJudgment, ThemeMatchRun
from src.models.topic import TopicStatus
from src.services.settings_service import SettingsService
from src.services.theme_comparison import THRESHOLDS_KEY
from src.services.theme_list import ThemeListService
from src.services.theme_map import theme_map
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

TODAY = date(2026, 12, 16)  # A Wednesday


@pytest.fixture
def themes(db_session):
    service = ThemeListService(db_session)
    names = ("Agents", "Chips", "Robots")
    made = {name: service.create_theme(name, status=TopicStatus.ACTIVE) for name in names}
    service.create_theme("Only proposed", status=TopicStatus.PROPOSED)
    db_session.flush()
    return made


@pytest.fixture
def article(db_session, themes):
    def make(title, published, judged=None, kind="single", publication="Daily"):
        content = ContentFactory(
            title=title,
            publication=publication,
            published_date=published,
            status=ContentStatus.COMPLETED,
        )
        SummaryFactory(content=content, key_themes=[])
        db_session.add(ContentType(content_id=content.id, reader_type=kind))
        if judged is not None:
            db_session.add(ThemeMatchRun(content_id=content.id, model="m"))
            db_session.flush()
            for name, (probability, decision) in judged.items():
                db_session.add(
                    ThemeJudgment(
                        content_id=content.id,
                        topic_id=themes[name].id,
                        probability=probability,
                        decision=decision,
                    )
                )
        db_session.flush()
        return content

    return make


def found(result):
    return {a["title"]: (a["themes"], a["suggested"]) for a in result["articles"]}


def test_decided_themes_and_likely_suggestions(db_session, article):
    article(
        "News",
        datetime(2026, 12, 15),
        {"Agents": (0.4, "accepted"), "Chips": (0.6, None), "Robots": (0.45, None)},
    )
    article("Rejected", datetime(2026, 12, 15), {"Agents": (0.9, "rejected")})
    article("Roundup", datetime(2026, 12, 15), {"Agents": (0.9, None)}, kind="aggregator")
    article("New", datetime(2026, 12, 16, 23))

    result = theme_map(db_session, 2, TODAY)

    assert found(result) == {"News": (["agents"], ["chips"])}
    assert [theme["slug"] for theme in result["themes"]] == ["agents", "chips", "robots"]
    assert (result["single_articles"], result["not_matched"], result["hidden"]) == (3, 1, 0)

    SettingsService(db_session).set(
        THRESHOLDS_KEY, json.dumps({"m": {"review": 0.3, "attach": 0.5}})
    )
    db_session.flush()
    assert found(theme_map(db_session, 2, TODAY)) == {"News": (["chips", "agents"], [])}


def test_the_period_is_whole_weeks_by_publication_date(db_session, article):
    fits = {"Agents": (0.9, "accepted")}
    article("Sunday before", datetime(2026, 12, 6, 23, 59), fits)
    article("First Monday", datetime(2026, 12, 7), fits)
    article("Tomorrow", datetime(2026, 12, 17), fits)

    result = theme_map(db_session, 2, TODAY)

    assert result["start"] == date(2026, 12, 7)
    assert [(a["title"], a["published_on"]) for a in result["articles"]] == [
        ("First Monday", date(2026, 12, 7))
    ]


def test_suggestions_stay_hidden_while_theme_questions_are_open(db_session, article, themes):
    content = article("Asked about", datetime(2026, 12, 15), {"Agents": (0.9, None)})
    db_session.add(ThemeQuestion(content_id=content.id, topic_id=themes["Agents"].id))
    db_session.flush()

    result = theme_map(db_session, 2, TODAY)

    assert result["articles"] == []
    assert result["hidden"] == 1


def test_an_original_names_the_roundups_that_mention_it(db_session, article):
    original = article("Original", datetime(2026, 12, 15), {"Agents": (0.9, "accepted")})
    roundup = article("Issue 5", datetime(2026, 12, 15), kind="aggregator", publication="Roundup")
    db_session.add(
        NewsOriginal(
            address="example.com/a", content_id=original.id, mentions=[{"content_id": roundup.id}]
        )
    )
    db_session.flush()

    [only] = theme_map(db_session, 2, TODAY)["articles"]
    assert only["mentioned_by"] == ["Roundup"]
