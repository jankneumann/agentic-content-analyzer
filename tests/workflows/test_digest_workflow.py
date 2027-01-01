from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.contracts.workflow_models import DigestCreateRequest
from src.models.content import ContentSource
from src.models.digest import Digest, DigestData, DigestStatus, DigestType
from src.models.jobs import ResourceReference
from src.models.query import (
    ResolvedContentItem,
    ResolvedContentSet,
    SelectionPolicy,
    compute_selection_fingerprint,
)
from src.models.theme import ThemeAnalysisResult
from src.processors.theme_analyzer import ThemeAnalysisError
from src.workflows.digest import DigestWorkflow, validate_digest_provenance


@pytest.mark.asyncio
async def test_digest_workflow_persists_exact_selection_and_attaches(db_session) -> None:
    start = datetime(2026, 7, 1, tzinfo=UTC)
    end = datetime(2026, 7, 2, tzinfo=UTC)
    policy = SelectionPolicy(start_date=start, end_date=end)
    resolved = ResolvedContentSet(
        policy=policy,
        fingerprint=compute_selection_fingerprint(policy, [], []),
    )
    resolver = Mock()
    resolver.resolve.return_value = resolved
    theme_workflow = SimpleNamespace(
        analyze_persisted=AsyncMock(
            return_value=ThemeAnalysisResult(
                start_date=start,
                end_date=end,
                selection_fingerprint=resolved.fingerprint,
            )
        )
    )
    creator = SimpleNamespace(
        create_digest=AsyncMock(
            return_value=DigestData(
                digest_type=DigestType.DAILY,
                period_start=start,
                period_end=end,
                title="Daily",
                executive_overview="Overview",
                newsletter_count=0,
                agent_framework="test",
                model_used="test",
                source_content_ids=[],
                source_summary_ids=[],
                selection_fingerprint=resolved.fingerprint,
                selection_policy=policy.model_dump(mode="json"),
            )
        )
    )
    operations = SimpleNamespace(
        get=AsyncMock(return_value=SimpleNamespace(resource=None)),
        update_progress=AsyncMock(),
        attach_resource=AsyncMock(),
        attach_completion=AsyncMock(),
    )

    @contextmanager
    def sessions():
        yield db_session

    workflow = DigestWorkflow(
        operation_service=operations,
        resolver=resolver,
        theme_workflow=theme_workflow,
        creator=creator,
        session_factory=sessions,
    )
    request = DigestCreateRequest(digest_type="daily", period_start=start, period_end=end)

    record = await workflow.execute("61", request, resolved_set=resolved)

    assert record.status == DigestStatus.PENDING_REVIEW
    assert record.operation_id == 61
    assert record.selection_fingerprint == resolved.fingerprint
    resolver.resolve.assert_not_called()
    assert theme_workflow.analyze_persisted.await_args.kwargs["resolved_set"] is resolved
    assert theme_workflow.analyze_persisted.await_args.kwargs["owner_operation_id"] == 61
    assert creator.create_digest.await_args.args[1] is resolved
    creator.create_digest.assert_awaited_once()
    operations.attach_resource.assert_awaited_once_with(
        "61",
        ResourceReference(type="digest", id=str(record.id), url=f"/api/v1/digests/{record.id}"),
    )
    assert db_session.get(Digest, record.id) is not None

    operations.get.return_value = SimpleNamespace(
        resource=ResourceReference(
            type="digest", id=str(record.id), url=f"/api/v1/digests/{record.id}"
        )
    )
    repeated = await workflow.execute("61", request, resolved_set=resolved)
    assert repeated.id == record.id
    assert creator.create_digest.await_count == 1
    assert operations.attach_resource.await_count == 1
    assert operations.attach_completion.await_count == 2

    creator.create_digest.return_value = creator.create_digest.return_value.model_copy(
        update={"selection_fingerprint": "b" * 64}
    )
    operations.get.return_value = SimpleNamespace(resource=None)
    with pytest.raises(ValueError, match="provenance"):
        await workflow.execute("63", request, resolved_set=resolved)
    mismatched = db_session.query(Digest).filter_by(operation_id=63).one()
    assert mismatched.status == DigestStatus.FAILED


def test_digest_apply_preserves_reserved_provenance() -> None:
    trusted_content_ids = [31]
    trusted_summary_ids = [41]
    trusted_policy = {"schema_version": 1, "source_types": ["rss"]}
    record = SimpleNamespace(
        source_content_ids=trusted_content_ids,
        source_summary_ids=trusted_summary_ids,
        selection_fingerprint="a" * 64,
        selection_policy=trusted_policy,
        newsletter_count=1,
    )
    data = SimpleNamespace(
        title="Daily",
        executive_overview="Overview",
        strategic_insights=[],
        technical_developments=[],
        emerging_trends=[],
        actionable_recommendations={},
        sources=[],
        newsletter_count=1,
        agent_framework="test",
        model_used="test",
        model_version=None,
        token_usage=None,
        processing_time_seconds=None,
        markdown_content=None,
        theme_tags=None,
        source_content_ids=[31],
        source_summary_ids=[41],
        selection_fingerprint="a" * 64,
        selection_policy=dict(trusted_policy),
        historical_context=None,
        is_combined=False,
        child_digest_ids=None,
        source_digest_count=None,
    )

    DigestWorkflow._apply(record, data)

    assert record.source_content_ids is trusted_content_ids
    assert record.source_summary_ids is trusted_summary_ids
    assert record.selection_policy is trusted_policy
    assert record.selection_fingerprint == "a" * 64
    assert record.newsletter_count == 1


