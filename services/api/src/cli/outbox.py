import asyncio

from ai_rabbitmq.connection import RabbitMQConnection

from libs.datasources.postgresql.connection import PostgreSQLConnection
from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ..clients.outbox import ConfirmedOutboxPublisher
from ..config.outbox import OutboxConfig
from ..datasources.postgresql.repositories.outbox import OutboxRepository
from ..services.outbox import OutboxRelay
from ..types.dataclasses.outbox import RelayResult


async def relay_once() -> RelayResult:
    config = OutboxConfig()  # type: ignore[call-arg]  # Loaded from runtime environment.
    async with PostgreSQLConnection(options=config.postgres).open() as engine:
        async with RabbitMQConnection(options=config.rabbitmq).open() as connection:
            async with connection.channel(
                publisher_confirms=True, on_return_raises=True
            ) as channel:
                relay = OutboxRelay(
                    repository=OutboxRepository(sessions=PostgreSQLSessionFactory(engine=engine)),
                    publisher=ConfirmedOutboxPublisher(channel=channel),
                )
                return await relay.run_once()


def main() -> None:
    # Explicit operator invocation until durable consumers are available.
    try:
        result = asyncio.run(relay_once())
    except Exception:
        raise SystemExit("Outbox relay failed; unpublished rows retained") from None
    print(f"confirmed={result.confirmed} deferred={result.deferred} lost={result.lost}")
    if result.deferred or result.lost:
        raise SystemExit(1)
