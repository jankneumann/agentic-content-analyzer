"""Theme matches API."""

from datetime import UTC, datetime, timedelta

from src.models.article_type import ContentType
from src.models.content import ContentStatus
from src.models.theme_match import ThemeJudgment, ThemeMatchRun
from src.models.topic import TopicStatus
from src.services.theme_list import ThemeListService
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

BASE = "/api/v1/kb/theme-matches"


def test_nothing_there(client):
    assert client.get(BASE).json() == {"articles": [], "websites": [], "compared": False}


def test_read_and_decide(client, db_session):
    content = ContentFactory(title="News", publication="Daily", status=ContentStatus.COMPLETED)
    yesterday = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)
    SummaryFactory(content=content, executive_summary="Short", created_at=yesterday)
    lists = ThemeListService(db_session)
    agents = lists.create_theme("Agents", status=TopicStatus.ACTIVE)
    lists.create_theme("Chips", status=TopicStatus.ACTIVE)
    db_session.add_all(
        [
            ContentType(content_id=content.id, reader_type="single"),
            ThemeMatchRun(content_id=content.id, model="m"),
        ]
    )
    db_session.flush()
    db_session.add(ThemeJudgment(content_id=content.id, topic_id=agents.id, probability=0.8))
    db_session.commit()

    def themes(**params):
        [article] = client.get(BASE, params=params).json()["articles"]
        return article.pop("themes"), article

    unsure = {"slug": "agents", "name": "Agents", "probability": 0.8, "state": "unsure"}
    assert themes() == (
        [unsure],
        {
            "content_id": content.id,
            "title": "News",
            "publication": "Daily",
            "summary": "Short",
            "mentioned_by": [],
            "state": "matched",
        },
    )

    def decide(decision, *slugs, content_id=content.id):
        body = {"themes": slugs, "decision": decision}
        return client.put(f"{BASE}/{content_id}", json=body).status_code

    assert decide("rejected", "agents") == 204
    assert decide("accepted", "chips") == 204
    assert [(t["slug"], t["state"]) for t in themes(days=30)[0]] == [
        ("agents", "rejected"),
        ("chips", "accepted"),
    ]

    assert decide("accepted", "unknown") == 404
    assert decide("accepted", "agents", content_id=content.id + 1) == 404
    assert decide("unsure", "agents") == 422
    assert decide("accepted") == 422
    assert client.get(BASE, params={"days": 0}).status_code == 422
