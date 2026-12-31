"""Choose which news from roundups to read in the original, day by day.

Items about the same news are joined: by the address they link to, or by what they say.
News more publications mention comes first, and then what fits the theme list best.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from itertools import pairwise
from typing import Any

import numpy as np

from src.services.link_lookup import is_redirect, same_site, site

PER_DAY = 50
SAME_NEWS = 0.85  # Similarity of two texts; not measured yet
WINDOW = timedelta(days=3)  # How long news can still be joined or chosen

# Where people post or publish about anything, so not a source to subscribe to
_PLATFORMS = [
    "x.com",
    "twitter.com",
    "linkedin.com",
    "facebook.com",
    "instagram.com",
    "threads.net",
    "bsky.app",
    "reddit.com",
    "youtube.com",
    "youtu.be",
    "github.com",
    "arxiv.org",
    "doi.org",
    "huggingface.co",
    "news.ycombinator.com",
    "apps.apple.com",
    "play.google.com",
    "docs.google.com",
    "drive.google.com",
    "amazon.com",
]
_NOT_A_NAME = frozenset(["www", "blog", "news", "research", "com", "org", "net", "app", "the"])


@dataclass(frozen=True)
class Item:
    content_id: int
    publication: str
    day: date
    title: str
    detail: str = ""
    address: str | None = None

    @property
    def text(self) -> str:
        return f"{self.title}. {self.detail}" if self.detail else self.title


@dataclass(eq=False)
class News:
    """Items about the same news."""

    total: Any  # Sum of the items' vectors
    centre: Any = None  # The same with length one
    items: list[Item] = field(default_factory=list)
    interest: float = 0.0  # Similarity to the closest theme on the list
    stored_id: int | None = None  # The article, if there already is one
    chosen_on: date | None = None
    # The similarity that joined it, and of what came closest without being joined
    joined_at: list[tuple[float, Item]] = field(default_factory=list)
    closest: tuple[float, News] | None = None

    @property
    def publications(self) -> list[str]:
        return sorted({item.publication for item in self.items})

    @property
    def title(self) -> str:
        return self.items[0].title

    @property
    def last_day(self) -> date:
        return max(item.day for item in self.items)

    @property
    def address(self) -> str | None:
        """What to read: the site the news is about, then the address linked most often."""
        links = Counter(item.address for item in self.items if item.address)
        words = _words(" ".join(item.title for item in self.items))
        return max(
            links,
            key=lambda a: (_names(a, words), not _on_platform(site(a)), links[a]),
            default=None,
        )

    def add(self, item: Item, vector: Any, interest: float) -> None:
        self.items.append(item)
        self.total = self.total + vector
        self.centre = self.total / (np.linalg.norm(self.total) or 1)
        self.interest = max(self.interest, interest)


@dataclass(frozen=True)
class Day:
    day: date
    issues: int
    items: int
    news: int  # Among the items of this day
    repeated: int  # Of these, in several publications so far
    stored: int
    without_link: int
    candidates: int  # What could be chosen, with what is left of the days before
    chosen: list[News]  # As they were on this day


@dataclass(frozen=True)
class Website:
    site: str
    publications: list[str]
    articles: int
    example: str


def rank_days(
    items: Iterable[Item],
    vectors: Any,
    interest: Any,
    stored: Mapping[str, int],
    per_day: int | Mapping[date, int] = PER_DAY,
    same_news: float = SAME_NEWS,
    chosen_before: Mapping[str, date] | None = None,
) -> tuple[list[Day], list[News]]:
    """What each day would choose, knowing only that day and the ones before.

    ``vectors`` has a row of length one for each item, ``interest`` a number. Days missing
    in ``per_day`` choose nothing. ``chosen_before`` has the addresses of earlier runs.
    """
    by_day: dict[date, list[tuple[Item, Any, float]]] = defaultdict(list)
    for item, vector, value in zip(items, vectors, interest, strict=True):
        by_day[item.day].append((item, vector, float(value)))

    chosen_before = chosen_before or {}
    all_news: list[News] = []
    by_address: dict[str, News] = {}
    days = []
    # A day without roundups can still choose what is left of the days before
    asked = per_day if isinstance(per_day, Mapping) else ()
    for today in sorted({*by_day, *asked}):
        recent = [news for news in all_news if today - news.last_day < WINDOW]
        touched: list[News] = []
        for item, vector, value in by_day[today]:
            news = by_address.get(item.address) if item.address else None
            if news is None:
                news, closest = _same_news(item, vector, recent, same_news)
                if news is None:
                    news = News(np.zeros_like(vector), closest=closest)
                    all_news.append(news)
            if news not in recent:
                recent.append(news)
            news.add(item, vector, value)
            if item.address:
                by_address.setdefault(item.address, news)
                news.stored_id = news.stored_id or stored.get(item.address)
                news.chosen_on = news.chosen_on or chosen_before.get(item.address)
            if news not in touched:
                touched.append(news)

        candidates = [n for n in recent if not n.stored_id and not n.chosen_on and n.address]
        limit = per_day if isinstance(per_day, int) else per_day.get(today, 0)
        chosen = sorted(candidates, key=lambda n: (-len(n.publications), -n.interest))[:limit]
        for news in chosen:
            news.chosen_on = today
        days.append(
            Day(
                day=today,
                issues=len({item.content_id for item, *_ in by_day[today]}),
                items=len(by_day[today]),
                news=len(touched),
                repeated=sum(len(n.publications) > 1 for n in touched),
                stored=sum(n.stored_id is not None for n in touched),
                without_link=sum(n.stored_id is None and not n.address for n in touched),
                candidates=len(candidates),
                # Items of later days still join the news and can change its address
                chosen=[replace(news, items=list(news.items)) for news in chosen],
            )
        )
    return days, all_news


def _same_news(
    item: Item, vector: Any, recent: list[News], same_news: float
) -> tuple[News | None, tuple[float, News] | None]:
    """The news the item is about, or else what comes closest."""
    # An issue doesn't report the same news twice
    others = [n for n in recent if all(i.content_id != item.content_id for i in n.items)]
    if not others:
        return None, None
    similarity, best = max(
        ((float(n.centre @ vector), n) for n in others), key=lambda pair: pair[0]
    )
    if similarity < same_news:
        return None, (similarity, best)
    best.joined_at.append((similarity, item))
    return best, None


def suggest_websites(items: Iterable[Item], known: Collection[str]) -> list[Website]:
    """Websites several publications link to repeatedly and that aren't a source yet."""
    links: dict[str, list[Item]] = defaultdict(list)
    for item in items:
        if item.address and not is_redirect(item.address):
            links[site(item.address)].append(item)
    websites = [
        Website(
            name,
            sorted({item.publication for item in linked}),
            len({item.address for item in linked}),
            linked[0].address or "",
        )
        for name, linked in links.items()
        if not _on_platform(name) and not any(same_site(name, source) for source in known)
    ]
    return sorted(
        (w for w in websites if len(w.publications) > 1 and w.articles > 1),
        key=lambda w: (-len(w.publications), -w.articles, w.site),
    )


def _on_platform(name: str) -> bool:
    return any(name == platform or name.endswith(f".{platform}") for platform in _PLATFORMS)


def _words(text: str) -> set[str]:
    words = re.findall(r"\w+", text.lower())
    return {*words, *(one + two for one, two in pairwise(words))}


def _names(address: str, words: set[str]) -> bool:
    """Whether the news is about the website itself, such as openai.com for OpenAI."""
    labels = site(address).split(".")[:-1]
    return any(
        len(name) > 2 and name not in _NOT_A_NAME and name in words
        for name in (label.replace("-", "") for label in labels)
    )
