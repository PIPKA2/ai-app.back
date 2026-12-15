from collections.abc import Mapping
from uuid import uuid4

from ai_types.dtos.v1.analytics import TerminalGenerationFacts
from sqlalchemy.ext.asyncio import AsyncSession

from ....config.constants import OUTBOX_EVENT_EXCHANGE
from .. import queries


async def append_attempt_event(
    session: AsyncSession,
    *,
    params: Mapping[str, object],
    version: int,
    event_type: str,
    status: str,
    terminal: TerminalGenerationFacts | None = None,
) -> None:
    event_id = uuid4()
    event: dict[str, object] = {
        "event_id": str(event_id),
        "schema_version": 2 if terminal is not None else 1,
        "generation_id": str(params["generation_id"]),
        "attempt_id": str(params["attempt_id"]),
        "state_version": version,
        "status": status,
    }
    if terminal is not None:
        event["terminal"] = terminal.model_dump(mode="json", exclude_none=True)
    data = {
        **params,
        "id": event_id,
        "state_version": version,
        "event_type": event_type,
        "payload": event,
    }
    await session.execute(queries.INTENT_EVENT, data)
    await session.execute(
        queries.DISPATCH_OUTBOX,
        {**data, "exchange": OUTBOX_EVENT_EXCHANGE, "routing_key": event_type},
    )
