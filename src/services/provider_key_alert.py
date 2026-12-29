"""Alert once a day per provider that refuses its API key.

Another provider's model usually answers instead, so the run succeeds and nothing
else reports the problem. The alert goes through the same durable outbox as every
other alert (``workflow_terminal_events``); worker maintenance delivers it.
"""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime

from sqlalchemy import text

from src.config.models import Provider
from src.contracts.workflow_alert_models import SYSTEM_CHECK_EVENT_KEY_PATTERNS
from src.services.model_errors import key_was_rejected
from src.utils.logging import get_logger

logger = get_logger(__name__)

_DAY_SECONDS = 24 * 3600
#: Providers used with an API key. Each has a ``<provider>_key_rejected`` alert code.
ALERTED_PROVIDERS = frozenset(
    {
        Provider.ANTHROPIC,
        Provider.CLOUDFLARE,
        Provider.GOOGLE_AI,
        Provider.OPENAI,
        Provider.TYPESAFE,
        Provider.XAI,
    }
)
# What this process already recorded: a run can meet the same bad key hundreds of times
_recorded: set[str] = set()


def event_key_for(provider: Provider, moment: datetime) -> str:
    """Return the same key for a provider all day (UTC), so one alert goes out per day."""
    now = int(moment.timestamp())
    return f"system_check:provider_key:{provider.value}:{now - now % _DAY_SECONDS}"


def provider_from_event_key(event_key: str) -> str | None:
    """Return the provider a key alert is about, or None for any other event."""
    if re.fullmatch(SYSTEM_CHECK_EVENT_KEY_PATTERNS["system.provider_key"], event_key) is None:
        return None
    return event_key.split(":")[2]


async def alert_if_key_rejected(provider: Provider, error: Exception) -> None:
    """Async form of ``alert_if_key_rejected_sync``; the database call runs in a thread."""
    if key_was_rejected(error):
        await asyncio.to_thread(alert_if_key_rejected_sync, provider, error)


def alert_if_key_rejected_sync(provider: Provider, error: Exception) -> None:
    """Record an alert if ``error`` means the provider refused its key. Never raises."""
    if provider not in ALERTED_PROVIDERS or not key_was_rejected(error):
        return
    moment = datetime.now(UTC)
    event_key = event_key_for(provider, moment)
    if event_key in _recorded:
        return
    try:
        _record(event_key, moment)
    except Exception:
        logger.exception("Could not record the alert for the rejected %s key", provider.value)
        return
    _recorded.add(event_key)
    logger.error("%s rejected its API key; replace it", provider.value)


def _record(event_key: str, moment: datetime) -> None:
    """Commit on a connection of its own, so the caller's rollback can't undo the alert."""
    from src.storage.database import get_engine

    with get_engine().begin() as connection:
        connection.execute(
            text(
                "INSERT INTO workflow_terminal_events (event_key, source_kind, occurred_at) "
                "VALUES (:event_key, 'system_check', :occurred_at) "
                "ON CONFLICT (event_key) DO NOTHING"
            ),
            {"event_key": event_key, "occurred_at": moment},
        )
