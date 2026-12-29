"""Gmail newsletter ingestion.

Provides Content model ingestion for Gmail newsletters using the unified
content model. Creates Content records with markdown as the primary format.
"""

import base64
import json
import os.path
import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from pydantic import BaseModel

from src.config import settings
from src.ingestion.credential_failures import SessionExpiredError
from src.ingestion.result import (
    IngestionError,
    IngestionResponse,
    SourceFetchResult,
    build_response_from_source_results,
)
from src.models.content import Content, ContentSource, ContentStatus
from src.services.mail_labels import LABEL_DAYS, labels_of, note_label, with_labels
from src.storage.database import get_db
from src.utils.content_hash import generate_markdown_hash
from src.utils.html_parser import extract_links, html_to_text
from src.utils.logging import get_logger
from src.utils.substack import (
    extract_substack_canonical_url,
    find_existing_substack_content,
    normalize_substack_url,
)

logger = get_logger(__name__)

_MAX_LABELLED = 5000  # Emails of one label looked up to note it on stored ones

# Gmail API scopes — ingest needs readonly; digest email delivery needs send.
# ``aca auth gmail`` must request this exact set so the saved token works.
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
]


def gmail_credentials_ready() -> bool:
    """True when a headless Gmail token is present (file or env JSON).

    Client secrets alone are not enough: ``aca auth gmail`` must mint a
    refresh token. Ingest must never open a browser OAuth flow.
    """
    if (settings.gmail_oauth_token_json or "").strip():
        return True
    return os.path.exists(settings.gmail_token_file)


class ContentData(BaseModel):
    """Data model for Gmail content ingestion (unified Content model)."""

    source_type: ContentSource
    source_id: str
    source_url: str | None = None

    title: str
    author: str | None = None
    publication: str | None = None
    published_date: datetime | None = None

    markdown_content: str
    links_json: list[str] | None = None
    metadata_json: dict | None = None

    raw_content: str | None = None  # Original HTML
    raw_format: str = "html"

    parser_used: str = "markitdown"
    content_hash: str


def html_to_markdown(html: str) -> str:
    """Convert HTML to markdown using Trafilatura-based converter.

    Uses a two-tier extraction approach:
    - Primary: Trafilatura for fast, high-quality extraction (~50ms)
    - Fallback: MarkItDown if Trafilatura is unavailable

    Args:
        html: HTML content to convert

    Returns:
        Markdown representation of the HTML
    """
    if not html:
        return ""

    try:
        from src.parsers.html_markdown import convert_html_to_markdown

        result = convert_html_to_markdown(html=html)
        if result:
            return result

        # If converter returned empty, fall back to text
        logger.debug("HTML-to-markdown converter returned empty, using text fallback")
        return html_to_text(html)

    except ImportError:
        # Trafilatura not installed, use legacy MarkItDown approach
        logger.debug("Trafilatura not available, using MarkItDown fallback")
        return _html_to_markdown_markitdown(html)
    except Exception as e:
        logger.warning(f"HTML-to-markdown conversion failed, falling back to text: {e}")
        return html_to_text(html)


def _html_to_markdown_markitdown(html: str) -> str:
    """Legacy MarkItDown-based HTML to markdown conversion.

    Used as fallback when Trafilatura is not available.

    Args:
        html: HTML content to convert

    Returns:
        Markdown representation of the HTML
    """
    try:
        from src.parsers.markitdown_parser import MarkItDownParser

        parser = MarkItDownParser()

        # MarkItDown can parse HTML directly, but we need to write to a temp file
        # because the API expects a file path for HTML
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".html", delete=False, encoding="utf-8"
        ) as f:
            f.write(html)
            temp_path = f.name

        try:
            import asyncio

            # Run the async parse method
            result = asyncio.get_event_loop().run_until_complete(
                parser.parse(Path(temp_path), format_hint="html")
            )
            return result.markdown_content or ""
        finally:
            # Clean up temp file
            Path(temp_path).unlink(missing_ok=True)

    except Exception as e:
        logger.warning(f"MarkItDown conversion failed, falling back to text: {e}")
        return html_to_text(html)


