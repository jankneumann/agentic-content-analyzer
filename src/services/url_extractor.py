"""URL content extraction service.

This service fetches URLs and extracts their content to markdown,
integrating with the existing parser infrastructure.
"""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import httpx
from sqlalchemy.orm.attributes import flag_modified

from src.models.content import Content, ContentSource, ContentStatus
from src.queue.execution_claim import (
    ClaimRejected,
    ContentExecutionPhase,
    acquire_content_execution,
    current_execution_claim,
    guard_content_execution,
)
from src.utils.content_hash import generate_markdown_hash
from src.utils.logging import get_logger
from src.utils.security import validate_url

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = get_logger(__name__)

# Default timeout for URL fetching
DEFAULT_TIMEOUT = 30.0

# Maximum content size to download (10MB)
MAX_CONTENT_SIZE = 10 * 1024 * 1024

# Allowed content types for HTML extraction
ALLOWED_CONTENT_TYPES = ("text/html", "application/xhtml+xml")

# User agent for web requests
USER_AGENT = (
    "Mozilla/5.0 (compatible; NewsletterAggregator/1.0; "
    "+https://github.com/jankneumann/agentic-content-analyzer)"
)


class URLExtractor:
    """Service for extracting content from URLs.

    Uses httpx for async HTTP requests and routes content
    through the existing parser infrastructure.
    """

    def __init__(self, db: "Session") -> None:
        """Initialize the URL extractor.

        Args:
            db: SQLAlchemy database session
        """
        self.db = db

    async def extract_content(self, content_id: int, *, resume_owned: bool = False) -> Content:
        """Extract and parse content from a URL.

        Fetches the URL, parses HTML to markdown, and updates
        the Content record with the extracted content.

        Args:
            content_id: ID of the Content record to process

        Returns:
            Updated Content record

        Raises:
            ValueError: If content not found or has no URL
            httpx.HTTPError: If URL fetch fails
        """
        # Get the content record
        content = self.db.query(Content).filter(Content.id == content_id).first()
        if not content:
            raise ValueError(f"Content not found: {content_id}")

        if not content.source_url:
            raise ValueError(f"Content has no source URL: {content_id}")

        claim = current_execution_claim()
        if claim is not None:
            content = acquire_content_execution(
                self.db,
                content_id,
                ContentExecutionPhase.PARSING,
                allow_interrupted=resume_owned,
            )
        else:
            content.status = ContentStatus.PARSING
        self.db.commit()

        try:
            # Fetch the URL
            html_content, final_url = await self._fetch_url(content.source_url)

            # Parse HTML to markdown
            markdown_content, metadata = await self._parse_html(html_content, final_url)

            if claim is not None:
                content = guard_content_execution(
                    self.db,
                    content_id,
                    ContentExecutionPhase.PARSING,
                )

            # Mutate only after the final claim and Content fence is locked.
            content.markdown_content = markdown_content
            content.content_hash = generate_markdown_hash(markdown_content)
            content.status = ContentStatus.PARSED
            content.error_message = None
            content.parsed_at = datetime.now(UTC)
            content.parser_used = "URLExtractor"
            if claim is not None:
                content.status_operation_id = None
                content.status_claim_generation = None
                content.status_operation_phase = None
                content.status_owner_version = None

            # Update title if still set to URL placeholder
            if metadata.get("title") and content.title == content.source_url:
                content.title = metadata["title"]

            # Store additional metadata (use flag_modified for JSON mutation tracking)
            if content.metadata_json is None:
                content.metadata_json = {}
            content.metadata_json.update(metadata)
            flag_modified(content, "metadata_json")

            self.db.commit()
            logger.info(f"Successfully extracted content from {content.source_url}")

            return content

        except ClaimRejected:
            self.db.rollback()
            raise
        except Exception:
            self.db.rollback()
            if claim is not None:
                content = guard_content_execution(
                    self.db,
                    content_id,
                    ContentExecutionPhase.PARSING,
                )
                content.status_owner_version = (content.status_owner_version or 0) + 1
            else:
                content = self.db.query(Content).filter(Content.id == content_id).first()
                if content is None:
                    raise
            content.status = ContentStatus.FAILED
            # Secure error message to prevent information leakage
            content.error_message = "Content extraction failed. Please try again later."
            self.db.commit()
            logger.error(f"Failed to extract content from {content.source_url}", exc_info=True)
            raise

    async def _fetch_url(self, url: str) -> tuple[str, str]:
        """Fetch content from a URL.

        Handles redirects manually to ensure strict SSRF validation at each step.

        Args:
            url: URL to fetch

        Returns:
            Tuple of (html_content, final_url after redirects)

        Raises:
            httpx.HTTPError: If fetch fails
            ValueError: If content is too large, not HTML, or redirects exceed limit
        """
        max_redirects = 10
        redirect_count = 0
        current_url = url

        async with httpx.AsyncClient(
            timeout=DEFAULT_TIMEOUT,
            follow_redirects=False,  # Handle redirects manually for security check
            headers={"User-Agent": USER_AGENT},
        ) as client:
            while redirect_count < max_redirects:
                # Validate URL before request to prevent SSRF
                await validate_url(current_url)

                # Stream response
                async with client.stream("GET", current_url) as response:
                    # Handle redirects
                    if response.is_redirect:
                        location = response.headers.get("Location")
                        if not location:
                            # 3xx without Location header, treat as error or stop?
                            # Standard behavior is to stop if no location.
                            response.raise_for_status()

                        from urllib.parse import urljoin

                        # Resolve relative URLs
                        current_url = urljoin(str(response.url), location)
                        redirect_count += 1
                        continue

                    # Raise for 4xx/5xx errors
                    response.raise_for_status()

                    # Check content size from headers
                    content_length = response.headers.get("content-length")
                    if content_length and int(content_length) > MAX_CONTENT_SIZE:
                        raise ValueError(
                            f"Content too large: {content_length} bytes (max {MAX_CONTENT_SIZE})"
                        )

                    # Check content type
                    content_type = response.headers.get("content-type", "")
                    if not any(content_type.startswith(ct) for ct in ALLOWED_CONTENT_TYPES):
                        raise ValueError(
                            f"Unsupported content type: {content_type} (expected HTML)"
                        )

                    # Download content in chunks
                    content_chunks = []
                    current_size = 0
                    async for chunk in response.aiter_bytes():
                        current_size += len(chunk)
                        if current_size > MAX_CONTENT_SIZE:
                            raise ValueError(
                                f"Response body too large (max {MAX_CONTENT_SIZE} bytes)"
                            )
                        content_chunks.append(chunk)

                    # Reassemble and decode content
                    body_bytes = b"".join(content_chunks)

                    # Use detected encoding or fallback to utf-8
                    encoding = response.encoding or "utf-8"
                    try:
                        text = body_bytes.decode(encoding)
                    except (LookupError, UnicodeDecodeError):
                        # Fallback to utf-8 with replacement if encoding fails
                        text = body_bytes.decode("utf-8", errors="replace")

                    return text, str(response.url)

            raise ValueError(f"Too many redirects (max {max_redirects})")

    async def _parse_html(self, html_content: str, url: str) -> tuple[str, dict]:
        """Parse HTML content to markdown.

        Uses the existing parser router if available, otherwise
        falls back to basic extraction.

        Args:
            html_content: Raw HTML content
            url: URL for context (e.g., resolving relative links)

        Returns:
            Tuple of (markdown_content, metadata_dict)
        """
        metadata: dict = {}

        try:
            # Use trafilatura for high-quality web content extraction
            import trafilatura

            # Extract main content with metadata
            downloaded = html_content if html_content else trafilatura.fetch_url(url)
            markdown_content = trafilatura.extract(
                downloaded,
                include_comments=False,
                include_tables=True,
                include_links=True,
                output_format="markdown",
            )

            if not markdown_content:
                # Fallback to basic extraction if trafilatura returns nothing
                markdown_content = self._basic_html_extraction(html_content)
                metadata = {
                    "word_count": len(markdown_content.split()),
                    "source_url": url,
                    "parser_fallback": True,
                }
            else:
                metadata = {
                    "word_count": len(markdown_content.split()),
                    "source_url": url,
                }

                # Try to extract title
                extracted_meta = trafilatura.extract_metadata(downloaded)
                if extracted_meta and extracted_meta.title:
                    metadata["title"] = extracted_meta.title
                if extracted_meta and extracted_meta.date:
                    metadata["page_date"] = extracted_meta.date

        except ImportError:
            # Fallback to basic extraction if trafilatura not available
            markdown_content = self._basic_html_extraction(html_content)
            metadata = {
                "word_count": len(markdown_content.split()),
                "source_url": url,
                "parser_fallback": True,
            }

        except Exception as e:
            logger.warning(f"Trafilatura extraction failed, using fallback: {e}")
            markdown_content = self._basic_html_extraction(html_content)
            metadata = {
                "word_count": len(markdown_content.split()),
                "source_url": url,
                "parser_fallback": True,
                "parser_error": "Advanced parsing failed, used fallback",
            }

        return markdown_content, metadata

    def _basic_html_extraction(self, html_content: str) -> str:
        """Basic HTML to text extraction fallback.

        Strips HTML tags and normalizes whitespace. This is a simple
        fallback when the parser router is not available.

        Args:
            html_content: Raw HTML content

        Returns:
            Plain text content
        """
        import re

        # Remove script and style elements
        text = re.sub(
            r"<(script|style)[^>]*>.*?</\1>", "", html_content, flags=re.DOTALL | re.IGNORECASE
        )

        # Remove HTML tags
        text = re.sub(r"<[^>]+>", " ", text)

        # Decode HTML entities
        import html

        text = html.unescape(text)

        # Normalize whitespace
        text = " ".join(text.split())

        return text


