"""Propose the starting theme list from the free-text themes of summaries."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import numpy as np
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from src.config.models import ModelStep, get_model_config
from src.models.content import Content
from src.models.summary import Summary
from src.models.topic import TopicStatus, theme_name_key
from src.services.llm_router import LLMRouter
from src.services.prompt_service import PromptService
from src.services.theme_list import ThemeListService
from src.storage.database import get_db
from src.utils.logging import get_logger

logger = get_logger(__name__)

MAX_CLUSTERS = 300
MAX_NAMES_SHOWN = 8
# Close names only shorten the input, so a wrong pair costs more than a missed one.
SAME_CLUSTER_SIMILARITY = 0.88
_MAX_OUTPUT_TOKENS = 64_000
_NAME_LIMIT = 200


class ThemeProposalError(RuntimeError):
    """No usable list came out. Nothing was stored."""


class _Theme(BaseModel):
    name: str
    definition: str = ""
    clusters: list[int] = []


class _Group(BaseModel):
    name: str
    themes: list[_Theme] = []


class _Area(BaseModel):
    name: str
    groups: list[_Group] = []


class _Reply(BaseModel):
    areas: list[_Area]


@dataclass
class Cluster:
    """Names that probably mean the same subject."""

    names: Counter[str] = field(default_factory=Counter)
    content_ids: set[int] = field(default_factory=set)
    publications: set[str] = field(default_factory=set)

    def absorb(self, other: Cluster) -> None:
        self.names.update(other.names)
        self.content_ids |= other.content_ids
        self.publications |= other.publications

    @property
    def label(self) -> str:
        return self.names.most_common(1)[0][0]

    def line(self, number: int) -> str:
        names = "; ".join(name for name, _ in self.names.most_common(MAX_NAMES_SHOWN))
        return f"{number} | {names} | {len(self.content_ids)} | {len(self.publications)}"


def collect_names(db: Session, after: datetime, before: datetime) -> list[Cluster]:
    """Free-text themes of the period; names that differ only in spelling are one entry."""
    published = func.coalesce(Content.published_date, Content.ingested_at)
    rows = (
        db.query(Summary.key_themes, Content.id, Content.publication)
        .join(Content, Summary.content_id == Content.id)
        .filter(published >= after, published < before)
        .order_by(Summary.id)
    )
    found: dict[str, Cluster] = {}
    for themes, content_id, publication in rows:
        for raw in themes if isinstance(themes, list) else []:
            # One entry is one line of the prompt, and "|" separates its columns.
            name = " ".join(raw.replace("|", " ").split()) if isinstance(raw, str) else ""
            key = theme_name_key(name)
            if not key or len(name) > _NAME_LIMIT:
                continue
            cluster = found.setdefault(key, Cluster())
            cluster.names[name] += 1
            cluster.content_ids.add(content_id)
            cluster.publications.add(publication or "")
    return sorted(found.values(), key=lambda c: (-len(c.content_ids), c.label))


async def group_close_names(entries: list[Cluster]) -> list[Cluster]:
    """Join entries whose names are close in meaning, most frequent first."""
    from src.services.embedding import get_embedding_provider

    if not entries:
        return []
    vectors = np.asarray(
        await get_embedding_provider().embed_batch([e.label for e in entries]), dtype=float
    )
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    vectors = vectors / np.where(lengths == 0, 1, lengths)
    clusters: list[Cluster] = []
    centres: list[int] = []
    for i, entry in enumerate(entries):
        if centres:
            similarity = vectors[centres] @ vectors[i]
            best = int(similarity.argmax())
            if similarity[best] >= SAME_CLUSTER_SIMILARITY:
                clusters[best].absorb(entry)
                continue
        clusters.append(entry)
        centres.append(i)
    return sorted(clusters, key=lambda c: (-len(c.content_ids), c.label))


def _parse(text: str) -> _Reply:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("the reply contains no JSON object")
    reply = _Reply.model_validate(json.loads(text[start : end + 1]))
    if not any(group.themes for area in reply.areas for group in area.groups):
        raise ValueError("the reply contains no themes")
    return reply


async def _ask_model(clusters: list[Cluster], router: LLMRouter) -> _Reply:
    prompts = PromptService()
    system = prompts.get_pipeline_prompt("theme_list")
    prompt = prompts.render(
        "pipeline.theme_list.user_template",
        clusters="\n".join(c.line(i) for i, c in enumerate(clusters, 1)),
    )
    correction = ""
    for _ in range(2):
        response = await router.generate(
            model=get_model_config().get_model_for_step(ModelStep.THEME_ANALYSIS),
            system_prompt=system,
            user_prompt=prompt + correction,
            max_tokens=_MAX_OUTPUT_TOKENS,
            temperature=0.2,
        )
        try:
            return _parse(response.text)
        except ValueError as exc:  # also invalid JSON and wrong fields
            problem = str(exc)[:500]
            logger.warning("Theme list reply not usable: %s", problem)
            correction = (
                f"\n\nYour previous reply could not be used: {problem}\n"
                "Reply with the complete JSON object only."
            )
    raise ThemeProposalError(f"The model gave no usable list twice: {problem}")


def store_proposal(db: Session, reply: _Reply, clusters: list[Cluster]) -> dict[str, int]:
    """Write the list as proposed. Double names are joined, the first one stays."""
    service = ThemeListService(db)
    used: set[int] = set()
    seen_themes: set[str] = set()
    counts = {"areas": 0, "groups": 0, "themes": 0}
    # A name of its own beats being another name of a different theme.
    theme_keys = {theme_name_key(t.name) for a in reply.areas for g in a.groups for t in g.themes}
    areas: dict[str, int] = {}
    groups: dict[tuple[int, str], int] = {}
    for area in reply.areas:
        for group in area.groups:
            for theme in group.themes:
                key = theme_name_key(theme.name)
                area_key, group_key = theme_name_key(area.name), theme_name_key(group.name)
                if not (key and area_key and group_key) or key in seen_themes:
                    continue
                seen_themes.add(key)
                if area_key not in areas:
                    areas[area_key] = service.create_group(area.name[:_NAME_LIMIT]).id
                    counts["areas"] += 1
                place = (areas[area_key], group_key)
                if place not in groups:
                    groups[place] = service.create_group(
                        group.name[:_NAME_LIMIT], areas[area_key]
                    ).id
                    counts["groups"] += 1
                numbers = [n for n in theme.clusters if 1 <= n <= len(clusters) and n not in used]
                used.update(numbers)
                mine = [clusters[n - 1] for n in numbers]
                topic = service.create_theme(
                    theme.name[:_NAME_LIMIT],
                    definition=theme.definition.strip() or None,
                    group_id=groups[place],
                    other_names=[
                        n for c in mine for n in c.names if theme_name_key(n) not in theme_keys
                    ],
                    status=TopicStatus.PROPOSED,
                    skip_taken_names=True,
                )
                topic.mention_count = len(set().union(*(c.content_ids for c in mine)))
                counts["themes"] += 1
    if not counts["themes"]:
        raise ThemeProposalError("The model's list contains no usable theme names")
    db.flush()
    return {**counts, "clusters": len(clusters), "clusters_left_out": len(clusters) - len(used)}


async def propose_theme_list(
    after: datetime,
    before: datetime,
    *,
    replace: bool = False,
    router: LLMRouter | None = None,
) -> dict[str, Any]:
    """Propose a theme list. Refuses when one exists, unless it may be replaced."""
    with get_db() as db:
        _check_free(ThemeListService(db), replace)
        entries = collect_names(db, after, before)
    if not entries:
        raise ThemeProposalError("No summaries with themes in this period")

    clusters = await group_close_names(entries)
    dropped = max(0, len(clusters) - MAX_CLUSTERS)
    clusters = clusters[:MAX_CLUSTERS]
    reply = await _ask_model(clusters, router or LLMRouter(get_model_config()))

    with get_db() as db:
        # Asked again: the reader may have approved a list while the model was working.
        service = ThemeListService(db)
        _check_free(service, replace)
        if not service.is_empty():
            service.discard_proposal()
        result = store_proposal(db, reply, clusters)
        db.commit()
    return {"names": len(entries), "rare_clusters_not_shown": dropped, **result}


def _check_free(service: ThemeListService, replace: bool) -> None:
    if service.has_approved_themes():
        raise ThemeProposalError("The theme list is already approved and stays as it is")
    if not service.is_empty() and not replace:
        raise ThemeProposalError(
            "A proposed list already exists. Use --replace to discard it and its edits."
        )
