"""Theme map API."""

from datetime import UTC, datetime, timedelta

BASE = "/api/v1/kb/theme-map"


def test_nothing_there(client):
    today = datetime.now(UTC).date()
    monday = today - timedelta(days=today.weekday())
    assert client.get(BASE, params={"weeks": 1}).json() == {
        "start": monday.isoformat(),
        "weeks": 1,
        "themes": [],
        "articles": [],
        "single_articles": 0,
        "not_matched": 0,
        "hidden": 0,
        "compared": False,
    }


def test_the_period_is_limited(client):
    assert client.get(BASE, params={"weeks": 53}).status_code == 422
    assert client.get(BASE, params={"weeks": 0}).status_code == 422
