"""The reader's theme list as theme analysis and digests use it."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field

from sqlalchemy.orm import Session, aliased

from src.models.topic import ThemeGroup, Topic, TopicAlias, theme_name_key
from src.services.theme_matching import MatchState, listed_themes, themes_of
from src.storage.database import get_db

_FITS = (MatchState.ACCEPTED, MatchState.ATTACHED)


@dataclass(frozen=True)
class ListedTheme:
    slug: str
    name: str
    area: str | None
    definition: str | None


@dataclass(frozen=True)
class ReaderThemes:
    """The approved list, and which of its themes fit some articles. Empty without a list."""

    listed: tuple[ListedTheme, ...] = ()
    by_name: Mapping[str, ListedTheme] = field(default_factory=dict)  # Other names included
    fitting: Mapping[int, tuple[str, ...]] = field(default_factory=dict)  # Article to names
    rejected: Mapping[int, tuple[str, ...]] = field(default_factory=dict)  # By the reader

    def find(self, name: str) -> ListedTheme | None:
        return self.by_name.get(theme_name_key(name))

    def rename(self, names: Iterable[str]) -> list[str]:
        """These names as the list has them, without repeats. Unknown names stay."""
        found = ((self.find(name), name) for name in names)
        return list(dict.fromkeys(theme.name if theme else name for theme, name in found))

    def as_text(self) -> str:
        """The list for a prompt, by area."""
        areas: dict[str, list[str]] = defaultdict(list)
        for theme in self.listed:
            line = f"- {theme.name}: {theme.definition}" if theme.definition else f"- {theme.name}"
            areas[theme.area or "Not grouped yet"].append(line)
        return "\n\n".join("\n".join([f"## {area}", *lines]) for area, lines in areas.items())


def list_with_areas(db: Session) -> dict[int, ListedTheme]:
    """The themes on the approved list in its order, by their ID."""
    topics = {topic.id: topic for topic in listed_themes(db)}
    area = aliased(ThemeGroup)
    rows = (
        db.query(Topic.id, area.name)
        .outerjoin(ThemeGroup, Topic.group_id == ThemeGroup.id)
        .outerjoin(area, ThemeGroup.area_id == area.id)
        .filter(Topic.id.in_(topics))
        .order_by(area.position, area.id, ThemeGroup.position, ThemeGroup.id, Topic.name)
    )
    return {
        topic_id: ListedTheme(
            topics[topic_id].slug, topics[topic_id].name, name, topics[topic_id].definition
        )
        for topic_id, name in rows
    }


def load_reader_themes(content_ids: Collection[int]) -> ReaderThemes:
    """The list as it is now, with what is decided about these articles."""
    with get_db() as db:
        listed = list_with_areas(db)
        if not listed:
            return ReaderThemes()
        aliases = db.query(TopicAlias).filter(TopicAlias.topic_id.in_(listed))
        fitting, rejected = {}, {}
        for content_id, matches in themes_of(db, content_ids).items():
            fitting[content_id] = tuple(m.theme.name for m in matches if m.state in _FITS)
            rejected[content_id] = tuple(
                m.theme.name for m in matches if m.state == MatchState.REJECTED
            )
        return ReaderThemes(
            listed=tuple(listed.values()),
            by_name={alias.name_key: listed[alias.topic_id] for alias in aliases},
            fitting=fitting,
            rejected=rejected,
        )