@pytest.mark.asyncio
async def test_a_failed_theme_analysis_does_not_stop_the_digest(db_session) -> None:
    start, end = datetime(2026, 7, 1, tzinfo=UTC), datetime(2026, 7, 2, tzinfo=UTC)
    policy = SelectionPolicy(start_date=start, end_date=end)
    resolved = ResolvedContentSet(
        policy=policy, fingerprint=compute_selection_fingerprint(policy, [], [])
    )
    creator = SimpleNamespace(create_digest=AsyncMock(side_effect=RuntimeError("stop here")))
    workflow = DigestWorkflow(
        operation_service=AsyncMock(get=AsyncMock(return_value=SimpleNamespace(resource=None))),
        theme_workflow=SimpleNamespace(
            analyze_persisted=AsyncMock(side_effect=ThemeAnalysisError("No model answered"))
        ),
        creator=creator,
        session_factory=lambda: nullcontext(db_session),
    )
    request = DigestCreateRequest(digest_type="daily", period_start=start, period_end=end)

    with pytest.raises(RuntimeError, match="stop here"):
        await workflow.execute("63", request, resolved_set=resolved)

    assert creator.create_digest.await_args.kwargs["themes"] == []


@pytest.mark.asyncio
async def test_digest_failure_keeps_reserved_failed_resource(db_session) -> None:
    start = datetime(2026, 7, 1, tzinfo=UTC)
    end = datetime(2026, 7, 2, tzinfo=UTC)
    policy = SelectionPolicy(start_date=start, end_date=end)
    resolved = ResolvedContentSet(
        policy=policy,
        fingerprint=compute_selection_fingerprint(policy, [], []),
    )
    resolver = Mock()
    resolver.resolve.return_value = resolved
    theme_workflow = SimpleNamespace(
        analyze_persisted=AsyncMock(
            return_value=ThemeAnalysisResult(
                start_date=start,
                end_date=end,
                selection_fingerprint=resolved.fingerprint,
            )
        )
    )
    creator = SimpleNamespace(
        create_digest=AsyncMock(side_effect=RuntimeError("generation failed"))
    )
    operations = SimpleNamespace(
        get=AsyncMock(return_value=SimpleNamespace(resource=None)),
        update_progress=AsyncMock(),
        attach_resource=AsyncMock(),
        attach_completion=AsyncMock(),
    )

    @contextmanager
    def sessions():
        yield db_session

    workflow = DigestWorkflow(
        operation_service=operations,
        resolver=resolver,
        theme_workflow=theme_workflow,
        creator=creator,
        session_factory=sessions,
    )

    with pytest.raises(RuntimeError, match="generation failed"):
        await workflow.execute(
            "62", DigestCreateRequest(digest_type="daily", period_start=start, period_end=end)
        )

    failed = db_session.query(Digest).order_by(Digest.id.desc()).first()
    assert failed is not None
    assert failed.status == DigestStatus.FAILED
    operations.attach_resource.assert_awaited_once()
    operations.attach_completion.assert_not_awaited()

    changed_policy = SelectionPolicy(
        start_date=start,
        end_date=datetime(2026, 7, 3, tzinfo=UTC),
    )
    resolver.resolve.return_value = ResolvedContentSet(
        policy=changed_policy,
        fingerprint=compute_selection_fingerprint(changed_policy, [], []),
    )
    operations.get.return_value = SimpleNamespace(
        resource=ResourceReference(
            type="digest", id=str(failed.id), url=f"/api/v1/digests/{failed.id}"
        )
    )
    with pytest.raises(ValueError, match="selection changed"):
        await workflow.execute(
            "62", DigestCreateRequest(digest_type="daily", period_start=start, period_end=end)
        )
    assert creator.create_digest.await_count == 1


@pytest.mark.parametrize(
    "updates",
    [
        {"newsletter_count": 0},
        {"source_content_ids": None},
        {"source_content_ids": [32]},
        {"source_summary_ids": None},
        {"source_summary_ids": [42]},
        {"selection_fingerprint": "b" * 64},
        {
            "selection_policy": SelectionPolicy(source_types=(ContentSource.GMAIL,)).model_dump(
                mode="json"
            )
        },
    ],
)
def test_digest_provenance_fails_closed_on_count_and_nullable_ids(updates: dict) -> None:
    now = datetime(2026, 7, 1, tzinfo=UTC)
    policy = SelectionPolicy(source_types=(ContentSource.RSS,))
    item = ResolvedContentItem(
        content_id=31,
        summary_id=41,
        source_type=ContentSource.RSS,
        title="Existing",
        selection_date=now,
    )
    resolved = ResolvedContentSet(
        policy=policy,
        items=(item,),
        fingerprint=compute_selection_fingerprint(policy, [31], [41]),
    )
    candidate = SimpleNamespace(
        source_content_ids=[31],
        source_summary_ids=[41],
        selection_fingerprint=resolved.fingerprint,
        selection_policy=policy.model_dump(mode="json"),
        newsletter_count=1,
    )
    for field, value in updates.items():
        setattr(candidate, field, value)

    with pytest.raises(ValueError, match="provenance"):
        validate_digest_provenance(candidate, resolved)
