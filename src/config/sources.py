"""Unified source configuration models and loader.

Loads ingestion source definitions from YAML config files in sources.d/
directory or a single sources.yaml file. Supports cascading defaults:
  _defaults.yaml globals → per-file defaults → per-entry fields

Source types: rss, youtube_playlist, youtube_channel, youtube_rss, podcast, gmail, substack,
websearch, blog, scholar, arxiv, huggingface_papers, readwise, obsidian_vault, x_bookmarks

"""

import hashlib
import hmac
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

logger = logging.getLogger(__name__)

_CONFIGURED_SOURCE_KEY_DOMAIN = b"aca:configured-source-key:v1\x00"


# --- Source Default Models ---


class SourceDefaults(BaseModel):
    """Defaults that can be set globally (_defaults.yaml) or per file.

    Any field here can be overridden per source entry. When `type` is set,
    all entries in the file inherit that type unless they override it.
    """

    type: str | None = None
    enabled: bool = True
    max_entries: int = 10
    days_back: int = 7
    tags: list[str] = []
    # YouTube-specific defaults
    visibility: Literal["public", "private"] = "public"
    languages: list[str] = ["en"]
    gemini_summary: bool = True
    gemini_resolution: str = "default"
    proofread: bool = True
    hint_terms: list[str] = []
    # YouTube duration routing (see redesign-youtube-ingestion-pipeline)
    min_duration_seconds: int | None = None  # drop videos shorter than this
    max_duration_seconds: int | None = None  # drop videos longer than this
    long_video_threshold_seconds: int = 2700  # 45-min boundary; >= goes long path
    long_video_strategy: Literal["grounding", "segments"] = "grounding"
    video_fps: float | None = 0.1  # short-path frame sampling (~1 frame/10s)
    segment_overlap_seconds: int = 15  # overlap for the segments strategy
    unknown_duration_strategy: Literal["short", "grounding", "segments", "skip"] = "short"
    # Podcast-specific defaults
    transcribe: bool = True
    stt_provider: Literal["openai", "local_whisper"] = "openai"
    # Chunking overrides (for search indexing)
    chunk_size_tokens: int | None = None  # Override global CHUNK_SIZE_TOKENS
    chunk_overlap_tokens: int | None = None  # Override global CHUNK_OVERLAP_TOKENS
    chunking_strategy: str | None = (
        None  # Force: structured, youtube_transcript, gemini_summary, markdown, section, tree_index
    )
    min_node_tokens: int | None = None  # Override global min_node_tokens for chunk thinning
    # Content relevance filtering
    content_filter_strategy: Literal["none", "keyword", "llm", "keyword+llm"] | None = None
    content_filter_topics: list[str] | None = None
    content_filter_excerpt_chars: int | None = None  # Characters for LLM classification
    # Blog-specific defaults
    request_delay: float = 1.0


# --- Source Type Models ---


class SourceBase(BaseModel):
    """Base for all source definitions."""

    type: str
    name: str | None = None
    tags: list[str] = []
    enabled: bool = True
    max_entries: int | None = None
    # Content relevance filtering (inherited by all source types via cascade)
    content_filter_strategy: str | None = None
    content_filter_topics: list[str] | None = None
    content_filter_excerpt_chars: int | None = None
    # Provenance: where this resolved source came from. Defaults to "yaml";
    # set to "db" by the database-override merge in load_sources_config().
    # Purely informational — ignored by ingestion logic.
    origin: Literal["yaml", "db"] = "yaml"


class RSSSource(SourceBase):
    type: Literal["rss"] = "rss"
    url: str


class YouTubeDurationRoutingMixin(BaseModel):
    """Duration-routing fields shared by all YouTube source types.

    Defaults preserve the redesigned pipeline behavior: length filters off,
    45-min long-video threshold, grounding for long videos, fps≈0.1 short path.
    """

    min_duration_seconds: int | None = None
    max_duration_seconds: int | None = None
    long_video_threshold_seconds: int = 2700
    long_video_strategy: Literal["grounding", "segments"] = "grounding"
    video_fps: float | None = 0.1
    segment_overlap_seconds: int = 15
    unknown_duration_strategy: Literal["short", "grounding", "segments", "skip"] = "short"


class YouTubePlaylistSource(SourceBase, YouTubeDurationRoutingMixin):
    type: Literal["youtube_playlist"] = "youtube_playlist"
    id: str
    visibility: Literal["public", "private"] = "public"
    hint_terms: list[str] = []
    proofread: bool = True
    gemini_summary: bool = True
    gemini_resolution: str = "default"


