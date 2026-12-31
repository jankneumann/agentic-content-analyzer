"""Find the themes on the list that might fit an article.

This only has to include the right themes. Judging them is the model's job.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

import numpy as np
from sqlalchemy.orm import Session, aliased

from src.models.summary import Summary
from src.models.topic import ThemeGroup, Topic, TopicAlias, TopicStatus, theme_name_key

NEAREST = 5  # For each free-text theme, and for the executive summary
MAX_CANDIDATES = 20

_OFF_THE_LIST = (TopicStatus.ARCHIVED, TopicStatus.MERGED)


@dataclass(frozen=True)
class Candidate:
    topic_id: int
    similarity: float


@dataclass(frozen=True)
class Found:
    candidates: list[Candidate]  # For the article
    by_name: dict[str, list[Candidate]]  # For each free-text theme


def free_text_themes(summary: Summary) -> list[str]:
    """The summary's own theme names, without repeats."""
    names: dict[str, str] = {}
    for raw in summary.key_themes if isinstance(summary.key_themes, list) else []:
        name = " ".join(raw.split()) if isinstance(raw, str) else ""
        if key := theme_name_key(name):
            names.setdefault(key, name)
    return list(names.values())


class ThemeIndex:
    """The names and definitions of all listed themes, ready for comparison."""

    def __init__(
        self, topic_ids: list[int], vectors: Any, known: dict[str, int], areas: dict[int, str]
    ) -> None:
        self._topic_ids = topic_ids  # One per vector; a theme has several
        self._vectors = vectors
        self.known = known  # Name key to theme
        self._areas = areas  # Theme to the name key of its area

    @classmethod
    async def build(cls, db: Session, include_proposed: bool = True) -> ThemeIndex:
        hidden = _OFF_THE_LIST if include_proposed else (*_OFF_THE_LIST, TopicStatus.PROPOSED)
        area = aliased(ThemeGroup)
        themes = (
            db.query(Topic.id, Topic.name, Topic.definition, area.name.label("area"))
            .outerjoin(ThemeGroup, Topic.group_id == ThemeGroup.id)
            .outerjoin(area, ThemeGroup.area_id == area.id)
            .filter(Topic.on_theme_list.is_(True), Topic.status.not_in(hidden))
            .order_by(Topic.id)
            .all()
        )
        entries = [(t.id, f"{t.name}: {t.definition}" if t.definition else t.name) for t in themes]
        aliases = (
            db.query(TopicAlias.topic_id, TopicAlias.name, TopicAlias.name_key)
            .filter(TopicAlias.topic_id.in_([t.id for t in themes]))
            .order_by(TopicAlias.id)
            .all()
        )
        entries += [(a.topic_id, a.name) for a in aliases]
        return cls(
            [topic_id for topic_id, _ in entries],
            await embed_texts([text for _, text in entries]),
            {a.name_key: a.topic_id for a in aliases},
            {t.id: theme_name_key(t.area) for t in themes if t.area},
        )

    async def search(
        self,
        summary: Summary,
        names: list[str] | None = None,
        areas: Collection[str] = frozenset(),
    ) -> Found:
        """Find themes for an article and for each of its free-text themes (or ``names``).

        The themes of ``areas`` (name keys) closest to the article are always among them.
        """
        names = free_text_themes(summary) if names is None else names
        if not self._topic_ids:
            return Found([], {name: [] for name in names})
        texts = [*names, summary.executive_summary or ""]
        similarity = await embed_texts(texts) @ self._vectors.T
        nearest = [self._nearest(row) for row in similarity]
        for name, found in zip(names, nearest, strict=False):
            if topic_id := self.known.get(theme_name_key(name)):
                found[topic_id] = 1.0
        best: dict[int, float] = {}
        for found in nearest:
            for topic_id, value in found.items():
                best[topic_id] = max(value, best.get(topic_id, value))
        expected = self._nearest(similarity[-1], areas) if areas else {}
        for topic_id, value in expected.items():
            best[topic_id] = max(value, best.get(topic_id, value))
        others = [c for c in _ranked(best) if c.topic_id not in expected]
        kept = {c.topic_id for c in others[: MAX_CANDIDATES - len(expected)]} | set(expected)
        return Found(
            candidates=[c for c in _ranked(best) if c.topic_id in kept],
            by_name={
                name: _ranked(found)[:NEAREST] for name, found in zip(names, nearest, strict=False)
            },
        )

    async def candidates(
        self, summary: Summary, areas: Collection[str] = frozenset()
    ) -> list[Candidate]:
        """Up to 20 themes, the most similar first. Themes named outright come before all others."""
        return (await self.search(summary, areas=areas)).candidates

    def closeness(self, vectors: Any) -> Any:
        """For each row, its similarity to the theme it is closest to; 0 without a list."""
        if not self._topic_ids or not len(vectors):
            return np.zeros(len(vectors))
        return (vectors @ self._vectors.T).max(axis=1)

    def _nearest(self, similarity: Any, areas: Collection[str] | None = None) -> dict[int, float]:
        nearest: dict[int, float] = {}
        for i in np.argsort(-similarity, kind="stable"):
            if areas is not None and self._areas.get(self._topic_ids[i]) not in areas:
                continue
            nearest.setdefault(self._topic_ids[i], float(similarity[i]))
            if len(nearest) == NEAREST:
                break
        return nearest


def _ranked(similarity: dict[int, float]) -> list[Candidate]:
    ranked = sorted(similarity.items(), key=lambda item: (-item[1], item[0]))
    return [Candidate(topic_id, value) for topic_id, value in ranked]


async def embed_texts(texts: list[str]) -> Any:
    """Embed texts as rows of length one, so that a product is the similarity."""
    from src.services.embedding import get_embedding_provider

    if not texts:
        return np.zeros((0, 0))
    vectors = np.asarray(await get_embedding_provider().embed_batch(texts), dtype=float)
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(lengths == 0, 1, lengths)
