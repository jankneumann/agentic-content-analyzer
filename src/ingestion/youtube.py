"""YouTube transcript ingestion.

Provides Content model ingestion for YouTube videos using the unified content model.
Creates Content records with markdown-formatted transcripts including timestamp links.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_httplib2 import AuthorizedHttp
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import HttpRequest, build_http
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import NoTranscriptFound, TranscriptsDisabled

from src.config import settings
from src.config.settings import get_gemini_api_key_from_env
from src.contracts.operation_context import OperationOutcome, OperationStage
from src.ingestion.log_redaction import adapter_log_extra
from src.ingestion.result import (
    IngestionError,
    IngestionResponse,
    SourceFetchResult,
    build_response_from_source_results,
    public_source_key_for,
)
from src.models.content import Content, ContentSource, ContentStatus
from src.models.youtube import TranscriptSegment, YouTubeTranscript
from src.storage.database import get_db
from src.utils.content_hash import generate_markdown_hash
from src.utils.logging import get_logger
from src.utils.youtube_links import extract_video_id, validate_video_id_format
from src.workflows.stage_observability import StageError, operation_stage

if TYPE_CHECKING:
    from src.config.sources import YouTubeChannelSource, YouTubePlaylistSource, YouTubeRSSSource


# Note on YouTube per-item failure tracking:
# YouTube's source-level errors (stale OAuth, channel-not-resolvable, feed 5xx)
# populate ``error``/``error_type`` and flip ``success`` to False. Per-item
# failures inside a source (transcript fetch errors, etc.) are NOT tracked on
# ``items_failed`` today — ``_process_video`` returns False for both transient
# errors and intentional skips (no transcript, dedup, force=False), and we
# intentionally don't conflate skips with failures. Future work could promote
# raised exceptions inside ``_process_video`` to ``items_failed``.

logger = get_logger(__name__)

T = TypeVar("T")

YouTubeStageFailure = StageError


@dataclass(frozen=True, slots=True)
class YouTubeItemOutcome:
    """One bounded, correlated domain outcome for a selected video."""

    outcome: OperationOutcome
    stage: OperationStage
    error_code: str | None = None
    retryable: bool | None = None

    @classmethod
    def succeeded(cls, *, stage: OperationStage) -> YouTubeItemOutcome:
        return cls(OperationOutcome.SUCCEEDED, stage)

    @classmethod
    def skipped_duplicate(cls) -> YouTubeItemOutcome:
        return cls(
            OperationOutcome.SKIPPED_DUPLICATE,
            OperationStage.DEDUPLICATE,
            "youtube_duplicate",
            False,
        )

    @classmethod
    def skipped_policy(cls, *, error_code: str) -> YouTubeItemOutcome:
        return cls(
            OperationOutcome.SKIPPED_POLICY,
            OperationStage.FILTER,
            error_code,
            False,
        )

    @classmethod
    def filtered(cls, *, error_code: str) -> YouTubeItemOutcome:
        return cls(OperationOutcome.FILTERED, OperationStage.FILTER, error_code, False)

    @classmethod
    def failed(
        cls,
        *,
        stage: OperationStage,
        error_code: str,
        retryable: bool,
    ) -> YouTubeItemOutcome:
        return cls(
            OperationOutcome.RETRYABLE_FAILURE if retryable else OperationOutcome.PERMANENT_FAILURE,
            stage,
            error_code,
            retryable,
        )

    @property
    def is_failure(self) -> bool:
        return self.outcome in {
            OperationOutcome.RETRYABLE_FAILURE,
            OperationOutcome.PERMANENT_FAILURE,
        }

    def __bool__(self) -> bool:
        return self.outcome == OperationOutcome.SUCCEEDED


# YouTube API scopes (for private playlists)
SCOPES = ["https://www.googleapis.com/auth/youtube.readonly"]

# Default language preferences for transcripts
DEFAULT_LANGUAGES = ["en", "en-US", "en-GB"]


# A channel's uploads playlist has the channel's ID with "UU" in place of "UC".
_CHANNEL_ID = re.compile(r"UC([A-Za-z0-9_-]{22})")
_UPLOADS_PREFIX = "UU"

# The Data API allows 10,000 units a day by default, and one listed page costs one.
# Channels stop here so that the reader's own playlists can always be listed.
CHANNEL_PAGES_PER_DAY = 8000


class ChannelQuotaReachedError(RuntimeError):
    """Channels have used their share of the day's YouTube quota."""

    def __init__(self) -> None:
        super().__init__(
            "Channels have used their share of today's YouTube quota; "
            "the rest is kept for playlists"
        )


class _ChannelPageBudget:
    """Counts the channel pages this process has listed since the last quota reset."""

    # The quota resets at midnight Pacific time. Standard time is used all year, so
    # in summer the count starts over an hour late, which only errs on the safe side.
    _PACIFIC = timezone(timedelta(hours=-8))

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._day: date | None = None
        self._used = 0

    def spend_page(self) -> None:
        with self._lock:
            today = datetime.now(self._PACIFIC).date()
            if today != self._day:
                self._day, self._used = today, 0
            if self._used >= CHANNEL_PAGES_PER_DAY:
                raise ChannelQuotaReachedError
            self._used += 1


_channel_page_budget = _ChannelPageBudget()


def _request_on_own_connection(
    credentials: Credentials | None,
    api_key: str | None = None,
) -> Callable[..., HttpRequest]:
    """Return a ``requestBuilder`` that gives every request its own connection.

    A service otherwise sends all requests over one ``httplib2.Http``, which is
    not thread-safe. Playlists and channels are fetched from several threads at
    once, and two threads reading one TLS connection segfault the whole worker.

    ``api_key`` goes into a header. ``developerKey`` would put it in the URL,
    which every ``HttpError`` message repeats, and those are logged.
    """

    def build_request(_shared_http: Any, *args: Any, **kwargs: Any) -> HttpRequest:
        http = build_http()
        if credentials is not None:
            http = AuthorizedHttp(credentials, http=http)
        request = HttpRequest(http, *args, **kwargs)
        if api_key is not None:
            request.headers["X-Goog-Api-Key"] = api_key
        return request

    return build_request


