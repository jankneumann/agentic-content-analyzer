"""Find out which article a newsletter's link leads to, without opening the article.

Newsletters wrap links in their own tracking addresses. Some contain the real address;
the others have to be opened, which tells the newsletter that the link was clicked.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import re
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

import httpx
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.ingestion.obsidian_parser import ObsidianClipError, canonicalize_source_url
from src.models.link_destination import LinkDestination
from src.services.reference_extractor import classify_url
from src.utils.logging import get_logger
from src.utils.security import validate_url
from src.utils.substack import normalize_substack_url

logger = get_logger(__name__)

LOOKUPS_PER_DAY = 300
MAX_ATTEMPTS = 3  # On different days
_AT_ONCE = 5
_BATCH = 20  # Stored together, so that an interrupted run loses few lookups
_MAX_HOPS = 8
_TIMEOUT = 10.0

_REDIRECT_SITES = frozenset(
    [
        "t.co",
        "bit.ly",
        "buff.ly",
        "lnkd.in",
        "tinyurl.com",
        "ow.ly",
        "dlvr.it",
        "shorturl.at",
        "rebrand.ly",
        "list-manage.com",
        "awstrack.me",
        "sendgrid.net",
        "mailchi.mp",
        "hubspotlinks.com",
        "mlsend.com",
        "convertkit-mail.com",
        "convertkit-mail2.com",
        "convertkit-mail4.com",
        "kit-mail.com",
        "kit-mail3.com",
        "feedproxy.google.com",
    ]
)
_REDIRECT_NAMES = frozenset(
    [
        "click",
        "clicks",
        "link",
        "links",
        "track",
        "tracking",
        "trk",
        "email",
        "mail",
        "ct",
        "e",
        "t",
        "go",
        "url",
        "r",
    ]
)
_REDIRECT_PATHS = re.compile(
    r"^https?://(substack\.com/redirect/|(www\.)?google\.com/url\?|(www\.)?linkedin\.com/redir/)",
    re.IGNORECASE,
)
_SHARED_POST = re.compile(r"https?://open\.substack\.com/pub/([\w-]+)/p/([\w-]+)", re.IGNORECASE)
_TRACKING = frozenset(  # Besides utm_*
    ["fbclid", "gclid", "mc_cid", "mc_eid", "mkt_tok", "_hsenc", "_hsmi", "ck_subscriber_id", "ref"]
)
_ADDRESS = re.compile(r"https?://[^\s\"'<>\\]+")

# Links that change a subscription or act in the reader's name
_NEVER_OPEN = re.compile(
    r"unsubscribe|opt[-_]?out|email[-_]?preferences|manage[-_](subscription|preferences)|referral"
    r"|/(login|signin|sign-in|signup|sign-up|subscribe|share|sharer|preferences|account|intent)"
    r"([/.?#]|$)",
    re.IGNORECASE,
)
_NEVER_OPEN_TEXT = re.compile(
    r"\b(unsubscribe|opt out|abmelden|abbestellen|preferences|manage (your )?subscription"
    r"|update your profile|refer a friend|share (this|on|via)|log ?in|sign ?(in|up)|subscribe)\b",
    re.IGNORECASE,
)
_SHORT_TEXT = 5  # Words; a longer link text is a headline that may contain such a word


@dataclass(frozen=True)
class Lookups:
    found: dict[str, str]  # Link to the address of its article
    failed: int
    waiting: int  # Over the limit; a later run continues with them
    # Where to open an article whose address leaves out "www.", which some sites need
    www: dict[str, str] = field(default_factory=dict)


def article_address(url: str) -> str | None:
    """The same address for every link to one article, or None if it can't be one."""
    if paper := classify_url(url):
        return paper.external_url
    if shared := _SHARED_POST.match(url):
        return f"https://{shared[1].lower()}.substack.com/p/{shared[2]}"
    if post := normalize_substack_url(url):
        return post
    if video := _video(url):
        return f"https://youtube.com/watch?v={video}"
    try:
        parts = urlsplit(canonicalize_source_url(url, tracking_query_names=_TRACKING))
    except ObsidianClipError:
        return None
    query = f"?{parts.query}" if parts.query else ""
    return f"https://{parts.netloc.removeprefix('www.')}{parts.path.rstrip('/')}{query}"


def _video(url: str) -> str | None:
    if site(url) == "youtu.be":
        return urlsplit(url).path.strip("/")
    if site(url) in ("youtube.com", "m.youtube.com") and urlsplit(url).path == "/watch":
        return dict(parse_qsl(urlsplit(url).query)).get("v")
    return None


def site(url: str) -> str:
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    return host.lower().rstrip(".").removeprefix("www.")


def same_site(one: str, other: str) -> bool:
    return one == other or one.endswith(f".{other}") or other.endswith(f".{one}")


def is_redirect(url: str) -> bool:
    """Whether the address only leads to another one."""
    host = site(url)
    if _REDIRECT_PATHS.match(url) or any(
        host == known or host.endswith(f".{known}") for known in _REDIRECT_SITES
    ):
        return True
    labels = host.split(".")
    return len(labels) > 2 and labels[0] in _REDIRECT_NAMES


def contained_address(url: str) -> str | None:
    """The article's address, if the tracking address has it in readable form."""
    for part in _parts(url):
        if found := _ADDRESS.match(part):
            return found[0]
        if found := _ADDRESS.search(_decoded(part)):
            return found[0]
    return None


def _parts(url: str) -> Iterator[str]:
    parts = urlsplit(url)
    for _, value in parse_qsl(parts.query):
        yield value
    for segment in parts.path.split("/"):
        yield unquote(segment)


