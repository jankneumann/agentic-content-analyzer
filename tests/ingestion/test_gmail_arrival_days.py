"""A period is fetched day by day, by arrival, with the limit applied to each day."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

from src.config.sources import GmailSource
from src.ingestion.gmail import GmailClient
from src.ingestion.registry import _gmail_plan

DAY = datetime(2026, 12, 10, tzinfo=UTC)


class Mailbox:
    """The two Gmail calls the client makes, answered from arrival times."""

    def __init__(self, arrivals: dict[str, datetime]) -> None:
        self.arrivals = arrivals
        self.queries: list[str] = []

    def list(self, *, q: str, **page_args) -> MagicMock:
        self.queries.append(q)
        limit = page_args["maxResults"]
        after = int((re.search(r"after:(\d+)", q) or ["", "0"])[1])
        before = int((re.search(r"before:(\d+)", q) or ["", "99999999999"])[1])
        found = sorted(
            (m for m, t in self.arrivals.items() if after < t.timestamp() < before),
            key=lambda m: self.arrivals[m],
            reverse=True,
        )
        offset = int(page_args.get("pageToken", 0))
        page = {"messages": [{"id": m} for m in found[offset : offset + limit]]}
        if offset + limit < len(found):
            page["nextPageToken"] = str(offset + limit)
        return MagicMock(execute=lambda: page)

    def get(self, *, id: str, **_kwargs) -> MagicMock:
        message = {
            "internalDate": str(int(self.arrivals[id].timestamp() * 1000)),
            "payload": {
                "mimeType": "text/plain",
                # Sent the day before it arrived.
                "headers": [
                    {"name": "Subject", "value": id},
                    {"name": "Date", "value": "Wed, 09 Dec 2026 23:59:00 +0000"},
                ],
                "body": {"data": "Ym9keQ=="},
            },
        }
        return MagicMock(execute=lambda: message)


def _fetch(mailbox: Mailbox, **kwargs):
    client = GmailClient.__new__(GmailClient)
    client.service = MagicMock()
    client.service.users.return_value.messages.return_value = mailbox
    return client.fetch_content(query="label:x", **kwargs)


def _busy_days(days: int, per_day: int) -> Mailbox:
    return Mailbox(
        {
            f"{day}-{n}": DAY + timedelta(days=day, minutes=n)
            for day in range(days)
            for n in range(per_day)
        }
    )


def test_a_past_day_gets_its_own_mail_not_the_newest() -> None:
    contents = _fetch(
        _busy_days(5, 4), max_results=50, after_date=DAY, before_date=DAY + timedelta(days=1)
    )

    assert {c.title for c in contents} == {"0-0", "0-1", "0-2", "0-3"}


def test_the_limit_applies_to_each_day() -> None:
    contents = _fetch(
        _busy_days(3, 130), max_results=120, after_date=DAY, before_date=DAY + timedelta(days=3)
    )

    per_day = [sum(c.title.startswith(f"{day}-") for c in contents) for day in range(3)]
    assert per_day == [120, 120, 120]


def test_mail_is_dated_by_arrival_and_midnight_belongs_to_one_day() -> None:
    mailbox = Mailbox({"midnight": DAY, "next": DAY + timedelta(days=1)})

    contents = _fetch(mailbox, max_results=50, after_date=DAY, before_date=DAY + timedelta(days=1))

    assert [(c.title, c.published_date) for c in contents] == [("midnight", DAY)]


def test_without_a_start_the_newest_mail_is_fetched_once() -> None:
    mailbox = _busy_days(3, 10)

    contents = _fetch(mailbox, max_results=5)

    assert mailbox.queries == ["label:x"]
    assert {c.title for c in contents} == {f"2-{n}" for n in range(5, 10)}


def test_a_scheduled_period_passes_both_ends() -> None:
    source = GmailSource(type="gmail", query="label:x", max_results=50)

    (command,) = _gmail_plan((source,), DAY, DAY + timedelta(days=1))

    assert (command.after_date, command.before_date) == (DAY, DAY + timedelta(days=1))
    assert command.max_items == 50