def _write_token_file(path: str, content: str) -> None:
    """Persist OAuth state when the filesystem allows it.

    Hardened containers run with a read-only root, and the credentials are
    already usable in memory, so a refused write is logged, never fatal.
    """
    try:
        with open(path, "w") as handle:
            handle.write(content)
    except OSError as exc:
        logger.warning("Gmail OAuth state not written to %s: %s", path, exc.strerror)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _arrival_days(
    after: datetime | None, before: datetime | None
) -> Iterator[tuple[datetime | None, datetime | None]]:
    """Split a range into days; without a start there is only one open range."""
    if after is None:
        yield None, before
        return
    start = _utc(after)
    end = _utc(before) if before else datetime.now(UTC)
    while start < end:
        next_start = min(start + timedelta(days=1), end)
        yield start, next_start
        start = next_start


def _arrival_query(query: str, start: datetime | None, end: datetime | None) -> str:
    # Gmail reads a plain date as midnight in California; a timestamp is exact.
    # One second early, because after: does not promise to include its own second.
    if start is not None:
        query = f"{query} after:{int(start.timestamp()) - 1}"
    if end is not None:
        query = f"{query} before:{int(_utc(end).timestamp())}"
    return query


class GmailClient:
    """Gmail API client for fetching newsletters."""

    def __init__(self) -> None:
        """Initialize Gmail client."""
        self.service = None
        self._authenticate()

    def _authenticate(self) -> None:
        """Authenticate with Gmail API using OAuth2.

        Token + credentials hydration: if ``gmail_oauth_token_json`` or
        ``gmail_credentials_json`` is set (typically via the
        ``GMAIL_OAUTH_TOKEN_JSON`` / ``GMAIL_CREDENTIALS_JSON`` env vars) and
        the corresponding file does not already exist on disk, the JSON is
        written to that file. This lets headless cloud deployments inject
        OAuth state without filesystem access — same pattern as YouTube.
        """
        # Hydrate token / credentials files from env when running in cloud
        if settings.gmail_oauth_token_json and not os.path.exists(settings.gmail_token_file):
            logger.info("Hydrating Gmail OAuth token file from GMAIL_OAUTH_TOKEN_JSON setting")
            _write_token_file(settings.gmail_token_file, settings.gmail_oauth_token_json)
        if settings.gmail_credentials_json and not os.path.exists(settings.gmail_credentials_file):
            logger.info("Hydrating Gmail credentials file from GMAIL_CREDENTIALS_JSON setting")
            _write_token_file(settings.gmail_credentials_file, settings.gmail_credentials_json)

        creds = None

        # Load existing credentials; a read-only filesystem that refused the
        # hydration above still authenticates from the setting itself.
        if os.path.exists(settings.gmail_token_file):
            creds = Credentials.from_authorized_user_file(settings.gmail_token_file, SCOPES)
        elif settings.gmail_oauth_token_json:
            creds = Credentials.from_authorized_user_info(
                json.loads(settings.gmail_oauth_token_json), SCOPES
            )

        # Refresh or get new credentials. Interactive OAuth belongs only in
        # ``aca auth gmail``; a worker that opens a browser hangs the pipeline.
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                logger.info("Refreshing Gmail credentials...")
                try:
                    creds.refresh(Request())
                except RefreshError:
                    # invalid_grant: revoked, expired (a "Testing" OAuth app
                    # kills refresh tokens after 7 days), or password changed.
                    raise SessionExpiredError(
                        source="gmail",
                        credential_label="OAuth refresh token",
                        refresh_command="aca auth gmail",
                    ) from None
                _write_token_file(settings.gmail_token_file, creds.to_json())
            else:
                raise FileNotFoundError(
                    "Gmail OAuth token is not available. Run `aca auth gmail` "
                    "locally, or set GMAIL_OAUTH_TOKEN_JSON for headless deployments."
                )

        self.service = build("gmail", "v1", credentials=creds)
        logger.info("Gmail API client initialized")

    def _extract_body(self, payload: dict[str, Any]) -> tuple[str | None, str | None]:
        """
        Extract HTML and plain text body from message payload.

        Args:
            payload: Gmail message payload

        Returns:
            Tuple of (html_body, text_body)
        """
        html_body = None
        text_body = None

        def extract_parts(part: dict[str, Any]) -> None:
            """Recursively extract parts from message."""
            nonlocal html_body, text_body

            mime_type = part.get("mimeType", "")
            body = part.get("body", {})
            data = body.get("data", "")

            # Decode base64 data if present
            if data:
                decoded = base64.urlsafe_b64decode(data).decode("utf-8", errors="ignore")
                if mime_type == "text/html":
                    html_body = decoded
                elif mime_type == "text/plain":
                    text_body = decoded

            # Recurse into multipart
            if "parts" in part:
                for subpart in part["parts"]:
                    extract_parts(subpart)

        extract_parts(payload)

        # If no text body but we have HTML, convert HTML to text
        if html_body and not text_body:
            text_body = html_to_text(html_body)

        return html_body, text_body

    def _parse_date(self, date_str: str) -> datetime:
        """
        Parse email date header.

        Args:
            date_str: RFC 2822 date string

        Returns:
            datetime object
        """
        from email.utils import parsedate_to_datetime

        try:
            return parsedate_to_datetime(date_str)
        except Exception as e:
            logger.warning(f"Error parsing date '{date_str}': {e}, using current time")
            return datetime.utcnow()

    def _extract_publication_name(self, sender: str) -> str:
        """
        Extract publication name from sender string.

        Args:
            sender: Email sender string (e.g., "Newsletter Name <email@example.com>")

        Returns:
            Publication name
        """
        # Try to extract name from "Name <email>" format
        if "<" in sender:
            name = sender.split("<")[0].strip()
            # Remove quotes if present
            name = name.strip('"').strip("'")
            if name:
                return name

        # Extract from email domain
        if "@" in sender:
            # Get email part
            email = sender.split("<")[-1].strip(">").strip()
            domain = email.split("@")[-1].split(".")[0]
            return domain.capitalize()

        return sender

    def fetch_content(
        self,
        query: str = "label:newsletters-ai",
        max_results: int = 10,
        after_date: datetime | None = None,
        before_date: datetime | None = None,
    ) -> list[ContentData]:
        """
        Fetch newsletters from Gmail as ContentData (unified Content model).

        With after_date, each day of arrival is searched on its own, so a busy
        day cannot use up the limit of the days before it. Without it, the
        newest messages are fetched.

        Args:
            query: Gmail search query (default: emails with 'newsletters' label)
            max_results: Maximum number of emails to fetch, per day if after_date is set
            after_date: Only fetch emails that arrived at or after this time
            before_date: Only fetch emails that arrived before this time

        Returns:
            List of ContentData objects ready for Content table
        """
        try:
            message_ids: list[str] = []
            for start, end in _arrival_days(after_date, before_date):
                full_query = _arrival_query(query, start, end)
                logger.info(f"Fetching content with query: {full_query}")
                message_ids.extend(self._list_message_ids(full_query, max_results))

            logger.info(f"Found {len(message_ids)} messages")

            # Fetch and parse each message
            contents = []
            for message_id in dict.fromkeys(message_ids):
                try:
                    content_data = self._fetch_and_parse_content(message_id)
                    if content_data:
                        contents.append(content_data)
                except Exception as e:
                    logger.error(f"Error parsing message {message_id}: {e}")
                    continue

            logger.info(f"Successfully parsed {len(contents)} content items")
            return contents

        except HttpError as error:
            logger.error(f"Gmail API error: {error}")
            raise

    def recent_message_ids(self, query: str) -> list[str]:
        """The messages of the last weeks, without fetching them."""
        return self._list_message_ids(f"{query} newer_than:{LABEL_DAYS}d", _MAX_LABELLED)

    def _list_message_ids(self, query: str, limit: int) -> list[str]:
        """Return up to ``limit`` matching message IDs, newest first."""
        message_ids: list[str] = []
        page_token: str | None = None
        while len(message_ids) < limit:
            # Gmail allows 500 per page; 100 keeps the batches reasonable.
            list_kwargs: dict = {
                "userId": "me",
                "q": query,
                "maxResults": min(100, limit - len(message_ids)),
            }
            if page_token:
                list_kwargs["pageToken"] = page_token
            results = self.service.users().messages().list(**list_kwargs).execute()
            message_ids.extend(message["id"] for message in results.get("messages", []))
            page_token = results.get("nextPageToken")
            if not page_token:
                break
        return message_ids

    def _fetch_and_parse_content(self, message_id: str) -> ContentData | None:
        """
        Fetch and parse a single Gmail message as ContentData.

        Args:
            message_id: Gmail message ID

        Returns:
            ContentData object or None if parsing fails
        """
        try:
            # Get full message
            message = (
                self.service.users()
                .messages()
                .get(userId="me", id=message_id, format="full")
                .execute()
            )

            # Extract headers
            headers = {h["name"]: h["value"] for h in message["payload"]["headers"]}

            # Extract key metadata
            subject = headers.get("Subject", "No Subject")
            sender = headers.get("From", "Unknown")
            date_str = headers.get("Date", "")
            message_id_header = headers.get("Message-ID", message_id)

            # Arrival rather than the Date header: digests select by this date, and
            # mail is fetched by arrival, so the two must fall on the same day.
            arrived_ms = message.get("internalDate")
            published_date = (
                datetime.fromtimestamp(int(arrived_ms) / 1000, UTC)
                if arrived_ms
                else self._parse_date(date_str)
            )

            # Extract sender name and email
            sender_email = sender
            publication = self._extract_publication_name(sender)

            # Extract body (HTML and text)
            html_body, text_body = self._extract_body(message["payload"])

            # Convert HTML to markdown (primary content format)
            # Track which parser was used for metadata
            markdown_content = ""
            parser_used = "trafilatura"

            if html_body:
                try:
                    from src.parsers.html_markdown import convert_html_to_markdown

                    markdown_content = convert_html_to_markdown(html=html_body)
                    if markdown_content:
                        logger.debug(
                            f"Trafilatura extraction successful for {subject}: "
                            f"{len(markdown_content)} chars"
                        )
                    else:
                        # Trafilatura returned empty, fall back to text
                        markdown_content = html_to_text(html_body)
                        parser_used = "text_fallback"
                except ImportError:
                    # Trafilatura not installed, use legacy MarkItDown
                    markdown_content = html_to_markdown(html_body)
                    parser_used = "markitdown"
            elif text_body:
                # If no HTML, use plain text as markdown
                markdown_content = text_body
                parser_used = "plaintext"

            if not markdown_content:
                logger.warning(f"No content found for message {message_id}")
                return None

            # Extract links from HTML
            links = extract_links(html_body) if html_body else []

            canonical_substack_url = extract_substack_canonical_url(links=links)

            # Generate content hash from normalized markdown
            content_hash = generate_markdown_hash(markdown_content)

            # Create content data
            content_data = ContentData(
                source_type=ContentSource.GMAIL,
                source_id=message_id_header,
                source_url=canonical_substack_url,
                title=subject,
                author=sender_email,
                publication=publication,
                published_date=published_date,
                markdown_content=markdown_content,
                links_json=links if links else None,
                metadata_json={
                    "gmail_message_id": message_id,
                    "has_html": bool(html_body),
                    "has_text": bool(text_body),
                    **({"substack_url": canonical_substack_url} if canonical_substack_url else {}),
                },
                raw_content=html_body,  # Preserve original HTML
                raw_format="html" if html_body else "text",
                parser_used=parser_used,
                content_hash=content_hash,
            )

            logger.debug(f"Parsed content: {subject} from {publication}")
            return content_data

        except Exception as e:
            logger.error(f"Error fetching message {message_id}: {e}")
            return None