class YouTubeClient:
    """YouTube API client for fetching playlist videos and transcripts."""

    def __init__(self, use_oauth: bool = True) -> None:
        """
        Initialize YouTube client.

        Args:
            use_oauth: If True, attempt OAuth for private playlist access.
                      Falls back to API key if OAuth credentials are unavailable or expired.
        """
        self._service: Any = None
        self.use_oauth = use_oauth
        self.oauth_available: bool = False
        self._authenticated: bool = False

    def _ensure_service(self) -> Any:
        """Lazily authenticate and return the YouTube Data API service.

        Authentication is deferred until a method actually needs the Data API
        (e.g. get_playlist_videos, resolve_channel_to_playlist). This allows
        transcript-only usage (get_transcript) without requiring any API credentials.

        Returns:
            Authenticated YouTube Data API service object.

        Raises:
            ValueError: If no API key or OAuth credentials are available.
        """
        if not self._authenticated:
            self._authenticate()
            self._authenticated = True
        return self._service

    @property
    def service(self) -> Any:
        """YouTube Data API service (lazy-authenticated on first access)."""
        return self._ensure_service()

    @service.setter
    def service(self, value: Any) -> None:
        """Allow setting service directly (used in tests)."""
        self._service = value
        self._authenticated = True

    def _authenticate(self) -> None:
        """Authenticate with YouTube API, falling back to API key if OAuth fails."""
        if self.use_oauth:
            try:
                self._authenticate_oauth()
                self.oauth_available = True
                return
            except (RefreshError, FileNotFoundError) as e:
                logger.warning(
                    f"OAuth authentication failed ({type(e).__name__}), "
                    "falling back to API key. Private playlists will be skipped."
                )
        self._authenticate_api_key()

    def _authenticate_oauth(self) -> None:
        """Authenticate using OAuth2 (for private playlists).

        Token hydration: If ``youtube_oauth_token_json`` is set in settings
        (typically via the ``YOUTUBE_OAUTH_TOKEN_JSON`` env var) and the token
        file does not already exist on disk, the JSON is written to the token
        file. This allows headless cloud deployments to inject OAuth tokens
        without mounting files.
        """
        creds = None

        # Hydrate token / credentials files from env/settings when running in cloud
        if settings.youtube_oauth_token_json and not os.path.exists(settings.youtube_token_file):
            logger.info("Hydrating YouTube OAuth token file from YOUTUBE_OAUTH_TOKEN_JSON setting")
            with open(settings.youtube_token_file, "w") as token:
                token.write(settings.youtube_oauth_token_json)
        if settings.youtube_credentials_json and not os.path.exists(
            settings.youtube_credentials_file
        ):
            logger.info("Hydrating YouTube credentials file from YOUTUBE_CREDENTIALS_JSON setting")
            with open(settings.youtube_credentials_file, "w") as creds_file:
                creds_file.write(settings.youtube_credentials_json)

        # Load existing credentials
        if os.path.exists(settings.youtube_token_file):
            creds = Credentials.from_authorized_user_file(settings.youtube_token_file, SCOPES)

        # Refresh or get new credentials
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                logger.info("Refreshing YouTube credentials...")
                try:
                    creds.refresh(Request())
                except RefreshError as e:
                    logger.error(
                        f"YouTube OAuth refresh token is invalid or revoked: {e}. "
                        "To fix this, re-run the OAuth flow locally to generate a "
                        "new token, then update the YOUTUBE_OAUTH_TOKEN_JSON env var "
                        "or replace the token file."
                    )
                    raise
            else:
                if not os.path.exists(settings.youtube_credentials_file):
                    raise FileNotFoundError(
                        f"YouTube credentials file not found: {settings.youtube_credentials_file}"
                    )
                logger.info("Starting YouTube OAuth flow...")
                flow = InstalledAppFlow.from_client_secrets_file(
                    settings.youtube_credentials_file, SCOPES
                )
                creds = flow.run_local_server(port=0)

            # Save credentials
            with open(settings.youtube_token_file, "w") as token:
                token.write(creds.to_json())
            logger.info("YouTube credentials saved")

        self._service = build(
            "youtube",
            "v3",
            credentials=creds,
            requestBuilder=_request_on_own_connection(creds),
        )
        logger.info("YouTube API client initialized (OAuth)")

    def _authenticate_api_key(self) -> None:
        """Authenticate using API key (for public playlists only)."""
        api_key = settings.get_youtube_api_key()
        if not api_key:
            raise ValueError(
                "YOUTUBE_API_KEY or GOOGLE_API_KEY required for public playlist access"
            )

        self._service = build(
            "youtube",
            "v3",
            http=build_http(),  # unused, but without it `build` looks for OAuth credentials
            requestBuilder=_request_on_own_connection(None, api_key),
        )
        logger.info("YouTube API client initialized (API key)")

    def _retry_with_backoff(self, fn: Callable[[], T], context: str = "") -> T:
        """Execute a callable with exponential backoff on HTTP 429 errors.

        Retries the given callable when an HTTP 429 (Too Many Requests) error
        is encountered. Uses exponential backoff with +-20% random jitter to
        avoid thundering-herd effects.

        Args:
            fn: Zero-argument callable to execute.
            context: Human-readable label for log messages (e.g. video ID).

        Returns:
            The return value of *fn* on success.

        Raises:
            HttpError: Re-raised after all retries are exhausted, or for
                non-429 HTTP errors.
        """
        max_retries = settings.youtube_max_retries
        base_delay = settings.youtube_backoff_base

        for attempt in range(max_retries + 1):
            try:
                return fn()
            except HttpError as e:
                if e.resp.status != 429 or attempt >= max_retries:
                    raise
                delay = base_delay * (2**attempt)
                jittered_delay = delay * random.uniform(0.8, 1.2)  # noqa: S311
                ctx = f" for {context}" if context else ""
                logger.warning(
                    f"HTTP 429 rate limit{ctx}, attempt {attempt + 1}/{max_retries}. "
                    f"Retrying in {jittered_delay:.1f}s..."
                )
                time.sleep(jittered_delay)

        # Unreachable, but satisfies type checker
        raise RuntimeError("Retry loop exited unexpectedly")  # pragma: no cover

    # In-memory cache for channel_id → uploads playlist ID
    _channel_playlist_cache: ClassVar[dict[str, str]] = {}

    def resolve_channel_to_playlist(self, channel_id: str) -> str | None:
        """Resolve a YouTube channel ID to its uploads playlist ID.

        A normal channel ID gives the playlist ID without a request. Otherwise this
        uses the YouTube Data API channels().list(part="contentDetails") to look up
        the channel's "uploads" playlist, which contains all public videos.

        Results are cached in-memory to avoid repeated API calls for the same
        channel across multiple ingestion runs within a single process.

        Args:
            channel_id: YouTube channel ID (e.g. "UCxxxxxx")

        Returns:
            Uploads playlist ID (e.g. "UUxxxxxx") or None if not found.
        """
        if match := _CHANNEL_ID.fullmatch(channel_id):
            return f"{_UPLOADS_PREFIX}{match[1]}"

        # Check cache first
        if channel_id in self._channel_playlist_cache:
            cached = self._channel_playlist_cache[channel_id]
            logger.debug(f"Channel {channel_id} → playlist {cached} (cached)")
            return cached

        try:
            request = self.service.channels().list(
                part="contentDetails",
                id=channel_id,
            )
            response = request.execute()

            items = response.get("items", [])
            if not items:
                logger.warning(f"Channel not found: {channel_id}")
                return None

            related = items[0]["contentDetails"]["relatedPlaylists"]
            uploads_id = related.get("uploads")
            if uploads_id:
                self._channel_playlist_cache[channel_id] = uploads_id
                logger.info(f"Resolved channel {channel_id} → playlist {uploads_id}")
            else:
                logger.warning(f"No uploads playlist for channel {channel_id}")

            return uploads_id

        except HttpError as e:
            logger.error(f"Error resolving channel {channel_id}: {e}")
            return None

    def get_playlist_videos(
        self,
        playlist_id: str,
        max_results: int = 50,
        after_date: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """
        Get videos from a YouTube playlist.

        A channel's uploads are listed newest first, so with ``after_date`` listing
        stops at the first page that reaches older videos. Other playlists can be in
        any order and are read to the end.

        Args:
            playlist_id: YouTube playlist ID
            max_results: Maximum videos to fetch
            after_date: Only include videos published after this date

        Returns:
            List of video metadata dictionaries
        """
        videos: list[dict[str, Any]] = []
        next_page_token = None
        is_uploads = playlist_id.startswith(_UPLOADS_PREFIX)

        while len(videos) < max_results:
            if is_uploads:
                _channel_page_budget.spend_page()
            reached_older_videos = False
            try:
                request = self.service.playlistItems().list(
                    part="snippet,contentDetails",
                    playlistId=playlist_id,
                    maxResults=50,  # a page costs the same whatever its size
                    pageToken=next_page_token,
                )
                response = request.execute()

                for item in response.get("items", []):
                    snippet = item["snippet"]
                    content_details = item["contentDetails"]

                    # Parse published date
                    published_str = snippet.get("publishedAt", "")
                    published_date = self._parse_date(published_str)

                    # Filter by date if specified
                    if after_date and published_date < after_date:
                        reached_older_videos = True
                        continue

                    video_data = {
                        "video_id": content_details["videoId"],
                        "title": snippet["title"],
                        "description": snippet.get("description", ""),
                        "channel_title": snippet.get("channelTitle", ""),
                        "published_date": published_date,
                        "thumbnail_url": self._get_best_thumbnail(snippet.get("thumbnails", {})),
                        "playlist_id": playlist_id,
                    }
                    videos.append(video_data)

                next_page_token = response.get("nextPageToken")
                if not next_page_token or (is_uploads and reached_older_videos):
                    break

            except HttpError as e:
                logger.error(f"Error fetching playlist {playlist_id}: {e}")
                raise

        logger.info(f"Found {len(videos)} videos in playlist {playlist_id}")
        return videos[:max_results]

    def get_video_durations(self, video_ids: list[str]) -> dict[str, int]:
        """Resolve durations (seconds) for video ids via the Data API.

        Uses ``videos().list(part="contentDetails")`` batched up to 50 ids per
        call (1 quota unit each). Returns a ``{video_id: seconds}`` map; ids that
        fail to resolve are simply absent so callers can fall back.
        """
        from src.ingestion.youtube_routing import parse_iso8601_duration

        durations: dict[str, int] = {}
        if not video_ids:
            return durations

        for start in range(0, len(video_ids), 50):
            batch = video_ids[start : start + 50]
            try:
                response = (
                    self.service.videos().list(part="contentDetails", id=",".join(batch)).execute()
                )
            except HttpError as e:
                logger.warning(f"Duration probe failed for batch {batch[:3]}...: {e}")
                continue
            for item in response.get("items", []):
                seconds = parse_iso8601_duration(item.get("contentDetails", {}).get("duration"))
                if seconds is not None:
                    durations[item["id"]] = seconds
        return durations

    def get_video_metadata(self, video_id: str) -> dict[str, Any] | None:
        """Fetch metadata for a single video via the YouTube Data API.

        Used when a user shares an individual video URL (which carries no
        playlist context). Returns a video dict shaped exactly like the entries
        produced by :meth:`get_playlist_videos` so it can be fed straight into
        ``_process_video``.

        Args:
            video_id: YouTube video ID.

        Returns:
            Video metadata dict, or None if the video could not be found.

        Raises:
            HttpError: If the Data API request fails (propagated for the caller
                to surface as an ingestion error).
        """
        request = self.service.videos().list(part="snippet", id=video_id)
        response = request.execute()

        items = response.get("items", [])
        if not items:
            logger.warning(f"Video not found: {video_id}")
            return None

        snippet = items[0]["snippet"]
        return {
            "video_id": video_id,
            "title": snippet.get("title", video_id),
            "description": snippet.get("description", ""),
            "channel_title": snippet.get("channelTitle", ""),
            "published_date": self._parse_date(snippet.get("publishedAt", "")),
            "thumbnail_url": self._get_best_thumbnail(snippet.get("thumbnails", {})),
            "playlist_id": None,
        }

    def get_transcript(
        self,
        video_id: str,
        languages: list[str] | None = None,
    ) -> YouTubeTranscript | None:
        """
        Get transcript for a YouTube video.

        Wraps the transcript fetch with exponential backoff retry logic to
        handle HTTP 429 (rate limit) errors from the YouTube Transcript API.
        If all retries are exhausted for a video, it is skipped without
        aborting the rest of the playlist/feed.

        Args:
            video_id: YouTube video ID
            languages: Preferred languages (in order)

        Returns:
            YouTubeTranscript object or None if unavailable
        """
        if languages is None:
            languages = DEFAULT_LANGUAGES

        try:
            # Create API instance (v1.2+ API)
            ytt_api = YouTubeTranscriptApi()

            # Try to get transcript in preferred languages (with retry)
            transcript_list = self._retry_with_backoff(
                lambda: ytt_api.list(video_id),
                context=f"video {video_id}",
            )

            # Try manual transcripts first, then auto-generated
            transcript = None
            is_auto_generated = False

            try:
                transcript = transcript_list.find_manually_created_transcript(languages)
            except NoTranscriptFound:
                # Fall back to auto-generated
                try:
                    transcript = transcript_list.find_generated_transcript(languages)
                    is_auto_generated = True
                except NoTranscriptFound:
                    # Try any available transcript
                    for t in transcript_list:
                        transcript = t
                        is_auto_generated = t.is_generated
                        break

            if not transcript:
                logger.warning(f"No transcript found for video {video_id}")
                return None

            # Fetch the transcript with retry (returns FetchedTranscript in v1.2+)
            fetched = self._retry_with_backoff(
                lambda: transcript.fetch(),  # type: ignore[union-attr]
                context=f"video {video_id}",
            )
            language = transcript.language_code

            # Convert to our segment model (v1.2+ returns snippet objects)
            segments = [
                TranscriptSegment(
                    text=snippet.text,
                    start=snippet.start,
                    duration=snippet.duration,
                    is_generated=is_auto_generated,
                )
                for snippet in fetched
            ]

            logger.debug(
                f"Got transcript for {video_id}: {len(segments)} segments, "
                f"language={language}, auto={is_auto_generated}"
            )

            return YouTubeTranscript(
                video_id=video_id,
                title=f"YouTube Video {video_id}",  # Will be updated with actual title
                segments=segments,
                language=language,
                is_auto_generated=is_auto_generated,
            )

        except TranscriptsDisabled:
            logger.warning(f"Transcripts disabled for video {video_id}")
            return None
        except HttpError as e:
            raise YouTubeStageFailure(
                OperationStage.TRANSCRIPT, "youtube_transcript_failed", True, e
            ) from e
        except Exception as e:
            raise YouTubeStageFailure(
                OperationStage.TRANSCRIPT, "youtube_transcript_failed", True, e
            ) from e

    def _parse_date(self, date_str: str) -> datetime:
        """Parse ISO 8601 date string."""
        try:
            return datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        except Exception:
            return datetime.now(UTC)

    def _get_best_thumbnail(self, thumbnails: dict[str, Any]) -> str | None:
        """Get highest quality thumbnail URL."""
        for quality in ["maxres", "high", "medium", "default"]:
            if quality in thumbnails:
                url = thumbnails[quality].get("url")
                if isinstance(url, str):
                    return url
        return None


def transcript_to_markdown(transcript: YouTubeTranscript) -> str:
    """Convert a YouTube transcript to markdown with timestamps.

    Creates a markdown document with:
    - Title as H1
    - Video metadata (channel, date, URL)
    - Transcript with timestamp deep-links

    Args:
        transcript: YouTubeTranscript object

    Returns:
        Markdown string
    """
    lines = []

    # Title
    lines.append(f"# {transcript.title}")
    lines.append("")

    # Metadata
    if transcript.channel_title:
        lines.append(f"**Channel:** {transcript.channel_title}")
    if transcript.published_date:
        lines.append(f"**Published:** {transcript.published_date.strftime('%Y-%m-%d')}")
    lines.append(f"**Video:** [{transcript.video_id}]({transcript.video_url})")
    lines.append("")

    # Transcript sections
    lines.append("## Transcript")
    lines.append("")

    # Group segments into paragraphs (by sentence endings or time gaps)
    current_paragraph: list[str] = []
    last_timestamp = 0.0

    for segment in transcript.segments:
        # Start new paragraph if there's a time gap > 5 seconds
        if segment.start - last_timestamp > 5 and current_paragraph:
            timestamp_url = f"{transcript.video_url}&t={int(last_timestamp)}"
            lines.append(f"[{_format_timestamp(last_timestamp)}]({timestamp_url})")
            lines.append(" ".join(current_paragraph))
            lines.append("")
            current_paragraph = []

        current_paragraph.append(segment.text)
        last_timestamp = segment.start

    # Add remaining paragraph
    if current_paragraph:
        timestamp_url = f"{transcript.video_url}&t={int(last_timestamp)}"
        lines.append(f"[{_format_timestamp(last_timestamp)}]({timestamp_url})")
        lines.append(" ".join(current_paragraph))

    return "\n".join(lines)


def _format_timestamp(seconds: float) -> str:
    """Format seconds as MM:SS or HH:MM:SS."""
    total_seconds = int(seconds)
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    secs = total_seconds % 60

    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


# Gemini content extraction prompt — comprehensive coverage, no editorial filtering
GEMINI_VIDEO_EXTRACTION_PROMPT = """Provide a comprehensive, detailed account of this YouTube video's content.

Cover ALL of the following:
- Every topic discussed, in the order presented
- Technical details, terminology, and concepts explained
- Specific examples, demos, or code shown
- Arguments made and conclusions drawn
- Speaker attributions (who said what, if multiple speakers)
- Any products, tools, companies, or research papers mentioned
- Numbers, statistics, benchmarks, or comparisons given

Be thorough and detailed — capture everything discussed. Do NOT editorialize, filter for relevance, or summarize. A separate summarization step will handle that.

Format as clean markdown with headers for major topic transitions."""


# Short-path prompt — timestamped segment boundaries + transcription (citable output)
GEMINI_TIMESTAMPED_EXTRACTION_PROMPT = """Analyze this video and produce TIMESTAMPED SEGMENTS covering the entire video in order.

For each coherent segment, output:
## [HH:MM:SS - HH:MM:SS] <short segment title>
- A faithful transcription of what is said in that window (not a summary)
- Visuals, demos, code, or on-screen text shown
- Any products, tools, companies, papers, numbers, or benchmarks mentioned

Rules:
- Cover the whole video in chronological order; do not skip sections.
- Use real timestamps from the video for each segment boundary.
- Do NOT editorialize or summarize — a separate step handles that.

Format as clean markdown."""


# Long-path grounding prompt — URL is embedded; Gemini grounds via Google Search
GEMINI_GROUNDING_EXTRACTION_PROMPT = """Using Google Search grounding, produce a detailed, factual account of this YouTube video:

{video_url}

Cover the main topics, technical details, arguments, people/products/papers mentioned,
and any notable numbers or benchmarks. Prefer information specific to THIS video
(its description, transcript, chapters, and discussion) over generic background.
Do NOT editorialize or summarize for relevance — capture the substance.

Format as clean markdown."""


def _probe_duration_yt_dlp(video_id: str) -> int | None:
    """Best-effort duration probe via yt-dlp when no Data API key is available.

    Returns seconds, or None if yt-dlp is unavailable or the probe fails. Never
    raises — duration stays "unknown" and the routing fallback takes over.
    """
    try:
        import yt_dlp  # type: ignore[import-untyped]
    except Exception:
        logger.debug("yt-dlp not installed; skipping duration fallback")
        return None
    try:
        url = f"https://www.youtube.com/watch?v={video_id}"
        with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True, "no_warnings": True}) as ydl:
            info = ydl.extract_info(url, download=False)
        duration = info.get("duration") if isinstance(info, dict) else None
        return int(duration) if duration else None
    except Exception as e:
        logger.debug(f"yt-dlp duration probe failed for {video_id}: {e}")
        return None


