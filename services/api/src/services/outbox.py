import asyncio
import json
import logging

from ai_types.dtos.v1.analytics import validate_analytics_event
from ai_types.dtos.v1.messages import SubmitCommand

from ..config.constants import (
    OUTBOX_BATCH_SIZE,
    OUTBOX_COMMAND_EXCHANGE,
    OUTBOX_EVENT_EXCHANGE,
    OUTBOX_EVENT_TYPES,
    OUTBOX_MAX_BACKOFF_EXPONENT,
    OUTBOX_MAX_BODY_BYTES,
    OUTBOX_PUBLISH_TIMEOUT,
    OUTBOX_RETRY_BASE_SECONDS,
    OUTBOX_RETRY_MAX_SECONDS,
)
from ..errors.outbox import InvalidOutboxMessage, OutboxPublishFailed
from ..types.dataclasses.outbox import OutboxLease, OutboxMessage, RelayResult
from ..types.protocols.outbox import OutboxPublisherProtocol, OutboxRepositoryProtocol

logger = logging.getLogger(__name__)


class OutboxRelay:
    def __init__(
        self, *, repository: OutboxRepositoryProtocol, publisher: OutboxPublisherProtocol
    ) -> None:
        self._repository = repository
        self._publisher = publisher

    @staticmethod
    def _body(lease: OutboxMessage) -> bytes:
        # Never turn a row into an arbitrary AMQP route. The message identity
        # must match the durable outbox ID on every delivery.
        payload = lease.payload
        try:
            if lease.exchange_name == OUTBOX_COMMAND_EXCHANGE:
                command = SubmitCommand.model_validate(lease.payload)
                if (
                    lease.event_type != command.type
                    or command.message_id != lease.id
                    or command.generation_id != lease.aggregate_id
                    or command.correlation_id != lease.aggregate_id
                    or lease.routing_key != f"generation.{command.provider}.v1"
                ):
                    raise InvalidOutboxMessage()
            elif lease.exchange_name == OUTBOX_EVENT_EXCHANGE:
                aggregate_field = {
                    "billing.ledger.recorded": "wallet_id",
                    "provider.cost.recorded": "attempt_id",
                    "provider.health.observed": "account_id",
                }.get(lease.event_type, "generation_id")
                if (
                    lease.event_type not in OUTBOX_EVENT_TYPES
                    or lease.routing_key != lease.event_type
                    or lease.payload.get("event_id") != str(lease.id)
                    or lease.payload.get(aggregate_field) != str(lease.aggregate_id)
                    or type(lease.payload.get("schema_version")) is not int
                    or lease.payload["schema_version"] != 1
                    or lease.created_at is None
                    or "occurred_at" in lease.payload
                    or "event_type" in lease.payload
                ):
                    raise InvalidOutboxMessage()
                event = validate_analytics_event(
                    {
                        **lease.payload,
                        "occurred_at": lease.created_at,
                        "event_type": lease.event_type,
                    }
                )
                payload = event.model_dump(mode="json", exclude_none=True)
            else:
                raise InvalidOutboxMessage()
            body = json.dumps(
                payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
        except (ValueError, TypeError, AttributeError):
            raise InvalidOutboxMessage() from None
        if len(body) > OUTBOX_MAX_BODY_BYTES:
            raise InvalidOutboxMessage()
        return body

    @staticmethod
    def _delay(lease: OutboxLease) -> int:
        exponent = min(max(lease.publish_attempts - 1, 0), OUTBOX_MAX_BACKOFF_EXPONENT)
        return min(OUTBOX_RETRY_BASE_SECONDS * (1 << exponent), OUTBOX_RETRY_MAX_SECONDS)

    async def run_once(self) -> RelayResult:
        confirmed = deferred = lost = 0
        for _ in range(OUTBOX_BATCH_SIZE):
            lease = await self._repository.claim()
            if lease is None:
                break
            try:
                body = self._body(lease)
                async with asyncio.timeout(OUTBOX_PUBLISH_TIMEOUT):
                    await self._publisher.publish(lease=lease, body=body)
            except (InvalidOutboxMessage, OutboxPublishFailed, TimeoutError) as error:
                logger.warning(
                    "Outbox publication deferred: id=%s attempt=%s reason=%s",
                    lease.id,
                    lease.publish_attempts,
                    type(error).__name__,
                )
                if await self._repository.defer(lease=lease, delay=self._delay(lease)):
                    deferred += 1
                else:
                    lost += 1
            else:
                # If the DB update fails after the ACK, keep the durable row.
                # A later lease can publish it again with the SAME message ID.
                if await self._repository.confirm(lease=lease):
                    confirmed += 1
                else:
                    lost += 1
        return RelayResult(confirmed=confirmed, deferred=deferred, lost=lost)
