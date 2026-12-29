"""PostgreSQL evidence: a rejected API key becomes exactly one readable ntfy message.

Only the alert receiver is replaced. The recorder, constraints, classifier,
telemetry emitter, outbox, sink and diagnostic route are the real ones.
"""

from __future__ import annotations

import importlib.util
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from types import SimpleNamespace

import anthropic
import asyncpg
import httpx
import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI
from sqlalchemy.orm import sessionmaker

from src.api.dependencies import verify_admin_key
from src.api.operation_routes import router as operation_router
from src.config.models import Provider
from src.services import provider_key_alert
from src.services.alert_sinks import WebhookAlertSink
from tests.integration.test_credential_failure_alert_end_to_end import _webhook_alert_settings
from tests.real_ingestion.harness import _asyncpg_dsn

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_a_rejected_key_is_delivered_once_and_names_the_provider(
    test_engine, monkeypatch
) -> None:
    from src.queue import worker

    received: list[httpx.Request] = []

    def receiver(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(200)

    async def public_address(_host: str, _port: int) -> tuple[str, ...]:
        return ("93.184.216.34",)

    def build_sink(settings: SimpleNamespace) -> WebhookAlertSink:
        return WebhookAlertSink(
            endpoint=settings.workflow_alert_webhook_endpoint,
            allowed_hosts=settings.get_workflow_alert_allowed_hosts(),
            secret=None,
            timeout_seconds=1,
            max_retry_after_seconds=3600,
            client=httpx.AsyncClient(transport=httpx.MockTransport(receiver)),
            resolver=public_address,
            payload_format="ntfy",
        )

    factory = sessionmaker(bind=test_engine, expire_on_commit=False)

    @contextmanager
    def get_db():
        with factory() as db:
            yield db

    monkeypatch.setattr("src.storage.database.get_db", get_db)
    monkeypatch.setattr("src.storage.database.get_engine", lambda: test_engine)
    monkeypatch.setattr(worker, "_build_workflow_alert_sink", build_sink)
    response = httpx.Response(401, request=httpx.Request("POST", "https://api.anthropic.com"))
    error = anthropic.AuthenticationError("invalid x-api-key SECRET", response=response, body=None)

    conn = await asyncpg.connect(_asyncpg_dsn(test_engine))
    mine = "system_check:provider_key:anthropic:%"
    try:
        # Two processes meeting the same bad key
        for _ in range(2):
            monkeypatch.setattr(provider_key_alert, "_recorded", set())
            await provider_key_alert.alert_if_key_rejected(Provider.ANTHROPIC, error)
        for _ in range(2):
            await worker._run_workflow_alert_maintenance_tick(
                conn, alert_settings=_webhook_alert_settings(), evaluate_freshness=False
            )

        (event,) = await conn.fetch(
            "SELECT * FROM workflow_terminal_events WHERE event_key LIKE $1", mine
        )
        assert event["classification_status"] == "ready"
        assert event["telemetry_emitted_at"] is not None
        (message,) = [r for r in received if str(event["id"]) in r.headers["Click"]]
        assert message.headers["Title"] == "aca: Anthropic rejected its API key"
        assert message.headers["Priority"] == "high"
        assert "anthropic_key_rejected" in message.content.decode()
        assert "SECRET" not in message.content.decode()

        app = FastAPI()
        app.include_router(operation_router)
        app.dependency_overrides[verify_admin_key] = lambda: "admin"

        @asynccontextmanager
        async def queue_connection(*_args, **_kwargs):
            yield conn

        monkeypatch.setattr(
            "src.api.operation_routes.queue_setup._queue_connection", queue_connection
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="https://ops.example.com"
        ) as client:
            diagnostic = await client.get(httpx.URL(message.headers["Click"]).path)
        assert diagnostic.status_code == 200, diagnostic.text
        assert diagnostic.json()["source_kind"] == "system_check"
    finally:
        await conn.execute(
            "DELETE FROM workflow_alert_deliveries WHERE event_id IN "
            "(SELECT id FROM workflow_terminal_events WHERE event_key LIKE $1)",
            mine,
        )
        await conn.execute("DELETE FROM workflow_terminal_events WHERE event_key LIKE $1", mine)
        await conn.close()


def test_migration_round_trips_and_a_downgrade_removes_only_key_alerts(test_engine) -> None:
    (path,) = Path("alembic/versions").glob("*_admit_provider_key_alerts.py")
    spec = importlib.util.spec_from_file_location("provider_key_alert_migration", path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    backup, key_alert = "system_check:backup_freshness:7", "system_check:provider_key:google_ai:7"
    insert = sa.text(
        "INSERT INTO workflow_terminal_events (event_key, source_kind, occurred_at) "
        "VALUES (:key, 'system_check', NOW())"
    )
    present = sa.text("SELECT event_key FROM workflow_terminal_events WHERE event_key LIKE '%7'")

    with test_engine.connect() as connection:
        transaction = connection.begin()
        try:
            migration.op = Operations(MigrationContext.configure(connection))
            connection.execute(insert, [{"key": backup}, {"key": key_alert}])
            migration.downgrade()
            assert connection.execute(present).scalars().all() == [backup]
            with pytest.raises(sa.exc.IntegrityError), connection.begin_nested():
                connection.execute(insert, {"key": key_alert})
            migration.upgrade()
            connection.execute(insert, {"key": key_alert})
            with pytest.raises(sa.exc.IntegrityError), connection.begin_nested():
                connection.execute(insert, {"key": "system_check:provider_key:Bad Name:7"})
        finally:
            transaction.rollback()
