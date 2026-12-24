"""DocumentChunk model for search indexing.

Stores chunked document content with structural metadata, embeddings,
and full-text search vectors. Each chunk belongs to a Content record
and is automatically deleted when the parent Content is removed (CASCADE).
"""

from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, relationship, validates

from src.models.base import Base


class ChunkType(StrEnum):
    """Types of document chunks based on content structure."""

    PARAGRAPH = "paragraph"
    TABLE = "table"
    CODE = "code"
    QUOTE = "quote"
    TRANSCRIPT = "transcript"
    SECTION = "section"


_HEADING_MAX_CHARS = 500


class DocumentChunk(Base):  # type: ignore[valid-type, misc]
    """A chunk of document content for search indexing.

    Each chunk represents a meaningful unit of text from a Content record,
    split by the appropriate ChunkingStrategy based on content type.
    Chunks store both dense embeddings (pgvector) for semantic search
    and TSVECTOR for native full-text search.

    The embedding and search_vector columns are managed via raw SQL
    in the migration (pgvector vector type and TSVECTOR with trigger).
    They are NOT declared as SQLAlchemy columns here to avoid import
    dependencies on pgvector Python bindings at model load time.
    Access them via raw SQL queries in the search strategies.

    The embedding column uses unconstrained ``vector`` (no fixed dimensions).
    Actual dimensions are determined by the configured embedding provider.
    The ``embedding_provider`` and ``embedding_model`` columns track which
    provider/model generated each embedding for provenance and mismatch detection.
    """

    __tablename__ = "document_chunks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    content_id = Column(
        Integer,
        ForeignKey("contents.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Chunk content
    chunk_text = Column(Text, nullable=False)
    chunk_index = Column(Integer, nullable=False)  # Order within document (0, 1, 2...)

    # Structural metadata
    section_path = Column(String(_HEADING_MAX_CHARS), nullable=True)  # "# Heading > ## Subheading"
    heading_text = Column(String(_HEADING_MAX_CHARS), nullable=True)  # Nearest heading above chunk
    chunk_type = Column(String(50), nullable=False, default=ChunkType.PARAGRAPH)

    # Location anchors
    page_number = Column(Integer, nullable=True)  # For PDFs
    start_char = Column(Integer, nullable=True)  # Character offset in source
    end_char = Column(Integer, nullable=True)
    timestamp_start = Column(Float, nullable=True)  # For YouTube (seconds)
    timestamp_end = Column(Float, nullable=True)
    deep_link_url = Column(String(2000), nullable=True)  # Direct link to chunk location

    # Tree index columns (nullable — flat chunks have all NULL)
    parent_chunk_id = Column(
        Integer,
        ForeignKey("document_chunks.id", ondelete="CASCADE"),
        nullable=True,
    )
    tree_depth = Column(Integer, nullable=True)  # NULL=flat, 0=root, 1+=children
    is_summary = Column(Boolean, nullable=True, default=False)  # True=LLM summary node

    # Embedding provenance metadata
    embedding_provider = Column(String(50), nullable=True)  # e.g. "openai", "local", "unknown"
    embedding_model = Column(String(100), nullable=True)  # e.g. "text-embedding-3-small"

    # Note: 'embedding' (vector) and 'search_vector' (tsvector) columns exist
    # in the database but are NOT mapped here. They are managed via raw SQL
    # in migrations and search strategy implementations.

    # Timestamps
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(UTC))

    # Relationships
    content: Mapped["Content"] = relationship(  # type: ignore[name-defined]  # noqa: F821
        "Content",
        back_populates="chunks",
        foreign_keys=[content_id],
    )

    # Tree relationships (self-referential)
    parent: Mapped["DocumentChunk | None"] = relationship(
        "DocumentChunk",
        remote_side="DocumentChunk.id",
        foreign_keys=[parent_chunk_id],
        back_populates="children",
    )
    children: Mapped[list["DocumentChunk"]] = relationship(
        "DocumentChunk",
        foreign_keys=[parent_chunk_id],
        back_populates="parent",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_document_chunks_content_id", "content_id"),
        Index("ix_document_chunks_chunk_type", "chunk_type"),
        Index("ix_document_chunks_parent_chunk_id", "parent_chunk_id"),
        Index("ix_document_chunks_content_tree", "content_id", "tree_depth"),
    )

    @validates("section_path", "heading_text")
    def _fit_heading(self, _key: str, value: str | None) -> str | None:
        """Shorten headings to the column; newsletters style whole paragraphs as one."""
        return value[:_HEADING_MAX_CHARS] if value else value

    def __repr__(self) -> str:
        return (
            f"<DocumentChunk(id={self.id}, content_id={self.content_id}, "
            f"index={self.chunk_index}, type='{self.chunk_type}')>"
        )
