"""The managed theme list: names, groups and areas of knowledge base topics.

Every change of a topic's name goes through here, so a name always leads to
exactly one topic. Methods flush but don't commit; the caller decides.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import cast, func, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from src.models.theme import ThemeCategory
from src.models.theme_label import ThemeQuestion
from src.models.theme_match import ThemeJudgment
from src.models.topic import (
    HIDDEN_TOPIC_STATUSES,
    ThemeGroup,
    Topic,
    TopicAlias,
    TopicNote,
    TopicStatus,
    theme_name_key,
)

_UNSET: Any = object()


class ThemeListError(ValueError):
    """The requested change isn't possible."""


class ThemeNotFoundError(ThemeListError):
    """The theme or group doesn't exist."""


class ThemeConflictError(ThemeListError):
    """The change contradicts something already on the list."""


def resolve_topic(db: Session, slug: str) -> Topic | None:
    """Find a topic by address; the address of a merged topic leads to the remaining one."""
    topic = db.query(Topic).filter_by(slug=slug).first()
    seen: set[int] = set()
    while topic is not None and topic.status == TopicStatus.MERGED and topic.merged_into_id:
        if topic.id in seen:
            break
        seen.add(topic.id)
        topic = db.get(Topic, topic.merged_into_id)
    return topic


def unique_slug(db: Session, name: str) -> str:
    from src.services.knowledge_base import slugify  # imports this module

    base = slugify(name)
    candidate = base
    suffix = 2
    while db.query(Topic.id).filter_by(slug=candidate).first() is not None:
        candidate = f"{base}-{suffix}"
        suffix += 1
    return candidate


