"""Shared fixtures for API contract and fuzz tests.

Provides:
- Schemathesis schema loaded directly from the FastAPI ASGI app
- Seeded test database with representative data across content types
- Auth headers injected into all generated requests

Contract tests run against the live app with a test database, validating
that responses conform to the OpenAPI schema and that fuzz inputs don't
cause 500 errors.

Uses Alembic migrations (not ORM metadata) for schema creation to ensure
the test database matches production exactly — including raw SQL columns
(search_vector, embedding), migration-only tables (pgqueuer_jobs), and
triggers that the ORM doesn't define.

Run:
    pytest tests/contract/ -m contract -v
"""

from __future__ import annotations

import os
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest
import schemathesis
from sqlalchemy.orm import Session, sessionmaker

# Ensure contract tests never boot embedded worker during app import/lifespan.
os.environ.setdefault("WORKER_ENABLED", "false")

from src.api.app import app
from src.models.audio_digest import AudioDigest  # noqa: F401
from src.models.content import ContentStatus
from src.models.settings import PromptOverride  # noqa: F401
from src.models.settings_override import SettingsOverride  # noqa: F401
from src.models.theme import ThemeAnalysis  # noqa: F401
from tests.contract.hypothesis_profile import activate_contract_profile
from tests.factories.content import ContentFactory
from tests.factories.digest import DigestFactory
from tests.factories.summary import SummaryFactory
from tests.helpers.test_db import create_test_engine, get_test_database_url

TEST_DATABASE_URL = get_test_database_url()

activate_contract_profile()

# Locate the alembic config relative to the project root
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_ALEMBIC_INI = _PROJECT_ROOT / "alembic.ini"

# ---------------------------------------------------------------------------
# Shared endpoint exclusion patterns used by both conformance and fuzz tests.
# SSE streaming endpoints return text/event-stream, binary endpoints serve
# files, and the OTEL proxy forwards raw OTLP payloads — none of these can
# be validated against JSON response schemas.
# ---------------------------------------------------------------------------
EXCLUDED_COMMON_PATHS: list[str] = [
    # SSE streaming endpoints (return text/event-stream, not JSON)
    r"/api/v1/contents/ingest/status/",
    r"/api/v1/contents/summarize/status/",
    r"/api/v1/content/\{content_id\}/status",
    r"/api/v1/chat/conversations/\{conversation_id\}/messages",
    r"/api/v1/chat/conversations/\{conversation_id\}/regenerate",
    r"/api/v1/notifications/stream",
    r"/api/v1/summaries/preview",
    # Binary file serving / audio streaming
    r"/api/v1/files/",
    r"/api/v1/podcasts/\{podcast_id\}/audio",
    r"/api/v1/audio-digests/\{audio_digest_id\}/stream",
    # OTEL proxy
    r"/api/v1/otel/",
    # Requires Neo4j
    r"/api/v1/settings/connections",
]


@pytest.fixture(autouse=True)
def contract_test_env(monkeypatch):
    """Set up environment variables required for contract tests."""
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    monkeypatch.setenv("WORKER_ENABLED", "false")
    monkeypatch.setenv("ENVIRONMENT", "development")
    # Set APP_SECRET_KEY so auth endpoints (login) don't return 500 "Not Configured"
    monkeypatch.setenv("APP_SECRET_KEY", "test-app-secret-key-for-contracts")

    from src.config.settings import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _reset_schema(engine) -> None:
    """Drop and recreate the public schema for a completely clean slate.

    More thorough than Base.metadata.drop_all() — also removes
    migration-only tables, triggers, functions, and extensions.
    """
    from sqlalchemy import text

    with engine.connect() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
        conn.execute(text("GRANT ALL ON SCHEMA public TO PUBLIC"))
        conn.commit()


