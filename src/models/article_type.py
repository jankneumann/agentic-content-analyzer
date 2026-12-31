"""Whether an article has one subject or collects separate items."""

from enum import StrEnum

from sqlalchemy import CheckConstraint, Column, Float, ForeignKey, Integer, String

from src.models.base import Base


class ArticleType(StrEnum):
    SINGLE = "single"  # One article
    AGGREGATOR = "aggregator"  # Separate items that point to sources elsewhere
    MIXED = "mixed"  # An article of its own and such items


COLLECTIONS = (ArticleType.AGGREGATOR, ArticleType.MIXED)  # What holds items from elsewhere

_TYPES = ", ".join(f"'{t.value}'" for t in ArticleType)


class ContentType(Base):  # type: ignore[valid-type, misc]
    """What a model and the reader said about one article.

    Both are kept, so that the model's errors can be counted. Which type counts is
    worked out in ``src/services/article_types.py``.
    """

    __tablename__ = "content_types"
    __table_args__ = (
        CheckConstraint(f"reader_type IN ({_TYPES})", name="ck_content_types_reader_type"),
        CheckConstraint(
            "(collects IS NULL) = (own_article IS NULL) AND (collects IS NULL) = (model IS NULL)",
            name="ck_content_types_model_answer",
        ),
    )

    content_id = Column(
        Integer,
        ForeignKey("contents.id", ondelete="CASCADE"),
        primary_key=True,
        autoincrement=False,
    )
    # Probabilities of "yes", and the model that gave them
    collects = Column(Float, nullable=True)
    own_article = Column(Float, nullable=True)
    model = Column(String(100), nullable=True)
    reader_type = Column(String(10), nullable=True)


class PublicationType(Base):  # type: ignore[valid-type, misc]
    """The type the reader set for all issues of a publication."""

    __tablename__ = "publication_types"
    __table_args__ = (CheckConstraint(f"type IN ({_TYPES})", name="ck_publication_types_type"),)

    publication = Column(String(500), primary_key=True)
    type = Column(String(10), nullable=False)
