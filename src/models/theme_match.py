"""How well themes on the list fit an article, as judged by a model."""

from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, Column, DateTime, Float, ForeignKey, Integer, String

from src.models.base import Base


class ThemeMatchRun(Base):  # type: ignore[valid-type, misc]
    """An article that was matched. Without a row, it still has to be."""

    __tablename__ = "theme_match_runs"

    content_id = Column(
        Integer,
        ForeignKey("contents.id", ondelete="CASCADE"),
        primary_key=True,
        autoincrement=False,
    )
    # What the model read. A newer summary is matched again.
    summary_id = Column(Integer, ForeignKey("summaries.id", ondelete="SET NULL"), nullable=True)
    model = Column(String(100), nullable=False)
    matched_at = Column(DateTime, nullable=False, default=lambda: datetime.now(UTC))


class ThemeJudgment(Base):  # type: ignore[valid-type, misc]
    """One theme the model or the reader judged for an article.

    Whether it counts is worked out in ``src/services/theme_matching.py``, so that new
    thresholds apply without asking a model again.
    """

    __tablename__ = "theme_judgments"
    __table_args__ = (
        CheckConstraint("decision IN ('accepted', 'rejected')", name="ck_theme_judgments_decision"),
    )

    content_id = Column(
        Integer,
        ForeignKey("theme_match_runs.content_id", ondelete="CASCADE"),
        primary_key=True,
        autoincrement=False,
    )
    topic_id = Column(
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        primary_key=True,
        autoincrement=False,
        index=True,
    )
    # None if the model refused the question or was never asked
    probability = Column(Float, nullable=True)
    decision = Column(String(10), nullable=True)  # The reader's: accepted or rejected