async def _resolve_duration(client: YouTubeClient, video: dict[str, Any]) -> int | None:
    """Resolve a video's duration (seconds) for routing.

    Precedence: a duration already on the video dict → Data API ``videos.list``
    → yt-dlp → unknown (None). Never raises.
    """
    existing = video.get("duration_seconds")
    if existing:
        return int(existing)

    video_id = video["video_id"]
    try:
        durations = await asyncio.to_thread(client.get_video_durations, [video_id])
        if video_id in durations:
            return durations[video_id]
    except Exception as e:
        logger.debug(f"Data API duration probe failed for {video_id}: {e}")

    return await asyncio.to_thread(_probe_duration_yt_dlp, video_id)


def _content_filter_from_source(source: Any) -> Any:
    """Build a ContentRelevanceFilter from a source's content_filter_* fields.

    Returns None when the source declares no filtering, so callers can cheaply
    skip the topic gate.
    """
    strategy = getattr(source, "content_filter_strategy", None)
    topics = getattr(source, "content_filter_topics", None)
    if not strategy or strategy == "none" or not topics:
        return None
    from src.services.content_filter import ContentRelevanceFilter

    return ContentRelevanceFilter(
        strategy=strategy,
        topics=topics,
        excerpt_chars=getattr(source, "content_filter_excerpt_chars", None) or 1000,
    )


async def _extract_video_content_with_gemini(
    video_url: str,
    model_step: str,
    gemini_resolution: str = "default",
    *,
    user_prompt: str = GEMINI_VIDEO_EXTRACTION_PROMPT,
    fps: float | None = None,
    start_offset: str | None = None,
    end_offset: str | None = None,
) -> str | None:
    """Extract video content using Gemini native YouTube video processing.

    Args:
        video_url: YouTube video URL.
        model_step: ModelStep value to use for model selection.
        gemini_resolution: Resolution setting (low, medium, high, default).
        user_prompt: Extraction prompt (defaults to comprehensive coverage; the
            short path passes the timestamped-segment prompt).
        fps: Frame sampling rate (frames/second); None uses Gemini's default.
        start_offset: Clip start duration string (e.g. "0s") for segmenting.
        end_offset: Clip end duration string (e.g. "2700s") for segmenting.

    Returns:
        Extracted content as markdown text, or None on failure.
    """
    from src.config.models import ModelStep, get_model_config
    from src.services.llm_router import LLMRouter

    api_key = get_gemini_api_key_from_env()
    if not api_key:
        logger.debug("GEMINI_API_KEY not set, skipping Gemini video extraction")
        return None

    try:
        model_config = get_model_config()
        step = ModelStep(model_step)
        model = model_config.get_model_for_step(step)
        router = LLMRouter(model_config)

        resolution = gemini_resolution if gemini_resolution != "default" else None

        response = await router.generate_with_video(
            model=model,
            system_prompt="You are a video content analyst. Extract detailed content from YouTube videos.",
            user_prompt=user_prompt,
            video_url=video_url,
            media_resolution=resolution,
            max_tokens=8192,
            temperature=0.3,
            fps=fps,
            start_offset=start_offset,
            end_offset=end_offset,
        )

        if response.text and len(response.text) > 100:
            logger.info(
                f"Gemini extracted {len(response.text)} chars from {video_url} "
                f"(model={model}, resolution={gemini_resolution}, fps={fps}, "
                f"offsets=({start_offset}, {end_offset}))"
            )
            return response.text

        logger.warning(f"Gemini returned insufficient content for {video_url}")
        return None

    except Exception as e:
        raise YouTubeStageFailure(OperationStage.MODEL, "youtube_model_failed", True, e) from e


async def _extract_long_video_with_grounding(
    video_url: str,
    model_step: str = "youtube_long_processing",
) -> str | None:
    """Long-video path: URL-in-prompt + Google Search grounding (no SDK video part)."""
    from src.config.models import ModelStep, get_model_config
    from src.services.llm_router import LLMRouter

    if not get_gemini_api_key_from_env():
        logger.debug("GEMINI_API_KEY not set, skipping grounding extraction")
        return None
    try:
        model_config = get_model_config()
        model = model_config.get_model_for_step(ModelStep(model_step))
        router = LLMRouter(model_config)
        response = await router.generate_with_grounding(
            model=model,
            system_prompt="You are a video content analyst. Extract detailed content from YouTube videos.",
            user_prompt=GEMINI_GROUNDING_EXTRACTION_PROMPT.format(video_url=video_url),
            max_tokens=8192,
            temperature=0.3,
        )
        if response.text and len(response.text) > 100:
            logger.info(f"Grounding extracted {len(response.text)} chars from {video_url}")
            return response.text
        logger.warning(f"Grounding returned insufficient content for {video_url}")
        return None
    except Exception as e:
        raise YouTubeStageFailure(OperationStage.MODEL, "youtube_model_failed", True, e) from e


async def _extract_long_video_with_segments(
    video_url: str,
    duration_seconds: int,
    *,
    window_seconds: int,
    overlap_seconds: int,
    gemini_resolution: str = "default",
    fps: float | None = None,
    model_step: str = "youtube_long_processing",
) -> str | None:
    """Long-video path: split into windows, process each natively, stitch results."""
    from src.ingestion.youtube_routing import plan_segments

    segments = plan_segments(duration_seconds, window_seconds, overlap_seconds)
    if not segments:
        return None

    parts: list[str] = []
    for seg in segments:
        text = await _extract_video_content_with_gemini(
            video_url=video_url,
            model_step=model_step,
            gemini_resolution=gemini_resolution,
            user_prompt=GEMINI_TIMESTAMPED_EXTRACTION_PROMPT,
            fps=fps,
            start_offset=seg.start_offset,
            end_offset=seg.end_offset,
        )
        if text:
            header = (
                f"<!-- segment {seg.index + 1}/{len(segments)}: "
                f"{seg.start_seconds}s-{seg.end_seconds}s -->"
            )
            parts.append(f"{header}\n{text}")

    if not parts:
        return None
    return "\n\n".join(parts)


