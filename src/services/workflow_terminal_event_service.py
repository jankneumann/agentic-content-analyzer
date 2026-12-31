"""Closed classification and safe projection for durable workflow terminal events."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Literal, cast
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import TypeAdapter, ValidationError

from src.config.release_identity import release_identity
from src.contracts.workflow_alert_models import (
    WORKFLOW_ALERT_CREDENTIAL_CODES,
    WorkflowAlertCounts,
    WorkflowAlertDiagnosticCode,
    WorkflowAlertEnvelopeV1,
    WorkflowAlertRemediationCommand,
    WorkflowAlertResourceReference,
    WorkflowAlertSeverity,
    WorkflowReleaseRevision,
    WorkflowReleaseRevisionSource,
    WorkflowTerminalEventV1,
    WorkflowTerminalOutcome,
    WorkflowTerminalSourceKind,
    WorkflowTypeName,
)
from src.contracts.workflow_models import (
    IngestionResultV2,
    OperationType,
    PipelineResultV2,
    WorkflowTerminalDeliveryCounts,
    WorkflowTerminalEventDiagnostic,
)
from src.services.provider_key_alert import provider_from_event_key
from src.telemetry.workflow_events import emit_workflow_terminal_telemetry

_MAX_COUNT = 9_223_372_036_854_775_807
_DIAGNOSTIC_CODE_ADAPTER = TypeAdapter(WorkflowAlertDiagnosticCode)
_REMEDIATION_COMMAND_ADAPTER = TypeAdapter(WorkflowAlertRemediationCommand)
_OPERATION_TYPES = frozenset(
    {
        "ingestion.execute",
        "summarization.run",
        "theme_analysis.create",
        "digest.create",
        "pipeline.run",
        "podcast_script.create",
        "podcast_audio.create",
        "audio_digest.create",
    }
)


@dataclass(frozen=True)
class TerminalEventEvidence:
    """Minimal persisted intent plus immutable reconciliation identity."""

    event_id: UUID
    event_key: str
    source_kind: WorkflowTerminalSourceKind
    operation_id: int | None
    claim_generation: int | None
    trace_id: str | None
    terminal_status: str | None
    reconciliation_action_id: int | None
    reconciliation_run_id: UUID | None
    reconciliation_content_id: int | None
    occurred_at: datetime


@dataclass(frozen=True)
class PersistedTerminalSnapshot:
    """Closed fields selected from fresh committed persistence."""

    operation_type: str | None = None
    operation_status: str | None = None
    result: object = None
    pipeline_root_id: int | None = None
    pipeline_root_status: str | None = None
    pipeline_root_result: object = None
    reconciliation_reason: str | None = None
    # System-check evidence. A system check has no operation row and no
    # reconciliation row to read, so its committed evidence is the backup target's
    # manifest — read here, in the I/O layer, so `classify_terminal_event` stays a
    # pure function of (event, snapshot) exactly as it is for every other kind.
    system_check_outcome: WorkflowTerminalOutcome | None = None
    system_check_codes: tuple[WorkflowAlertDiagnosticCode, ...] = ()
    system_check_counts: WorkflowAlertCounts | None = None


@dataclass(frozen=True)
class TerminalClassification:
    workflow_type: WorkflowTypeName
    outcome: WorkflowTerminalOutcome
    severity: WorkflowAlertSeverity
    source_kind: WorkflowTerminalSourceKind
    external_eligible: bool
    external_routed: bool
    suppression_reason: Literal["pipeline_root_aggregates"] | None = None
    resource_refs: tuple[WorkflowAlertResourceReference, ...] = ()
    source_keys: tuple[str, ...] = ()
    counts: WorkflowAlertCounts = field(default_factory=WorkflowAlertCounts)
    codes: tuple[WorkflowAlertDiagnosticCode, ...] = ()
    remediation_command: WorkflowAlertRemediationCommand | None = None


@dataclass(frozen=True)
class ProcessedTerminalEvent:
    """Result of one idempotent pending-event processing boundary."""

    event: TerminalEventEvidence | None
    classification: TerminalClassification | None
    classification_status: Literal["ready", "telemetry_only", "rejected"]
    envelope: WorkflowAlertEnvelopeV1 | None


class TerminalClassificationDeferredError(Exception):
    """A nonterminal aggregate root must settle before routing its child."""


class WorkflowTerminalEventService:
    """Read committed safe fields, classify once, and checkpoint telemetry."""

    def __init__(
        self,
        connection: Any,
        *,
        diagnostic_origin: str | None = None,
        external_delivery_enabled: bool = False,
        telemetry_emitter: Callable[..., bool] = emit_workflow_terminal_telemetry,
        release_identity: Callable[
            [], tuple[str, WorkflowReleaseRevisionSource]
        ] = release_identity,
    ) -> None:
        self._connection = connection
        self._diagnostic_origin = diagnostic_origin
        self._external_delivery_enabled = external_delivery_enabled
        self._telemetry_emitter = telemetry_emitter
        self._release_identity = release_identity

    async def process_pending_event(
        self,
        event_id: UUID,
        *,
        close_deferred_child: bool = False,
    ) -> ProcessedTerminalEvent | None:
        """Process one event without making telemetry or delivery authoritative."""

        row = await self._connection.fetchrow(_EVENT_QUERY, event_id)
        if row is None or row["classification_status"] != "pending":
            return None
        try:
            event = _event_from_row(row)
            snapshot = await self._fresh_snapshot(event)
            classification = classify_terminal_event(
                event,
                snapshot,
                defer_nonterminal_root=not close_deferred_child,
            )
            envelope = None
            if self._external_delivery_enabled and classification.external_routed:
                if self._diagnostic_origin is None:
                    raise ValueError("enabled external delivery requires a diagnostic origin")
                revision, revision_source = self._release_identity()
                envelope = project_alert_envelope(
                    event,
                    classification,
                    self._diagnostic_origin,
                    release_revision=revision,
                    release_revision_source=revision_source,
                )
            status: Literal["ready", "telemetry_only", "rejected"] = (
                "ready" if envelope is not None else "telemetry_only"
            )
        except TerminalClassificationDeferredError:
            return None
        except (KeyError, TypeError, ValueError, ValidationError):
            updated = await self._store_classification(
                event_id,
                classification_status="rejected",
                envelope=None,
                trace_id=row.get("trace_id"),
            )
            if not updated:
                return None
            return ProcessedTerminalEvent(
                event=None,
                classification=None,
                classification_status="rejected",
                envelope=None,
            )

        updated = await self._store_classification(
            event.event_id,
            classification_status=status,
            envelope=envelope,
            trace_id=event.trace_id,
        )
        if not updated:
            return None

        try:
            emitted = self._telemetry_emitter(
                event_id=event.event_id,
                event_key=event.event_key,
                operation_type=classification.workflow_type,
                outcome=classification.outcome,
                severity=classification.severity,
                source_kind=classification.source_kind,
            )
        except Exception:
            emitted = False
        if emitted:
            await self._connection.execute(_TELEMETRY_CHECKPOINT_QUERY, event.event_id)
        return ProcessedTerminalEvent(
            event=event,
            classification=classification,
            classification_status=status,
            envelope=envelope,
        )

    async def get_diagnostic(
        self,
        event_id: UUID,
    ) -> WorkflowTerminalEventDiagnostic | None:
        """Return one closed diagnostic projection without raw payloads or errors."""

        row = await self._connection.fetchrow(_DIAGNOSTIC_QUERY, event_id)
        if row is None:
            return None
        operation_id = row["operation_id"]
        return WorkflowTerminalEventDiagnostic(
            event_id=row["id"],
            event_key=row["event_key"],
            source_kind=row["source_kind"],
            operation_id=str(operation_id) if operation_id is not None else None,
            claim_generation=row["claim_generation"],
            terminal_status=row["terminal_status"],
            classification_status=row["classification_status"],
            release_revision=row["release_revision"],
            release_revision_source=row["release_revision_source"],
            occurred_at=row["occurred_at"],
            telemetry_emitted_at=row["telemetry_emitted_at"],
            delivery_counts=WorkflowTerminalDeliveryCounts(
                pending=row["deliveries_pending"],
                leased=row["deliveries_leased"],
                delivered=row["deliveries_delivered"],
                permanent_failure=row["deliveries_permanent_failure"],
                exhausted=row["deliveries_exhausted"],
            ),
        )

    async def process_pending_operation_events(
        self,
        operation_ids: list[int],
        *,
        close_deferred_children: bool = False,
    ) -> list[ProcessedTerminalEvent]:
        """Close current terminal attempts before canonical retry clears job state."""

        if not operation_ids:
            return []
        rows = await self._connection.fetch(
            _PENDING_OPERATION_EVENTS_QUERY,
            operation_ids,
        )
        processed: list[ProcessedTerminalEvent] = []
        for row in rows:
            result = await self.process_pending_event(
                row["id"],
                close_deferred_child=close_deferred_children,
            )
            if result is not None:
                processed.append(result)
        return processed

    async def _fresh_snapshot(
        self,
        event: TerminalEventEvidence,
    ) -> PersistedTerminalSnapshot:
        if event.source_kind == "operation":
            row = await self._connection.fetchrow(_OPERATION_SNAPSHOT_QUERY, event.operation_id)
            if row is None:
                raise ValueError("terminal operation no longer exists")
            result = _decode_json(row["result"])
            return PersistedTerminalSnapshot(
                operation_type=row["operation_type"],
                operation_status=row["operation_status"],
                result=result,
                pipeline_root_id=row["pipeline_root_id"],
                pipeline_root_status=row.get("pipeline_root_status"),
                pipeline_root_result=_decode_json(row.get("pipeline_root_result")),
            )
        if event.source_kind == "reconciliation_action":
            row = await self._connection.fetchrow(
                _RECONCILIATION_ACTION_QUERY,
                event.reconciliation_action_id,
                event.reconciliation_run_id,
                event.reconciliation_content_id,
            )
            if row is None:
                raise ValueError("reconciliation action evidence no longer exists")
            return PersistedTerminalSnapshot(reconciliation_reason=row["reason"])
        if event.source_kind == "system_check":
            return _system_check_snapshot(event.event_key)
        return PersistedTerminalSnapshot()

    async def _store_classification(
        self,
        event_id: UUID,
        *,
        classification_status: Literal["ready", "telemetry_only", "rejected"],
        envelope: WorkflowAlertEnvelopeV1 | None,
        trace_id: str | None,
    ) -> bool:
        serialized = (
            json.dumps(envelope.model_dump(mode="json"), separators=(",", ":"))
            if envelope is not None
            else None
        )
        row = await self._connection.fetchrow(
            _CLASSIFICATION_UPDATE_QUERY,
            event_id,
            classification_status,
            serialized,
            trace_id,
        )
        return row is not None


_EVENT_QUERY = """
SELECT event.id, event.event_key, event.source_kind, event.operation_id,
       event.claim_generation, COALESCE(event.trace_id, attempt.trace_id) AS trace_id,
       event.terminal_status, event.reconciliation_action_id,
       event.reconciliation_run_id, event.reconciliation_content_id,
       event.classification_status, event.occurred_at