@pytest.fixture(scope="session")
def contract_db_engine():
    """Create test database via Alembic migrations (session-scoped).

    Uses Alembic instead of ORM metadata to ensure the test database
    matches production exactly — including raw SQL columns (search_vector,
    embedding), migration-only tables (pgqueuer_jobs), triggers, and
    indexes that the ORM doesn't define.
    """
    engine = create_test_engine(TEST_DATABASE_URL)

    # Clean slate: drop and recreate public schema
    _reset_schema(engine)

    # Run Alembic migrations against the test database.
    # Must use subprocess because alembic/env.py imports src.config.settings
    # at module level, caching the main DATABASE_URL. A fresh process with
    # DATABASE_URL pointing to the test DB avoids this.
    import subprocess

    # Override all provider-specific URL vars so settings.get_effective_database_url()
    # returns TEST_DATABASE_URL regardless of .env or profile configuration.
    env = {
        **os.environ,
        "DATABASE_URL": TEST_DATABASE_URL,
        "LOCAL_DATABASE_URL": TEST_DATABASE_URL,
        "NEON_DATABASE_URL": "",
        "SUPABASE_DIRECT_URL": "",
    }
    result = subprocess.run(
        ["alembic", "upgrade", "head"],  # noqa: S607
        cwd=str(_PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Alembic migration failed:\n{result.stderr}\n{result.stdout}")

    yield engine

    _reset_schema(engine)
    engine.dispose()


@pytest.fixture
def contract_db_session(contract_db_engine) -> Session:
    """Create a database session with savepoint-isolated route transactions.

    SQLAlchemy's ``create_savepoint`` join mode keeps route-level commits and
    rollbacks inside the externally owned test transaction. One fuzz request
    therefore cannot invalidate the connection used by later requests.
    """
    connection = contract_db_engine.connect()
    transaction = connection.begin()

    session_factory = sessionmaker(bind=connection, join_transaction_mode="create_savepoint")
    session = session_factory()

    # Configure factories to use this session
    ContentFactory._meta.sqlalchemy_session = session  # type: ignore[attr-defined]
    SummaryFactory._meta.sqlalchemy_session = session  # type: ignore[attr-defined]
    DigestFactory._meta.sqlalchemy_session = session  # type: ignore[attr-defined]

    yield session

    ContentFactory._meta.sqlalchemy_session = None  # type: ignore[attr-defined]
    SummaryFactory._meta.sqlalchemy_session = None  # type: ignore[attr-defined]
    DigestFactory._meta.sqlalchemy_session = None  # type: ignore[attr-defined]
    session.close()
    if transaction.is_active:
        transaction.rollback()
    connection.close()


@pytest.fixture
def seeded_db(contract_db_session):
    """Seed the database with representative content for contract testing.

    Creates content records across different source types (gmail, rss, youtube)
    with associated summaries and a digest, so GET endpoints return real data
    and Schemathesis can validate response shapes against the schema.
    """
    session = contract_db_session

    # Create content from different sources
    c1 = ContentFactory(
        gmail=True,
        parsed=True,
        source_id="contract-test-001",
        source_url="https://example.com/newsletter-1",
        title="AI Weekly: Contract Test Edition",
        author="AI Weekly Team",
        publication="AI Weekly",
        published_date=datetime(2025, 6, 1, 10, 0, 0, tzinfo=UTC),
        markdown_content="# AI Weekly\n\nTransformers continue to evolve.",
        content_hash="contract_hash_001",
    )
    c2 = ContentFactory(
        rss=True,
        source_id="contract-test-002",
        source_url="https://example.com/rss-article-2",
        title="Vector Search Performance Guide",
        author="Data Engineering",
        publication="Data Weekly",
        published_date=datetime(2025, 5, 15, 10, 0, 0, tzinfo=UTC),
        markdown_content="# Vector Search\n\nPgvector vs Pinecone benchmarks.",
        content_hash="contract_hash_002",
        status=ContentStatus.COMPLETED,
    )
    c3 = ContentFactory(
        youtube=True,
        parsed=True,
        source_id="contract-test-003",
        source_url="https://youtube.com/watch?v=contract123",
        title="AI Agents Deep Dive",
        author="Tech Channel",
        publication="Tech Channel",
        published_date=datetime(2025, 7, 1, 10, 0, 0, tzinfo=UTC),
        markdown_content="# AI Agents\n\nAutonomous agents overview.",
        content_hash="contract_hash_003",
    )
    session.flush()

    # Create summaries for completed content
    SummaryFactory(
        content=c1,
        executive_summary="AI advances in transformer architectures.",
        key_themes=["Transformers", "NLP"],
        strategic_insights=["Transformer efficiency improving"],
        technical_details=["Context windows expanding"],
        actionable_items=["Evaluate new models"],
        notable_quotes=["Transformers changed everything"],
        relevance_scores={"cto_leadership": 0.9, "technical_teams": 0.85},
        agent_framework="claude",
        token_usage=2500,
        processing_time_seconds=3.5,
    )

    # Update content status
    c1.status = ContentStatus.COMPLETED

    # Create a digest
    DigestFactory(
        daily=True,
        pending_review=True,
        period_start=datetime(2025, 6, 1, 0, 0, 0, tzinfo=UTC),
        period_end=datetime(2025, 6, 1, 23, 59, 59, tzinfo=UTC),
        title="Contract Test Daily Digest",
        executive_overview="Test digest for contract validation.",
        strategic_insights=[],
        technical_developments=[],
        emerging_trends=[],
        actionable_recommendations={},
        sources=[{"content_id": c1.id, "title": c1.title}],
        newsletter_count=3,
        agent_framework="claude",
        model_used="claude-sonnet-4-5",
    )

    session.commit()
    return session


def _make_db_patcher(session):
    """Create mock get_db context manager bound to the test session.

    Savepoint isolation is handled by SQLAlchemy's ``create_savepoint`` join
    mode, which keeps the externally owned test transaction intact.

    If a route handler triggers a database error, we rollback the session
    so the next request starts from a fresh savepoint.
    """

    @contextmanager
    def mock_get_db():
        try:
            yield session
        except Exception:
            session.rollback()
            raise

    return mock_get_db


def _make_isolated_db_patcher(session):
    """Create a real per-call session for services that own their DB context."""
    bind = session.get_bind()
    engine = bind.engine if hasattr(bind, "engine") else bind

    @contextmanager
    def isolated_get_db():
        with Session(bind=engine) as isolated_session:
            yield isolated_session

    return isolated_get_db


@pytest.fixture
def contract_schema(seeded_db):
    """Load Schemathesis schema from the FastAPI ASGI app with DB patching.

    Patches get_db across all route modules so Schemathesis-generated
    requests hit the test database with seeded data.
    """
    mock_get_db = _make_db_patcher(seeded_db)
    isolated_get_db = _make_isolated_db_patcher(seeded_db)

    patch_targets = (
        # Source-level patch — catches lazy imports inside service methods
        # (e.g., PromptService._get_override_from_db, SettingsService._get_override_from_db)
        # that do `from src.storage.database import get_db` at call time.
        ("src.storage.database.get_db", mock_get_db),
        # Route-level patches — each route module has already imported get_db
        # at module load time, so the source patch alone doesn't cover them.
        ("src.api.audio_digest_routes.get_db", mock_get_db),
        ("src.api.summary_routes.get_db", mock_get_db),
        ("src.api.digest_routes.get_db", mock_get_db),
        ("src.api.podcast_routes.get_db", mock_get_db),
        ("src.api.script_routes.get_db", mock_get_db),
        ("src.api.chat_routes.get_db", mock_get_db),
        ("src.api.settings_routes.get_db", mock_get_db),
        ("src.api.settings_override_routes.get_db", mock_get_db),
        ("src.api.model_settings_routes.get_db", mock_get_db),
        ("src.api.voice_settings_routes.get_db", mock_get_db),
        ("src.api.content_routes.get_db", mock_get_db),
        ("src.api.source_routes.get_db", mock_get_db),
        ("src.api.upload_routes.get_db", mock_get_db),
        ("src.api.save_routes.get_db", mock_get_db),
        ("src.api.search_routes.get_db", mock_get_db),
        ("src.api.kb_routes.get_db", mock_get_db),
        ("src.api.routes.kb_routes.get_db", mock_get_db),
        ("src.api.routes.kb_search_routes.get_db", mock_get_db),
        ("src.api.routes.theme_list_routes.get_db", mock_get_db),
        ("src.api.shared_routes.get_db", mock_get_db),
        ("src.api.evaluation_routes.get_db", mock_get_db),
        ("src.api.agent_routes.get_db", mock_get_db),
        # ContentQueryService owns its context and may execute after earlier
        # fuzz requests have completed; keep that lifecycle truly isolated.
        ("src.services.content_query.get_db", isolated_get_db),
        # Schemathesis restarts the app lifespan for every generated case, and the
        # startup notification cleanup reserves a durable operation root each time:
        # ~0.16s per case, which pushed the GET sweep past its 300s budget.
        # Contract tests do not exercise cleanup, so the lifespan skips it.
        ("src.services.notification_cleanup.auto_cleanup_notifications", lambda: 0),
        ("src.services.script_review_service.get_db", mock_get_db),
    )

    with ExitStack() as stack:
        for target, replacement in patch_targets:
            stack.enter_context(patch(target, replacement))

        # AuthMiddleware gates /openapi.json behind owner-auth — supply the
        # admin-key header on schema fetch so Schemathesis can load the spec.
        # Per-request auth is also injected by tests/contract/test_*.py via
        # `case.headers["X-Admin-Key"] = "test-admin-key"`.
        yield schemathesis.openapi.from_asgi(
            "/openapi.json",
            app,
            headers={"X-Admin-Key": "test-admin-key"},
        )
