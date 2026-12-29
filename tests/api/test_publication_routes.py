"""Publications API."""

from contextlib import nullcontext
from datetime import UTC, datetime, timedelta

from src.models.content import ContentSource, ContentStatus
from src.models.relevance import ContentRelevance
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


def test_mail_labels(client, db_session, monkeypatch):
    # The source settings open their own session
    monkeypatch.setattr("src.storage.database.get_db", lambda: nullcontext(db_session))
    url = f"{BASE}/mail-labels"
    before = {row["label"]: row for row in client.get(url).json()}
    assert before["newsletters-finance"]["only_fitting"]
    assert before["newsletters-ai-grok"]["article_type"] == "aggregator"
    content = ContentFactory(
        published_date=datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1),
        source_type=ContentSource.GMAIL,
        status=ContentStatus.PARSED,
        metadata_json={"mail_labels": ["newsletters-sw"]},
    )
    db_session.add(ContentRelevance(content_id=content.id, english=True, relevance=0.3, model="m"))
    db_session.commit()

    def status():
        return client.get(f"/api/v1/contents/{content.id}").json()["status"]

    change = {"enabled": True, "areas": ["Software"], "only_fitting": True}
    assert client.put(f"{url}/newsletters-sw", json=change).status_code == 204
    after = {row["label"]: row for row in client.get(url).json()}
    assert after["newsletters-sw"] == before["newsletters-sw"] | change
    assert after["newsletters-ai"] == before["newsletters-ai"]
    assert status() == "filtered_out"

    off = change | {"enabled": False, "only_fitting": False}
    assert client.put(f"{url}/newsletters-sw", json=off).status_code == 204
    assert not {row["label"]: row for row in client.get(url).json()}["newsletters-sw"]["enabled"]
    assert status() == "parsed"
    assert client.put(f"{url}/unknown", json=change).status_code == 404