class YouTubeContentIngestionService:
    """Service for ingesting YouTube transcripts into the unified Content model.

    This is the preferred ingestion service for new code. It creates Content
    records with markdown as the primary format, enabling the unified content
    pipeline for summarization and digest creation.
    """

    def __init__(self, use_oauth: bool = True) -> None:
        """Initialize YouTube content ingestion service."""
        self.client = YouTubeClient(use_oauth=use_oauth)

    async def ingest_video(
        self,
        url_or_id: str,
        *,
        force_reprocess: bool = False,
        languages: list[str] | None = None,
        tags: list[str] | None = None,
        notes: str | None = None,
    ) -> IngestionResponse:
        """Ingest a single shared YouTube video (URL or bare 11-char video id).

        This is the entrypoint for auto-routed video links: it fetches the
        video's metadata, then reuses :meth:`_process_video` (the same code path
        as playlist/channel ingestion) to extract a transcript / Gemini summary
        and persist a Content record.

        When ``force_reprocess`` is True an existing ``youtube:<id>`` row is
        updated in place — this is what the save-URL API relies on, since it
        pre-creates a placeholder row and wants the extraction to fill it rather
        than create a second row.

        Args:
            url_or_id: A YouTube watch/share URL or a bare 11-character video id.
            force_reprocess: Re-extract and overwrite an existing row in place.
            languages: Preferred transcript languages.
            tags: Optional user tags to merge into the row's metadata.
            notes: Optional user note to merge into the row's metadata.

        Returns:
            Canonical IngestionResponse (command='ingest.url', source='url').
            ``details`` carries ``routed_to='youtube_video'``, ``video_id``,
            ``content_id`` (may be None if nothing was persisted) and
            ``duplicate``.
        """
        video_id = extract_video_id(url_or_id)
        if video_id is None and validate_video_id_format(url_or_id):
            video_id = url_or_id

        if video_id is None:
            return IngestionResponse(
                command="ingest.url",
                source="url",
                status="error",
                errors=[
                    IngestionError(
                        code="invalid_youtube_url",
                        message=f"Could not extract a YouTube video id from: {url_or_id}",
                        url=url_or_id,
                    )
                ],
                details={"routed_to": "youtube_video", "url": url_or_id},
            )

        # Metadata fetch is a sync Data API call — bridge to a thread.
        try:
            video = await asyncio.to_thread(self.client.get_video_metadata, video_id)
        except Exception:
            logger.warning(f"YouTube metadata fetch failed for {video_id}")
            return IngestionResponse(
                command="ingest.url",
                source="url",
                status="error",
                items_failed=1,
                errors=[
                    IngestionError(
                        code="youtube_metadata_failed",
                        message="YouTube metadata provider failed",
                        url=url_or_id,
                    )
                ],
                details={
                    "routed_to": "youtube_video",
                    "url": url_or_id,
                    "video_id": video_id,
                    "outcome": OperationOutcome.RETRYABLE_FAILURE,
                    "stage": OperationStage.METADATA,
                    "error_code": "youtube_metadata_failed",
                },
            )

        if video is None:
            return IngestionResponse(
                command="ingest.url",
                source="url",
                status="error",
                errors=[
                    IngestionError(
                        code="youtube_video_not_found",
                        message=f"Video not found: {video_id}",
                        url=url_or_id,
                    )
                ],
                details={"routed_to": "youtube_video", "url": url_or_id, "video_id": video_id},
            )

        outcome = _normalize_youtube_outcome(
            await self._process_video(
                video,
                playlist_id="",
                force_reprocess=force_reprocess,
                languages=languages,
            )
        )
        if outcome.is_failure:
            return IngestionResponse(
                command="ingest.url",
                source="url",
                status="error",
                items_failed=1,
                errors=[_youtube_outcome_error(outcome, url_or_id)],
                details={
                    "routed_to": "youtube_video",
                    "url": url_or_id,
                    "video_id": video_id,
                    **_youtube_outcome_details(outcome),
                },
            )

        # Resolve the resulting row (created or updated in place) and merge any
        # user-supplied tags/notes — _process_video rewrites metadata_json on a
        # force_reprocess update, so this must run afterwards.
        source_id = f"youtube:{video_id}"
        content_id: int | None = None
        with get_db() as db:
            row = (
                db.query(Content)
                .filter(
                    Content.source_type == ContentSource.YOUTUBE,
                    Content.source_id == source_id,
                )
                .first()
            )
            if row is not None:
                content_id = row.id
                if tags or notes:
                    meta = dict(row.metadata_json or {})
                    if tags:
                        meta["tags"] = tags
                    if notes:
                        meta["notes"] = notes
                    row.metadata_json = meta

        duplicate = outcome.outcome == OperationOutcome.SKIPPED_DUPLICATE
        succeeded = outcome.outcome == OperationOutcome.SUCCEEDED
        return IngestionResponse(
            command="ingest.url",
            source="url",
            status="ok",
            items_ingested=1 if succeeded else 0,
            items_skipped=0 if succeeded else 1,
            details={
                "routed_to": "youtube_video",
                "url": url_or_id,
                "video_id": video_id,
                "content_id": content_id,
                "duplicate": duplicate,
                **_youtube_outcome_details(outcome),
            },
        )

    async def _process_video(
        self,
        video: dict[str, Any],
        playlist_id: str,
        force_reprocess: bool = False,
        languages: list[str] | None = None,
        *,
        gemini_summary: bool = True,
        gemini_resolution: str = "default",
        proofread: bool = True,
        hint_terms: list[str] | None = None,
        video_fps: float | None = 0.1,
        long_video_threshold_seconds: int = 2700,
        long_video_strategy: str = "grounding",
        segment_overlap_seconds: int = 15,
        unknown_duration_strategy: str = "short",
        min_duration_seconds: int | None = None,
        max_duration_seconds: int | None = None,
        content_filter: Any = None,
    ) -> YouTubeItemOutcome:
        """Process a single video from a playlist.

        Each call creates its own DB session for per-video isolation.

        Args:
            video: Video metadata dict from YouTubeClient.get_playlist_videos.
            playlist_id: YouTube playlist ID.
            force_reprocess: Reprocess existing videos.
            languages: Preferred transcript languages.
            gemini_summary: Try Gemini native video extraction first.
            gemini_resolution: Resolution for Gemini (low, medium, high, default).
            proofread: Run LLM proofreading on auto-generated captions.
            hint_terms: Per-playlist hint terms for proofreading.
            video_fps: Frame sampling rate for the short path (~0.1 = 1 frame/10s).
            long_video_threshold_seconds: Boundary (>=) to the long-video path.
            long_video_strategy: "grounding" (default) or "segments" for long videos.
            segment_overlap_seconds: Overlap between windows for the segments strategy.
            unknown_duration_strategy: Routing when duration cannot be resolved.
            min_duration_seconds: Drop videos shorter than this (length filter).
            max_duration_seconds: Drop videos longer than this (length filter).
            content_filter: Optional ContentRelevanceFilter applied to title +
                description before processing.

        Returns:
            True if video was ingested/updated, False if skipped/failed.
        """
        current_stage = OperationStage.METADATA
        try:
            if languages is None:
                languages = DEFAULT_LANGUAGES

            with get_db() as db:
                # Generate source_id
                source_id = f"youtube:{video['video_id']}"

                # Check if already exists in Content table
                existing = (
                    db.query(Content)
                    .filter(
                        Content.source_type == ContentSource.YOUTUBE,
                        Content.source_id == source_id,
                    )
                    .first()
                )

                if existing and not force_reprocess:
                    logger.debug(f"Video already exists: {video['title']}")
                    return YouTubeItemOutcome.skipped_duplicate()

                # --- Topic filter (title + description) before any processing ---
                if content_filter is not None and getattr(content_filter, "enabled", False):
                    fr = content_filter.is_relevant(
                        title=video.get("title", ""),
                        content=video.get("description", ""),
                    )
                    if not fr.relevant:
                        logger.info(f"Filtered out by topic: {video.get('title')!r}")
                        return YouTubeItemOutcome.filtered(error_code="youtube_content_policy")

                video_url = f"https://www.youtube.com/watch?v={video['video_id']}"
                processing_method = "transcript"
                parser_used = "youtube_transcript_api"
                raw_content = None
                raw_format = None
                markdown_content = None
                transcript_language = None
                is_auto_generated = False
                segment_count = 0
                duration_seconds = 0.0

                # --- Duration probe + routing ---
                from src.ingestion.youtube_routing import Route, decide_route

                probed_duration = await _resolve_duration(self.client, video)
                route = decide_route(
                    probed_duration,
                    long_video_threshold_seconds=long_video_threshold_seconds,
                    long_video_strategy=long_video_strategy,
                    min_duration_seconds=min_duration_seconds,
                    max_duration_seconds=max_duration_seconds,
                    unknown_duration_strategy=unknown_duration_strategy,
                )
                if route == Route.FILTERED:
                    logger.info(
                        f"Filtered out by length/route (duration={probed_duration}s): "
                        f"{video.get('title')!r}"
                    )
                    return YouTubeItemOutcome.filtered(error_code="youtube_duration_policy")

                # --- Path 1: Gemini native video extraction (duration-routed) ---
                if gemini_summary:
                    current_stage = OperationStage.MODEL
                    gemini_content = None
                    if route == Route.SHORT:
                        gemini_content = await _extract_video_content_with_gemini(
                            video_url=video_url,
                            model_step="youtube_processing",
                            gemini_resolution=gemini_resolution,
                            user_prompt=GEMINI_TIMESTAMPED_EXTRACTION_PROMPT,
                            fps=video_fps,
                        )
                        processing_method = "gemini_short"
                    elif route == Route.LONG_GROUNDING:
                        gemini_content = await _extract_long_video_with_grounding(video_url)
                        processing_method = "gemini_grounding"
                    elif route == Route.LONG_SEGMENTS and probed_duration:
                        gemini_content = await _extract_long_video_with_segments(
                            video_url=video_url,
                            duration_seconds=int(probed_duration),
                            window_seconds=long_video_threshold_seconds,
                            overlap_seconds=segment_overlap_seconds,
                            gemini_resolution=gemini_resolution,
                            fps=video_fps,
                        )
                        processing_method = "gemini_segments"
                    if gemini_content:
                        markdown_content = gemini_content
                        parser_used = "gemini"
                        if probed_duration:
                            duration_seconds = float(probed_duration)

                # --- Path 2: Transcript-based extraction (fallback) ---
                if markdown_content is None:
                    current_stage = OperationStage.TRANSCRIPT
                    transcript = await asyncio.to_thread(
                        self.client.get_transcript, video["video_id"], languages
                    )

                    if not transcript:
                        logger.warning(f"No transcript for: {video['title']}")
                        return YouTubeItemOutcome.skipped_policy(
                            error_code="youtube_transcript_unavailable"
                        )

                    # Update transcript with video metadata
                    transcript.title = video["title"]
                    transcript.channel_title = video["channel_title"]
                    transcript.published_date = video["published_date"]
                    transcript.thumbnail_url = video.get("thumbnail_url")
                    transcript.playlist_id = video.get("playlist_id")

                    transcript_language = transcript.language
                    is_auto_generated = transcript.is_auto_generated
                    segment_count = len(transcript.segments)
                    duration_seconds = sum(s.duration for s in transcript.segments)

                    # Proofread auto-generated captions
                    if proofread and transcript.is_auto_generated:
                        try:
                            from src.ingestion.youtube_captions import (
                                proofread_transcript,
                            )

                            result = await proofread_transcript(
                                segments=transcript.segments,
                                hint_terms=hint_terms,
                                is_auto_generated=True,
                            )
                            transcript.segments = result.segments
                            is_auto_generated = True
                            processing_method = "transcript_proofread"
                            logger.info(
                                f"Proofread {result.corrections_count} corrections "
                                f"for {video['title']}"
                            )
                        except Exception as e:
                            raise YouTubeStageFailure(
                                OperationStage.MODEL,
                                "youtube_model_failed",
                                True,
                                e,
                            ) from e

                    # Convert to markdown
                    markdown_content = transcript_to_markdown(transcript)

                    # Store raw transcript as JSON for re-parsing
                    raw_content = json.dumps(transcript.to_storage_dict())
                    raw_format = "transcript_json"

                # Generate content hash from markdown
                content_hash = generate_markdown_hash(markdown_content)

                # Check for content duplicate
                content_duplicate = None
                if not existing and content_hash:
                    content_duplicate = (
                        db.query(Content).filter(Content.content_hash == content_hash).first()
                    )

                # Build metadata
                metadata_json: dict[str, Any] = {
                    "video_id": video["video_id"],
                    "playlist_id": playlist_id,
                    "processing_method": processing_method,
                    "thumbnail_url": video.get("thumbnail_url"),
                }
                if processing_method.startswith("gemini"):
                    metadata_json["gemini_resolution"] = gemini_resolution
                    metadata_json["duration_seconds"] = duration_seconds
                    metadata_json["video_fps"] = video_fps
                else:
                    metadata_json.update(
                        {
                            "language": transcript_language,
                            "is_auto_generated": is_auto_generated,
                            "segment_count": segment_count,
                            "duration_seconds": duration_seconds,
                            "is_proofread": processing_method == "transcript_proofread",
                        }
                    )

                # Optional: Extract keyframes
                if settings.youtube_keyframe_extraction:
                    current_stage = OperationStage.EXTRACT
                    metadata_json = await self._extract_keyframes(
                        video_id=video["video_id"],
                        transcript=None,
                        metadata_json=metadata_json,
                    )

                current_stage = OperationStage.PERSIST
                if existing and force_reprocess:
                    # Update existing
                    existing.title = video["title"]
                    existing.author = video["channel_title"]
                    existing.publication = video["channel_title"]
                    existing.published_date = video["published_date"]
                    existing.source_url = video_url
                    existing.markdown_content = markdown_content
                    existing.raw_content = raw_content
                    existing.raw_format = raw_format
                    existing.metadata_json = metadata_json
                    existing.content_hash = content_hash
                    existing.parser_used = parser_used
                    existing.status = ContentStatus.PARSED
                    existing.error_message = None
                    logger.info(f"Updated for reprocessing: {video['title']}")
                    return YouTubeItemOutcome.succeeded(stage=OperationStage.PERSIST)

                elif content_duplicate:
                    # Link to canonical
                    content = Content(
                        source_type=ContentSource.YOUTUBE,
                        source_id=source_id,
                        source_url=video_url,
                        title=video["title"],
                        author=video["channel_title"],
                        publication=video["channel_title"],
                        published_date=video["published_date"],
                        markdown_content=markdown_content,
                        raw_content=raw_content,
                        raw_format=raw_format,
                        metadata_json=metadata_json,
                        parser_used=parser_used,
                        content_hash=content_hash,
                        canonical_id=content_duplicate.id,
                        status=ContentStatus.COMPLETED,
                    )
                    db.add(content)
                    logger.info(f"Linked duplicate: {video['title']}")
                    return YouTubeItemOutcome.skipped_duplicate()

                else:
                    # Create new
                    content = Content(
                        source_type=ContentSource.YOUTUBE,
                        source_id=source_id,
                        source_url=video_url,
                        title=video["title"],
                        author=video["channel_title"],
                        publication=video["channel_title"],
                        published_date=video["published_date"],
                        markdown_content=markdown_content,
                        raw_content=raw_content,
                        raw_format=raw_format,
                        metadata_json=metadata_json,
                        parser_used=parser_used,
                        content_hash=content_hash,
                        status=ContentStatus.PARSED,
                    )
                    db.add(content)
                    db.flush()  # Ensure content.id is assigned for indexing

                    # Index for search (fail-safe — never blocks ingestion)
                    from src.services.indexing import index_content

                    index_content(content, db)

                    logger.info(f"Ingested: {video['title']}")
                    return YouTubeItemOutcome.succeeded(stage=OperationStage.PERSIST)

        except Exception as error:
            failure = (
                error
                if isinstance(error, StageError)
                else _youtube_stage_failure(error, current_stage)
            )
            with operation_stage(f"youtube.{failure.stage.value}", failure.stage) as evidence:
                evidence.fail(
                    failure.cause,
                    error_code=failure.error_code,
                    retryable=failure.retryable,
                )
            logger.error(
                "YouTube item processing failed",
                extra={"stage": failure.stage.value, "error_code": failure.error_code},
            )
            return YouTubeItemOutcome.failed(
                stage=failure.stage,
                error_code=failure.error_code,
                retryable=failure.retryable,
            )

    async def ingest_playlist(
        self,
        playlist_id: str,
        max_videos: int = 10,
        after_date: datetime | None = None,
        force_reprocess: bool = False,
        languages: list[str] | None = None,
        *,
        gemini_summary: bool = True,
        gemini_resolution: str = "default",
        proofread: bool = True,
        hint_terms: list[str] | None = None,
        video_fps: float | None = 0.1,
        long_video_threshold_seconds: int = 2700,
        long_video_strategy: str = "grounding",
        segment_overlap_seconds: int = 15,
        unknown_duration_strategy: str = "short",
        min_duration_seconds: int | None = None,
        max_duration_seconds: int | None = None,
        content_filter: Any = None,
    ) -> SourceFetchResult:
        """Ingest content from a YouTube playlist as Content records.

        Supports two content extraction paths:
        1. Gemini native video extraction (if gemini_summary=True and GEMINI_API_KEY set)
        2. Transcript-based extraction via youtube-transcript-api (fallback)

        When using transcript path, auto-generated captions can be proofread
        via LLM to correct proper noun misspellings.

        Args:
            playlist_id: YouTube playlist ID
            max_videos: Maximum videos to process
            after_date: Only process videos after this date
            force_reprocess: Reprocess existing videos
            languages: Preferred transcript languages
            gemini_summary: Try Gemini native video extraction first.
            gemini_resolution: Resolution for Gemini (low, medium, high, default).
            proofread: Run LLM proofreading on auto-generated captions.
            hint_terms: Per-playlist hint terms for proofreading.

        Returns:
            SourceFetchResult tracking items_fetched (videos persisted),
            items_failed (videos that raised exceptions during processing),
            and item_errors (one IngestionError per failed video). Aggregators
            override ``name`` (and for channels, ``url``) before consuming.
        """
        logger.info(f"Starting YouTube content ingestion for playlist {playlist_id}...")

        playlist_url = f"https://www.youtube.com/playlist?list={playlist_id}"
        fetch_result = SourceFetchResult(url=playlist_url)

        if languages is None:
            languages = DEFAULT_LANGUAGES

        # Get videos from playlist (sync YouTube API call)
        videos = await asyncio.to_thread(
            self.client.get_playlist_videos,
            playlist_id,
            max_videos,
            after_date,
        )

        if not videos:
            logger.info("No videos found in playlist")
            return fetch_result

        # Process videos in parallel with concurrency limit
        semaphore = asyncio.Semaphore(settings.youtube_max_concurrent_videos)

        async def process_with_limit(video: dict[str, Any]) -> YouTubeItemOutcome:
            async with semaphore:
                return await self._process_video(
                    video,
                    playlist_id,
                    force_reprocess=force_reprocess,
                    languages=languages,
                    gemini_summary=gemini_summary,
                    gemini_resolution=gemini_resolution,
                    proofread=proofread,
                    hint_terms=hint_terms,
                    video_fps=video_fps,
                    long_video_threshold_seconds=long_video_threshold_seconds,
                    long_video_strategy=long_video_strategy,
                    segment_overlap_seconds=segment_overlap_seconds,
                    unknown_duration_strategy=unknown_duration_strategy,
                    min_duration_seconds=min_duration_seconds,
                    max_duration_seconds=max_duration_seconds,
                    content_filter=content_filter,
                )

        tasks = [process_with_limit(v) for v in videos]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        normalized = [
            _normalize_youtube_outcome(result)
            for result in results
            if not isinstance(result, Exception)
        ]
        fetch_result.items_fetched = sum(
            item.outcome == OperationOutcome.SUCCEEDED for item in normalized
        )
        fetch_result.items_skipped = sum(
            item.outcome in {OperationOutcome.SKIPPED_DUPLICATE, OperationOutcome.SKIPPED_POLICY}
            for item in normalized
        )
        fetch_result.items_filtered = sum(
            item.outcome == OperationOutcome.FILTERED for item in normalized
        )
        for item in normalized:
            if item.is_failure:
                fetch_result.items_failed += 1
                fetch_result.item_errors.append(_youtube_outcome_error(item, playlist_url))

        # Surface per-video exceptions as item-level errors. _process_video
        # itself catches its own exceptions and returns False (logged + not
        # surfaced) — exceptions reaching gather are unhandled (programming
        # errors, transport failures inside the thread call). Both cases get
        # logged; only the latter promote to items_failed/item_errors so the
        # envelope reports honest signal rather than conflating skips/dedupes
        # with real failures.
        for video, r in zip(videos, results, strict=False):
            if isinstance(r, Exception):
                logger.error("Unexpected error in video processing")
                fetch_result.items_failed += 1
                video_url = (
                    f"https://www.youtube.com/watch?v={video.get('video_id')}"
                    if video.get("video_id")
                    else playlist_url
                )
                fetch_result.item_errors.append(
                    IngestionError(
                        code="video_processing_error",
                        message="Unexpected video processing error",
                        url=video_url,
                    )
                )

        logger.info(
            f"Successfully ingested {fetch_result.items_fetched} content items "
            f"({fetch_result.items_failed} failed)"
        )
        return fetch_result

    async def ingest_all_playlists(
        self,
        sources: list[YouTubePlaylistSource] | None = None,
        playlist_ids: list[str] | None = None,
        max_videos_per_playlist: int = 10,
        after_date: datetime | None = None,
        force_reprocess: bool = False,
    ) -> IngestionResponse:
        """Ingest transcripts from multiple playlists as Content records.

        Source resolution (in priority order):
        1. sources parameter (YouTubePlaylistSource objects)
        2. playlist_ids parameter (backward compatible)
        3. SourcesConfig (YAML files)
        4. Legacy settings (youtube_playlists.txt)

        Sources with visibility='private' are skipped when OAuth is unavailable
        and emit an IngestionError(code='oauth_unavailable') on the envelope.

        Returns:
            Canonical IngestionResponse envelope (command='ingest.youtube-playlist',
            source='youtube-playlist'). Per-playlist failures populate ``errors``;
            total ingested videos populate ``items_ingested``.
        """
        source_results: list[SourceFetchResult] = []

        # --- Source resolution ---
        resolved_sources: list[YouTubePlaylistSource] = []

        if sources is not None:
            resolved_sources = [s for s in sources if s.enabled]
        elif playlist_ids is not None:
            # Backward compatibility: wrap raw IDs as source objects
            from src.config.sources import YouTubePlaylistSource as YTSource

            resolved_sources = [YTSource(id=pid) for pid in playlist_ids if pid]
        else:
            # Try SourcesConfig first
            config = settings.get_sources_config()
            resolved_sources = config.get_youtube_playlist_sources()

            if not resolved_sources:
                from src.config.sources import has_active_sources_config

                # A queued snapshot is authoritative, including an empty subtype.
                legacy = [] if has_active_sources_config() else settings.get_youtube_playlists()
                if legacy:
                    from src.config.sources import YouTubePlaylistSource as YTSource

                    resolved_sources = [
                        YTSource(id=p["id"], name=p.get("description")) for p in legacy if p["id"]
                    ]

        if not resolved_sources:
            logger.warning("No YouTube playlists configured")
            return build_response_from_source_results(
                command="ingest.youtube-playlist",
                source="youtube-playlist",
                items_ingested=0,
                source_results=source_results,
            )

        # --- Visibility filtering ---
        eligible_sources: list[YouTubePlaylistSource] = []
        for source in resolved_sources:
            playlist_url = f"https://www.youtube.com/playlist?list={source.id}"
            if source.visibility == "private" and not self.client.oauth_available:
                logger.warning(
                    "Skipping private playlist (OAuth not available)",
                    extra=adapter_log_extra(
                        source_key=public_source_key_for(source),
                        code="oauth_unavailable",
                    ),
                )
                source_results.append(
                    SourceFetchResult(
                        url=playlist_url,
                        name=source.name,
                        success=False,
                        error="OAuth not available for private playlist",
                        error_type="oauth_unavailable",
                        public_source_key=public_source_key_for(source),
                    )
                )
                continue
            eligible_sources.append(source)

        # --- Parallel playlist processing ---
        semaphore = asyncio.Semaphore(settings.youtube_max_concurrent_playlists)

        async def ingest_one(source: YouTubePlaylistSource) -> SourceFetchResult:
            public_source_key = public_source_key_for(source)
            async with semaphore:
                try:
                    max_videos = source.max_entries or max_videos_per_playlist
                    fetch_result = await self.ingest_playlist(
                        playlist_id=source.id,
                        max_videos=max_videos,
                        after_date=after_date,
                        force_reprocess=force_reprocess,
                        gemini_summary=source.gemini_summary,
                        gemini_resolution=source.gemini_resolution,
                        proofread=source.proofread,
                        hint_terms=source.hint_terms if source.hint_terms else None,
                        video_fps=source.video_fps,
                        long_video_threshold_seconds=source.long_video_threshold_seconds,
                        long_video_strategy=source.long_video_strategy,
                        segment_overlap_seconds=source.segment_overlap_seconds,
                        unknown_duration_strategy=source.unknown_duration_strategy,
                        min_duration_seconds=source.min_duration_seconds,
                        max_duration_seconds=source.max_duration_seconds,
                        content_filter=_content_filter_from_source(source),
                    )
                    # Inner method built fetch_result with the playlist URL but
                    # doesn't know the configured display name — set it here.
                    fetch_result.name = source.name
                    fetch_result.public_source_key = public_source_key
                    return fetch_result
                except Exception as e:
                    logger.error(
                        "Error ingesting playlist",
                        extra=adapter_log_extra(
                            source_key=public_source_key,
                            code="playlist_ingest_error",
                            error=e,
                        ),
                    )
                    return SourceFetchResult(
                        url=f"https://www.youtube.com/playlist?list={source.id}",
                        name=source.name,
                        success=False,
                        error=str(e),
                        error_type="playlist_ingest_error",
                        public_source_key=public_source_key,
                    )

        tasks = [ingest_one(s) for s in eligible_sources]
        gathered = await asyncio.gather(*tasks, return_exceptions=True)

        total = 0
        for configured_source, r in zip(eligible_sources, gathered, strict=True):
            if isinstance(r, SourceFetchResult):
                source_results.append(r)
                if r.success:
                    total += r.items_fetched
            elif isinstance(r, Exception):
                logger.error(
                    "Unexpected error in playlist processing",
                    extra=adapter_log_extra(
                        source_key=public_source_key_for(configured_source),
                        code="unexpected_error",
                        error=r,
                    ),
                )
                source_results.append(
                    SourceFetchResult(
                        url="(unknown)",
                        success=False,
                        error=str(r),
                        error_type="unexpected_error",
                        public_source_key=public_source_key_for(configured_source),
                    )
                )

        skipped_private = sum(1 for r in source_results if r.error_type == "oauth_unavailable")
        if skipped_private:
            logger.info(f"Skipped {skipped_private} private playlist(s) due to missing OAuth")

        return build_response_from_source_results(
            command="ingest.youtube-playlist",
            source="youtube-playlist",
            items_ingested=total,
            source_results=source_results,
        )

    async def ingest_channels(
        self,
        sources: list[YouTubeChannelSource] | None = None,
        max_videos_per_channel: int = 10,
        after_date: datetime | None = None,
        force_reprocess: bool = False,
    ) -> IngestionResponse:
        """Ingest transcripts from YouTube channels by resolving to uploads playlists.

        Each channel is resolved to its uploads playlist via the YouTube Data API,
        then ingested using the same playlist ingestion logic.

        Source resolution:
        1. sources parameter (YouTubeChannelSource objects)
        2. SourcesConfig (YAML files)

        Sources with visibility='private' are skipped when OAuth is unavailable
        and emit an IngestionError(code='oauth_unavailable') on the envelope.
        Channels that don't resolve to an uploads playlist emit
        IngestionError(code='channel_unresolvable').

        Returns:
            Canonical IngestionResponse envelope (command='ingest.youtube-playlist',
            source='youtube-playlist' — channels are aggregated under the playlist
            command since the orchestrator combines both).
        """
        source_results: list[SourceFetchResult] = []

        # --- Source resolution ---
        resolved_sources: list[YouTubeChannelSource] = []

        if sources is not None:
            resolved_sources = [s for s in sources if s.enabled]
        else:
            config = settings.get_sources_config()
            resolved_sources = config.get_youtube_channel_sources()

        if not resolved_sources:
            logger.info("No YouTube channels configured")
            return build_response_from_source_results(
                command="ingest.youtube-playlist",
                source="youtube-playlist",
                items_ingested=0,
                source_results=source_results,
            )

        # --- Visibility filtering ---
        eligible_sources: list[YouTubeChannelSource] = []
        for source in resolved_sources:
            channel_url = f"https://www.youtube.com/channel/{source.channel_id}"
            if source.visibility == "private" and not self.client.oauth_available:
                logger.warning(
                    f"Skipping private channel '{source.name or source.channel_id}' "
                    "(OAuth not available)"
                )
                source_results.append(
                    SourceFetchResult(
                        url=channel_url,
                        name=source.name,
                        success=False,
                        error="OAuth not available for private channel",
                        error_type="oauth_unavailable",
                        public_source_key=public_source_key_for(source),
                    )
                )
                continue
            eligible_sources.append(source)

        # --- Parallel channel processing ---
        semaphore = asyncio.Semaphore(settings.youtube_max_concurrent_playlists)

        async def ingest_one(source: YouTubeChannelSource) -> SourceFetchResult:
            channel_url = f"https://www.youtube.com/channel/{source.channel_id}"
            public_source_key = public_source_key_for(source)
            async with semaphore:
                # Resolve channel to uploads playlist (sync API call)
                playlist_id = await asyncio.to_thread(
                    self.client.resolve_channel_to_playlist, source.channel_id
                )
                if not playlist_id:
                    logger.warning(
                        f"Could not resolve channel '{source.name or source.channel_id}' "
                        "to uploads playlist, skipping"
                    )
                    return SourceFetchResult(
                        url=channel_url,
                        name=source.name,
                        success=False,
                        error="Could not resolve channel to uploads playlist",
                        error_type="channel_unresolvable",
                        public_source_key=public_source_key,
                    )

                try:
                    max_videos = source.max_entries or max_videos_per_channel
                    fetch_result = await self.ingest_playlist(
                        playlist_id=playlist_id,
                        max_videos=max_videos,
                        after_date=after_date,
                        force_reprocess=force_reprocess,
                        languages=source.languages,
                        gemini_summary=source.gemini_summary,
                        gemini_resolution=source.gemini_resolution,
                        proofread=source.proofread,
                        hint_terms=source.hint_terms if source.hint_terms else None,
                        video_fps=source.video_fps,
                        long_video_threshold_seconds=source.long_video_threshold_seconds,
                        long_video_strategy=source.long_video_strategy,
                        segment_overlap_seconds=source.segment_overlap_seconds,
                        unknown_duration_strategy=source.unknown_duration_strategy,
                        min_duration_seconds=source.min_duration_seconds,
                        max_duration_seconds=source.max_duration_seconds,
                        content_filter=_content_filter_from_source(source),
                    )
                    # Override URL/name so the envelope reports the channel
                    # the user configured (not the resolved uploads playlist).
                    # Per-video item_errors retain their original watch?v= URLs.
                    fetch_result.url = channel_url
                    fetch_result.name = source.name
                    fetch_result.public_source_key = public_source_key
                    return fetch_result
                except Exception as e:
                    logger.error(
                        "Error ingesting channel",
                        extra=adapter_log_extra(
                            source_key=public_source_key,
                            code="channel_ingest_error",
                            error=e,
                        ),
                    )
                    return SourceFetchResult(
                        url=channel_url,
                        name=source.name,
                        success=False,
                        error=str(e),
                        error_type="channel_ingest_error",
                        public_source_key=public_source_key,
                    )

        tasks = [ingest_one(s) for s in eligible_sources]
        gathered = await asyncio.gather(*tasks, return_exceptions=True)

        total = 0
        for configured_source, r in zip(eligible_sources, gathered, strict=True):
            if isinstance(r, SourceFetchResult):
                source_results.append(r)
                if r.success:
                    total += r.items_fetched
            elif isinstance(r, Exception):
                logger.error(
                    "Unexpected error in channel processing",
                    extra=adapter_log_extra(
                        source_key=public_source_key_for(configured_source),
                        code="unexpected_error",
                        error=r,
                    ),
                )
                source_results.append(
                    SourceFetchResult(
                        url="(unknown)",
                        success=False,
                        error=str(r),
                        error_type="unexpected_error",
                        public_source_key=public_source_key_for(configured_source),
                    )
                )

        skipped_private = sum(1 for r in source_results if r.error_type == "oauth_unavailable")
        if skipped_private:
            logger.info(f"Skipped {skipped_private} private channel(s) due to missing OAuth")

        return build_response_from_source_results(
            command="ingest.youtube-playlist",
            source="youtube-playlist",
            items_ingested=total,
            source_results=source_results,
        )

    async def _extract_keyframes(
        self,
        video_id: str,
        transcript: YouTubeTranscript | None,
        metadata_json: dict[str, Any],
    ) -> dict[str, Any]:
        """Extract keyframes from a video and add to metadata."""
        try:
            from src.ingestion.youtube_keyframes import KeyframeExtractor

            extractor = KeyframeExtractor()

            if not await extractor.is_available():
                logger.warning("Keyframe extraction skipped: ffmpeg not available")
                return metadata_json

            segments = (
                [
                    {"text": seg.text, "start": seg.start, "duration": seg.duration}
                    for seg in transcript.segments
                ]
                if transcript and transcript.segments
                else []
            )

            result = await extractor.extract_keyframes_for_video(
                video_id=video_id,
                transcript_segments=segments,
            )

            if result.error:
                logger.warning(f"Keyframe extraction failed: {result.error}")
                return metadata_json

            if result.slides:
                slide_data = []
                for slide in result.slides:
                    slide_entry: dict[str, Any] = {
                        "frame_path": slide.path,
                        "timestamp": slide.timestamp,
                        "timestamp_url": f"https://youtube.com/watch?v={video_id}&t={int(slide.timestamp)}",
                        "hash": slide.hash_value,
                    }
                    if segments:
                        closest_segment = min(
                            segments,
                            key=lambda s: abs(s["start"] - slide.timestamp),
                        )
                        slide_entry["transcript_text"] = closest_segment["text"]

                    slide_data.append(slide_entry)

                metadata_json["slides"] = slide_data
                metadata_json["slide_count"] = result.slide_count
                metadata_json["extraction_method"] = result.extraction_method

                logger.info(f"Added {result.slide_count} keyframes to metadata")

        except ImportError:
            logger.warning("Keyframe extraction skipped: dependencies not installed")
        except Exception as e:
            if isinstance(e, StageError):
                raise
            raise YouTubeStageFailure(
                OperationStage.EXTRACT, "youtube_keyframe_failed", False, e
            ) from e

        return metadata_json


