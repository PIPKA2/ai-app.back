from collections.abc import Mapping
from uuid import uuid4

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
) -> None:
    event_id = uuid4()
    event = {
        "event_id": str(event_id),
        "schema_version": 1,
        "generation_id": str(params["generation_id"]),
        "attempt_id": str(params["attempt_id"]),
        "state_version": version,
        "status": status,
    }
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