FROM workflow_terminal_events AS event
LEFT JOIN operation_observation_attempts AS attempt
  ON attempt.operation_id = event.operation_id
 AND attempt.claim_generation = event.claim_generation
WHERE event.id = $1
"""

_DIAGNOSTIC_QUERY = """
SELECT event.id, event.event_key, event.source_kind, event.operation_id,
       event.claim_generation, event.terminal_status, event.classification_status,
       event.envelope->>'release_revision' AS release_revision,
       event.envelope->>'release_revision_source' AS release_revision_source,
       event.occurred_at, event.telemetry_emitted_at,
       COUNT(delivery.id) FILTER (WHERE delivery.status = 'pending') AS deliveries_pending,
       COUNT(delivery.id) FILTER (WHERE delivery.status = 'leased') AS deliveries_leased,
       COUNT(delivery.id) FILTER (WHERE delivery.status = 'delivered') AS deliveries_delivered,
       COUNT(delivery.id) FILTER (
           WHERE delivery.status = 'permanent_failure'
       ) AS deliveries_permanent_failure,
       COUNT(delivery.id) FILTER (WHERE delivery.status = 'exhausted') AS deliveries_exhausted
FROM workflow_terminal_events AS event
LEFT JOIN workflow_alert_deliveries AS delivery ON delivery.event_id = event.id
WHERE event.id = $1
GROUP BY event.id
"""

_OPERATION_SNAPSHOT_QUERY = """
WITH RECURSIVE lineage AS (
    SELECT id, parent_job_id, entrypoint, payload, status, ARRAY[id] AS visited
    FROM pgqueuer_jobs
    WHERE id = $1
    UNION ALL
    SELECT parent.id, parent.parent_job_id, parent.entrypoint, parent.payload,
           parent.status,
           child.visited || parent.id
    FROM pgqueuer_jobs AS parent
    JOIN lineage AS child ON parent.id = child.parent_job_id
    WHERE NOT parent.id = ANY(child.visited)
), root AS (
    SELECT id,
           CASE
             WHEN payload->>'schema_version' = '2' THEN payload->>'operation_type'
             WHEN entrypoint = 'run_pipeline' THEN 'pipeline.run'
             ELSE NULL
           END AS operation_type,
           status AS operation_status,
           CASE WHEN payload->>'schema_version' = '2'
                THEN payload->'result' ELSE NULL END AS result
    FROM lineage
    WHERE parent_job_id IS NULL
)
SELECT CASE
         WHEN job.payload->>'schema_version' = '2' THEN job.payload->>'operation_type'
         WHEN job.entrypoint IN ('ingest_content', 'extract_url_content')
           THEN 'ingestion.execute'
         WHEN job.entrypoint IN ('summarize_content', 'summarize_batch')
           THEN 'summarization.run'
         WHEN job.entrypoint IN ('analyze_themes', 'create_theme_analysis')
           THEN 'theme_analysis.create'
         WHEN job.entrypoint = 'create_digest' THEN 'digest.create'
         WHEN job.entrypoint = 'run_pipeline' THEN 'pipeline.run'
         WHEN job.entrypoint IN ('create_podcast_script', 'generate_podcast_script')
           THEN 'podcast_script.create'
         WHEN job.entrypoint IN ('create_podcast_audio', 'generate_podcast_audio')
           THEN 'podcast_audio.create'
         WHEN job.entrypoint IN ('create_audio_digest', 'generate_audio_digest')
           THEN 'audio_digest.create'
         ELSE NULL
       END AS operation_type,
       job.status AS operation_status,
       CASE WHEN job.payload->>'schema_version' = '2'
            THEN job.payload->'result' ELSE NULL END AS result,
       CASE WHEN root.id <> job.id AND root.operation_type = 'pipeline.run'
            THEN root.id ELSE NULL END AS pipeline_root_id,
       CASE WHEN root.id <> job.id AND root.operation_type = 'pipeline.run'
            THEN root.operation_status ELSE NULL END AS pipeline_root_status,
       CASE WHEN root.id <> job.id AND root.operation_type = 'pipeline.run'
            THEN root.result ELSE NULL END AS pipeline_root_result
