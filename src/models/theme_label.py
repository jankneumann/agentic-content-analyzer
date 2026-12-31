"""Questions for the reader, to compare the models that match themes."""

from datetime import UTC, datetime

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)

from src.models.base import Base


class ThemeQuestion(Base):  # type: ignore[valid-type, misc]
    """Does a theme (``topic_id``) fit the article, or which theme does a ``name`` mean?

    A theme is asked about for one of three reasons, told apart by two columns:

    ============================  ============  ==============
    Reason                        similarity    stands_for
    ============================  ============  ==============
    Drawn for the reader          set           set
    Also suggested by the search  set           empty
    Added by the reader           empty         empty
    ============================  ============  ==============
    """

    __tablename__ = "theme_questions"
    __table_args__ = (
        CheckConstraint("(topic_id IS NULL) <> (name IS NULL)", name="ck_theme_questions_kind"),
        UniqueConstraint("content_id", "topic_id", name="uq_theme_questions_pair"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    content_id = Column(
        Integer, ForeignKey("contents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    topic_id = Column(Integer, ForeignKey("topics.id", ondelete="CASCADE"), nullable=True)
    name = Column(String(500), nullable=True)

    # How the pair was drawn: its similarity, and how many candidates it stands for.
    # Likely themes are drawn more often than they occur, so the report needs both.
    similarity = Column(Float, nullable=True)
    stands_for = Column(Integer, nullable=True)

    answer = Column(String(10), nullable=True)  # yes, no, theme, none or unsure
    answer_topic_id = Column(Integer, ForeignKey("topics.id", ondelete="CASCADE"), nullable=True)
    answered_at = Column(DateTime, nullable=True)
    # Importance of a fitting theme for the article, 0 first; empty until the reader orders them
    position = Column(Integer, nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(UTC))
