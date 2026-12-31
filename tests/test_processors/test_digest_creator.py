"""Tests for digest creation."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.models.content import ContentSource
from src.models.digest import DigestData, DigestRequest, DigestType
from src.models.query import (
    ResolvedContentItem,
    ResolvedContentSet,
    SelectionPolicy,
    compute_selection_fingerprint,
)
from src.models.summary import Summary
from src.models.theme import ThemeAnalysisResult, ThemeCategory, ThemeData, ThemeTrend
from src.processors.digest_creator import DigestCreator
from src.processors.provenance import LoadedContentItem
from src.services.reader_themes import ReaderThemes


@pytest.fixture
def sample_themes() -> list[ThemeData]:
    """Create sample themes for testing."""
    return [
        ThemeData(
            name="Large Language Models",
            description="Advancements in LLM capabilities",
            category=ThemeCategory.ML_AI,
            mention_count=5,
            newsletter_ids=[1, 2],
            first_seen=datetime(2025, 1, 1),
            last_seen=datetime(2025, 1, 5),
            trend=ThemeTrend.GROWING,
            relevance_score=0.9,
            strategic_relevance=0.85,
            tactical_relevance=0.75,
            novelty_score=0.6,
            cross_functional_impact=0.8,
            related_themes=["Transformers", "GPT"],
            key_points=[
                "Context windows expanding to 1M+ tokens",
                "Multimodal capabilities improving",
                "Cost reduction trends continuing",
            ],
        ),
        ThemeData(
            name="Vector Databases",
            description="Specialized databases for embeddings",
            category=ThemeCategory.DATA_ENGINEERING,
            mention_count=3,
            newsletter_ids=[2],
            first_seen=datetime(2025, 1, 2),
            last_seen=datetime(2025, 1, 5),
            trend=ThemeTrend.ESTABLISHED,
            relevance_score=0.7,
            strategic_relevance=0.6,
            tactical_relevance=0.85,
            novelty_score=0.3,
            cross_functional_impact=0.5,
            related_themes=["RAG", "Embeddings"],
            key_points=[
                "Performance optimization techniques",
                "Hybrid search approaches",
            ],
        ),
    ]


@pytest.fixture
def sample_contents() -> list[dict]:
    """Create sample content data for testing."""
    return [
        {
            "id": 1,
            "title": "AI Weekly - Latest in LLMs",
            "publication": "AI Weekly",
            "published_date": datetime(2025, 1, 1),
            "url": "https://example.com/article1",
            "source_type": "rss",
        },
        {
            "id": 2,
            "title": "Tech Trends Report",
            "publication": "TechCrunch",
            "published_date": datetime(2025, 1, 2),
            "url": "https://example.com/article2",
            "source_type": "gmail",
        },
    ]


# Legacy alias for backwards compatibility
@pytest.fixture
def sample_newsletters(sample_contents) -> list[dict]:
    """Alias for sample_contents."""
    return sample_contents


@pytest.fixture
def sample_summaries() -> list[Summary]:
    """Create sample content summaries for testing."""
    summaries = []
    for i, content_id in enumerate([1, 2]):
        summary = Summary(
            content_id=content_id,
            executive_summary=f"Summary for content {content_id}",
            key_themes=["AI", "Machine Learning"],
            strategic_insights=["Strategic insight 1"],
            technical_details=["Technical detail 1"],
            actionable_items=["Action item 1"],
            notable_quotes=["Notable quote 1"],
            relevant_links=[],
            relevance_scores={"leadership": 0.8, "technical": 0.7},
            agent_framework="claude",
            model_used="claude-sonnet-4-5",
        )
        summary.id = content_id
        summaries.append(summary)
    return summaries


@pytest.fixture
def sample_selection(sample_contents, sample_summaries):
    """Build one immutable selection and its exact persisted pairs."""
    policy = SelectionPolicy(
        start_date=datetime(2025, 1, 1),
        end_date=datetime(2025, 1, 5),
    )
    items = tuple(
        ResolvedContentItem(
            content_id=content["id"],
            summary_id=summary.id,
            source_type=ContentSource(content["source_type"]),
            title=content["title"],
            publication=content["publication"],
            selection_date=content["published_date"],
        )
        for content, summary in zip(sample_contents, sample_summaries, strict=True)
    )
    resolved = ResolvedContentSet(
        policy=policy,
        items=items,
        fingerprint=compute_selection_fingerprint(
            policy,
            [item.content_id for item in items],
            [item.summary_id for item in items],
        ),
    )
    loaded = tuple(
        LoadedContentItem(
            content=SimpleNamespace(
                id=content["id"],
                title=content["title"],
                publication=content["publication"],
                source_url=content["url"],
                source_type=ContentSource(content["source_type"]),
            ),
            summary=summary,
        )
        for content, summary in zip(sample_contents, sample_summaries, strict=True)
    )
    loader = MagicMock()
    loader.load.return_value = loaded
    return resolved, loader


def _empty_selection(request: DigestRequest) -> ResolvedContentSet:
    policy = SelectionPolicy(start_date=request.period_start, end_date=request.period_end)
    return ResolvedContentSet(
        policy=policy,
        fingerprint=compute_selection_fingerprint(policy, [], []),
    )


@pytest.fixture
def mock_llm_response() -> dict:
    """Create mock LLM response for digest generation."""
    return {
        "title": "AI/Tech Digest - January 1-5, 2025",
        "executive_overview": (
            "This week saw significant advancements in large language models and "
            "infrastructure for AI applications. Key strategic decisions needed around "
            "vector database adoption and LLM deployment strategies."
        ),
        "strategic_insights": [
            {
                "title": "LLM Capabilities Expanding Rapidly",
                "summary": "Context windows and multimodal capabilities reaching new heights.",
                "details": [
                    "Context windows now exceed 1M tokens in production systems",
                    "Cost per token decreasing 40% year-over-year",
                    "Strategic implications for document processing workflows",
                ],
                "themes": ["Large Language Models", "AI Infrastructure"],
                "continuity": "Building on Q4 2024 trends in model efficiency.",
            },
        ],
        "technical_developments": [
            {
                "title": "Hybrid Vector Search Approaches",
                "summary": "Combining vector and keyword search for better accuracy.",
                "details": [
                    "Reranking models improving relevance by 30%",
                    "Hybrid search combining semantic and exact matching",
                    "Implementation patterns for production RAG systems",
                ],
                "themes": ["Vector Databases", "RAG"],
                "continuity": None,
            },
        ],
        "emerging_trends": [
            {
                "title": "Multi-Agent Orchestration",
                "summary": "New frameworks for coordinating multiple AI agents.",
                "details": [
                    "LangGraph and similar frameworks gaining adoption",
                    "Use cases in research and data analysis",
                    "Observability challenges being addressed",
                ],
                "themes": ["AI Agents", "Orchestration"],
                "continuity": "First discussed 4 weeks ago, now seeing production use.",
            },
        ],
        "actionable_recommendations": {
            "for_leadership": [
                "Evaluate long-context LLM use cases for your organization",
                "Budget for vector database infrastructure",
            ],
            "for_teams": [
                "Prototype hybrid search for your RAG systems",
                "Explore agent orchestration frameworks",
            ],
            "for_individuals": [
                "Learn about embedding models and vector search",
                "Experiment with LangGraph or similar tools",
            ],
        },
    }


@pytest.mark.asyncio
async def test_create_digest_success(
    sample_themes, sample_contents, sample_selection, mock_llm_response
):
    """Test successful digest creation."""
    request = DigestRequest(
        digest_type=DigestType.DAILY,
        period_start=datetime(2025, 1, 1),
        period_end=datetime(2025, 1, 5),
    )

    resolved, loader = sample_selection
    with (
        patch.object(
            DigestCreator,
            "_check_token_budget",
            new=AsyncMock(return_value=(False, {})),
        ),
        patch.object(
            DigestCreator,
            "_generate_digest_content",
            new=AsyncMock(return_value=mock_llm_response),
        ),
    ):
        creator = DigestCreator(content_loader=loader, reader_themes=lambda ids: ReaderThemes())
        digest = await creator.create_digest(request, resolved, themes=sample_themes)

    # Verify digest structure
    assert isinstance(digest, DigestData)
    assert digest.digest_type == DigestType.DAILY
    assert digest.title == "AI/Tech Digest - January 1-5, 2025"
    assert "significant advancements" in digest.executive_overview
    assert digest.newsletter_count == 2
    assert digest.agent_framework == "claude"
    assert digest.processing_time_seconds > 0

    # Verify sections
    assert len(digest.strategic_insights) == 1
    assert digest.strategic_insights[0].title == "LLM Capabilities Expanding Rapidly"
    assert len(digest.technical_developments) == 1
    assert len(digest.emerging_trends) == 1

    # Verify recommendations
    assert "for_leadership" in digest.actionable_recommendations
    assert len(digest.actionable_recommendations["for_leadership"]) == 2

    # Verify sources
    assert len(digest.sources) == 2
    assert digest.sources[0]["publication"] == "AI Weekly"


@pytest.mark.asyncio
async def test_create_digest_no_newsletters():
    """Test digest creation when no newsletters found."""
    request = DigestRequest(
        digest_type=DigestType.DAILY,
        period_start=datetime(2025, 1, 1),
        period_end=datetime(2025, 1, 1),
    )

    resolved = _empty_selection(request)
    loader = MagicMock()
    loader.load.return_value = ()
    creator = DigestCreator(content_loader=loader, reader_themes=lambda ids: ReaderThemes())
    digest = await creator.create_digest(request, resolved)

    # Should return empty digest
    assert digest.newsletter_count == 0
    assert "No content" in digest.executive_overview
    assert len(digest.strategic_insights) == 0
    assert len(digest.technical_developments) == 0
    assert len(digest.emerging_trends) == 0


@pytest.mark.asyncio
async def test_create_digest_without_historical_context(sample_themes, sample_selection):
    """Test digest creation with historical context disabled."""
    request = DigestRequest(
        digest_type=DigestType.DAILY,
        period_start=datetime(2025, 1, 1),
        period_end=datetime(2025, 1, 1),
        include_historical_context=False,
    )

    theme_result = ThemeAnalysisResult(
        start_date=request.period_start,
        end_date=request.period_end,
        newsletter_count=1,
        newsletter_ids=[1],
        themes=sample_themes,
        total_themes=2,
        emerging_themes_count=0,
        top_theme="Large Language Models",
        agent_framework="claude",
        model_used="claude-sonnet-4-20250514",
        processing_time_seconds=5.0,
    )

    digest_content_stub = {
        "title": "Test Digest",
        "executive_overview": "stub overview",
        "strategic_insights": [],
        "technical_developments": [],
        "emerging_trends": [],
        "actionable_recommendations": {},
    }

    with (
        patch("src.processors.digest_creator.ThemeAnalyzer") as mock_analyzer_class,
        patch.object(
            DigestCreator,
            "_check_token_budget",
            new=AsyncMock(return_value=(False, {})),
        ),
        patch.object(
            DigestCreator,
            "_generate_digest_content",
            new=AsyncMock(return_value=digest_content_stub),
        ),
    ):
        mock_analyzer = AsyncMock()
        mock_analyzer.analyze_themes.return_value = theme_result
        mock_analyzer_class.return_value = mock_analyzer

        resolved, loader = sample_selection
        creator = DigestCreator(content_loader=loader, reader_themes=lambda ids: ReaderThemes())
        await creator.create_digest(request, resolved)

        mock_analyzer.analyze_themes.assert_awaited_once_with(
            mock_analyzer.analyze_themes.await_args.args[0],
            resolved,
            include_historical_context=False,
        )


def test_build_themes_context(sample_themes):
    """Test themes context string building."""
    creator = DigestCreator()
    context = creator._build_themes_context(sample_themes)

    # Check that all themes are included
    assert "Large Language Models" in context
    assert "Vector Databases" in context

    # Check metadata is present
    assert "ml_ai" in context
    assert "growing" in context
    assert "Relevance:" in context

    # Check key points are included
    assert "Context windows expanding" in context
    assert "Performance optimization" in context


def test_build_contents_context(sample_contents, sample_summaries):
    """Test contents context string building."""
    creator = DigestCreator()
    context = creator._build_contents_context(sample_contents, sample_summaries)

    # Check that content items are listed
    assert "AI Weekly" in context
    assert "TechCrunch" in context
    assert "Latest in LLMs" in context
    assert "2025-01-01" in context


def test_an_original_stands_in_for_the_items_about_it(sample_contents, sample_summaries):
    roundup, original = sample_contents[0]["id"], sample_contents[1]["id"]
    summary = next(s for s in sample_summaries if s.content_id == roundup)
    summary.structure = "news"
    summary.points = [
        {"title": "Read", "detail": "Short version"},
        {"title": "Not read", "detail": "Only here"},
    ]
    creator = DigestCreator()
    creator.mentions = {original: [(roundup, "Read"), (999, "In no article here")]}
    context = creator._build_contents_context(sample_contents, sample_summaries)

    assert f"- **Read** - see the original article [{original}]" in context
    assert "Short version" not in context
    assert "**Not read** - Only here" in context
    assert f"**Mentioned by:** {sample_contents[0]['publication']}" in context


def test_build_digest_prompt():
    """Test digest prompt construction."""
    creator = DigestCreator()

    request = DigestRequest(
        digest_type=DigestType.WEEKLY,
        period_start=datetime(2025, 1, 1),
        period_end=datetime(2025, 1, 7),
        max_strategic_insights=3,
        max_technical_developments=4,
        max_emerging_trends=2,
    )

    prompt = creator._build_digest_prompt(
        request=request,
        themes_context="Test themes context",
        contents_context="Test contents context",
        theme_count=5,
    )

    # Check prompt structure
    assert "Time Period" in prompt
    assert "Weekly digest" in prompt
    assert "2025-01-01" in prompt
    assert "2025-01-07" in prompt

    # Check themes and contents context included
    assert "Test themes context" in prompt
    assert "Test contents context" in prompt

    # Check guidance for weekly digest
    assert "broader context" in prompt or "patterns" in prompt

    # Check limits are specified
    assert "3 most important" in prompt or "Limit to 3" in prompt
    assert "4 most significant" in prompt or "Limit to 4" in prompt
    assert "2 most noteworthy" in prompt or "Limit to 2" in prompt

    # Check JSON structure is defined
    assert "strategic_insights" in prompt
    assert "technical_developments" in prompt
    assert "emerging_trends" in prompt
    assert "actionable_recommendations" in prompt


def test_build_sources(sample_contents):
    """Test sources list building."""
    creator = DigestCreator()
    sources = creator._build_sources(sample_contents)

    assert len(sources) == 2
    assert sources[0]["title"] == "AI Weekly - Latest in LLMs"
    assert sources[0]["publication"] == "AI Weekly"
    assert sources[0]["date"] == "2025-01-01"
    assert sources[0]["url"] == "https://example.com/article1"
    assert sources[0]["content_id"] == 1
    assert sources[0]["source_type"] == "rss"


def test_build_sources_without_url():
    """Test sources list building when URL is missing."""
    contents = [
        {
            "id": 1,
            "title": "Test Article",
            "publication": "Test Pub",
            "published_date": datetime(2025, 1, 1),
            "source_type": "gmail",
            # No URL
        }
    ]

    creator = DigestCreator()
    sources = creator._build_sources(contents)

    assert len(sources) == 1
    assert sources[0]["url"] is None


def test_create_empty_digest():
    """Test empty digest creation."""
    creator = DigestCreator()

    request = DigestRequest(
        digest_type=DigestType.DAILY,
        period_start=datetime(2025, 1, 1),
        period_end=datetime(2025, 1, 1),
    )

    digest = creator._create_empty_digest(request, _empty_selection(request))

    assert digest.newsletter_count == 0
    assert "No Content" in digest.title
    assert "No content" in digest.executive_overview
    assert len(digest.strategic_insights) == 0
    assert digest.agent_framework == "claude"