FROM pgqueuer_jobs AS job
LEFT JOIN root ON TRUE
WHERE job.id = $1
"""

_RECONCILIATION_ACTION_QUERY = """
SELECT reason
FROM content_reconciliation_actions
WHERE id = $1 AND run_id = $2 AND content_id = $3
"""

_PENDING_OPERATION_EVENTS_QUERY = """
SELECT event.id
FROM workflow_terminal_events AS event
JOIN pgqueuer_jobs AS job ON job.id = event.operation_id
WHERE event.source_kind = 'operation'
  AND event.classification_status = 'pending'
  AND event.operation_id = ANY($1::bigint[])
  AND event.claim_generation = job.claim_generation
  AND event.terminal_status = job.status
ORDER BY event.created_at, event.id
"""

_CLASSIFICATION_UPDATE_QUERY = """
UPDATE workflow_terminal_events
SET classification_status = $2,
    envelope = $3::jsonb,
    trace_id = COALESCE(trace_id, $4)
WHERE id = $1
  AND classification_status = 'pending'
  AND (trace_id IS NULL OR trace_id IS NOT DISTINCT FROM $4)
RETURNING id
"""

_TELEMETRY_CHECKPOINT_QUERY = """
UPDATE workflow_terminal_events
SET telemetry_emitted_at = COALESCE(telemetry_emitted_at, NOW())
WHERE id = $1 AND telemetry_emitted_at IS NULL
"""


def _decode_json(value: object) -> object:
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return None


def _event_from_row(row: Any) -> TerminalEventEvidence:
    source_kind = row["source_kind"]
    # A FOURTH closed set on the emission path, in addition to the three CHECK
    # constraints and the three gates A13 identified. It was found by the
    # end-to-end acceptance test rather than by reading the design — which is the
    # point of that test existing: this raise is caught by `process_pending_event`
    # and written as `classification_status='rejected'` with no delivery and no
    # error anybody sees, so a missing entry here silently drops the alert.
    if source_kind not in {
        "operation",
        "reconciliation_action",
        "reconciliation_failure",
        "system_check",
    }:
        raise ValueError("terminal event has an unknown source kind")
    event_id = row["id"]
    run_id = row["reconciliation_run_id"]
    return TerminalEventEvidence(
        event_id=event_id if isinstance(event_id, UUID) else UUID(str(event_id)),
        event_key=row["event_key"],
        source_kind=cast(WorkflowTerminalSourceKind, source_kind),
        operation_id=row["operation_id"],
        claim_generation=row["claim_generation"],
        trace_id=row.get("trace_id"),
        terminal_status=row["terminal_status"],
        reconciliation_action_id=row["reconciliation_action_id"],
        reconciliation_run_id=(
            run_id
            if isinstance(run_id, UUID)
            else UUID(str(run_id))
            if run_id is not None
            else None
        ),
        reconciliation_content_id=row["reconciliation_content_id"],
        occurred_at=row["occurred_at"],
    )


def classify_terminal_event(
    event: TerminalEventEvidence,
    snapshot: PersistedTerminalSnapshot,
    *,
    defer_nonterminal_root: bool = True,
) -> TerminalClassification:
    """Classify only closed, committed lifecycle/result evidence."""

    _validate_event_identity(event)
    if event.source_kind == "system_check":
        # A13 point 10. Without this branch the function falls through to
        # `_operation_type(None)`, which raises — and the raise is swallowed into a
        # rejected row. Persisting is not classifying, and classifying is not
        # projecting; all three are needed before a delivery exists.
        #
        # The condition (stale / no-history / partial) and the tallies are carried
        # on the event by the emitter, because this function reads only committed
        # persistence and a system check has no row to read.
        return _classification(
            workflow_type=(
                "system.provider_key"
                if provider_from_event_key(event.event_key)
                else "system.backup_freshness"
            ),
            outcome=snapshot.system_check_outcome or "unknown",
            source_kind=event.source_kind,
            codes=tuple(snapshot.system_check_codes),
            counts=snapshot.system_check_counts or WorkflowAlertCounts(),
        )
    if event.source_kind == "reconciliation_failure":
        return _classification(
            workflow_type="content.reconciliation",
            outcome="failed",
            source_kind=event.source_kind,
            resource_refs=_content_reference(event.reconciliation_content_id),
            codes=("apply_failed",),
        )
    if event.source_kind == "reconciliation_action":
        reason = _safe_diagnostic_code(snapshot.reconciliation_reason)
        if reason is None:
            raise ValueError("reconciliation action requires a closed reason")
        return _classification(
            workflow_type="content.reconciliation",
            outcome="reconciled",
            source_kind=event.source_kind,
            resource_refs=_content_reference(event.reconciliation_content_id),
            codes=(reason,),
        )

    operation_type = _operation_type(snapshot.operation_type)
    lifecycle = snapshot.operation_status
    if lifecycle != event.terminal_status or lifecycle not in {
        "completed",
        "failed",
        "cancelled",
    }:
        raise ValueError("persisted operation lifecycle does not match terminal intent")
    if lifecycle == "failed":
        codes: tuple[WorkflowAlertDiagnosticCode, ...] = ("operation_failed",)
        remediation_command = None
        if operation_type == "ingestion.execute":
            # A credential-gated source fails closed: the handler attaches its
            # result (code `session_expired` / `credentials_missing`) and THEN
            # fails the operation. Reading only the lifecycle here reduced that to
            # a bare `operation_failed` that told nobody what to run.
            codes, remediation_command = _failed_ingestion_codes(snapshot)
        return _apply_pipeline_routing(
            _classification(
                workflow_type=operation_type,
                outcome="failed",
                source_kind=event.source_kind,
                codes=codes,
                remediation_command=remediation_command,
            ),
            snapshot,
            operation_id=event.operation_id,
            defer_nonterminal_root=defer_nonterminal_root,
        )
    if lifecycle == "cancelled":
        return _classification(
            workflow_type=operation_type,
            outcome="cancelled",
            source_kind=event.source_kind,
        )
    if operation_type == "ingestion.execute":
        classification = _classify_ingestion(event, snapshot)
    elif operation_type == "pipeline.run":
        classification = _classify_pipeline(event, snapshot)
    else:
        classification = _classification(
            workflow_type=operation_type,
            outcome="success",
            source_kind=event.source_kind,
        )
    return _apply_pipeline_routing(
        classification,
        snapshot,
        operation_id=event.operation_id,
        defer_nonterminal_root=defer_nonterminal_root,
    )


def build_diagnostic_url(
    trusted_origin: str,
    *,
    operation_id: int | None = None,
    event_id: UUID | None = None,
) -> str:
    """Build one exact diagnostic URL from trusted, non-user-controlled parts."""

    try:
        parsed = urlsplit(trusted_origin)
    except ValueError as exc:
        raise ValueError("invalid trusted diagnostic origin") from exc
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or parsed.hostname != parsed.hostname.encode("idna").decode("ascii")
    ):
        raise ValueError("invalid trusted diagnostic origin")
    if (operation_id is None) == (event_id is None):
        raise ValueError("diagnostic route requires exactly one closed identity")
    origin = f"https://{parsed.netloc}"
    if operation_id is not None:
        if isinstance(operation_id, bool) or operation_id <= 0:
            raise ValueError("diagnostic route requires a positive operation ID")
        return f"{origin}/api/v1/operations/{operation_id}"
    return f"{origin}/api/v1/workflow-terminal-events/{event_id}"


def project_alert_envelope(
    event: TerminalEventEvidence,
    classification: TerminalClassification,
    trusted_origin: str,
    *,
    release_revision: WorkflowReleaseRevision = "development",
    release_revision_source: WorkflowReleaseRevisionSource = "local_development",
) -> WorkflowAlertEnvelopeV1:
    """Project an allowlist-first v1 external envelope or fail closed."""

    _validate_event_identity(event)
    if not classification.external_routed or classification.severity == "info":
        raise ValueError("terminal classification is not externally routable")
    if event.source_kind == "operation":
        if event.operation_id is None or event.claim_generation is None:
            raise ValueError("operation alert requires literal claim identity")
        operation_id = str(event.operation_id)
        attempt = event.claim_generation + 1
        diagnostic_url = build_diagnostic_url(
            trusted_origin,
            operation_id=event.operation_id,
        )
    else:
        operation_id = None
        attempt = 1
        diagnostic_url = build_diagnostic_url(trusted_origin, event_id=event.event_id)

    # Passed only when present so `model_fields_set` stays the historical
    # allowlist for every alert that is not a credential failure.
    remediation: dict[str, WorkflowAlertRemediationCommand] = (
        {"remediation_command": classification.remediation_command}
        if classification.remediation_command is not None
        else {}
    )
    return WorkflowAlertEnvelopeV1(
        event_id=event.event_id,
        event_key=event.event_key,
        occurred_at=event.occurred_at,
        severity=cast(Literal["warning", "error"], classification.severity),
        outcome=cast(
            Literal["partial", "zero_items", "failed", "unknown", "reconciled"],
            classification.outcome,
        ),
        source_kind=event.source_kind,
        workflow_type=classification.workflow_type,
        release_revision=release_revision,
        release_revision_source=release_revision_source,
        operation_id=operation_id,
        attempt=attempt,
        diagnostic_url=diagnostic_url,
        resource_refs=list(classification.resource_refs),
        source_keys=list(classification.source_keys),
        counts=classification.counts,
        codes=list(classification.codes),
        **remediation,
    )


def _classify_ingestion(
    event: TerminalEventEvidence,
    snapshot: PersistedTerminalSnapshot,
) -> TerminalClassification:
    try:
        result = IngestionResultV2.model_validate(snapshot.result)
    except (TypeError, ValidationError):
        return _classification(
            workflow_type="ingestion.execute",
            outcome="unknown",
            source_kind=event.source_kind,
        )
    outcome: WorkflowTerminalOutcome = (
        result.outcome
        if result.outcome in {"success", "partial", "zero_items", "unknown"}
        else "unknown"
    )
    if outcome == "unknown" and result.outcome != "unknown":
        return _classification(
            workflow_type="ingestion.execute",
            outcome="unknown",
            source_kind=event.source_kind,
        )

    resources, resources_omitted = _content_references(result.content_ids)
    source_keys = tuple(dict.fromkeys(item.source_key for item in result.source_outcomes))
    codes, codes_omitted = _ingestion_codes(result)
    counts = WorkflowAlertCounts(
        items_ingested=_bounded_count(result.items_ingested),
        items_skipped=_bounded_count(result.items_skipped),
        items_failed=_bounded_count(result.items_failed),
        sources_total=_bounded_count(len(result.source_outcomes) + result.source_outcomes_omitted),
        sources_omitted=_bounded_count(result.source_outcomes_omitted),
        resources_omitted=resources_omitted,
        codes_omitted=codes_omitted,
    )
    return _classification(
        workflow_type="ingestion.execute",
        outcome=outcome,
        source_kind=event.source_kind,
        resource_refs=resources,
        source_keys=source_keys,
        counts=counts,
        codes=codes,
        remediation_command=_credential_remediation(result.command_key, codes),
    )


def _classify_pipeline(
    event: TerminalEventEvidence,
    snapshot: PersistedTerminalSnapshot,
) -> TerminalClassification:
    try:
        result = PipelineResultV2.model_validate(snapshot.result)
    except (TypeError, ValidationError):
        return _classification(
            workflow_type="pipeline.run",
            outcome="unknown",
            source_kind=event.source_kind,
        )
    raw_outcome = result.ingestion_summary.outcome
    outcome: WorkflowTerminalOutcome = (
        raw_outcome if raw_outcome in {"success", "partial", "zero_items", "unknown"} else "unknown"
    )
    sources = result.ingestion_summary.sources
    counts = WorkflowAlertCounts(
        items_ingested=_bounded_count(sum(item.items_ingested or 0 for item in sources)),
        items_skipped=_bounded_count(sum(item.items_skipped or 0 for item in sources)),
        items_failed=_bounded_count(sum(item.items_failed or 0 for item in sources)),
        sources_total=_bounded_count(len(sources) + result.ingestion_summary.sources_omitted),
        sources_omitted=_bounded_count(result.ingestion_summary.sources_omitted),
    )
    return _classification(
        workflow_type="pipeline.run",
        outcome=outcome,
        source_kind=event.source_kind,
        counts=counts,
    )


def _classification(
    *,
    workflow_type: WorkflowTypeName,
    outcome: WorkflowTerminalOutcome,
    source_kind: WorkflowTerminalSourceKind,
    resource_refs: tuple[WorkflowAlertResourceReference, ...] = (),
    source_keys: tuple[str, ...] = (),
    counts: WorkflowAlertCounts | None = None,
    codes: tuple[WorkflowAlertDiagnosticCode, ...] = (),
    remediation_command: WorkflowAlertRemediationCommand | None = None,
) -> TerminalClassification:
    if outcome == "failed":
        severity: WorkflowAlertSeverity = "error"
    elif outcome in {"partial", "zero_items", "unknown", "reconciled"}:
        severity = "warning"
    else:
        severity = "info"
    external_eligible = severity != "info"
    return TerminalClassification(
        workflow_type=workflow_type,
        outcome=outcome,
        severity=severity,
        source_kind=source_kind,
        external_eligible=external_eligible,
        external_routed=external_eligible,
        suppression_reason=None,
        resource_refs=resource_refs,
        source_keys=source_keys,
        counts=counts or WorkflowAlertCounts(),
        codes=codes,
        remediation_command=remediation_command if external_eligible else None,
    )


def _apply_pipeline_routing(
    classification: TerminalClassification,
    snapshot: PersistedTerminalSnapshot,
    *,
    operation_id: int | None,
    defer_nonterminal_root: bool,
) -> TerminalClassification:
    if not classification.external_eligible or snapshot.pipeline_root_id is None:
        return classification
    if classification.remediation_command is not None:
        # The pipeline root's aggregate alert carries per-source outcomes but no
        # codes, so suppressing this child in its favour would turn "run
        # `aca auth session substack`" into an anonymous `partial`. A dead
        # session is the scheduled pipeline's most likely failure, so the child
        # alert is routed on its own and never waits on the root.
        return classification
    root_status = snapshot.pipeline_root_status
    if root_status in {"queued", "in_progress"}:
        if defer_nonterminal_root:
            raise TerminalClassificationDeferredError
        return replace(
            classification,
            external_routed=False,
            suppression_reason="pipeline_root_aggregates",
        )
    if root_status == "cancelled":
        return classification
    suppress = root_status == "failed"
    if root_status == "completed":
        suppress = _pipeline_result_outcome(snapshot.pipeline_root_result) in {
            "partial",
            "zero_items",
            "failed",
            "unknown",
        } or _fetches_original(operation_id, snapshot.pipeline_root_result)
    if not suppress:
        return classification
    return replace(
        classification,
        external_routed=False,
        suppression_reason="pipeline_root_aggregates",
    )


def _fetches_original(operation_id: int | None, root_result: object) -> bool:
    """Whether the pipeline started this only to read news in the original.

    Pages that can't be read are normal there, and the digest does without them.
    """
    originals = root_result.get("originals") if isinstance(root_result, dict) else None
    return isinstance(originals, dict) and operation_id in originals.get("operation_ids", [])


def _pipeline_result_outcome(result_value: object) -> WorkflowTerminalOutcome:
    try:
        result = PipelineResultV2.model_validate(result_value)
    except (TypeError, ValidationError):
        return "unknown"
    outcome = result.ingestion_summary.outcome
    return outcome if outcome in {"success", "partial", "zero_items", "unknown"} else "unknown"


def _validate_event_identity(event: TerminalEventEvidence) -> None:
    if event.source_kind == "operation":
        WorkflowTerminalEventV1(
            event_id=event.event_id,
            event_key=event.event_key,
            source_kind=event.source_kind,
            operation_id=str(event.operation_id) if event.operation_id is not None else None,
            claim_generation=event.claim_generation,
            terminal_status=cast(
                Literal["completed", "failed", "cancelled"] | None,
                event.terminal_status,
            ),
            occurred_at=event.occurred_at,
        )
        if event.reconciliation_action_id is not None or event.reconciliation_run_id is not None:
            raise ValueError("operation terminal event contains reconciliation identity")
        if event.reconciliation_content_id is not None:
            raise ValueError("operation terminal event contains reconciliation identity")
        return

    if event.source_kind == "system_check":
        # A13 point 8. Without this arm the reconciliation check below raises for
        # any non-operation kind whose reconciliation identity is NULL — and a
        # system check has none. `process_pending_event` catches that ValueError
        # and writes classification_status='rejected' with envelope=None: no
        # delivery, no raise, no error logged as a failure, and the orphan cleanup
        # in the worker then DELETEs the row. The alert reporting that backups are
        # dead would itself have been silently dropped.
        if (
            event.operation_id is not None
            or event.claim_generation is not None
            or event.terminal_status is not None
            or event.reconciliation_action_id is not None
            or event.reconciliation_run_id is not None
            or event.reconciliation_content_id is not None
        ):
            raise ValueError("system check terminal event must carry no workflow identity")
        WorkflowTerminalEventV1(
            event_id=event.event_id,
            event_key=event.event_key,
            source_kind=event.source_kind,
            occurred_at=event.occurred_at,
        )
        return

    if (
        event.operation_id is not None
        or event.claim_generation is not None
        or event.terminal_status is not None
        or event.reconciliation_run_id is None
        or event.reconciliation_content_id is None
    ):
        raise ValueError("reconciliation terminal event identity is incomplete")
    WorkflowTerminalEventV1(
        event_id=event.event_id,
        event_key=event.event_key,
        source_kind=event.source_kind,
        occurred_at=event.occurred_at,
    )
    if event.source_kind == "reconciliation_action":
        if event.reconciliation_action_id is None:
            raise ValueError("reconciliation action event requires action ID")
    elif event.reconciliation_action_id is not None:
        raise ValueError("reconciliation failure event must omit action ID")


def _system_check_snapshot(event_key: str) -> PersistedTerminalSnapshot:
    """Gather the evidence of a system check: its key names a provider, or the manifest."""
    if provider := provider_from_event_key(event_key):
        code = _safe_diagnostic_code(f"{provider}_key_rejected")
        if code is None:
            raise ValueError("system check names an unknown provider")
        return PersistedTerminalSnapshot(system_check_outcome="failed", system_check_codes=(code,))
    return _backup_freshness_snapshot()


def _backup_freshness_snapshot() -> PersistedTerminalSnapshot:
    """Read the backup manifest as this event's committed evidence.

    Classifying on the CURRENT manifest rather than on a condition frozen at
    emission time is deliberate: if a backup succeeded between the worker noticing
    staleness and the classifier running, the alert should describe what is true
    now. The reader is cached and never raises, so this costs nothing on the
    common path and cannot turn a classification into an outage.
    """
    from src.config.settings import get_settings
    from src.services.backup.manifest_reader import BackupFreshnessStatus, read_freshness

    freshness = read_freshness(get_settings())
    code = freshness.diagnostic_code
    outcome: WorkflowTerminalOutcome
    if freshness.status is BackupFreshnessStatus.STALE:
        outcome = "failed"
    elif freshness.status is BackupFreshnessStatus.PARTIAL:
        outcome = "partial"
    elif not freshness.alertable:
        # The condition resolved between emission and classification: a backup
        # landed, or monitoring was turned off. `success` classifies to severity
        # `info`, which is not externally routed, so the event is stored
        # `telemetry_only` and no delivery is created. Mapping this to `unknown`
        # instead would deliver a warning-severity alert carrying an EMPTY `codes`
        # list — an alert asserting a problem it cannot name, about a backup that
        # is fine. A monitor that cries wolf is a monitor operators mute.
        outcome = "success"
    else:
        outcome = "unknown"
    return PersistedTerminalSnapshot(
        system_check_outcome=outcome,
        system_check_codes=(cast(WorkflowAlertDiagnosticCode, code),) if code else (),
        system_check_counts=WorkflowAlertCounts(
            manifest_age_seconds=_bounded_count(freshness.manifest_age_seconds or 0),
            stores_succeeded=_bounded_count(freshness.stores_succeeded),
            stores_failed=_bounded_count(freshness.stores_failed),
            stores_skipped=_bounded_count(freshness.stores_skipped),
        ),
    )


def _operation_type(value: str | None) -> OperationType:
    if value not in _OPERATION_TYPES:
        raise ValueError("persisted operation has no closed workflow type")
    return cast(OperationType, value)


def _safe_diagnostic_code(value: str | None) -> WorkflowAlertDiagnosticCode | None:
    try:
        return _DIAGNOSTIC_CODE_ADAPTER.validate_python(value)
    except ValidationError:
        return None


def _failed_ingestion_codes(
    snapshot: PersistedTerminalSnapshot,
) -> tuple[tuple[WorkflowAlertDiagnosticCode, ...], WorkflowAlertRemediationCommand | None]:
    """Codes of a failed ingestion: `operation_failed` first, then its result's."""

    try:
        result = IngestionResultV2.model_validate(snapshot.result)
    except (TypeError, ValidationError):
        return ("operation_failed",), None
    result_codes, _omitted = _ingestion_codes(result)
    failed: WorkflowAlertDiagnosticCode = "operation_failed"
    codes = tuple(dict.fromkeys((failed, *result_codes)))[:20]
    return codes, _credential_remediation(result.command_key, codes)


