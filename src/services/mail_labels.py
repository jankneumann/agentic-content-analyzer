"""What the Gmail label of an email says about it.

The reader sorts newsletters with labels. An import notes the label it fetched, and
the settings of that Gmail source say what follows from it. A label is a hint: the
text decides which themes an article is about.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session, defer

from src.config.sources import GmailSource, load_sources_config
from src.models.article_type import ArticleType
from src.models.content import Content, ContentSource
from src.models.topic import theme_name_key
from src.services.source_override_service import SourceOverrideService
from src.services.theme_list import ThemeNotFoundError

LABEL_DAYS = 30  # How far back stored emails follow a label
_KEY = "mail_labels"  # In ``Content.metadata_json``


def labels_of(metadata: Any) -> list[str]:
    labels = metadata.get(_KEY) if isinstance(metadata, dict) else None
    return [label for label in labels if isinstance(label, str)] if labels else []


def with_labels(metadata: dict[str, Any] | None, labels: Iterable[str]) -> dict[str, Any]:
    """The metadata with these labels added to those it has."""
    return {**(metadata or {}), _KEY: list(dict.fromkeys([*labels_of(metadata), *labels]))}


def note_label(db: Session, label: str, message_ids: list[str]) -> int:
    """Add a label to stored emails, and to the articles they are copies of."""
    emails = db.query(Content.id, Content.canonical_id).filter(
        Content.source_type == ContentSource.GMAIL,
        Content.metadata_json["gmail_message_id"].astext.in_(message_ids),
    )
    ids = {content_id for row in emails for content_id in row if content_id is not None}
    contents = (
        db.query(Content)
        .filter(Content.id.in_(ids))
        .options(defer(Content.markdown_content), defer(Content.raw_content))
        .order_by(Content.id)
        .populate_existing()
        .with_for_update()
    )
    added = 0
    for content in contents:
        if label not in labels_of(content.metadata_json):
            content.metadata_json = with_labels(content.metadata_json, [label])
            added += 1
    db.flush()
    return added


@dataclass(frozen=True)
class MailLabels:
    """The settings of all labels, those no longer imported included."""

    sources: dict[str, GmailSource]

    @classmethod
    def load(cls) -> MailLabels:
        sources = load_sources_config().sources
        return cls({s.label: s for s in sources if isinstance(s, GmailSource) and s.label})

    def names(self, metadata: Any) -> list[str]:
        return [source.name or label for label, source in self._known(metadata)]

    def article_type(self, metadata: Any) -> ArticleType | None:
        for _, source in self._known(metadata):
            if source.article_type:
                return ArticleType(source.article_type)
        return None

    def only_fitting(self, metadata: Any) -> bool:
        """Whether the article has to belong to an area. Any label without that rule wins."""
        known = self._known(metadata)
        return bool(known) and all(source.only_fitting for _, source in known)

    def areas(self, metadata: Any) -> frozenset[str]:
        """Name keys of the areas whose themes are always considered."""
        return frozenset(
            theme_name_key(area) for _, source in self._known(metadata) for area in source.areas
        )

    def _known(self, metadata: Any) -> list[tuple[str, GmailSource]]:
        return [(x, self.sources[x]) for x in labels_of(metadata) if x in self.sources]


def change_label(
    db: Session, label: str, *, enabled: bool, areas: list[str], only_fitting: bool
) -> None:
    """Store the reader's settings as an override of the Gmail source. Flushes only."""
    source = MailLabels.load().sources.get(label)
    if source is None:
        raise ThemeNotFoundError("There is no such mail label")
    config = source.model_dump() | {
        "enabled": enabled,
        "areas": list(dict.fromkeys(areas)),
        "only_fitting": only_fitting,
    }
    SourceOverrideService(db).upsert(config, enabled=enabled, commit=False)
