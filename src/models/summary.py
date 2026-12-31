"""Summary data models."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from src.models.base import Base
from src.utils.numbered_links import address_of


class SummaryStructure(StrEnum):
    """How an article is built, which decides what its summary has to keep."""

    ARTICLE = "article"  # One argument or report
    POINTS = "points"  # One subject, several points that each stand for themselves
    IDEAS = "ideas"  # Separate ideas or predictions, often by several people
    NEWS = "news"  # Separate items that were reported elsewhere


class SummaryPoint(BaseModel):
    """One point, idea or news item of an article."""

    title: str = Field(min_length=1)
    detail: str = ""
    who: str | None = None  # Whose idea it is
    themes: list[str] = Field(default_factory=list)
    url: str | None = None  # The source of a news item, taken from the article


class Summary(Base):
    """Content summary database model.

    Summaries are linked to Content records via content_id.
    """

    __tablename__ = "summaries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # Content FK - links summary to source content
    content_id = Column(
        Integer, ForeignKey("contents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    operation_id = Column(BigInteger, nullable=True)
    operation_claim_generation = Column(BigInteger, nullable=True)

    # Summary content
    executive_summary = Column(Text, nullable=False)
    structure = Column(String(10), nullable=True)  # SummaryStructure; empty in old summaries
    points = Column(JSON, nullable=True)  # List[SummaryPoint], in the order of the article
    key_themes = Column(JSON, nullable=False)  # List[str]
    strategic_insights = Column(JSON, nullable=False)  # List[str]
    technical_details = Column(JSON, nullable=False)  # List[str]
    actionable_items = Column(JSON, nullable=False)  # List[str]
    notable_quotes = Column(JSON, nullable=False)  # List[str]
    relevant_links = Column(
        JSON, nullable=False, default=list
    )  # List[Dict[str, str]] - {"title": "...", "url": "..."}

    # Relevance scoring
    relevance_scores = Column(JSON, nullable=False)  # Dict[str, float]

    # Unified content model fields (Phase 4)
    markdown_content = Column(Text, nullable=True)  # Full markdown representation
    theme_tags = Column(JSON, nullable=True)  # List[str] - Extracted theme tags

    # Sharing
    is_public = Column(Boolean, nullable=False, default=False, server_default="false")
    share_token = Column(String(36), nullable=True, unique=True, index=True)

    # Metadata
    agent_framework = Column(String(100), nullable=False)  # claude, openai, google, microsoft
    model_used = Column(
        String(100), nullable=False, index=True
    )  # General model ID (e.g., "claude-sonnet-4-5")
    model_version = Column(String(20), nullable=True)  # Version (e.g., "20250929")
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(UTC), index=True)
    token_usage = Column(Integer, nullable=True)
    processing_time_seconds = Column(Float, nullable=True)

    # Relationships
    content = relationship("Content", back_populates="summaries")

    __table_args__ = (
        CheckConstraint(
            """
            (operation_id IS NULL AND operation_claim_generation IS NULL)
            OR (operation_id IS NOT NULL AND operation_id > 0
                AND operation_claim_generation IS NOT NULL
                AND operation_claim_generation > 0)
            """,
            name="ck_summaries_operation_owner_complete",
        ),
        CheckConstraint(
            "structure IN ('article', 'points', 'ideas', 'news')", name="ck_summaries_structure"
        ),
    )


# Backwards compatibility alias (deprecated)
NewsletterSummary = Summary


class SummaryData(BaseModel):
    """Pydantic model for summary data transfer."""

    content_id: int | None = None  # FK to contents table
    executive_summary: str
    structure: SummaryStructure | None = None
    points: list[SummaryPoint] = Field(default_factory=list)
    key_themes: list[str] = Field(default_factory=list)
    strategic_insights: list[str] = Field(default_factory=list)
    technical_details: list[str] = Field(default_factory=list)
    actionable_items: list[str] = Field(default_factory=list)
    notable_quotes: list[str] = Field(default_factory=list)
    relevant_links: list[dict[str, str]] = Field(
        default_factory=list
    )  # [{"title": "...", "url": "..."}]
    relevance_scores: dict[str, float] = Field(default_factory=dict)

    # Unified content model fields
    markdown_content: str | None = None
    theme_tags: list[str] | None = None

    agent_framework: str
    model_used: str  # General model ID (e.g., "claude-sonnet-4-5")
    model_version: str | None = None  # Version (e.g., "20250929")
    token_usage: int | None = None
    processing_time_seconds: float | None = None


def read_structure(value: Any) -> SummaryStructure | None:
    """The structure a model named, or None if it isn't one."""
    return SummaryStructure(value) if value in list(SummaryStructure) else None


def read_points(value: Any, addresses: list[str]) -> list[SummaryPoint]:
    """The usable points of a model's reply. One bad entry doesn't cost the others.

    A model names a link by its number; ``addresses`` holds the links it was shown.
    """
    points = []
    for entry in value if isinstance(value, list) else []:
        if isinstance(entry, str):
            entry = {"title": entry}
        if isinstance(entry, dict):
            entry = {name: part for name, part in entry.items() if part is not None}
            entry["url"] = address_of(entry.get("link"), addresses)
        try:
            points.append(SummaryPoint.model_validate(entry))
        except ValidationError:
            continue
    return points
