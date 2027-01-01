"""Theme analysis and digests use the names on the reader's list."""

import json
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.config.models import Provider
from src.models.article_type import ContentType
from src.models.content import ContentStatus
from src.models.digest import DigestData, DigestRequest, DigestSection, DigestType
from src.models.query import (
    ResolvedContentItem,
    ResolvedContentSet,
    SelectionPolicy,
    compute_selection_fingerprint,
)
from src.models.summary import Summary
from src.models.theme_match import ThemeMatchRun
from src.models.topic import TopicStatus
from src.processors.digest_creator import DigestCreator
from src.processors.provenance import LoadedContentItem
from src.processors.theme_analyzer import NO_LIST, ThemeAnalyzer
from src.services import reader_themes as rt
from src.services.llm_router import LLMResponse
from src.services.reader_themes import ListedTheme, ReaderThemes
from src.services.theme_list import ThemeListService
from src.services.theme_matching import MatchState, decide
from tests.factories.content import ContentFactory
from tests.factories.summary import SummaryFactory

AGENTS = ListedTheme("ai-agents", "AI agents", "AI Engineering", "Software that acts by itself.")
CHIPS = ListedTheme("chips", "Chips", None, None)
READER = ReaderThemes(
    listed=(AGENTS, CHIPS),
    by_name={"ai agents": AGENTS, "agentic ai": AGENTS, "chips": CHIPS},
    fitting={1: (), 2: ("AI agents",), 3: ()},
    rejected={1: ("Chips",), 2: (), 3: ("AI agents",)},
)
CONTENTS = [
    {
        "id": i,
        "title": f"Article {i}",
        "publication": "Blog",
        "published_date": datetime(2026, 12, i),
        "source_type": "rss",
    }
    for i in (1, 2, 3)
]
SUMMARIES = [
    {"content_id": i, "executive_summary": "Text", "key_themes": [f"Own {i}"]} for i in (1, 2, 3)
]


def said(name, content_ids, relevance=0.8, **values):
    """A theme as the model returns it."""
    return {
        "name": name,
        "description": f"About {name}",
        "category": "ml_ai",
        "content_ids": content_ids,
        "trend": "growing",
        "relevance_score": relevance,
        "strategic_relevance": 0.5,
        "tactical_relevance": 0.5,
        "novelty_score": 0.5,
        "cross_functional_impact": 0.5,
        **values,
    }


async def analyze(*themes, reader=READER):
    config = MagicMock()
    config.calculate_cost.return_value = 0.0
    router = MagicMock()
    router.generate = AsyncMock(
        return_value=SimpleNamespace(
            text=json.dumps(themes),
            provider=SimpleNamespace(value="x"),
            input_tokens=1,
            output_tokens=1,
            model_version=None,
            selected_model="m",
        )
    )
    analyzer = ThemeAnalyzer(model_config=config, model_override="m", llm_router=router)
    found = await analyzer._extract_themes_with_llm(CONTENTS, SUMMARIES, [], 10, 0.3, reader)
    return found, router.generate.await_args.kwargs["user_prompt"]


@pytest.mark.asyncio
async def test_names_of_one_theme_become_the_name_on_the_list():
    found, _ = await analyze(
        said("Agentic AI", [1], 0.6, key_points=["b"], related_themes=["Chips", "AI Agents"]),
        said("ai-agents", [2], 0.9, key_points=["a"]),
    )

    (theme,) = found
    assert (theme.name, theme.slug, theme.area) == ("AI agents", "ai-agents", "AI Engineering")
    assert theme.on_list is True
    assert theme.description == "About ai-agents"  # The more relevant one
    assert theme.key_points == ["a", "b"]
    assert theme.related_themes == ["Chips"]
    assert (theme.content_ids, theme.mention_count) == ([1, 2], 2)
    assert (theme.first_seen.day, theme.last_seen.day) == (1, 2)


@pytest.mark.asyncio
async def test_decided_matches_count_more_than_the_analysis():
    found, prompt = await analyze(said("AI agents", [1, 3]), said("Chips", [1]))

    (theme,) = found  # The only article about chips was rejected for it
    assert theme.name == "AI agents"
    assert theme.content_ids == [1, 2]
    assert "Themes on the list: AI agents" in prompt
    assert "Doesn't belong to: Chips" in prompt


@pytest.mark.asyncio
async def test_a_subject_not_on_the_list_keeps_its_name():
    found, prompt = await analyze(said("Humanoid robots", [3], category="AI Engineering"))

    (theme,) = found
    assert (theme.name, theme.on_list, theme.area) == ("Humanoid robots", False, None)
    assert theme.content_ids == [3]
    assert "## AI Engineering\n- AI agents: Software that acts by itself." in prompt
    assert "## Not grouped yet\n- Chips" in prompt


@pytest.mark.asyncio
async def test_without_a_list_the_analysis_names_the_themes():
    found, prompt = await analyze(said("Agentic AI", [1]), reader=ReaderThemes())

    assert [(t.name, t.slug, t.category) for t in found] == [("Agentic AI", None, "ml_ai")]
    assert found[0].on_list is None
    assert NO_LIST in prompt