async def extract_url_to_content(
    db: "Session",
    url: str,
    title: str | None = None,
    excerpt: str | None = None,
    tags: list[str] | None = None,
    notes: str | None = None,
    source: str | None = None,
) -> Content:
    """Create a Content record from a URL and extract its content.

    This is a convenience function that creates the Content record
    and immediately starts extraction.

    Args:
        db: SQLAlchemy database session
        url: URL to save and extract
        title: Optional title (extracted if not provided)
        excerpt: Optional excerpt/selection from the page
        tags: Optional list of tags
        notes: Optional user notes
        source: Optional source identifier (e.g., "ios_shortcut")

    Returns:
        Created Content record (extraction may still be in progress)
    """
    # Check for duplicate
    existing = db.query(Content).filter(Content.source_url == url).first()
    if existing:
        return existing

    # Create content record
    metadata = {}
    if excerpt:
        metadata["excerpt"] = excerpt
    if tags:
        metadata["tags"] = tags
    if notes:
        metadata["notes"] = notes
    if source:
        metadata["capture_source"] = source

    content = Content(
        source_type=ContentSource.WEBPAGE,
        source_id=f"webpage:{url}",
        source_url=url,
        title=title or url,  # Use URL as title until extracted
        markdown_content="",  # Placeholder until extraction completes
        content_hash=generate_markdown_hash(""),
        status=ContentStatus.PENDING,
        metadata_json=metadata if metadata else None,
        ingested_at=datetime.now(UTC),
    )

    db.add(content)
    db.commit()
    db.refresh(content)

    return content
