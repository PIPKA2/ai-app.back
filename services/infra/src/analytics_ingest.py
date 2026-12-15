"""Independent analytics ingestion; no PostgreSQL or Gateway dependency."""

import asyncio
import json
import logging
import signal
from datetime import UTC
from typing import TYPE_CHECKING, Self

from ai_clickhouse.connection import ClickHouseConnection
from ai_config.base import BSettings
from ai_config.options import ClickHouseOptions, RabbitMQOptions
from ai_rabbitmq.connection import RabbitMQConnection
from ai_types.dtos.v1.analytics import (
    AnalyticsEvent,
    BillingEvent,
    GenerationEvent,
    ProviderCostEvent,
    ProviderHealthEvent,
    validate_analytics_event,
)
from pydantic import Field, SecretStr

if TYPE_CHECKING:
    from aio_pika.abc import AbstractIncomingMessage, AbstractQueue

logger = logging.getLogger(__name__)

QUEUE = "generation.analytics.v1"
EVENT_EXCHANGE = "generation.events.v1"
TABLE = "analytics.domain_events"
COLUMNS = (
    "event_id",
    "event_type",
    "schema_version",
    "occurred_at",
    "generation_id",
    "attempt_id",
    "model_id",
    "operation",
    "status",
    "state_version",
    "terminal_user_ref",
    "terminal_model_id",
    "terminal_provider_id",
    "terminal_account_id",
    "terminal_operation",
    "quoted_credits",
    "captured_credits",
    "queue_latency_ms",
    "duration_ms",
    "attempt_duration_ms",
    "terminal_error_code",
)
BILLING_TABLE = "analytics.billing_events"
BILLING_COLUMNS = (
    "event_id",
    "event_type",
    "schema_version",
    "occurred_at",
    "wallet_id",
    "user_ref",
    "generation_id",
    "entry_type",
    "unit",
    "delta_available",
    "delta_reserved",
    "available_after",
    "reserved_after",
)
COST_TABLE = "analytics.provider_cost_events"
COST_COLUMNS = (
    "event_id",
    "occurred_at",
    "provider_id",
    "account_id",
    "generation_id",
    "attempt_id",
    "cost_kind",
    "amount",
    "unit",
)
HEALTH_TABLE = "analytics.provider_health_events"
HEALTH_COLUMNS = (
    "event_id",
    "occurred_at",
    "provider_id",
    "account_id",
    "available",
    "balance",
    "unit",
    "cooldown_until",
)
MAX_BODY_BYTES = 8192
BATCH_SIZE = 500
FLUSH_SECONDS = 1.0
MAX_RETRY_SECONDS = 30


class AnalyticsConfig(BSettings):
    clickhouse_host: str = Field(min_length=1)
    clickhouse_user: str = Field(min_length=1)
    clickhouse_password: SecretStr = Field(min_length=1)
    clickhouse_port: int = Field(default=8123, ge=1, le=65535)
    clickhouse_secure: bool = False
    rabbitmq_host: str = Field(min_length=1)
    rabbitmq_user: str = Field(min_length=1)
    rabbitmq_password: SecretStr = Field(min_length=1)
    rabbitmq_port: int = Field(default=5672, ge=1, le=65535)
    rabbitmq_vhost: str = "/"
    rabbitmq_ssl: bool = False

    @classmethod
    def from_env(cls) -> Self:
        return cls()  # type: ignore[call-arg]  # BaseSettings loads required fields from env.

    @property
    def clickhouse(self) -> ClickHouseOptions:
        return ClickHouseOptions(
            host=self.clickhouse_host,
            port=self.clickhouse_port,
            database="analytics",
            username=self.clickhouse_user,
            password=self.clickhouse_password,
            secure=self.clickhouse_secure,
        )

    @property
    def rabbitmq(self) -> RabbitMQOptions:
        return RabbitMQOptions(
            host=self.rabbitmq_host,
            port=self.rabbitmq_port,
            username=self.rabbitmq_user,
            password=self.rabbitmq_password,
            virtualhost=self.rabbitmq_vhost,
            ssl=self.rabbitmq_ssl,
        )


def decode(message: "AbstractIncomingMessage") -> AnalyticsEvent:
    if (
        len(message.body) > MAX_BODY_BYTES
        or message.content_type != "application/json"
        or message.exchange != EVENT_EXCHANGE
    ):
        raise ValueError("Invalid analytics envelope")
    payload = json.loads(message.body)
    if (
        not isinstance(payload, dict)
        or type(payload.get("schema_version")) is not int
        or not isinstance(payload.get("occurred_at"), str)
    ):
        raise ValueError("Invalid analytics schema")
    event = validate_analytics_event(payload)
    if message.message_id != str(event.event_id) or message.routing_key != event.event_type:
        raise ValueError("Invalid analytics identity")
    return event


def row(event: GenerationEvent) -> list[object]:
    terminal = event.terminal
    return [
        event.event_id,
        event.event_type,
        event.schema_version,
        event.occurred_at.astimezone(UTC),
        event.generation_id,
        event.attempt_id,
        event.model_id,
        event.operation or "",
        event.status,
        event.state_version,
        terminal.user_ref if terminal else None,
        terminal.model_id if terminal else None,
        terminal.provider_id if terminal else None,
        terminal.account_id if terminal else None,
        terminal.operation if terminal else None,
        terminal.quoted_credits if terminal else None,
        terminal.captured_credits if terminal else None,
        terminal.queue_latency_ms if terminal else None,
        terminal.duration_ms if terminal else None,
        terminal.attempt_duration_ms if terminal else None,
        terminal.error_code if terminal else None,
    ]