class YouTubeChannelSource(SourceBase, YouTubeDurationRoutingMixin):
    type: Literal["youtube_channel"] = "youtube_channel"
    channel_id: str
    visibility: Literal["public", "private"] = "public"
    languages: list[str] = ["en"]
    hint_terms: list[str] = []
    proofread: bool = True
    gemini_summary: bool = True
    gemini_resolution: str = "default"


class YouTubeRSSSource(SourceBase, YouTubeDurationRoutingMixin):
    type: Literal["youtube_rss"] = "youtube_rss"
    url: str
    gemini_summary: bool = True
    gemini_resolution: str = "low"


class PodcastSource(SourceBase):
    type: Literal["podcast"] = "podcast"
    url: str
    transcribe: bool = True
    stt_provider: Literal["openai", "local_whisper"] = "openai"
    languages: list[str] = ["en"]


class GmailSource(SourceBase):
    type: Literal["gmail"] = "gmail"
    query: str = "label:newsletters-ai"
    max_results: int = 50
    # What the label says about its emails; see src/services/mail_labels.py
    areas: list[str] = []
    article_type: Literal["single", "aggregator", "mixed"] | None = None
    only_fitting: bool = False

    @property
    def label(self) -> str | None:
        """The Gmail label, if the query asks for one label and nothing else."""
        match = re.fullmatch(r"label:([^\s{}()\"]+)", self.query.strip())
        return match[1].lower() if match else None


class SubstackSource(SourceBase):
    type: Literal["substack"] = "substack"
    url: str


class WebSearchSource(SourceBase):
    """Scheduled web search source for pipeline ingestion.

    Each entry defines a named search with a specific provider (perplexity or grok)
    and a custom prompt. Provider-specific options are passed through to the
    corresponding ingestion service.
    """

    type: Literal["websearch"] = "websearch"
    provider: Literal["perplexity", "grok"]
    prompt: str
    # Provider-specific overrides
    max_results: int | None = None  # perplexity
    max_threads: int | None = None  # grok
    recency_filter: str | None = None  # perplexity
    context_size: str | None = None  # perplexity
    domain_filter: list[str] | None = None  # perplexity


class BlogSource(SourceBase):
    type: Literal["blog"] = "blog"
    url: str
    link_selector: str | None = None
    link_pattern: str | None = None
    request_delay: float = 1.0
    # When scrape yield is empty or thin (SPA chrome), ingest this feed instead.
    rss_url: str | None = None


class ScholarSource(SourceBase):
    type: Literal["scholar"] = "scholar"
    query: str
    fields_of_study: list[str] = []
    paper_types: list[str] = []
    min_citation_count: int = 0
    year_range: str = ""
    venues: list[str] = []


class ArxivSource(SourceBase):
    type: Literal["arxiv"] = "arxiv"
    categories: list[str] = []
    search_query: str | None = None
    sort_by: Literal["relevance", "lastUpdatedDate", "submittedDate"] = "submittedDate"
    pdf_extraction: bool = True
    max_pdf_pages: int = 80


class HuggingFacePapersSource(SourceBase):
    type: Literal["huggingface_papers"] = "huggingface_papers"
    url: str = "https://huggingface.co/papers"
    request_delay: float = 1.0


class ReadwiseSource(SourceBase):
    """Readwise Highlights API v2 source.

    A single entry syncs every book + highlight across all Readwise-connected
    upstreams (Kindle, Instapaper, Pocket, Apple Books, Airr, Reader, etc.).
    Use `source_types` to restrict which upstreams get imported.
    """

    type: Literal["readwise"] = "readwise"
    # Restrict to specific Readwise source_types (e.g. kindle, instapaper, pocket,
    # apple_books, airr, reader, podcast, supplemental). Empty list = all.
    source_types: list[str] = []
    # Include deleted highlights (tombstones) — needed for soft-delete sync.
    include_deleted: bool = False


X_BOOKMARKS_LOCATOR = "account"
"""Fixed natural-key locator of the single-account X bookmarks source.

The bookmarks of the one X account whose ``auth_token``/``ct0`` session is
configured are one source, whatever the entry is named. Every entry therefore
has the natural key ``x_bookmarks:account``: renaming it keeps its database
override and its opaque public key, and a database override with
``enabled: true`` shadows the shipped (disabled) YAML entry.
"""


