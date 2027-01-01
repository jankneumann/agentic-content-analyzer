"""Questions for the reader, to compare the models that could find links between articles."""

from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import JSON, Column, DateTime, Float, ForeignKey, Integer, UniqueConstraint

from src.models.base import Base


class LinkKind(StrEnum):
    SAME_NEWS = "same_news"
    BUILDS_ON = "builds_on"  # The newer article on the older one
    CONTRADICTS = "contradicts"


class LinkQuestion(Base):  # type: ignore[valid-type, misc]
    """How are two articles linked?"""

    __tablename__ = "link_questions"
    __table_args__ = (UniqueConstraint("older_id", "newer_id", name="uq_link_questions_pair"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    older_id = Column(Integer, ForeignKey("contents.id", ondelete="CASCADE"), nullable=False)
    newer_id = Column(
        Integer, ForeignKey("contents.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # How the pair was drawn: its similarity, and how many pairs it stands for.
    # Close pairs are drawn more often than they occur, so the report needs both.
    similarity = Column(Float, nullable=False)
    stands_for = Column(Integer, nullable=False)

    # The kinds the reader chose, empty for no link. Nothing if the reader isn't sure.
    links = Column(JSON(none_as_null=True), nullable=True)
    answered_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(UTC))