def _normalize_youtube_outcome(value: object) -> YouTubeItemOutcome:
    if isinstance(value, YouTubeItemOutcome):
        return value
    if value is True:
        return YouTubeItemOutcome.succeeded(stage=OperationStage.PERSIST)
    if value is False:
        return YouTubeItemOutcome.skipped_duplicate()
    raise TypeError("YouTube processor returned an unsupported outcome")


def _youtube_stage_failure(error: BaseException, stage: OperationStage) -> YouTubeStageFailure:
    error_codes = {
        OperationStage.METADATA: "youtube_metadata_failed",
        OperationStage.FETCH: "youtube_download_failed",
        OperationStage.TRANSCRIPT: "youtube_transcript_failed",
        OperationStage.MODEL: "youtube_model_failed",
        OperationStage.EXTRACT: "youtube_keyframe_failed",
        OperationStage.PERSIST: "youtube_persistence_failed",
    }
    return YouTubeStageFailure(
        stage,
        error_codes.get(stage, "youtube_processing_failed"),
        stage != OperationStage.EXTRACT,
        error,
    )


def _youtube_outcome_error(outcome: YouTubeItemOutcome, url: str) -> IngestionError:
    return IngestionError(
        code=outcome.error_code or "youtube_processing_failed",
        message=f"YouTube {outcome.stage.value} stage failed",
        url=url,
    )


