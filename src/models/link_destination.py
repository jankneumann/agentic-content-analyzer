"""Where the tracking links of newsletters lead."""

from sqlalchemy import Column, DateTime, Integer, String, Text

from src.models.base import Base


class LinkDestination(Base):  # type: ignore[valid-type, misc]
    """One opened link, so that it isn't opened again.

    Only a hash of the link is kept: it can be very long and identifies the subscriber.
    """

    __tablename__ = "link_destinations"

    address_hash = Column(String(64), primary_key=True)
    destination = Column(Text, nullable=True)  # None if the last attempt failed
    attempts = Column(Integer, nullable=False)
    looked_up_at = Column(DateTime(timezone=True), nullable=False, index=True)