def _credential_remediation(
    command_key: str,
    codes: tuple[WorkflowAlertDiagnosticCode, ...],
) -> WorkflowAlertRemediationCommand | None:
    """The closed refresh command for a credential failure, else None.

    The command comes from the persisted `command_key` via the one table the CLI
    and the adapters share. It is never read from a diagnostic message, so no
    source text, URL, or credential value can reach the envelope through it.
    """

    if WORKFLOW_ALERT_CREDENTIAL_CODES.isdisjoint(codes):
        return None
    from src.ingestion.credential_failures import refresh_command_for

    try:
        return _REMEDIATION_COMMAND_ADAPTER.validate_python(refresh_command_for(command_key))
    except ValidationError:
        return None


def _ingestion_codes(
    result: IngestionResultV2,
) -> tuple[tuple[WorkflowAlertDiagnosticCode, ...], int]:
    raw_codes = [
        diagnostic.code
        for diagnostics in (result.errors, result.warnings)
        for diagnostic in diagnostics
    ]
    for source in result.source_outcomes:
        raw_codes.extend(item.code for item in (*source.errors, *source.warnings))
    safe_codes = [code for value in raw_codes if (code := _safe_diagnostic_code(value))]
    unique = tuple(dict.fromkeys(safe_codes))
    declared_omitted = (
        result.errors_omitted
        + result.warnings_omitted
        + sum(item.errors_omitted + item.warnings_omitted for item in result.source_outcomes)
    )
    omitted = declared_omitted + len(raw_codes) - len(unique)
    return unique[:20], _bounded_count(omitted + max(0, len(unique) - 20))


def _content_reference(content_id: int | None) -> tuple[WorkflowAlertResourceReference, ...]:
    if content_id is None or isinstance(content_id, bool) or content_id <= 0:
        raise ValueError("reconciliation event requires a positive content ID")
    return (WorkflowAlertResourceReference(type="content", id=str(content_id)),)


def _content_references(
    values: list[int],
) -> tuple[tuple[WorkflowAlertResourceReference, ...], int]:
    identifiers = tuple(
        dict.fromkeys(
            value for value in values if not isinstance(value, bool) and 0 < value <= _MAX_COUNT
        )
    )
    selected = identifiers[:20]
    return (
        tuple(WorkflowAlertResourceReference(type="content", id=str(value)) for value in selected),
        _bounded_count(len(identifiers) - len(selected)),
    )


def _bounded_count(value: int) -> int:
    return min(max(value, 0), _MAX_COUNT)