def _youtube_outcome_details(outcome: YouTubeItemOutcome) -> dict[str, Any]:
    return {
        "outcome": outcome.outcome,
        "stage": outcome.stage,
        "error_code": outcome.error_code,
        "retryable": outcome.retryable,
    }


class YouTubeRSSIngestionService:
    """Service for ingesting YouTube videos discovered via RSS/Atom feeds.

    YouTube channels provide Atom feeds at:
    https://www.youtube.com/feeds/videos.xml?channel_id=UC...

    This service parses these feeds to discover new videos, then fetches
    transcripts using the YouTube Transcript API (no YouTube Data API quota used
    for discovery).
    """

    def __init__(self) -> None:
        """Initialize YouTube RSS ingestion service."""
        self.client = YouTubeClient(use_oauth=False)

    def _parse_feed(self, feed_url: str, max_entries: int = 10) -> list[dict[str, Any]]:
        """Parse a YouTube RSS/Atom feed and extract video metadata.

        Args:
            feed_url: URL of the YouTube RSS feed
            max_entries: Maximum entries to process

        Returns:
            List of dicts with video_id, title, published_date, channel_title, link
        """
        import feedparser

        feed = feedparser.parse(feed_url)

        if feed.bozo and not feed.entries:
            logger.warning(f"Failed to parse YouTube RSS feed: {feed_url}")
            return []

        videos = []
        for entry in feed.entries[:max_entries]:
            # YouTube Atom feeds include video ID in yt:videoId tag
            video_id = entry.get("yt_videoid")
            if not video_id:
                # Fallback: extract from link
                link = entry.get("link", "")
                if "watch?v=" in link:
                    video_id = link.split("watch?v=")[1].split("&")[0]

            if not video_id:
                continue

            # Parse published date
            published = None
            if hasattr(entry, "published_parsed") and entry.published_parsed:
                try:
                    published = datetime(*entry.published_parsed[:6], tzinfo=UTC)
                except (TypeError, ValueError):
                    pass

            videos.append(
                {
                    "video_id": video_id,
                    "title": entry.get("title", ""),
                    "channel_title": entry.get("author", feed.feed.get("title", "")),
                    "published_date": published,
                    "link": entry.get("link", ""),
                }
            )

        return videos

    async def ingest_feed(
        self,
        feed_url: str,
        max_entries: int = 10,
        after_date: datetime | None = None,
        force_reprocess: bool = False,
        source_name: str | None = None,
        source_tags: list[str] | None = None,
        *,
        gemini_summary: bool = True,
        gemini_resolution: str = "low",
        video_fps: float | None = 0.1,
        long_video_threshold_seconds: int = 2700,
        long_video_strategy: str = "grounding",
        segment_overlap_seconds: int = 15,
        unknown_duration_strategy: str = "short",
        min_duration_seconds: int | None = None,
        max_duration_seconds: int | None = None,
        content_filter: Any = None,
    ) -> SourceFetchResult:
        """Ingest videos from a single YouTube RSS feed.

        Supports Gemini native video extraction (with low resolution by default
        for cost savings) and transcript-based fallback.

        Args:
            feed_url: YouTube RSS feed URL
            max_entries: Maximum videos to process
            after_date: Only include videos published after this date
            force_reprocess: Re-fetch already existing videos
            source_name: Optional name for metadata
            source_tags: Optional tags for metadata
            gemini_summary: Try Gemini native video extraction first.
            gemini_resolution: Resolution for Gemini (default: low for RSS).

        Returns:
            SourceFetchResult tracking items_fetched (videos persisted),
            items_failed (videos that raised exceptions during processing),
            and item_errors. The aggregator collects these without further
            wrapping.
        """
        fetch_result = SourceFetchResult(url=feed_url, name=source_name)

        # feedparser is sync — run in thread
        videos = await asyncio.to_thread(self._parse_feed, feed_url, max_entries)

        if not videos:
            logger.info(f"No videos found in RSS feed: {feed_url}")
            return fetch_result

        # Process videos in parallel with concurrency limit
        semaphore = asyncio.Semaphore(settings.youtube_max_concurrent_videos)

        async def process_one(video: dict[str, Any]) -> bool:
            async with semaphore:
                return await self._process_rss_video(
                    video,
                    feed_url=feed_url,
                    after_date=after_date,
                    force_reprocess=force_reprocess,
                    source_name=source_name,
                    source_tags=source_tags,
                    gemini_summary=gemini_summary,
                    gemini_resolution=gemini_resolution,
                    video_fps=video_fps,
                    long_video_threshold_seconds=long_video_threshold_seconds,
                    long_video_strategy=long_video_strategy,
                    segment_overlap_seconds=segment_overlap_seconds,
                    unknown_duration_strategy=unknown_duration_strategy,
                    min_duration_seconds=min_duration_seconds,
                    max_duration_seconds=max_duration_seconds,
                    content_filter=content_filter,
                )

        tasks = [process_one(v) for v in videos]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        fetch_result.items_fetched = sum(1 for r in results if r is True)

        # Promote exceptions reaching gather to item-level errors. Per-video
        # internal failures inside _process_rss_video are caught + logged
        # there and don't surface here — only unhandled exceptions do.
        for video, r in zip(videos, results, strict=False):
            if isinstance(r, Exception):
                logger.error(f"Unexpected error in RSS video processing: {r}")
                fetch_result.items_failed += 1
                video_url = (
                    f"https://www.youtube.com/watch?v={video.get('video_id')}"
                    if video.get("video_id")
                    else feed_url
                )
                fetch_result.item_errors.append(
                    IngestionError(
                        code="video_processing_error",
                        message=str(r),
                        url=video_url,
                    )
                )

        return fetch_result

    async def _process_rss_video(
        self,
        video: dict[str, Any],
        *,
        feed_url: str,
        after_date: datetime | None = None,
        force_reprocess: bool = False,
        source_name: str | None = None,
        source_tags: list[str] | None = None,
        gemini_summary: bool = True,
        gemini_resolution: str = "low",
        video_fps: float | None = 0.1,
        long_video_threshold_seconds: int = 2700,
        long_video_strategy: str = "grounding",
        segment_overlap_seconds: int = 15,
        unknown_duration_strategy: str = "short",
        min_duration_seconds: int | None = None,
        max_duration_seconds: int | None = None,
        content_filter: Any = None,
    ) -> bool:
        """Process a single video from an RSS feed.

        Each call creates its own DB session for per-video isolation. Applies the
        same topic/length filtering and duration routing as the playlist path.

        Returns:
            True if video was ingested, False if skipped/failed.
        """
        try:
            from src.ingestion.youtube_routing import Route, decide_route

            video_id = video["video_id"]
            source_id = f"youtube:{video_id}"

            # Date filter
            if after_date and video.get("published_date") and video["published_date"] < after_date:
                return False

            with get_db() as db:
                # Dedup check
                if not force_reprocess:
                    existing = db.query(Content).filter(Content.source_id == source_id).first()
                    if existing:
                        logger.debug(f"Skipping existing video: {video_id}")
                        return False

                # Topic filter (title + description) before any processing
                if content_filter is not None and getattr(content_filter, "enabled", False):
                    fr = content_filter.is_relevant(
                        title=video.get("title", ""),
                        content=video.get("description", ""),
                    )
                    if not fr.relevant:
                        logger.info(f"Filtered out by topic: {video.get('title')!r}")
                        return False

                video_url = f"https://www.youtube.com/watch?v={video_id}"
                processing_method = "transcript"
                parser_used = "youtube_transcript_api"
                raw_content = None
                raw_format = None
                markdown_content = None
                transcript_meta: dict[str, Any] | None = None

                # Duration probe + routing
                probed_duration = await _resolve_duration(self.client, video)
                route = decide_route(
                    probed_duration,
                    long_video_threshold_seconds=long_video_threshold_seconds,
                    long_video_strategy=long_video_strategy,
                    min_duration_seconds=min_duration_seconds,
                    max_duration_seconds=max_duration_seconds,
                    unknown_duration_strategy=unknown_duration_strategy,
                )
                if route == Route.FILTERED:
                    logger.info(
                        f"Filtered out by length/route (duration={probed_duration}s): "
                        f"{video.get('title')!r}"
                    )
                    return False

                # --- Path 1: Gemini native video extraction (duration-routed) ---
                if gemini_summary:
                    gemini_content = None
                    if route == Route.SHORT:
                        gemini_content = await _extract_video_content_with_gemini(
                            video_url=video_url,
                            model_step="youtube_rss_processing",
                            gemini_resolution=gemini_resolution,
                            user_prompt=GEMINI_TIMESTAMPED_EXTRACTION_PROMPT,
                            fps=video_fps,
                        )
                        processing_method = "gemini_short"
                    elif route == Route.LONG_GROUNDING:
                        gemini_content = await _extract_long_video_with_grounding(video_url)
                        processing_method = "gemini_grounding"
                    elif route == Route.LONG_SEGMENTS and probed_duration:
                        gemini_content = await _extract_long_video_with_segments(
                            video_url=video_url,
                            duration_seconds=int(probed_duration),
                            window_seconds=long_video_threshold_seconds,
                            overlap_seconds=segment_overlap_seconds,
                            gemini_resolution=gemini_resolution,
                            fps=video_fps,
                        )
                        processing_method = "gemini_segments"
                    if gemini_content:
                        markdown_content = gemini_content
                        parser_used = "gemini"

                # --- Path 2: Transcript-based extraction (fallback) ---
                if markdown_content is None:
                    transcript = await asyncio.to_thread(self.client.get_transcript, video_id)
                    if not transcript:
                        logger.info(f"No transcript available for {video_id}: {video['title']}")
                        return False

                    # Enrich transcript with feed metadata
                    if not transcript.title and video.get("title"):
                        transcript.title = video["title"]
                    if not transcript.channel_title and video.get("channel_title"):
                        transcript.channel_title = video["channel_title"]
                    if not transcript.published_date and video.get("published_date"):
                        transcript.published_date = video["published_date"]

                    markdown_content = transcript_to_markdown(transcript)
                    raw_content = json.dumps(transcript.to_storage_dict())
                    raw_format = "transcript_json"
                    transcript_meta = {
                        "language": transcript.language,
                        "is_auto_generated": transcript.is_auto_generated,
                        "segment_count": len(transcript.segments),
                        "duration_seconds": transcript.duration_seconds,
                        "thumbnail_url": transcript.thumbnail_url,
                    }

                content_hash = generate_markdown_hash(markdown_content)

                # Build metadata
                metadata: dict[str, Any] = {
                    "video_id": video_id,
                    "processing_method": processing_method,
                    "feed_url": feed_url,
                    "discovery_method": "rss",
                }
                if processing_method.startswith("gemini"):
                    metadata["gemini_resolution"] = gemini_resolution
                    metadata["video_fps"] = video_fps
                    if probed_duration:
                        metadata["duration_seconds"] = probed_duration
                elif transcript_meta is not None:
                    metadata.update(transcript_meta)
                if source_name:
                    metadata["source_name"] = source_name
                if source_tags:
                    metadata["source_tags"] = source_tags

                content = Content(
                    source_type=ContentSource.YOUTUBE,
                    source_id=source_id,
                    title=video.get("title", f"Video {video_id}"),
                    author=video.get("channel_title"),
                    publication=video.get("channel_title"),
                    source_url=video_url,
                    raw_content=raw_content,
                    raw_format=raw_format,
                    markdown_content=markdown_content,
                    content_hash=content_hash,
                    parser_used=parser_used,
                    status=ContentStatus.PARSED,
                    published_date=video.get("published_date"),
                    metadata_json=metadata,
                )
                db.add(content)
                db.flush()  # Ensure content.id is assigned for indexing

                # Index for search (fail-safe — never blocks ingestion)
                from src.services.indexing import index_content

                index_content(content, db)

                logger.info(f"Ingested YouTube RSS video: {video['title']}")
                return True

        except Exception as e:
            logger.error(f"Error processing RSS video {video.get('video_id', 'unknown')}: {e}")
            return False

    async def ingest_all_feeds(
        self,
        sources: list[YouTubeRSSSource] | None = None,
        max_entries_per_feed: int = 10,
        after_date: datetime | None = None,
        force_reprocess: bool = False,
    ) -> IngestionResponse:
        """Ingest videos from multiple YouTube RSS feeds.

        Source resolution:
        1. sources parameter (YouTubeRSSSource objects)
        2. SourcesConfig (YAML files)

        Returns:
            Canonical IngestionResponse envelope (command='ingest.youtube-rss',
            source='youtube-rss'). Per-feed failures populate ``errors`` with
            code='feed_ingest_error'.
        """
        source_results: list[SourceFetchResult] = []

        resolved_sources: list[YouTubeRSSSource] = []

        if sources is not None:
            resolved_sources = [s for s in sources if s.enabled]
        else:
            config = settings.get_sources_config()
            resolved_sources = config.get_youtube_rss_sources()

        if not resolved_sources:
            logger.info("No YouTube RSS feeds configured")
            return build_response_from_source_results(
                command="ingest.youtube-rss",
                source="youtube-rss",
                items_ingested=0,
                source_results=source_results,
            )

        logger.info(f"Processing {len(resolved_sources)} YouTube RSS feed(s)")

        # Process feeds in parallel with concurrency limit
        semaphore = asyncio.Semaphore(settings.youtube_max_concurrent_playlists)

        async def ingest_one(source: YouTubeRSSSource) -> SourceFetchResult:
            public_source_key = public_source_key_for(source)
            async with semaphore:
                logger.debug(
                    "Fetching YouTube RSS feed",
                    extra=adapter_log_extra(source_key=public_source_key),
                )
                try:
                    max_entries = source.max_entries or max_entries_per_feed
                    fetch_result = await self.ingest_feed(
                        feed_url=source.url,
                        max_entries=max_entries,
                        after_date=after_date,
                        force_reprocess=force_reprocess,
                        source_name=source.name,
                        source_tags=source.tags if source.tags else None,
                        gemini_summary=source.gemini_summary,
                        gemini_resolution=source.gemini_resolution,
                        video_fps=source.video_fps,
                        long_video_threshold_seconds=source.long_video_threshold_seconds,
                        long_video_strategy=source.long_video_strategy,
                        segment_overlap_seconds=source.segment_overlap_seconds,
                        unknown_duration_strategy=source.unknown_duration_strategy,
                        min_duration_seconds=source.min_duration_seconds,
                        max_duration_seconds=source.max_duration_seconds,
                        content_filter=_content_filter_from_source(source),
                    )
                    fetch_result.public_source_key = public_source_key
                    return fetch_result
                except Exception as e:
                    logger.error(
                        "Error ingesting YouTube RSS feed",
                        extra=adapter_log_extra(
                            source_key=public_source_key,
                            code="feed_ingest_error",
                            error=e,
                        ),
                    )
                    return SourceFetchResult(
                        url=source.url,
                        name=source.name,
                        success=False,
                        error=str(e),
                        error_type="feed_ingest_error",
                        public_source_key=public_source_key,
                    )

        tasks = [ingest_one(s) for s in resolved_sources]
        gathered = await asyncio.gather(*tasks, return_exceptions=True)

        total = 0
        for configured_source, r in zip(resolved_sources, gathered, strict=True):
            if isinstance(r, SourceFetchResult):
                source_results.append(r)
                if r.success:
                    total += r.items_fetched
            elif isinstance(r, Exception):
                logger.error(
                    "Unexpected error in RSS feed processing",
                    extra=adapter_log_extra(
                        source_key=public_source_key_for(configured_source),
                        code="unexpected_error",
                        error=r,
                    ),
                )
                source_results.append(
                    SourceFetchResult(
                        url="(unknown)",
                        success=False,
                        error=str(r),
                        error_type="unexpected_error",
                        public_source_key=public_source_key_for(configured_source),
                    )
                )

        logger.info(
            f"YouTube RSS feed ingestion complete: {total} item(s) from "
            f"{len(resolved_sources)} feed(s)"
        )
        return build_response_from_source_results(
            command="ingest.youtube-rss",
            source="youtube-rss",
            items_ingested=total,
            source_results=source_results,
        )