class XBookmarksSource(SourceBase):
    """Bookmarks of the operator's X account, read with a browser session.

    Credentials (``X_AUTH_TOKEN`` and ``X_CT0``) never live here: they are
    captured with ``aca auth session x`` and resolved at run time through the
    credential provider. ``max_entries`` caps the bookmarks read per run.
    """

    type: Literal["x_bookmarks"] = "x_bookmarks"
    # Same bounds as XBookmarksIngestCommand.max_items, which it plans into.
    max_entries: int | None = Field(default=None, ge=1, le=10_000)
    # Submit each bookmarked post's outbound article link as its own url
    # ingestion. Off by default: the post row and its content_reference are
    # always kept, expansion only adds a summarized article row.
    expand_links: bool = False


class ObsidianVaultSource(SourceBase):
    """Private worker-local configuration for one repeatable Obsidian vault."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    type: Literal["obsidian_vault"] = "obsidian_vault"
    vault_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    vault_path: str = Field(min_length=1, max_length=4_096, repr=False)
    ingest_folder: str = Field(default="Inbox", min_length=1, max_length=1_024, repr=False)

    # Per-scan limits mirror the scanner defaults and never exceed its hard ceilings.
    max_files: int = Field(default=1_000, ge=1, le=10_000)
    max_entries: int = Field(default=10_000, ge=1, le=100_000)
    max_total_bytes: int = Field(default=64 * 1024 * 1024, ge=1, le=256 * 1024 * 1024)
    max_depth: int = Field(default=8, ge=0, le=32)
    max_duration_seconds: float = Field(default=300.0, gt=0, le=3_600.0)
    max_note_bytes: int = Field(default=4 * 1024 * 1024, ge=1, le=16 * 1024 * 1024)
    settle_seconds: float = Field(default=0.0, ge=0, le=60.0)
    max_concurrency: int = Field(default=1, ge=1, le=8)

    # Parser complexity limits are configurable only inside conservative hard bounds.
    max_frontmatter_bytes: int = Field(default=16_384, ge=1, le=1024 * 1024)
    max_yaml_nodes: int = Field(default=256, ge=1, le=4_096)
    max_yaml_depth: int = Field(default=16, ge=1, le=64)
    max_yaml_aliases: int = Field(default=8, ge=0, le=64)
    max_yaml_string_chars: int = Field(default=4_096, ge=1, le=65_536)

    @field_validator("vault_path")
    @classmethod
    def validate_vault_path(cls, value: str) -> str:
        path = Path(value)
        if "\x00" in value or "\\" in value or not path.is_absolute():
            raise ValueError("vault_path must be an absolute Unix path")
        if any(part in {".", ".."} for part in path.parts):
            raise ValueError("vault_path cannot contain dot or traversal components")
        return value

    @field_validator("ingest_folder")
    @classmethod
    def validate_ingest_folder(cls, value: str) -> str:
        if "\x00" in value or "\\" in value or value.startswith("/") or Path(value).is_absolute():
            raise ValueError("ingest_folder must be a safe relative path")
        parts = value.split("/")
        if any(part in {"", ".", ".."} for part in parts):
            raise ValueError("ingest_folder must be a safe relative path")
        return value

    @model_validator(mode="after")
    def validate_nested_byte_limits(self) -> "ObsidianVaultSource":
        if self.max_note_bytes > self.max_total_bytes:
            raise ValueError("max_note_bytes cannot exceed max_total_bytes")
        if self.max_frontmatter_bytes > self.max_note_bytes:
            raise ValueError("max_frontmatter_bytes cannot exceed max_note_bytes")
        return self


# Discriminated union for all source types
Source = Annotated[
    RSSSource
    | YouTubePlaylistSource
    | YouTubeChannelSource
    | YouTubeRSSSource
    | PodcastSource
    | GmailSource
    | SubstackSource
    | WebSearchSource
    | BlogSource
    | ScholarSource
    | ArxivSource
    | HuggingFacePapersSource
    | ReadwiseSource
    | ObsidianVaultSource
    | XBookmarksSource,
    Field(discriminator="type"),
]


class SourcesConfig(BaseModel):
    """Merged config after loading all files."""

    model_config = ConfigDict(hide_input_in_errors=True)

    version: int = 1
    defaults: SourceDefaults = SourceDefaults()
    sources: list[Source] = []

    def get_sources_by_type(self, source_type: str) -> list[Source]:
        """Get all enabled sources of a given type."""
        return [s for s in self.sources if s.type == source_type and s.enabled]

    def get_rss_sources(self) -> list[RSSSource]:
        """Get all enabled RSS sources."""
        return [s for s in self.sources if isinstance(s, RSSSource) and s.enabled]

    def get_youtube_playlist_sources(self) -> list[YouTubePlaylistSource]:
        """Get all enabled YouTube playlist sources."""
        return [s for s in self.sources if isinstance(s, YouTubePlaylistSource) and s.enabled]

    def get_youtube_channel_sources(self) -> list[YouTubeChannelSource]:
        """Get all enabled YouTube channel sources."""
        return [s for s in self.sources if isinstance(s, YouTubeChannelSource) and s.enabled]

    def get_youtube_rss_sources(self) -> list[YouTubeRSSSource]:
        """Get all enabled YouTube RSS sources."""
        return [s for s in self.sources if isinstance(s, YouTubeRSSSource) and s.enabled]

    def get_podcast_sources(self) -> list[PodcastSource]:
        """Get all enabled podcast sources."""
        return [s for s in self.sources if isinstance(s, PodcastSource) and s.enabled]

    def get_gmail_sources(self) -> list[GmailSource]:
        """Get all enabled Gmail sources."""
        return [s for s in self.sources if isinstance(s, GmailSource) and s.enabled]

    def get_substack_sources(self) -> list[SubstackSource]:
        """Get all enabled Substack sources."""
        return [s for s in self.sources if isinstance(s, SubstackSource) and s.enabled]

    def get_websearch_sources(self) -> list[WebSearchSource]:
        """Get all enabled web search sources."""
        return [s for s in self.sources if isinstance(s, WebSearchSource) and s.enabled]

    def get_blog_sources(self) -> list[BlogSource]:
        """Get all enabled blog sources."""
        return [s for s in self.sources if isinstance(s, BlogSource) and s.enabled]

    def get_scholar_sources(self) -> list[ScholarSource]:
        """Get all enabled scholar sources."""
        return [s for s in self.sources if isinstance(s, ScholarSource) and s.enabled]

    def get_arxiv_sources(self) -> list[ArxivSource]:
        """Get all enabled arXiv sources."""
        return [s for s in self.sources if isinstance(s, ArxivSource) and s.enabled]

    def get_huggingface_papers_sources(self) -> list[HuggingFacePapersSource]:
        """Get all enabled HuggingFace Papers sources."""
        return [s for s in self.sources if isinstance(s, HuggingFacePapersSource) and s.enabled]

    def get_readwise_sources(self) -> list[ReadwiseSource]:
        """Get all enabled Readwise sources."""
        return [s for s in self.sources if isinstance(s, ReadwiseSource) and s.enabled]

    def get_obsidian_vault_sources(self) -> list[ObsidianVaultSource]:
        """Get all enabled worker-local Obsidian vault sources."""
        return [s for s in self.sources if isinstance(s, ObsidianVaultSource) and s.enabled]

    def get_x_bookmarks_sources(self) -> list[XBookmarksSource]:
        """Get the enabled X bookmarks source (at most one account is supported)."""
        return [s for s in self.sources if isinstance(s, XBookmarksSource) and s.enabled]


_ACTIVE_SOURCES_CONFIG: ContextVar[SourcesConfig | None] = ContextVar(
    "active_sources_config",
    default=None,
)


@contextmanager
def use_sources_config(config: SourcesConfig) -> Iterator[None]:
    """Use an immutable queued source snapshot in the current execution context."""
    token = _ACTIVE_SOURCES_CONFIG.set(config)
    try:
        yield
    finally:
        _ACTIVE_SOURCES_CONFIG.reset(token)


def has_active_sources_config() -> bool:
    """Return whether execution is bound to a queued source snapshot."""
    return _ACTIVE_SOURCES_CONFIG.get() is not None


# --- Source File Model (per-file schema) ---


class SourceFileConfig(BaseModel):
    """Schema for each YAML file in sources.d/ or a single sources.yaml."""

    version: int | None = None
    defaults: SourceDefaults = SourceDefaults()
    sources: list[dict[str, Any]] = []


# --- Loader Functions ---


def _apply_defaults(
    raw_source: dict[str, Any],
    file_defaults: dict[str, Any],
    global_defaults: dict[str, Any],
) -> dict[str, Any]:
    """Apply cascading defaults to a raw source entry.

    Resolution order: global_defaults → file_defaults → entry fields
    (most specific wins).
    """
    merged = {**global_defaults, **file_defaults, **raw_source}
    return merged


def load_sources_from_file(file_path: Path) -> SourceFileConfig:
    """Load and parse a single YAML source config file."""
    try:
        with open(file_path) as f:
            raw = yaml.safe_load(f)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        location = f" at line {mark.line + 1}, column {mark.column + 1}" if mark is not None else ""
        raise ValueError(f"invalid source YAML{location}") from None

    if raw is None:
        return SourceFileConfig()

    return SourceFileConfig.model_validate(raw)


def load_sources_directory(sources_dir: Path) -> SourcesConfig:
    """Load and merge all YAML files from a sources.d/ directory.

    Files are loaded alphabetically. `_defaults.yaml` is processed first
    (due to _ prefix sorting before letters) and provides global defaults.
    Per-file defaults override globals, and per-entry fields override both.

    Args:
        sources_dir: Path to the sources.d/ directory

    Returns:
        Merged SourcesConfig with all sources validated

    Raises:
        ValueError: If any source entry fails validation
    """
    global_defaults: dict[str, Any] = {}
    version = 1
    all_sources: list[dict[str, Any]] = []

    yaml_files = sorted(sources_dir.glob("*.yaml"))
    if not yaml_files:
        logger.warning(f"No YAML files found in {sources_dir}")
        return SourcesConfig()

    for yaml_file in yaml_files:
        try:
            file_config = load_sources_from_file(yaml_file)
        except Exception as e:
            raise ValueError(f"Error loading {yaml_file.name}: {e}") from e

        if yaml_file.name == "_defaults.yaml":
            global_defaults = file_config.defaults.model_dump(exclude_unset=True)
            if file_config.version is not None:
                version = file_config.version
            continue

        # Get per-file defaults (only explicitly set fields)
        file_defaults = file_config.defaults.model_dump(exclude_unset=True)

        for raw_source in file_config.sources:
            merged = _apply_defaults(raw_source, file_defaults, global_defaults)
            all_sources.append(merged)

    # Validate all merged entries via discriminated union
    try:
        config = SourcesConfig(version=version, sources=all_sources)
    except Exception as e:
        raise ValueError(f"Source validation failed: {e}") from e

    enabled_count = sum(1 for s in config.sources if s.enabled)
    logger.info(
        f"Loaded {len(config.sources)} sources from {sources_dir} ({enabled_count} enabled)"
    )
    return config


def load_sources_yaml(file_path: Path) -> SourcesConfig:
    """Load sources from a single sources.yaml file.

    Args:
        file_path: Path to sources.yaml

    Returns:
        SourcesConfig with all sources validated

    Raises:
        ValueError: If any source entry fails validation
    """
    try:
        file_config = load_sources_from_file(file_path)
    except Exception as e:
        raise ValueError(f"Error loading {file_path}: {e}") from e

    global_defaults = file_config.defaults.model_dump(exclude_unset=True)
    all_sources: list[dict[str, Any]] = []

    for raw_source in file_config.sources:
        merged = _apply_defaults(raw_source, {}, global_defaults)
        all_sources.append(merged)

    try:
        config = SourcesConfig(
            version=file_config.version or 1,
            sources=all_sources,
        )
    except Exception as e:
        raise ValueError(f"Source validation failed in {file_path}: {e}") from e

    enabled_count = sum(1 for s in config.sources if s.enabled)
    logger.info(f"Loaded {len(config.sources)} sources from {file_path} ({enabled_count} enabled)")
    return config


def load_sources_from_legacy(
    rss_feeds_file: str = "rss_feeds.txt",
    youtube_playlists_file: str = "youtube_playlists.txt",
) -> SourcesConfig:
    """Load sources from legacy config files (rss_feeds.txt + youtube_playlists.txt).

    This is the fallback when neither sources.d/ nor sources.yaml exist.
    Logs a warning recommending migration.

    Args:
        rss_feeds_file: Path to RSS feeds file
        youtube_playlists_file: Path to YouTube playlists file

    Returns:
        SourcesConfig constructed from legacy files
    """
    logger.warning(
        "No sources.d/ directory or sources.yaml found. "
        "Falling back to legacy config files. "
        "Run 'python -m src.config.migrate_sources --output-dir sources.d' to migrate."
    )

    sources: list[dict[str, Any]] = []

    # Load RSS feeds
    rss_path = Path(rss_feeds_file)
    if rss_path.exists():
        with open(rss_path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    sources.append({"type": "rss", "url": line})
        logger.info(
            f"Loaded {sum(1 for s in sources if s['type'] == 'rss')} RSS feeds from {rss_feeds_file}"
        )

    # Load YouTube playlists
    yt_path = Path(youtube_playlists_file)
    if yt_path.exists():
        yt_count = 0
        with open(yt_path) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "|" in line:
                    playlist_id, description = line.split("|", 1)
                    sources.append(
                        {
                            "type": "youtube_playlist",
                            "id": playlist_id.strip(),
                            "name": description.strip(),
                        }
                    )
                else:
                    sources.append(
                        {
                            "type": "youtube_playlist",
                            "id": line.strip(),
                        }
                    )
                yt_count += 1
        logger.info(f"Loaded {yt_count} YouTube playlists from {youtube_playlists_file}")

    return SourcesConfig(sources=sources)


# --- Database Override Merge ---

# Primary locator field per source type, used to build the natural key
# "<type>:<locator>". Types absent here fall back to "url" then "name".
_LOCATOR_FIELDS: dict[str, str | None] = {
    "blog": "url",
    "rss": "url",
    "substack": "url",
    "podcast": "url",
    "youtube_rss": "url",
    "youtube_playlist": "id",
    "youtube_channel": "channel_id",
    "gmail": "query",
    "scholar": "query",
    "huggingface_papers": "url",
    "arxiv": "search_query",
    "websearch": "prompt",
    "readwise": None,  # singleton; unnamed instances use the stable default locator
    "obsidian_vault": "vault_id",
    "x_bookmarks": None,  # single account; always the fixed X_BOOKMARKS_LOCATOR
}


def source_key(source: dict[str, Any] | SourceBase) -> str:
    """Derive the natural key ``<type>:<locator>`` for a source.

    The locator is the source's primary identifier for its type (``url`` for
    blog/rss/podcast/substack/youtube_rss, ``id`` for youtube_playlist,
    ``channel_id`` for youtube_channel, ``query`` for gmail/scholar, etc.),
    falling back to ``url`` then ``name``. The single-account ``x_bookmarks``
    source always uses the fixed :data:`X_BOOKMARKS_LOCATOR`, so renaming its
    entry never changes its identity. This single helper is the authority
    for source identity, reused by the loader merge, the override service, and
    the API/CLI so database overrides line up with their YAML twins.

    Raises:
        ValueError: If the source has no ``type`` or no derivable locator.
    """
    data = source if isinstance(source, dict) else source.model_dump()
    stype = data.get("type")
    if not stype:
        raise ValueError("source has no 'type' field")

    if stype == "x_bookmarks":
        return f"{stype}:{X_BOOKMARKS_LOCATOR}"

    field = _LOCATOR_FIELDS.get(stype, "url")
    locator = data.get(field) if field else None
    if not locator:
        # Fallbacks: a url if present, otherwise the human name.
        locator = data.get("url") or data.get("name")
    if not locator and stype == "readwise":
        locator = "default"
    if not locator:
        raise ValueError(f"cannot derive source key for type={stype!r}: no locator field")

    return f"{stype}:{locator}"


def configured_source_public_key(
    source: dict[str, Any] | SourceBase,
    *,
    secret: str,
) -> str:
    """Derive a stable public source key without exposing its natural locator."""

    validate_configured_source_key_secret(secret)
    natural_key = source_key(source).encode("utf-8")
    digest = hmac.new(
        secret.encode("utf-8"),
        _CONFIGURED_SOURCE_KEY_DOMAIN + natural_key,
        hashlib.sha256,
    ).hexdigest()
    return f"src_{digest[:20]}"


def validate_configured_source_key_secret(secret: str) -> None:
    """Reject configured-source HMAC secrets below the 256-bit minimum."""

    if len(secret.encode("utf-8")) < 32:
        raise ValueError("configured-source key secret must be at least 32 bytes")


def merge_source_overrides(config: SourcesConfig, overrides: list[dict[str, Any]]) -> SourcesConfig:
    """Pure merge of database overrides onto a YAML-loaded config.

    ``overrides`` is a list of ``{"source_key", "config", "enabled"}`` dicts.
    Database overrides take precedence over YAML sources sharing the same
    natural key; an override with ``enabled=False`` shadows (removes) its YAML
    twin. Each database-origin source is tagged ``origin="db"``.

    Returns the original config unchanged when ``overrides`` is empty or when the
    merged result fails validation (logged at warning).
    """
    if not overrides:
        return config

    # Key the YAML sources; unkeyable ones keep a synthetic key so they survive.
    by_key: dict[str, dict[str, Any]] = {}
    for i, src in enumerate(config.sources):
        dumped = src.model_dump()
        try:
            key = source_key(dumped)
        except ValueError:
            key = f"__yaml_unkeyed_{i}"
        by_key[key] = dumped

    for override in overrides:
        key = override["source_key"]
        merged = dict(override["config"])
        merged["origin"] = "db"
        # Carry the override's enabled flag onto the resolved source. A disabled
        # override keeps the source visible (so it can be re-enabled) while the
        # per-type getters (get_blog_sources, ...) exclude it from ingestion.
        merged["enabled"] = override.get("enabled", True)
        by_key[key] = merged

    try:
        return SourcesConfig(
            version=config.version,
            defaults=config.defaults,
            sources=list(by_key.values()),
        )
    except Exception:
        logger.warning(
            "Merged source-override validation failed; using YAML-only sources", exc_info=True
        )
        return config


def _apply_db_source_overrides(config: SourcesConfig) -> SourcesConfig:
    """Fetch database source overrides and merge them onto ``config``.

    Fails open: if the database is unavailable, the original YAML-only config is
    returned and the error is logged at debug.
    """
    try:
        from src.services.source_override_service import SourceOverrideService
        from src.storage.database import get_db

        with get_db() as db:
            overrides = SourceOverrideService(db).list_for_merge()
    except Exception:
        logger.debug(
            "DB source override lookup unavailable; using YAML-only sources", exc_info=True
        )
        return config

    return merge_source_overrides(config, overrides)


def load_yaml_sources_config(
    sources_dir: str = "sources.d",
    sources_file: str = "sources.yaml",
    rss_feeds_file: str = "rss_feeds.txt",
    youtube_playlists_file: str = "youtube_playlists.txt",
) -> SourcesConfig:
    """Load the YAML/legacy baseline only, without database overrides.

    Resolution order: sources.d/ directory, then sources.yaml, then the legacy
    rss_feeds.txt + youtube_playlists.txt files. Callers that hold their own
    database session merge overrides with :func:`merge_source_overrides`.
    """
    dir_path = Path(sources_dir)
    file_path = Path(sources_file)

    if dir_path.is_dir():
        logger.info(f"Loading sources from directory: {dir_path}")
        config = load_sources_directory(dir_path)
    elif file_path.is_file():
        logger.info(f"Loading sources from file: {file_path}")
        config = load_sources_yaml(file_path)
    else:
        config = load_sources_from_legacy(rss_feeds_file, youtube_playlists_file)

    return config


def load_sources_config(
    sources_dir: str = "sources.d",
    sources_file: str = "sources.yaml",
    rss_feeds_file: str = "rss_feeds.txt",
    youtube_playlists_file: str = "youtube_playlists.txt",
) -> SourcesConfig:
    """Load source configuration with three-tier resolution.

    Resolution order:
    1. sources.d/ directory (if exists) — recommended for production
    2. sources.yaml (if exists) — simpler setups
    3. Legacy files (rss_feeds.txt + youtube_playlists.txt) — backward compat

    Args:
        sources_dir: Path to sources.d/ directory
        sources_file: Path to sources.yaml file
        rss_feeds_file: Path to legacy RSS feeds file
        youtube_playlists_file: Path to legacy YouTube playlists file

    Returns:
        SourcesConfig with validated sources
    """
    active_config = _ACTIVE_SOURCES_CONFIG.get()
    if active_config is not None:
        return active_config

    config = load_yaml_sources_config(
        sources_dir, sources_file, rss_feeds_file, youtube_playlists_file
    )

    # Overlay database overrides on top of the YAML/legacy baseline. Fails open
    # to the YAML-only config when the database is unavailable.
    config = _apply_db_source_overrides(config)
    from src.ingestion.registry import SOURCE_REGISTRY

    SOURCE_REGISTRY.validate_config(config)
    return config
