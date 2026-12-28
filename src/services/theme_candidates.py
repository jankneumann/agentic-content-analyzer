"""Find the themes on the list that might fit an article.

This only has to include the right themes. Judging them is the model's job.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from sqlalchemy.orm import Session

from src.models.summary import Summary
from src.models.topic import Topic, TopicAlias, TopicStatus, theme_name_key

NEAREST = 5  # For each free-text theme, and for the executive summary
MAX_CANDIDATES = 20

_OFF_THE_LIST = (TopicStatus.ARCHIVED, TopicStatus.MERGED)


@dataclass(frozen=True)
class Candidate:
    topic_id: int
    similarity: float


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

    def __init__(self, topic_ids: list[int], vectors: Any, known: dict[str, int]) -> None:
        self._topic_ids = topic_ids  # One per vector; a theme has several
        self._vectors = vectors
        self.known = known  # Name key to theme

    @classmethod
    async def build(cls, db: Session, include_proposed: bool = True) -> ThemeIndex:
        hidden = _OFF_THE_LIST if include_proposed else (*_OFF_THE_LIST, TopicStatus.PROPOSED)
        themes = (
            db.query(Topic.id, Topic.name, Topic.definition)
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
            await _embed([text for _, text in entries]),
            {a.name_key: a.topic_id for a in aliases},
        )

    async def candidates(self, summary: Summary) -> list[Candidate]:
        """Up to 20 themes, the most similar first. Themes named outright come before all others."""
        names = free_text_themes(summary)
        if not self._topic_ids:
            return []
        similarity = await _embed([*names, summary.executive_summary or ""]) @ self._vectors.T
        best: dict[int, float] = {}
        for row in similarity:
            nearest: dict[int, float] = {}
            for i in np.argsort(-row, kind="stable"):
                nearest.setdefault(self._topic_ids[i], float(row[i]))
                if len(nearest) == NEAREST:
                    break
            for topic_id, value in nearest.items():
                best[topic_id] = max(value, best.get(topic_id, value))
        for name in names:
            if topic_id := self.known.get(theme_name_key(name)):
                best[topic_id] = 1.0
        ranked = sorted(best.items(), key=lambda item: (-item[1], item[0]))
        return [Candidate(topic_id, value) for topic_id, value in ranked[:MAX_CANDIDATES]]


async def _embed(texts: list[str]) -> Any:
    """Embed texts as rows of length one, so that a product is the similarity."""
    from src.services.embedding import get_embedding_provider

    if not texts:
        return np.zeros((0, 0))
    vectors = np.asarray(await get_embedding_provider().embed_batch(texts), dtype=float)
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(lengths == 0, 1, lengths)
