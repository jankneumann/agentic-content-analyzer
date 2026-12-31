"""News from roundups that has an article of its own."""

from sqlalchemy import JSON, Column, Date, ForeignKey, Integer, Text

from src.models.base import Base


class NewsOriginal(Base):  # type: ignore[valid-type, misc]
    """The original article of news, and the roundups that mention it."""

    __tablename__ = "news_originals"

    id = Column(Integer, primary_key=True)
    address = Column(Text, nullable=False, unique=True)
    # None until it is fetched, and for good if that fails
    content_id = Column(
        Integer, ForeignKey("contents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # The day of news it was fetched for; None if the article was already stored
    chosen_on = Column(Date, nullable=True, index=True)
    # [{"content_id": the roundup, "title": its item}]
    mentions = Column(JSON, nullable=False, default=list)
