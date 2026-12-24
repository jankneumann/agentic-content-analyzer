"""Only the gx-10 container that holds the credentials may claim jobs."""

from __future__ import annotations

import asyncio
import importlib
from unittest.mock import AsyncMock

import pytest

from src.queue import worker


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("role", "claims"),
    [(None, True), ("worker", True), ("scheduler", False), ("maintenance", False)],
)
async def test_only_the_worker_role_claims_jobs(
    monkeypatch: pytest.MonkeyPatch, role: str | None, claims: bool
) -> None:
    connection = AsyncMock()
    monkeypatch.setattr(worker.asyncpg, "connect", AsyncMock(return_value=connection))
    monkeypatch.setattr("src.queue.setup.ensure_queue_schema_compatible", AsyncMock())
    # src.config re-exports a `settings` instance that hides the module's name.
    settings_module = importlib.import_module("src.config.settings")
    settings = settings_module.get_settings().model_copy(update={"gx10_process_role": role})
    monkeypatch.setattr(settings_module, "get_settings", lambda: settings)
    ticks = AsyncMock(return_value=0)
    for name in dir(worker):
        if name.startswith("_run_") and name.endswith("_tick"):
            monkeypatch.setattr(worker, name, ticks)
    claim = AsyncMock(return_value=[])
    monkeypatch.setattr(worker, "_claim_jobs", claim)

    task = asyncio.create_task(worker.run_worker(poll_interval=0.01))
    await asyncio.sleep(0.1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert claim.await_count > 0 if claims else claim.await_count == 0
    # Every role still shares the maintenance work.
    assert ticks.await_count > 0
