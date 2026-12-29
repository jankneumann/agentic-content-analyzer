"""Whether articles belong to the reader's themes, and what to do with a publication."""

from enum import StrEnum

from sqlalchemy import Boolean, CheckConstraint, Column, Float, ForeignKey, Integer, String

from src.models.base import Base


class PublicationRule(StrEnum):
    KEEP = "keep"  # Everything, whatever the language or subject
    CHECK = "check"  # Only articles that may belong to a theme
    REJECT = "reject"


class RejectReason(StrEnum):
    UNRELATED = "unrelated"
    MARKETING = "marketing"
    LANGUAGE = "language"
    QUALITY = "quality"


_RULES = ", ".join(f"'{r.value}'" for r in PublicationRule)
_REASONS = ", ".join(f"'{r.value}'" for r in RejectReason)


class ContentRelevance(Base):  # type: ignore[valid-type, misc]
    """The language of an article, and how likely it belongs to the theme list."""

    __tablename__ = "content_relevance"
    __table_args__ = (
        CheckConstraint(
            "(relevance IS NULL) = (model IS NULL)", name="ck_content_relevance_model_answer"
        ),
    )

    content_id = Column(
        Integer,
        ForeignKey("contents.id", ondelete="CASCADE"),
        primary_key=True,
        autoincrement=False,
    )
    english = Column(Boolean, nullable=False)
    # Highest probability among the areas of the theme list, that area, and who said so
    relevance = Column(Float, nullable=True)
    area = Column(String(200), nullable=True)
    model = Column(String(100), nullable=True)


class PublicationRelevance(Base):  # type: ignore[valid-type, misc]
    """What the reader decided about a publication."""

    __tablename__ = "publication_relevance"
    __table_args__ = (
        CheckConstraint(f"rule IN ({_RULES})", name="ck_publication_relevance_rule"),
        CheckConstraint(f"reason IN ({_REASONS})", name="ck_publication_relevance_reason"),
        CheckConstraint(
            "(reason IS NOT NULL) = (rule = 'reject')",
            name="ck_publication_relevance_reason_for_reject",
        ),
    )

    publication = Column(String(500), primary_key=True)
    rule = Column(String(10), nullable=False)
    reason = Column(String(20), nullable=True)
