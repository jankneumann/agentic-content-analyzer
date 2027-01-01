"""Link questions API."""

from datetime import datetime

from src.models.article_link import LinkQuestion
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

BASE = "/api/v1/kb/link-questions"


def test_read_and_answer(client, db_session):
    older, newer = (
        ContentFactory(published_date=datetime(2026, 12, day), title=f"Day {day}") for day in (1, 2)
    )
    SummaryFactory(content=older)
    SummaryFactory(content=newer)
    db_session.flush()
    question = LinkQuestion(older_id=older.id, newer_id=newer.id, similarity=0.9, stands_for=2)
    db_session.add(question)
    db_session.commit()

    read = client.get(BASE).json()
    assert (read["total"], read["answered"]) == (1, 0)
    [pair] = read["pairs"]
    assert pair["older"]["title"] == "Day 1" and pair["newer"]["published_on"] == "2026-12-02"
    assert "similarity" not in pair  # It would steer the reader

    url = f"{BASE}/{pair['id']}"
    assert client.put(url, json={"links": ["builds_on"]}).status_code == 204
    assert client.get(BASE).json()["pairs"][0]["links"] == ["builds_on"]
    assert client.put(url, json={"links": None}).status_code == 204
    assert client.get(BASE).json()["answered"] == 1
    assert client.put(url, json={"links": ["cites"]}).status_code == 422
    assert client.put(url, json={}).status_code == 422
    assert client.put(f"{BASE}/999999", json={"links": []}).status_code == 404
    assert client.post(f"{BASE}/prepare", json={"days": 30}).status_code == 409


def test_too_few_articles(client):
    assert client.post(f"{BASE}/prepare", json={"days": 1}).status_code == 422
