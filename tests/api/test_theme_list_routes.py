"""Theme list API."""

import pytest

from src.models.topic import Topic, TopicStatus

BASE = "/api/v1/kb/theme-list"


@pytest.fixture
def group_id(client):
    area = client.post(f"{BASE}/groups", json={"name": "AI engineering"}).json()
    reply = client.post(f"{BASE}/groups", json={"name": "Agents", "area_id": area["id"]})
    assert reply.status_code == 201
    return reply.json()["id"]


def add(client, name, **values):
    reply = client.post(f"{BASE}/themes", json={"name": name, **values})
    assert reply.status_code == 201, reply.text
    return reply.json()


def test_empty_list(client):
    assert client.get(BASE).json() == {"areas": [], "ungrouped": [], "proposed_count": 0}


def test_list_shows_the_tree(client, group_id):
    add(client, "AI Agents", group_id=group_id, definition=" d ", other_names=["Agentic AI"])
    add(client, "Loose")
    body = client.get(BASE).json()
    theme = body["areas"][0]["groups"][0]["themes"][0]
    assert (theme["name"], theme["definition"]) == ("AI Agents", "d")
    assert theme["other_names"] == ["Agentic AI"]
    assert [t["name"] for t in body["ungrouped"]] == ["Loose"]


def test_left_out_fields_stay_and_null_removes_the_group(client, group_id):
    add(client, "AI Agents", group_id=group_id, definition="d")
    kept = client.patch(f"{BASE}/themes/ai-agents", json={"name": "Agents"}).json()
    assert (kept["group_id"], kept["definition"]) == (group_id, "d")
    assert kept["other_names"] == ["AI Agents"]
    moved = client.patch(f"{BASE}/themes/ai-agents", json={"group_id": None}).json()
    assert moved["group_id"] is None


def test_refused_changes(client, group_id):
    add(client, "AI Agents", group_id=group_id)
    add(client, "Evaluation")
    taken = client.patch(f"{BASE}/themes/evaluation", json={"name": "ai-agents"})
    assert taken.status_code == 409
    assert "AI Agents" in taken.json()["detail"]
    assert client.delete(f"{BASE}/groups/{group_id}").status_code == 409
    assert client.patch(f"{BASE}/themes/nope", json={"name": "x"}).status_code == 404
    self_merge = client.post(f"{BASE}/themes/evaluation/merge", json={"into": "evaluation"})
    assert self_merge.status_code == 422


@pytest.mark.parametrize(
    "body",
    [{"name": ""}, {"name": "  "}, {"name": "a\x00b"}, {"name": "x" * 201}, {"group_id": 2**31}],
)
def test_invalid_input(client, body):
    assert client.post(f"{BASE}/themes", json={"name": "ok", **body}).status_code == 422


def test_merge_and_old_address(client):
    add(client, "Bots")
    add(client, "AI Agents")
    merged = client.post(f"{BASE}/themes/bots/merge", json={"into": "ai-agents"})
    assert merged.json()["other_names"] == ["Bots"]
    assert client.get("/api/v1/kb/topics/bots").json()["slug"] == "ai-agents"


def test_proposed_themes_are_shown_only_on_the_list(client, db_session):
    db_session.add(Topic(slug="new", name="New", category="other", status=TopicStatus.PROPOSED))
    db_session.commit()
    assert client.get(BASE).json()["proposed_count"] == 1
    assert client.get("/api/v1/kb/topics").json() == []
    refused = client.patch("/api/v1/kb/topics/new", json={"status": "active"})
    assert refused.status_code == 422
    assert client.post(f"{BASE}/approve").json() == {"approved": 1}
    assert [t["slug"] for t in client.get("/api/v1/kb/topics").json()] == ["new"]


def test_clean_up_leaves_listed_themes(client, db_session):
    add(client, "AI Agents")
    db_session.add(Topic(slug="old", name="Old", category="other", status=TopicStatus.ACTIVE))
    db_session.commit()
    fixed = client.post("/api/v1/kb/lint/fix").json()
    assert [c["slug"] for c in fixed["corrections_applied"]] == ["old"]
    assert client.get("/api/v1/kb/topics/ai-agents").json()["status"] == "active"


def test_topic_routes_keep_names_in_step(client):
    client.post("/api/v1/kb/topics", json={"name": "Agents", "category": "ml_ai"})
    again = client.post("/api/v1/kb/topics", json={"name": "agents", "category": "ml_ai"})
    assert again.status_code == 409
    client.patch("/api/v1/kb/topics/agents", json={"name": "AI Agents"})
    client.delete("/api/v1/kb/topics/agents")
    assert add(client, "Agents")["slug"] != "agents"
    # Its present name is still free, so the archived topic can come back.
    back = client.patch("/api/v1/kb/topics/agents", json={"status": "active"})
    assert back.status_code == 200


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", ""),
        ("POST", "/approve"),
        ("POST", "/themes"),
        ("PATCH", "/themes/x"),
        ("POST", "/themes/x/merge"),
        ("DELETE", "/themes/x"),
        ("POST", "/groups"),
        ("PATCH", "/groups/1"),
        ("DELETE", "/groups/1"),
    ],
)
def test_every_route_needs_the_key(client, monkeypatch, method, path):
    from fastapi.testclient import TestClient

    from src.api.app import app
    from src.config.settings import get_settings

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("ADMIN_API_KEY", "a-key")
    get_settings.cache_clear()
    reply = TestClient(app).request(method, BASE + path)
    assert reply.status_code in (401, 403)