def digest_with(*themes):
    section = DigestSection(title="News", summary="Text", themes=list(themes))
    return DigestData(
        digest_type=DigestType.DAILY,
        period_start=datetime(2026, 12, 1),
        period_end=datetime(2026, 12, 2),
        title="Digest",
        executive_overview="Text",
        strategic_insights=[section],
        newsletter_count=1,
        agent_framework="x",
        model_used="m",
    )


@pytest.mark.asyncio
async def test_a_digest_has_no_themes_of_its_own_making():
    analyzed, _ = await analyze(said("Humanoid robots", [3]))
    digest = digest_with("Agentic AI", "AI agents", "Humanoid robots", "Made up", "chips")

    DigestCreator._use_known_themes(digest, analyzed, READER)
    assert digest.strategic_insights[0].themes == ["AI agents", "Humanoid robots", "Chips"]

    before_the_list = digest_with("Made up")
    DigestCreator._use_known_themes(before_the_list, [], ReaderThemes())
    assert before_the_list.strategic_insights[0].themes == ["Made up"]


@pytest.mark.asyncio
async def test_a_digest_shows_the_listed_themes_of_an_article():
    analyzed, _ = await analyze(said("Chips", [2, 3]), said("Humanoid robots", [1]))

    # Article 2 has a theme by decision, article 3 only from the analysis, article 1 none
    assert DigestCreator._themes_by_article(analyzed, READER) == {2: ["AI agents"], 3: ["Chips"]}


def test_the_list_is_read_with_its_areas_and_decisions(db_session, monkeypatch):
    db = db_session

    @contextmanager
    def get_db():
        yield db

    monkeypatch.setattr(rt, "get_db", get_db)
    assert rt.load_reader_themes([1]) == ReaderThemes()

    service = ThemeListService(db)
    area = service.create_group("AI Engineering")
    db.flush()
    group = service.create_group("Agents", area.id)
    db.flush()
    service.create_theme("Chips")
    service.create_theme("AI agents", group_id=group.id, other_names=["Agentic AI"])
    service.create_theme("Proposed", status=TopicStatus.PROPOSED)
    service.create_theme("Only an article", on_theme_list=False)
    content = ContentFactory(status=ContentStatus.COMPLETED)
    summary = SummaryFactory(content=content)
    db.add(ContentType(content_id=content.id, reader_type="single"))
    db.add(ThemeMatchRun(content_id=content.id, summary_id=summary.id, model="m"))
    db.flush()
    decide(db, content.id, ["ai-agents"], MatchState.ACCEPTED)
    decide(db, content.id, ["chips"], MatchState.REJECTED)
    db.flush()

    reader = rt.load_reader_themes([content.id])

    assert [(t.name, t.area) for t in reader.listed] == [
        ("AI agents", "AI Engineering"),
        ("Chips", None),
    ]
    assert reader.find("agentic-ai").slug == "ai-agents"
    assert reader.find("Proposed") is reader.find("Only an article") is None
    assert reader.fitting == {content.id: ("AI agents",)}
    assert reader.rejected == {content.id: ("Chips",)}


@pytest.mark.asyncio
async def test_a_digest_is_written_with_the_names_on_the_list():
    """From the articles to the tags of the digest; only the model's answers are made up."""
    policy = SelectionPolicy(start_date=datetime(2026, 12, 1), end_date=datetime(2026, 12, 2))
    selected = ResolvedContentSet(
        policy=policy,
        items=(
            ResolvedContentItem(
                content_id=2,
                summary_id=20,
                source_type="rss",
                title="A",
                selection_date=datetime(2026, 12, 2, tzinfo=UTC),
            ),
        ),
        eligible_content_count=1,
        missing_summary_ids=(),
        fingerprint=compute_selection_fingerprint(policy, [2], [20]),
    )
    content = SimpleNamespace(
        id=2, title="A", publication="Blog", source_url=None, source_type=SimpleNamespace(value="x")
    )
    summary = Summary(
        id=20,
        content_id=2,
        executive_summary="Text",
        key_themes=["LLM helpers"],
        strategic_insights=[],
        technical_details=[],
    )
    section = {"title": "News", "summary": "Text [2]", "themes": ["Agentic AI", "LLM helpers"]}
    answers = [
        json.dumps([said("Agentic AI", [2])]),
        json.dumps(
            {
                "title": "Digest",
                "executive_overview": "Text",
                "strategic_insights": [section],
                "technical_developments": [],
                "emerging_trends": [],
                "actionable_recommendations": {},
            }
        ),
    ]
    router = MagicMock()
    router.generate = AsyncMock(
        side_effect=[
            LLMResponse(text=text, input_tokens=1, output_tokens=1, provider=Provider.ANTHROPIC)
            for text in answers
        ]
    )
    loader = MagicMock()
    loader.load.return_value = (LoadedContentItem(content=content, summary=summary),)
    creator = DigestCreator(
        content_loader=loader, llm_router=router, reader_themes=lambda content_ids: READER
    )

    digest = await creator.create_digest(
        DigestRequest(
            digest_type=DigestType.DAILY,
            period_start=datetime(2026, 12, 1),
            period_end=datetime(2026, 12, 2),
            include_historical_context=False,
        ),
        selected,
    )

    prompt = router.generate.await_args.kwargs["user_prompt"]
    assert "1. AI agents (AI Engineering, growing)" in prompt
    assert "**Key Themes:** AI agents\n" in prompt
    assert digest.theme_tags == ["AI agents"]
    assert "#AI-agents" in digest.markdown_content
