"""Article types API."""

from datetime import UTC, datetime, timedelta

from src.services import article_types
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

BASE = "/api/v1/kb/article-types"


def test_nothing_there(client):
    read = client.get(BASE).json()
    assert (read["articles"], read["to_check"], read["publications"]) == (0, [], [])
    reply = client.post(f"{BASE}/recognize", json={}).json()
    assert reply == {"recognized": 0, "failed": 0, "open": 0, "error": None}


def test_recognize_correct_and_set_a_publication(client, monkeypatch):
    from src.config.models import Provider
    from src.services.decisions import Decisions

    async def decide(self, model, text, questions):
        said = {"collects": 0.9, "own_article": 0.1}
        return Decisions(said, frozenset(), model, Provider.OPENAI, 1, 0, 0.0)

    monkeypatch.setattr(article_types.LLMRouter, "decide", decide)
    yesterday = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)
    content = ContentFactory(published_date=yesterday, publication="Daily")
    SummaryFactory(content=content)

    assert client.post(f"{BASE}/recognize", json={"days": 7}).json()["recognized"] == 1
    assert client.put(f"{BASE}/{content.id}", json={"type": "mixed"}).status_code == 204
    always = {"publication": "Daily", "type": "aggregator"}
    assert client.put(f"{BASE}/publication", json=always).status_code == 204
    read = client.get(BASE, params={"days": 7}).json()
    [article], [publication] = read["to_check"], read["publications"]
    assert (article["model_type"], article["reader_type"]) == ("aggregator", "mixed")
    assert publication["always"] == "aggregator"
    assert (publication["types"], publication["wrong"]) == ({"mixed": 1}, 1)
    assert (read["sure"], read["unsure"]["checked"]) == ({"checked": 1, "wrong": 1}, 0)
    # The publication's setting makes the model unnecessary
    again = client.post(f"{BASE}/recognize", json={"days": 7, "again": True}).json()
    assert (again["recognized"], again["open"]) == (0, 0)


def test_refused(client):
    assert client.put(f"{BASE}/999999", json={"type": "single"}).status_code == 404
    assert client.put(f"{BASE}/1", json={"type": "blog"}).status_code == 422
    unknown = {"publication": "Nobody", "type": "single"}
    assert client.put(f"{BASE}/publication", json=unknown).status_code == 404
    assert client.get(BASE, params={"days": 0}).status_code == 422
