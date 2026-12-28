"""Theme questions API."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.models.content import ContentSource
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

BASE = "/api/v1/kb/theme-questions"


@pytest.fixture
def prepared(client, monkeypatch):
    provider = MagicMock()
    provider.embed_batch = AsyncMock(side_effect=lambda texts: [[1.0, 0.5] for _ in texts])
    monkeypatch.setattr("src.services.embedding.get_embedding_provider", lambda: provider)
    assert client.post("/api/v1/kb/theme-list/themes", json={"name": "Agents"}).status_code == 201
    yesterday = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)
    for _ in range(3):  # The first article skips the band with the only theme
        content = ContentFactory(published_date=yesterday, source_type=ContentSource.PODCAST)
        SummaryFactory(content=content, key_themes=["Swarms"])
    reply = client.post(f"{BASE}/prepare", json={})
    assert reply.status_code == 200, reply.text
    return client.get(BASE).json()


def test_nothing_prepared(client):
    assert client.get(BASE).json() == {"articles": [], "total": 0, "answered": 0}
    assert client.post(f"{BASE}/prepare", json={}).status_code == 409


def test_answer_and_read_back(client, prepared):
    questions = [q for a in prepared["articles"] for q in a["questions"]]
    pair = next(q for q in questions if q["theme"])
    name = next(q for q in questions if q["name"])
    assert client.put(f"{BASE}/{pair['id']}", json={"answer": "yes"}).status_code == 204
    chosen = client.put(f"{BASE}/{name['id']}", json={"answer": "theme", "theme": "agents"})
    assert chosen.status_code == 204
    after = client.get(BASE).json()
    assert (after["answered"], after["total"]) == (2, len(questions))
    assert client.post(f"{BASE}/prepare", json={}).status_code == 409


def test_refused_answers(client, prepared):
    name = next(q for a in prepared["articles"] for q in a["questions"] if q["name"])
    url = f"{BASE}/{name['id']}"
    assert client.put(url, json={"answer": "yes"}).status_code == 422
    assert client.put(url, json={"answer": "theme"}).status_code == 422
    assert client.put(url, json={"answer": "theme", "theme": "nope"}).status_code == 404
    assert client.put(f"{BASE}/999999", json={"answer": "yes"}).status_code == 404