def _decoded(part: str) -> str:
    text = part.split(".")[0]  # A signature can follow
    if len(text) < 16:
        return ""
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError):
        return ""
    return raw.decode("utf-8", errors="ignore").replace("\\/", "/")


def may_open(url: str, texts: Iterable[str] = ()) -> bool:
    """False for links that would unsubscribe, share or log in. ``texts``: what it is called."""
    return not _NEVER_OPEN.search(url) and not any(
        len(text.split()) <= _SHORT_TEXT and _NEVER_OPEN_TEXT.search(text) for text in texts
    )


def _unwrapped(url: str) -> str:
    """As far as the addresses can be read without opening one."""
    for _ in range(_MAX_HOPS):
        inner = contained_address(url) if is_redirect(url) else None
        if inner is None:
            break
        url = inner
    return url


async def find_articles(
    db: Session,
    urls: Iterable[str],
    limit: int = LOOKUPS_PER_DAY,
    seconds: float | None = None,
) -> Lookups:
    """The articles behind links, opening at most ``limit`` a day over all runs.

    Opens no more links once ``seconds`` have passed. Links come first that are first in ``urls``. Commits after every few lookups.
    """
    found: dict[str, str] = {}
    www: dict[str, str] = {}

    def add(links: Iterable[str], destination: str) -> None:
        if may_open(destination) and (address := article_address(destination)):
            found.update(dict.fromkeys(links, address))
            host = urlsplit(address).netloc
            if (urlsplit(destination).hostname or "").lower() == f"www.{host}":
                www[address] = address.replace("https://", "https://www.", 1)

    hidden: dict[str, list[str]] = {}  # What has to be opened, and the links that lead there
    for url in dict.fromkeys(urls):
        inner = _unwrapped(url)
        if not may_open(inner):
            continue
        if is_redirect(inner):
            hidden.setdefault(inner, []).append(url)
        else:
            add([url], inner)

    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    known = _known(db, hidden)
    waiting = [
        url
        for url in hidden
        if (row := known.get(_hash(url))) is None
        or (not row.destination and row.attempts < MAX_ATTEMPTS and row.looked_up_at < today)
    ]
    opened_today = db.query(LinkDestination).filter(LinkDestination.looked_up_at >= today).count()
    now = waiting[: max(0, limit - opened_today)]
    destinations = {url: row.destination for url in hidden if (row := known.get(_hash(url)))}
    opened = await _look_up(db, now, seconds)
    destinations.update(opened)

    failed = 0
    for url, links in hidden.items():
        if url not in destinations:
            continue
        destination = destinations[url]
        if destination is None:
            failed += 1
        else:
            add(links, destination)
    return Lookups(found, failed, len(waiting) - len(opened), www)


async def _look_up(
    db: Session, urls: list[str], seconds: float | None = None
) -> dict[str, str | None]:
    """Open the links and remember where they lead; None for those that fail."""
    destinations: dict[str, str | None] = {}
    started = time.monotonic()
    async with httpx.AsyncClient(
        timeout=_TIMEOUT, headers={"User-Agent": "Mozilla/5.0 (compatible)"}
    ) as client:
        for start in range(0, len(urls), _BATCH):
            if seconds is not None and time.monotonic() - started >= seconds:
                break
            results = await _open_all(client, urls[start : start + _BATCH])
            _store(db, results)
            destinations.update(results)
            logger.info(f"Looked up {len(destinations)} of {len(urls)} links")
    return destinations


async def _open_all(client: httpx.AsyncClient, urls: list[str]) -> dict[str, str | None]:
    slots = asyncio.Semaphore(_AT_ONCE)

    async def open_one(url: str) -> str | None:
        async with slots:
            try:
                return await _follow(client, url)
            except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
                # The message can contain the link
                logger.info(f"A link of {site(url)} leads nowhere: {type(exc).__name__}")
                return None

    return dict(zip(urls, await asyncio.gather(*map(open_one, urls)), strict=True))


async def _follow(client: httpx.AsyncClient, url: str) -> str:
    """Open tracking addresses until one leads to a website, which isn't opened."""
    for _ in range(_MAX_HOPS):
        url = _unwrapped(url)
        if not is_redirect(url) or not may_open(url):
            return url
        url = re.sub(r"^http:", "https:", url, flags=re.IGNORECASE)
        await validate_url(url)
        # Only the headers are read; many tracking servers don't answer HEAD
        async with client.stream("GET", url, follow_redirects=False) as response:
            if not response.has_redirect_location:
                response.raise_for_status()
                return url
            url = urljoin(url, response.headers["Location"])
    raise ValueError("Too many redirects")


def _hash(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()


def _known(db: Session, urls: Iterable[str]) -> dict[str, LinkDestination]:
    rows = db.query(LinkDestination).filter(LinkDestination.address_hash.in_(map(_hash, urls)))
    return {row.address_hash: row for row in rows}


def _store(db: Session, results: dict[str, str | None]) -> None:
    now = datetime.now(UTC)
    statement = insert(LinkDestination).values(
        [
            {"address_hash": _hash(url), "destination": to, "attempts": 1, "looked_up_at": now}
            for url, to in results.items()
        ]
    )
    db.execute(
        statement.on_conflict_do_update(
            index_elements=["address_hash"],
            set_={
                "destination": statement.excluded.destination,
                "attempts": LinkDestination.attempts + 1,
                "looked_up_at": statement.excluded.looked_up_at,
            },
        )
    )
    db.commit()
