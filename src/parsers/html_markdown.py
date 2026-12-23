"""HTML to Markdown converter with two-tier extraction.

Provides high-quality HTML-to-markdown conversion using:
- Trafilatura (primary): Fast, academic-quality extraction (~50ms)
- Crawl4AI (fallback): JS rendering for dynamic content (~2-5s)

Crawl4AI supports two modes selected by settings:
- Local mode: AsyncWebCrawler in-process (requires crawl4ai package)
- Remote mode: HTTP POST to Docker-hosted server (requires crawl4ai_server_url)

Usage:
    converter = HtmlMarkdownConverter()

    # From URL (RSS feeds)
    markdown = await converter.convert(url="https://example.com/article")

    # From raw HTML (Gmail)
    markdown = await converter.convert(html="<html>...</html>")

    # Batch conversion
    results = await converter.batch_convert([
        {"url": "https://example.com/1"},
        {"html": "<html>...</html>"},
    ])
"""

import asyncio
from dataclasses import dataclass
from typing import Any

import httpx

from src.utils.logging import get_logger

logger = get_logger(__name__)

# trafilatura's own download limits.
_FETCH_TIMEOUT_SECONDS = 30
_FETCH_MAX_BYTES = 20_000_000
_FETCH_USER_AGENT = (
    "Mozilla/5.0 (compatible; NewsletterAggregator/1.0; "
    "+https://github.com/jankneumann/agentic-content-analyzer)"
)


@dataclass
class QualityValidation:
    """Result of markdown quality validation."""

    valid: bool
    issues: list[str]
    stats: dict[str, Any]


@dataclass
class ConversionResult:
    """Result of HTML to markdown conversion."""

    markdown: str | None
    method: str  # "trafilatura", "crawl4ai", or "failed"
    quality: QualityValidation | None = None
    error: str | None = None


def _fetch_html(url: str) -> bytes | None:
    """Download a page, or return None if it is unavailable or oversized.

    Replaces ``trafilatura.fetch_url``, which ignores ``HTTPS_PROXY`` and so
    never reaches the internet from a host whose only egress is a proxy. The
    bytes stay undecoded: trafilatura detects the encoding itself.
    """
    body = bytearray()
    try:
        with httpx.stream(
            "GET",
            url,
            timeout=_FETCH_TIMEOUT_SECONDS,
            follow_redirects=True,
            headers={"User-Agent": _FETCH_USER_AGENT},
        ) as response:
            if response.status_code != 200:
                logger.warning(f"Fetching {url} returned HTTP {response.status_code}")
                return None
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > _FETCH_MAX_BYTES:
                    logger.warning(f"Fetching {url} stopped at {_FETCH_MAX_BYTES} bytes")
                    return None
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        logger.warning(f"Fetching {url} failed: {type(exc).__name__}")
        return None
    return bytes(body)


def validate_markdown_quality(
    markdown: str | None,
    min_length: int = 200,
) -> QualityValidation:
    """Validate extracted markdown quality.

    Args:
        markdown: Markdown content to validate
        min_length: Minimum acceptable content length

    Returns:
        QualityValidation with validity status, issues, and stats
    """
    issues: list[str] = []

    if not markdown:
        return QualityValidation(
            valid=False,
            issues=["No content extracted"],
            stats={"length": 0, "has_headings": False, "has_links": False, "code_blocks": 0},
        )

    # Length check
    if len(markdown) < min_length:
        issues.append(f"Content too short: {len(markdown)} chars (min: {min_length})")

    # Structure checks
    has_headings = "#" in markdown
    has_paragraphs = "\n\n" in markdown
    has_links = "](" in markdown

    if not has_headings and not has_paragraphs:
        issues.append("No document structure detected (no headings or paragraphs)")

    # Code block integrity check
    code_block_count = markdown.count("```")
    if code_block_count % 2 != 0:
        issues.append("Unmatched code blocks")

    return QualityValidation(
        valid=len(issues) == 0,
        issues=issues,
        stats={
            "length": len(markdown),
            "has_headings": has_headings,
            "has_paragraphs": has_paragraphs,
            "has_links": has_links,
            "code_blocks": code_block_count // 2,
        },
    )


CACHE_MODE_MAP: dict[str, Any] = {}
"""CacheMode enum mapping — populated lazily when crawl4ai is available."""