def main() -> None:
    """CLI entry point for YouTube ingestion (deprecated).

    Uses the unified Content model for all ingestion by default.

    .. deprecated::
        Use ``aca ingest youtube`` instead of ``python -m src.ingestion.youtube``.
    """
    import warnings

    warnings.warn(
        "Running 'python -m src.ingestion.youtube' is deprecated. "
        "Use 'aca ingest youtube' instead.",
        DeprecationWarning,
        stacklevel=2,
    )
    parser = argparse.ArgumentParser(description="Ingest YouTube transcripts")
    parser.add_argument(
        "--playlist-id",
        type=str,
        help="YouTube playlist ID (uses config if not specified)",
    )
    parser.add_argument(
        "--max-videos",
        type=int,
        default=10,
        help="Maximum videos to process per playlist",
    )
    parser.add_argument(
        "--after-date",
        type=str,
        help="Only process videos after this date (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force reprocess existing videos",
    )
    parser.add_argument(
        "--public-only",
        action="store_true",
        help="Use API key instead of OAuth (public playlists only)",
    )

    args = parser.parse_args()

    # Parse date if provided
    after_date = None
    if args.after_date:
        after_date = datetime.strptime(args.after_date, "%Y-%m-%d").replace(tzinfo=UTC)

    # Create service (uses unified Content model)
    service = YouTubeContentIngestionService(use_oauth=not args.public_only)

    # Ingest using asyncio.run() for the async service methods. After the
    # option-A refactor, ingest_playlist returns SourceFetchResult and
    # ingest_all_playlists returns IngestionResponse — both expose an
    # items count under different field names.
    if args.playlist_id:
        fetch_result = asyncio.run(
            service.ingest_playlist(
                playlist_id=args.playlist_id,
                max_videos=args.max_videos,
                after_date=after_date,
                force_reprocess=args.force,
            )
        )
        count = fetch_result.items_fetched
    else:
        response = asyncio.run(
            service.ingest_all_playlists(
                max_videos_per_playlist=args.max_videos,
                after_date=after_date,
                force_reprocess=args.force,
            )
        )
        count = response.items_ingested

    print(f"Ingested {count} content items")


if __name__ == "__main__":
    main()
