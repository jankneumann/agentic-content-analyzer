"""Publications API."""

from datetime import UTC, datetime, timedelta

from src.models.content import ContentSource, ContentStatus
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

BASE = "/api/v1/kb/publications"


def test_nothing_there(client):
    assert client.get(BASE).json() == {"open": 0, "has_themes": False, "publications": []}
    reply = client.post(f"{BASE}/check", json={}).json()
    assert reply == {"recognized": 0, "failed": 0, "open": 0, "error": None}


def test_reject_hides_summaries_and_can_be_taken_back(client):
    yesterday = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)
    content = ContentFactory(
        published_date=yesterday,
        publication="Daily",
        source_type=ContentSource.RSS,
        status=ContentStatus.COMPLETED,
    )
    SummaryFactory(content=content)

    def total(**params):
        return client.get("/api/v1/summaries", params=params).json()["total"]

    assert total() == 1
    rule = {"publication": "Daily", "rule": "reject", "reason": "marketing"}
    assert client.put(f"{BASE}/rule", json=rule).status_code == 204
    [row] = client.get(BASE, params={"days": 7}).json()["publications"]
    assert (row["rule"], row["reason"], row["articles"]) == ("reject", "marketing", 1)
    assert (total(), total(content_id=content.id)) == (0, 1)
    assert client.get(f"/api/v1/contents/{content.id}").json()["status"] == "filtered_out"

    assert client.put(f"{BASE}/rule", json=rule | {"rule": None}).status_code == 204
    assert total() == 1


def test_refused(client):
    unknown = {"publication": "Nobody", "rule": "reject"}
    assert client.put(f"{BASE}/rule", json=unknown).status_code == 404
    assert client.put(f"{BASE}/rule", json=unknown | {"rule": "maybe"}).status_code == 422
    assert client.get(BASE, params={"days": 0}).status_code == 422