def _build_cache_mode_map() -> dict[str, Any]:
    """Build CacheMode mapping from crawl4ai, or return empty dict if unavailable."""
    try:
        from crawl4ai import CacheMode

        return {
            "bypass": CacheMode.BYPASS,
            "enabled": CacheMode.ENABLED,
            "disabled": CacheMode.DISABLED,
            "read_only": CacheMode.READ_ONLY,
            "write_only": CacheMode.WRITE_ONLY,
        }
    except ImportError:
        return {}


class HtmlMarkdownConverter:
    """Two-tier HTML to Markdown converter with async support.

    Primary extraction uses Trafilatura for speed and quality.
    Falls back to Crawl4AI for JavaScript-heavy content (URL-only).

    Crawl4AI supports two modes:
    - Local: AsyncWebCrawler in-process (requires crawl4ai package install)
    - Remote: HTTP POST /md to Docker-hosted server (requires server_url)
    """

    def __init__(
        self,
        use_crawl4ai_fallback: bool | None = None,
        min_length_threshold: int | None = None,
        server_url: str | None = None,
        cache_mode: str | None = None,
        page_timeout: int | None = None,
        excluded_tags: list[str] | None = None,
    ) -> None:
        """Initialize converter.

        Constructor kwargs take precedence over settings. Pass None to use settings values.

        Args:
            use_crawl4ai_fallback: Enable Crawl4AI fallback (default from settings.crawl4ai_enabled)
            min_length_threshold: Minimum content length before triggering fallback
            server_url: Remote Crawl4AI server URL (default from settings.crawl4ai_server_url)
            cache_mode: Cache mode string (default from settings.crawl4ai_cache_mode)
            page_timeout: Page load timeout in ms (default from settings.crawl4ai_page_timeout)
            excluded_tags: HTML tags to exclude (default from settings.crawl4ai_excluded_tags)
        """
        from src.config.settings import get_settings

        settings = get_settings()

        self.use_fallback = (
            use_crawl4ai_fallback
            if use_crawl4ai_fallback is not None
            else settings.crawl4ai_enabled
        )
        self.min_length_threshold = (
            min_length_threshold if min_length_threshold is not None else 200
        )
        self.server_url = server_url if server_url is not None else settings.crawl4ai_server_url
        self.page_timeout = (
            page_timeout if page_timeout is not None else settings.crawl4ai_page_timeout
        )
        self.excluded_tags = (
            excluded_tags if excluded_tags is not None else settings.crawl4ai_excluded_tags
        )

        # Parse and validate cache mode
        cache_mode_str = cache_mode if cache_mode is not None else settings.crawl4ai_cache_mode
        self._cache_mode_str = cache_mode_str
        self._cache_mode_enum: Any = None  # Resolved lazily for local mode

        self._trafilatura_available: bool | None = None
        self._crawl4ai_available: bool | None = None

    def _resolve_cache_mode(self) -> Any:
        """Resolve cache mode string to CacheMode enum (local mode only).

        Returns:
            CacheMode enum value

        Raises:
            ValueError: If cache mode string is not recognized
        """
        global CACHE_MODE_MAP
        if not CACHE_MODE_MAP:
            CACHE_MODE_MAP = _build_cache_mode_map()
        if not CACHE_MODE_MAP:
            # crawl4ai not installed — caller should check _check_crawl4ai() first
            return None
        if self._cache_mode_str not in CACHE_MODE_MAP:
            valid = ", ".join(sorted(CACHE_MODE_MAP.keys()))
            raise ValueError(
                f"Invalid crawl4ai_cache_mode '{self._cache_mode_str}'. Valid options: {valid}"
            )
        return CACHE_MODE_MAP[self._cache_mode_str]

    def _check_trafilatura(self) -> bool:
        """Check if trafilatura is available."""
        if self._trafilatura_available is None:
            try:
                import trafilatura  # noqa: F401

                self._trafilatura_available = True
            except ImportError:
                self._trafilatura_available = False
                logger.warning("trafilatura not installed, falling back to basic conversion")
        return self._trafilatura_available

    def _check_crawl4ai(self) -> bool:
        """Check if crawl4ai is available."""
        if self._crawl4ai_available is None:
            try:
                import crawl4ai  # noqa: F401

                self._crawl4ai_available = True
            except ImportError:
                self._crawl4ai_available = False
                logger.debug("crawl4ai not installed, fallback disabled")
        return self._crawl4ai_available

    def _convert_with_trafilatura_sync(
        self,
        url: str | None = None,
        html: str | None = None,
    ) -> str | None:
        """Synchronous Trafilatura extraction (called via to_thread).

        Args:
            url: URL to fetch and extract
            html: Raw HTML to extract from

        Returns:
            Extracted markdown or None
        """
        if not self._check_trafilatura():
            return None

        from trafilatura import extract

        try:
            # Get HTML content
            if url and not html:
                document: str | bytes | None = _fetch_html(url)
            else:
                document = html

            if not document:
                return None

            # Extract with markdown output
            result = extract(
                document,
                output_format="markdown",
                include_formatting=True,
                include_links=True,
                include_tables=True,
                favor_precision=True,
                with_metadata=False,  # We handle metadata separately
            )

            # trafilatura.extract() returns str | None but is typed as Any
            return str(result) if result else None

        except Exception as e:
            logger.error(f"Trafilatura extraction failed: {e}")
            return None

    async def _convert_with_trafilatura(
        self,
        url: str | None = None,
        html: str | None = None,
    ) -> str | None:
        """Async wrapper for Trafilatura extraction.

        Args:
            url: URL to fetch and extract
            html: Raw HTML to extract from

        Returns:
            Extracted markdown or None
        """
        return await asyncio.to_thread(self._convert_with_trafilatura_sync, url, html)

    async def _convert_with_crawl4ai(self, url: str) -> str | None:
        """Crawl4AI extraction for JavaScript-heavy content.

        Dispatches to remote (HTTP) or local (in-process browser) mode
        based on whether server_url is configured.

        Note: Crawl4AI requires a URL - cannot process raw HTML.

        Args:
            url: URL to fetch and extract

        Returns:
            Extracted markdown or None
        """
        if self.server_url:
            return await self._convert_with_crawl4ai_remote(url)
        return await self._convert_with_crawl4ai_local(url)

    async def _convert_with_crawl4ai_remote(self, url: str) -> str | None:
        """Extract content via remote Crawl4AI Docker server (POST /md).

        Args:
            url: URL to extract content from

        Returns:
            Extracted markdown or None
        """
        try:
            timeout_seconds = self.page_timeout / 1000 + 5  # page timeout + network buffer
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                response = await client.post(
                    f"{self.server_url}/md",
                    json={"url": url, "c": self._cache_mode_str},
                    headers={"Content-Type": "application/json"},
                )
                if response.status_code == 200:
                    data = response.json()
                    markdown = data.get("result", {}).get("markdown")
                    return str(markdown) if markdown else None
                logger.warning(
                    "Crawl4AI remote server returned HTTP %d for %s",
                    response.status_code,
                    url,
                )
                return None
        except httpx.ConnectError:
            logger.warning(
                "Crawl4AI remote server unreachable at %s — is it running?",
                self.server_url,
            )
            return None
        except httpx.TimeoutException:
            logger.warning(
                "Crawl4AI remote server timed out for %s (timeout: %.0fs)",
                url,
                self.page_timeout / 1000,
            )
            return None
        except Exception as e:
            logger.error("Crawl4AI remote extraction failed: %s", e)
            return None

    async def _convert_with_crawl4ai_local(self, url: str) -> str | None:
        """Crawl4AI extraction via in-process AsyncWebCrawler (local browser).

        Args:
            url: URL to fetch and extract

        Returns:
            Extracted markdown or None
        """
        if not self._check_crawl4ai():
            return None

        try:
            from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig
            from crawl4ai.content_filter_strategy import PruningContentFilter
            from crawl4ai.markdown_generation_strategy import DefaultMarkdownGenerator

            cache_mode = self._resolve_cache_mode()

            # Configure content filtering
            content_filter = PruningContentFilter(
                threshold=0.45,
                threshold_type="dynamic",
                min_word_threshold=5,
            )

            md_generator = DefaultMarkdownGenerator(content_filter=content_filter)

            config_kwargs: dict[str, Any] = {
                "markdown_generator": md_generator,
                "page_timeout": self.page_timeout,
                "excluded_tags": self.excluded_tags,
            }
            if cache_mode is not None:
                config_kwargs["cache_mode"] = cache_mode

            config = CrawlerRunConfig(**config_kwargs)

            browser_config = BrowserConfig(headless=True, verbose=False)

            async with AsyncWebCrawler(config=browser_config) as crawler:
                result = await crawler.arun(url=url, config=config)

                if result.success:
                    # fit_markdown is the cleaned/filtered version (typed as Any)
                    markdown_content = result.markdown.fit_markdown
                    return str(markdown_content) if markdown_content else None

                logger.warning("Crawl4AI local extraction failed for %s", url)
                return None

        except Exception as e:
            logger.error("Crawl4AI local extraction failed: %s", e)
            return None

    def _passes_quality_check(self, markdown: str | None) -> bool:
        """Quick quality gate check.

        Args:
            markdown: Markdown content to check

        Returns:
            True if content passes quality threshold
        """
        if not markdown:
            return False
        return len(markdown) >= self.min_length_threshold

    async def convert(
        self,
        url: str | None = None,
        html: str | None = None,
        force_crawl4ai: bool = False,
    ) -> ConversionResult:
        """Convert URL or raw HTML to markdown with automatic fallback.

        Args:
            url: URL to fetch and extract (for RSS feeds)
            html: Raw HTML to extract from (for Gmail)
            force_crawl4ai: Skip Trafilatura and use Crawl4AI directly

        Returns:
            ConversionResult with markdown, method used, and quality info
        """
        if not url and not html:
            return ConversionResult(
                markdown=None,
                method="failed",
                error="Either url or html must be provided",
            )

        # Force Crawl4AI if requested (requires URL)
        if force_crawl4ai:
            if not url:
                return ConversionResult(
                    markdown=None,
                    method="failed",
                    error="Crawl4AI requires a URL, cannot use with raw HTML",
                )
            result = await self._convert_with_crawl4ai(url)
            quality = validate_markdown_quality(result, self.min_length_threshold)
            return ConversionResult(
                markdown=result,
                method="crawl4ai" if result else "failed",
                quality=quality,
            )

        # Primary: Trafilatura
        result = await self._convert_with_trafilatura(url=url, html=html)
        quality = validate_markdown_quality(result, self.min_length_threshold)

        if quality.valid:
            return ConversionResult(markdown=result, method="trafilatura", quality=quality)

        # Check if fallback is possible
        if not self.use_fallback:
            logger.debug(f"Quality check failed, fallback disabled: {quality.issues}")
            return ConversionResult(
                markdown=result,
                method="trafilatura",
                quality=quality,
            )

        # Fallback only works with URLs
        if not url:
            logger.debug("Quality check failed, but no URL for Crawl4AI fallback")
            return ConversionResult(
                markdown=result,
                method="trafilatura",
                quality=quality,
            )

        # Fallback: Crawl4AI
        logger.info(f"Trafilatura quality low ({quality.issues}), trying Crawl4AI")
        fallback_result = await self._convert_with_crawl4ai(url)
        fallback_quality = validate_markdown_quality(fallback_result, self.min_length_threshold)

        # Use fallback if it's better
        if fallback_result and (not result or len(fallback_result) > len(result)):
            return ConversionResult(
                markdown=fallback_result,
                method="crawl4ai",
                quality=fallback_quality,
            )

        # Stick with Trafilatura result
        return ConversionResult(markdown=result, method="trafilatura", quality=quality)

    async def batch_convert(
        self,
        items: list[dict[str, str]],
        max_concurrent: int = 10,
    ) -> list[dict[str, Any]]:
        """Process multiple items concurrently.

        Args:
            items: List of dicts with "url" and/or "html" keys
            max_concurrent: Maximum concurrent conversions

        Returns:
            List of results with input, markdown, success status, and error
        """
        semaphore = asyncio.Semaphore(max_concurrent)

        async def process_one(item: dict[str, str]) -> dict[str, Any]:
            async with semaphore:
                try:
                    result = await self.convert(
                        url=item.get("url"),
                        html=item.get("html"),
                    )
                    return {
                        "input": item,
                        "markdown": result.markdown,
                        "method": result.method,
                        "success": result.markdown is not None,
                        "error": result.error,
                    }
                except Exception as e:
                    return {
                        "input": item,
                        "markdown": None,
                        "method": "failed",
                        "success": False,
                        "error": str(e),
                    }

        return await asyncio.gather(*[process_one(item) for item in items])


# Convenience functions for simple sync usage
def convert_html_with_result(
    html: str | None = None,
    url: str | None = None,
) -> ConversionResult:
    """Synchronously convert HTML while retaining extractor/fallback evidence."""
    converter = HtmlMarkdownConverter()
    try:
        return asyncio.get_event_loop().run_until_complete(converter.convert(url=url, html=html))
    except RuntimeError:
        return asyncio.run(converter.convert(url=url, html=html))


def convert_html_to_markdown(
    html: str | None = None,
    url: str | None = None,
) -> str:
    """Synchronous convenience function for HTML to markdown conversion.

    This is a drop-in replacement for the existing html_to_markdown function.

    Args:
        html: Raw HTML content
        url: URL to fetch (alternative to html)

    Returns:
        Markdown string (empty string on failure)
    """
    return convert_html_with_result(html=html, url=url).markdown or ""