class GmailContentIngestionService:
    """Service for ingesting Gmail newsletters into the unified Content model.

    This is the preferred ingestion service for new code. It creates Content
    records with markdown as the primary format, enabling the unified content
    pipeline for summarization and digest creation.
    """

    def __init__(self) -> None:
        """Initialize Gmail content ingestion service."""
        self.client = GmailClient()

    def ingest_content(
        self,
        query: str = "label:newsletters-ai",
        max_results: int = 10,
        after_date: datetime | None = None,
        before_date: datetime | None = None,
        force_reprocess: bool = False,
        label: str | None = None,
    ) -> IngestionResponse:
        """
        Ingest newsletters from Gmail and store as Content records.

        Args:
            query: Gmail search query
            max_results: Maximum number to fetch, per day if after_date is set
            after_date: Only fetch mail that arrived at or after this time
            before_date: Only fetch mail that arrived before this time
            force_reprocess: If True, reprocess existing content (updates data and resets status)
            label: The Gmail label the query asks for, noted on its emails

        Returns:
            Canonical IngestionResponse envelope.
        """
        logger.info("Starting Gmail content ingestion (unified Content model)...")

        # Fetch content
        contents = self.client.fetch_content(
            query=query, max_results=max_results, after_date=after_date, before_date=before_date
        )

        fetch_result = SourceFetchResult(url=query, name="gmail")
        if label:
            for fetched in contents:
                fetched.metadata_json = with_labels(fetched.metadata_json, [label])
        if not contents:
            logger.info("No content found")
            self._note_label(query, label)
            return build_response_from_source_results(
                command="ingest.gmail",
                source="gmail",
                items_ingested=0,
                source_results=[fetch_result],
            )

        # Store in database
        count = 0
        persist_errors: list[IngestionError] = []
        with get_db() as db:
            # --- Bulk query optimization ---
            source_ids = [c.source_id for c in contents if c.source_id]
            content_hashes = [c.content_hash for c in contents if c.content_hash]

            # Bulk fetch existing content by source_id
            existing_by_source_id = {
                (c.source_type, c.source_id): c
                for c in db.query(Content)
                .filter(
                    Content.source_type == ContentSource.GMAIL,
                    Content.source_id.in_(source_ids),
                )
                .all()
            }

            # Bulk fetch existing content by content_hash
            existing_by_content_hash = {
                c.content_hash: c
                for c in db.query(Content).filter(Content.content_hash.in_(content_hashes)).all()
            }
            # --- End of optimization ---

            for content_data in contents:
                try:
                    # A savepoint per item: rolling the session back would also
                    # discard every item stored before the one that failed.
                    with db.begin_nested():
                        # Check if already exists by source_type + source_id (unique composite)
                        existing = existing_by_source_id.get(
                            (content_data.source_type, content_data.source_id)
                        )

                        substack_duplicate = None
                        if not existing and content_data.source_url:
                            canonical_url = normalize_substack_url(content_data.source_url)
                            substack_duplicate = find_existing_substack_content(db, canonical_url)

                        # If not found by source_id, check by content_hash (cross-source duplicate)
                        content_duplicate = None
                        if not existing and not substack_duplicate and content_data.content_hash:
                            content_duplicate = existing_by_content_hash.get(
                                content_data.content_hash
                            )

                        if existing:
                            if force_reprocess:
                                # Update existing content and reset status for reprocessing
                                existing.title = content_data.title
                                existing.author = content_data.author
                                existing.publication = content_data.publication
                                existing.published_date = content_data.published_date
                                existing.markdown_content = content_data.markdown_content
                                existing.links_json = content_data.links_json
                                existing.metadata_json = with_labels(
                                    content_data.metadata_json, labels_of(existing.metadata_json)
                                )
                                existing.raw_content = content_data.raw_content
                                existing.raw_format = content_data.raw_format
                                existing.parser_used = content_data.parser_used
                                existing.content_hash = content_data.content_hash
                                existing.status = ContentStatus.PARSED
                                existing.error_message = None
                                count += 1
                                logger.info(f"Updated for reprocessing: {content_data.title}")
                                continue
                            else:
                                logger.debug(
                                    f"Content already exists (use --force to reprocess): "
                                    f"{content_data.source_id}"
                                )
                                continue

                        elif substack_duplicate:
                            logger.info(
                                f"Substack URL duplicate detected: '{content_data.title}' "
                                f"matches existing content ID {substack_duplicate.id}"
                            )

                            content = Content(
                                source_type=content_data.source_type,
                                source_id=content_data.source_id,
                                source_url=content_data.source_url,
                                title=content_data.title,
                                author=content_data.author,
                                publication=content_data.publication,
                                published_date=content_data.published_date,
                                markdown_content=content_data.markdown_content,
                                links_json=content_data.links_json,
                                metadata_json=content_data.metadata_json,
                                raw_content=content_data.raw_content,
                                raw_format=content_data.raw_format,
                                parser_used=content_data.parser_used,
                                content_hash=content_data.content_hash,
                                canonical_id=substack_duplicate.id,
                                status=ContentStatus.COMPLETED,
                            )
                            db.add(content)
                            count += 1
                            logger.info(
                                f"Linked Substack duplicate to canonical ID {substack_duplicate.id}"
                            )
                            continue

                        elif content_duplicate:
                            # Found duplicate by content hash from different source
                            logger.info(
                                f"Content duplicate detected: '{content_data.title}' "
                                f"matches existing content ID {content_duplicate.id} "
                                f"(source: {content_duplicate.source_type.value})"
                            )

                            # Create content but link to canonical version
                            content = Content(
                                source_type=content_data.source_type,
                                source_id=content_data.source_id,
                                source_url=content_data.source_url,
                                title=content_data.title,
                                author=content_data.author,
                                publication=content_data.publication,
                                published_date=content_data.published_date,
                                markdown_content=content_data.markdown_content,
                                links_json=content_data.links_json,
                                metadata_json=content_data.metadata_json,
                                raw_content=content_data.raw_content,
                                raw_format=content_data.raw_format,
                                parser_used=content_data.parser_used,
                                content_hash=content_data.content_hash,
                                canonical_id=content_duplicate.id,  # Link to canonical
                                status=ContentStatus.COMPLETED,  # Mark as completed (duplicate)
                            )
                            db.add(content)
                            count += 1
                            logger.info(f"Linked duplicate to canonical ID {content_duplicate.id}")
                            continue

                        # Create new content
                        content = Content(
                            source_type=content_data.source_type,
                            source_id=content_data.source_id,
                            source_url=content_data.source_url,
                            title=content_data.title,
                            author=content_data.author,
                            publication=content_data.publication,
                            published_date=content_data.published_date,
                            markdown_content=content_data.markdown_content,
                            links_json=content_data.links_json,
                            metadata_json=content_data.metadata_json,
                            raw_content=content_data.raw_content,
                            raw_format=content_data.raw_format,
                            parser_used=content_data.parser_used,
                            content_hash=content_data.content_hash,
                            status=ContentStatus.PARSED,  # Ready for summarization
                        )

                        db.add(content)
                        db.flush()  # Ensure content.id is assigned for indexing

                        # Index for search (fail-safe — never blocks ingestion)
                        try:
                            from src.services.indexing import index_content

                            index_content(content, db)
                        except Exception:
                            pass

                        count += 1
                        logger.info(f"Ingested: {content_data.title}")

                except Exception as e:
                    logger.error(f"Error storing content: {e}")
                    persist_errors.append(
                        IngestionError(
                            code="persistence_error",
                            message="A Gmail message could not be persisted",
                            url=content_data.source_url,
                        )
                    )
                    continue

        self._note_label(query, label)
        fetch_result.items_fetched = count
        fetch_result.items_failed = len(persist_errors)
        fetch_result.item_errors.extend(persist_errors)
        logger.info(f"Successfully ingested {count} content items")
        return build_response_from_source_results(
            command="ingest.gmail",
            source="gmail",
            items_ingested=count,
            source_results=[fetch_result],
        )

    def _note_label(self, query: str, label: str | None) -> None:
        """Note the label on emails stored before, for example by the import of another label."""
        if not label:
            return
        try:
            message_ids = self.client.recent_message_ids(query)
            with get_db() as db:
                added = note_label(db, label, message_ids)
                db.commit()
            logger.info(f"Noted the label {label} on {added} stored articles")
        except Exception:
            # The emails themselves are stored; the next import tries this again
            logger.exception(f"Could not note the label {label} on stored emails")