class ThemeListService:
    """Read and change the theme list."""

    def __init__(self, db: Session) -> None:
        self.db = db

    # -- Reading ---------------------------------------------------------- #

    def read(self) -> dict[str, Any]:
        """The whole list: areas with groups with themes, and themes without a group."""
        self.db.flush()
        topics = (
            self.db.query(Topic)
            .filter(
                or_(
                    Topic.status == TopicStatus.PROPOSED,
                    Topic.status.notin_(HIDDEN_TOPIC_STATUSES),
                )
            )
            .order_by(func.lower(Topic.name), Topic.id)
            .all()
        )
        names: dict[int, list[str]] = {}
        for alias in self.db.query(TopicAlias).order_by(TopicAlias.id):
            names.setdefault(alias.topic_id, []).append(alias.name)
        by_group: dict[int | None, list[dict[str, Any]]] = {}
        for topic in topics:
            by_group.setdefault(topic.group_id, []).append(
                self.theme_dict(topic, names.get(topic.id, []))
            )

        groups = self.db.query(ThemeGroup).order_by(ThemeGroup.position, ThemeGroup.id).all()
        return {
            "areas": [
                {
                    "id": area.id,
                    "name": area.name,
                    "groups": [
                        {"id": g.id, "name": g.name, "themes": by_group.get(g.id, [])}
                        for g in groups
                        if g.area_id == area.id
                    ],
                }
                for area in groups
                if area.area_id is None
            ],
            "ungrouped": by_group.get(None, []),
            "proposed_count": sum(t.status == TopicStatus.PROPOSED for t in topics),
        }

    def theme_dict(self, topic: Topic, names: Iterable[str] | None = None) -> dict[str, Any]:
        if names is None:
            names = self.db.scalars(
                select(TopicAlias.name)
                .where(TopicAlias.topic_id == topic.id)
                .order_by(TopicAlias.id)
            )
        own = theme_name_key(topic.name)
        return {
            "slug": topic.slug,
            "name": topic.name,
            "definition": topic.definition,
            "status": TopicStatus(topic.status).value,
            "group_id": topic.group_id,
            "other_names": [n for n in names if theme_name_key(n) != own],
            "mention_count": topic.mention_count or 0,
        }

    def owner_of(self, name: str) -> Topic | None:
        """The topic a name leads to."""
        return (
            self.db.query(Topic)
            .join(TopicAlias, TopicAlias.topic_id == Topic.id)
            .filter(TopicAlias.name_key == theme_name_key(name))
            .first()
        )

    def get_theme(self, slug: str) -> Topic:
        topic = resolve_topic(self.db, slug)
        if topic is None or topic.status in (TopicStatus.ARCHIVED, TopicStatus.MERGED):
            raise ThemeNotFoundError(f"Theme not found: {slug}")
        return topic

    # -- Names ------------------------------------------------------------ #

    def claim_name(self, topic: Topic, name: str) -> None:
        """Make a name lead to this topic. Refused when it leads to another one."""
        key = theme_name_key(name)
        if not key:
            raise ThemeListError(f"'{name}' has no letters or digits")
        owner = self.owner_of(name)
        if owner is not None:
            if owner.id != topic.id:
                raise ThemeConflictError(
                    f"'{name}' already belongs to the theme '{owner.name}'. "
                    "Merge the two themes if they mean the same."
                )
            return
        try:
            with self.db.begin_nested():
                self.db.add(TopicAlias(name_key=key, name=name.strip(), topic_id=topic.id))
        except IntegrityError as exc:
            raise ThemeConflictError(f"'{name}' was just given to another theme") from exc

    def claim_name_if_free(self, topic: Topic, name: str) -> bool:
        try:
            self.claim_name(topic, name)
        except ThemeListError:
            return False
        return True

    def rename(self, topic: Topic, name: str) -> None:
        """Rename a topic. The old name still leads to it; the address stays the same."""
        name = name.strip()
        self.claim_name(topic, name)
        self.claim_name_if_free(topic, topic.name)
        topic.name = name
        self.db.flush()

    def _set_other_names(self, topic: Topic, names: list[str]) -> None:
        own = theme_name_key(topic.name)
        keep = {theme_name_key(n) for n in names} | {own}
        for alias in self.db.query(TopicAlias).filter_by(topic_id=topic.id).all():
            if alias.name_key not in keep:
                self.db.delete(alias)
        self.db.flush()
        for name in names:
            self.claim_name(topic, name)

    def _free_names(self, topic: Topic) -> None:
        self.db.query(TopicAlias).filter_by(topic_id=topic.id).delete()
        self.db.flush()

    # -- Themes ----------------------------------------------------------- #

    def create_theme(
        self,
        name: str,
        *,
        definition: str | None = None,
        group_id: int | None = None,
        other_names: Iterable[str] = (),
        status: TopicStatus = TopicStatus.ACTIVE,
        category: str = ThemeCategory.OTHER.value,
        summary: str | None = None,
        trend: str | None = None,
        on_theme_list: bool = True,
        skip_taken_names: bool = False,
    ) -> Topic:
        name = name.strip()
        if group_id is not None:
            self._require_group(group_id)
        topic = Topic(
            slug=unique_slug(self.db, name),
            name=name,
            definition=definition,
            group_id=group_id,
            on_theme_list=on_theme_list,
            status=status,
            category=category,
            summary=summary,
            trend=trend,
        )
        self.db.add(topic)
        self.db.flush()
        claim = self.claim_name_if_free if skip_taken_names else self.claim_name
        for own_name in (name, *other_names):
            claim(topic, own_name)
        return topic

    def update_theme(
        self,
        topic: Topic,
        *,
        name: str | None = None,
        definition: Any = _UNSET,
        group_id: Any = _UNSET,
        other_names: list[str] | None = None,
    ) -> Topic:
        topic.on_theme_list = True
        if group_id is not _UNSET:
            if group_id is not None:
                self._require_group(group_id)
            topic.group_id = group_id
        if definition is not _UNSET:
            topic.definition = definition
        if other_names is not None:
            self._set_other_names(topic, other_names)
        if name is not None:
            self.rename(topic, name)
        self.db.flush()
        return topic

    def merge(self, source: Topic, target: Topic) -> Topic:
        """Move everything of one theme to another. The old address leads to the new one."""
        if source.id == target.id:
            raise ThemeListError("A theme can't be merged into itself")
        # Two merges into one theme at the same time would each add to the old evidence.
        self.db.flush()
        self.db.query(Topic).filter(Topic.id.in_([source.id, target.id])).order_by(
            Topic.id
        ).populate_existing().with_for_update().all()
        for theme in (source, target):
            if theme.status in (TopicStatus.ARCHIVED, TopicStatus.MERGED):
                raise ThemeConflictError(f"'{theme.name}' was just taken off the list")
        if target.status == TopicStatus.PROPOSED and source.status != TopicStatus.PROPOSED:
            raise ThemeConflictError(
                f"'{target.name}' is only proposed. Merge it into '{source.name}' instead."
            )
        # A topic from before the list may not own its name yet.
        self.claim_name_if_free(source, source.name)
        self.db.execute(
            update(TopicAlias).where(TopicAlias.topic_id == source.id).values(topic_id=target.id)
        )
        self.db.execute(
            update(TopicNote).where(TopicNote.topic_id == source.id).values(topic_id=target.id)
        )
        self.db.execute(
            update(ThemeQuestion)
            .where(ThemeQuestion.answer_topic_id == source.id)
            .values(answer_topic_id=target.id)
        )
        self._merge_judgments(source, target)
        self.db.execute(
            update(Topic).where(Topic.merged_into_id == source.id).values(merged_into_id=target.id)
        )
        self.db.execute(
            update(Topic)
            .where(Topic.parent_topic_id == source.id, Topic.id != target.id)
            .values(parent_topic_id=target.id)
        )
        if target.parent_topic_id == source.id:
            target.parent_topic_id = None
        for column in ("source_content_ids", "source_summary_ids", "source_theme_ids"):
            merged = set(getattr(target, column) or []) | set(getattr(source, column) or [])
            setattr(target, column, sorted(merged))
        for other in self.db.query(Topic).filter(
            cast(Topic.related_topic_ids, JSONB).contains([source.id]), Topic.id != target.id
        ):
            other.related_topic_ids = sorted(
                (set(other.related_topic_ids) | {target.id}) - {source.id, other.id}
            )
        related = set(target.related_topic_ids or []) | set(source.related_topic_ids or [])
        target.related_topic_ids = sorted(related - {source.id, target.id})
        target.mention_count = (target.mention_count or 0) + (source.mention_count or 0)
        target.definition = target.definition or source.definition
        if target.article_md is None and source.article_md is not None:
            for column in ("article_md", "article_version", "summary", "last_compiled_at"):
                setattr(target, column, getattr(source, column))
        target.group_id = target.group_id or source.group_id
        target.on_theme_list = target.on_theme_list or source.on_theme_list
        source.status = TopicStatus.MERGED
        source.merged_into_id = target.id
        source.group_id = None
        source.on_theme_list = False
        self.db.flush()
        self.db.expire(source, ["notes"])
        self.db.expire(target, ["notes"])
        return target

    def retire(self, topic: Topic) -> None:
        """Take a theme off the list and free its names."""
        self._free_names(topic)
        topic.status = TopicStatus.ARCHIVED
        topic.group_id = None
        self.db.flush()

    def restore(self, topic: Topic, status: TopicStatus) -> None:
        """Bring back an archived topic, if its name is still free."""
        self.claim_name(topic, topic.name)
        topic.status = status
        topic.merged_into_id = None
        self.db.flush()

    # -- Areas and groups ------------------------------------------------- #

    def _get_group(self, group_id: int) -> ThemeGroup:
        group = self.db.get(ThemeGroup, group_id)
        if group is None:
            raise ThemeNotFoundError(f"Group not found: {group_id}")
        return group

    def _require_group(self, group_id: int) -> ThemeGroup:
        group = self._get_group(group_id)
        if group.area_id is None:
            raise ThemeListError(f"'{group.name}' is an area. Choose one of its groups.")
        return group

    def _require_area(self, area_id: int) -> ThemeGroup:
        area = self._get_group(area_id)
        if area.area_id is not None:
            raise ThemeListError(f"'{area.name}' is a group, not an area")
        return area

    def _check_group_name(self, name: str, area_id: int | None, own_id: int | None) -> None:
        if not theme_name_key(name):
            raise ThemeListError(f"'{name}' has no letters or digits")
        for other in self.db.query(ThemeGroup).filter(
            ThemeGroup.area_id.is_(None) if area_id is None else ThemeGroup.area_id == area_id
        ):
            if other.id != own_id and theme_name_key(other.name) == theme_name_key(name):
                raise ThemeConflictError(f"'{other.name}' already exists here")

    def create_group(self, name: str, area_id: int | None = None) -> ThemeGroup:
        """Create a group in an area, or an area when no area is given."""
        if area_id is not None:
            self._require_area(area_id)
        self._check_group_name(name, area_id, None)
        last = self.db.query(func.max(ThemeGroup.position)).filter(
            ThemeGroup.area_id.is_(None) if area_id is None else ThemeGroup.area_id == area_id
        )
        group = ThemeGroup(name=name.strip(), area_id=area_id, position=(last.scalar() or 0) + 1)
        self.db.add(group)
        self.db.flush()
        return group

    def update_group(
        self, group_id: int, *, name: str | None = None, area_id: int | None = None
    ) -> ThemeGroup:
        """Rename an area or group, or move a group to another area."""
        group = self._get_group(group_id)
        if area_id is not None:
            if group.area_id is None:
                raise ThemeListError("An area can't be moved into another area")
            self._require_area(area_id)
        new_area = group.area_id if area_id is None else area_id
        self._check_group_name(name or group.name, new_area, group.id)
        group.area_id = new_area
        if name:
            group.name = name.strip()
        self.db.flush()
        return group

    def delete_group(self, group_id: int) -> None:
        """Delete an area or group that is empty."""
        group = self._get_group(group_id)
        if self.db.query(ThemeGroup.id).filter_by(area_id=group.id).first():
            raise ThemeConflictError(f"'{group.name}' still has groups. Move them first.")
        if self.db.query(Topic.id).filter_by(group_id=group.id).first():
            raise ThemeConflictError(f"'{group.name}' still has themes. Move them first.")
        self.db.delete(group)
        self.db.flush()

    # -- Starting list ---------------------------------------------------- #

    def approve(self) -> int:
        """Put all proposed themes on the list.

        A topic that already exists under the same name, or had it before,
        stays and takes over the place, definition and other names.
        """
        proposed = self.db.query(Topic).filter_by(status=TopicStatus.PROPOSED).all()
        existing = {
            theme_name_key(t.name): t
            for t in self.db.query(Topic).filter(
                Topic.status.notin_(HIDDEN_TOPIC_STATUSES), Topic.on_theme_list.is_(False)
            )
        }
        for theme in proposed:
            same = self.owner_of(theme.name)
            if same is None or same.status in HIDDEN_TOPIC_STATUSES:
                same = existing.get(theme_name_key(theme.name))
            if same is not None:
                self.merge(theme, same)
            else:
                theme.status = TopicStatus.ACTIVE
        self.db.flush()
        return len(proposed)

    def _merge_judgments(self, source: Topic, target: Topic) -> None:
        """Where both themes were judged for an article, the higher probability stays.

        A decision of the reader stays too, "accepted" before "rejected".
        """
        moved = aliased(ThemeJudgment)
        self.db.execute(
            update(ThemeJudgment)
            .where(
                ThemeJudgment.topic_id == target.id,
                moved.topic_id == source.id,
                moved.content_id == ThemeJudgment.content_id,
            )
            .values(
                probability=func.greatest(ThemeJudgment.probability, moved.probability),
                # The first in the alphabet; PostgreSQL ignores empty values here
                decision=func.least(ThemeJudgment.decision, moved.decision),
            )
            .execution_options(synchronize_session=False)
        )
        judged = select(ThemeJudgment.content_id).where(ThemeJudgment.topic_id == target.id)
        mine = self.db.query(ThemeJudgment).filter(ThemeJudgment.topic_id == source.id)
        mine.filter(ThemeJudgment.content_id.in_(judged)).delete(synchronize_session=False)
        mine.update({"topic_id": target.id}, synchronize_session=False)

    def has_approved_themes(self) -> bool:
        return (
            self.db.query(Topic.id)
            .filter(Topic.on_theme_list.is_(True), Topic.status.notin_(HIDDEN_TOPIC_STATUSES))
            .first()
            is not None
        )

    def status_for_new_theme(self) -> TopicStatus:
        """A theme added while a list waits for approval waits with it."""
        if self.is_empty() or self.has_approved_themes():
            return TopicStatus.ACTIVE
        return TopicStatus.PROPOSED

    def is_empty(self) -> bool:
        return (
            self.db.query(ThemeGroup.id).first() is None
            and self.db.query(Topic.id).filter_by(status=TopicStatus.PROPOSED).first() is None
        )

    def discard_proposal(self) -> None:
        """Delete a list of which nothing was approved."""
        if self.has_approved_themes():
            raise ThemeConflictError("The theme list is already approved and stays as it is")
        proposed = select(Topic.id).where(Topic.status == TopicStatus.PROPOSED)
        merged = select(Topic.id).where(
            Topic.status == TopicStatus.MERGED, Topic.merged_into_id.in_(proposed)
        )
        ids = list(self.db.scalars(merged)) + list(self.db.scalars(proposed))
        for topic in self.db.query(Topic).filter(Topic.id.in_(ids)).all():
            self.db.delete(topic)
        self.db.flush()
        self.db.query(ThemeGroup).filter(ThemeGroup.area_id.isnot(None)).delete()
        self.db.query(ThemeGroup).delete()
        self.db.flush()