def billing_row(event: BillingEvent) -> list[object]:
    return [
        event.event_id,
        event.event_type,
        event.schema_version,
        event.occurred_at.astimezone(UTC),
        event.wallet_id,
        event.user_ref,
        event.generation_id,
        event.entry_type,
        event.unit,
        event.delta_available,
        event.delta_reserved,
        event.available_after,
        event.reserved_after,
    ]


def cost_row(event: ProviderCostEvent) -> list[object]:
    return [
        event.event_id,
        event.occurred_at.astimezone(UTC),
        event.provider_id,
        event.account_id,
        event.generation_id,
        event.attempt_id,
        event.cost_kind,
        event.amount,
        event.unit,
    ]


def health_row(event: ProviderHealthEvent) -> list[object]:
    return [
        event.event_id,
        event.occurred_at.astimezone(UTC),
        event.provider_id,
        event.account_id,
        event.available,
        event.balance,
        event.unit,
        event.cooldown_until.astimezone(UTC) if event.cooldown_until else None,
    ]


class AnalyticsWriter:
    def __init__(self, *, connection: ClickHouseConnection) -> None:
        self._connection = connection

    async def insert(self, events: list[AnalyticsEvent]) -> None:
        # A fresh connection after failure allows recovery from server restarts.
        # No asynchronous insert: ACK depends on a synchronous insert response.
        async with self._connection.open() as client:
            generations = [row(event) for event in events if isinstance(event, GenerationEvent)]
            billing = [billing_row(event) for event in events if isinstance(event, BillingEvent)]
            costs = [cost_row(event) for event in events if isinstance(event, ProviderCostEvent)]
            health = [
                health_row(event) for event in events if isinstance(event, ProviderHealthEvent)
            ]
            # A partial multi-table insert is safe to replay: each table uses
            # stable event IDs and exact report queries.
            if generations:
                await client.insert(
                    TABLE, generations, column_names=list(COLUMNS), settings={"async_insert": 0}
                )
            if billing:
                await client.insert(
                    BILLING_TABLE,
                    billing,
                    column_names=list(BILLING_COLUMNS),
                    settings={"async_insert": 0},
                )
            for table, columns, data in (
                (COST_TABLE, COST_COLUMNS, costs),
                (HEALTH_TABLE, HEALTH_COLUMNS, health),
            ):
                if data:
                    await client.insert(
                        table, data, column_names=list(columns), settings={"async_insert": 0}
                    )


class AnalyticsConsumer:
    def __init__(self, *, writer: AnalyticsWriter) -> None:
        self._writer = writer

    async def collect(
        self, queue: "AbstractQueue", stop: asyncio.Event
    ) -> list[tuple["AbstractIncomingMessage", AnalyticsEvent]]:
        batch: list[tuple[AbstractIncomingMessage, AnalyticsEvent]] = []
        deadline = asyncio.get_running_loop().time() + FLUSH_SECONDS
        for _ in range(BATCH_SIZE):
            if stop.is_set() or asyncio.get_running_loop().time() >= deadline:
                break
            message = await queue.get(fail=False, no_ack=False, timeout=5)
            if message is None:
                break
            try:
                event = decode(message)
            except (ValueError, TypeError, UnicodeError, RecursionError):
                # Provision the quarantine DLQ before enabling this consumer.
                # Never log raw message bodies or Pydantic error input values.
                logger.warning("Invalid analytics event rejected")
                await message.reject(requeue=False)
            else:
                batch.append((message, event))
        return batch

    async def flush(
        self,
        batch: list[tuple["AbstractIncomingMessage", AnalyticsEvent]],
        stop: asyncio.Event,
    ) -> None:
        if not batch:
            return
        events = [event for _, event in batch]
        delay = 1
        while not stop.is_set():
            try:
                await self._writer.insert(events)
            except Exception as error:
                # Hold this bounded unacknowledged batch during a CH outage.
                # No repeated NACK loop that exhausts quorum delivery limits.
                logger.warning("Analytics insert deferred: %s", type(error).__name__)
                await wait(stop, delay)
                delay = min(delay * 2, MAX_RETRY_SECONDS)
            else:
                for message, _ in batch:
                    await message.ack()
                return
        # Closing the channel returns unacknowledged messages to the broker.

    async def run(self, queue: "AbstractQueue", stop: asyncio.Event) -> None:
        while not stop.is_set():
            batch = await self.collect(queue, stop)
            if batch:
                await self.flush(batch, stop)
            else:
                await wait(stop, FLUSH_SECONDS)


async def wait(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass


async def run() -> None:
    config = AnalyticsConfig.from_env()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    consumer = AnalyticsConsumer(
        writer=AnalyticsWriter(connection=ClickHouseConnection(options=config.clickhouse))
    )
    async with RabbitMQConnection(options=config.rabbitmq).open() as connection:
        async with connection.channel() as channel:
            queue = await channel.get_queue(QUEUE, ensure=False)
            await consumer.run(queue, stop)


def main() -> None:
    try:
        asyncio.run(run())
    except Exception as error:
        raise SystemExit(f"Analytics consumer stopped: {type(error).__name__}") from None


if __name__ == "__main__":
    main()
