from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True, kw_only=True)
class OutboxMessage:
    id: UUID

    aggregate_id: UUID

    event_type: str

    exchange_name: str

    routing_key: str

    payload: dict[str, object] = field(repr=False)

    created_at: datetime | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class OutboxLease(OutboxMessage):
    lease_token: UUID
    publish_attempts: int


@dataclass(frozen=True, slots=True, kw_only=True)
class RelayResult:
    confirmed: int

    deferred: int

    lost: int
