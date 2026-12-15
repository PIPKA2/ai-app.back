import asyncio
import signal
from typing import cast

from ai_rabbitmq.connection import RabbitMQConnection
from ai_redis.connection import RedisConnection

from libs.datasources.postgresql.connection import PostgreSQLConnection
from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ..clients.outbox import ConfirmedOutboxPublisher
from ..config.constants import ATTEMPT_RECOVERY_BATCH_SIZE
from ..config.runtime import ControlRuntimeConfig
from ..datasources.postgresql.repositories.dispatcher import DispatchRepository
from ..datasources.postgresql.repositories.outbox import OutboxRepository
from ..datasources.postgresql.repositories.registry import RegistryCatalogRepository
from ..datasources.postgresql.repositories.reserved_recovery import PostgreSQLReservedRecovery
from ..datasources.postgresql.repositories.submit_intents import PostgreSQLSubmitIntents
from ..datasources.postgresql.uow import SettlementUnitOfWorkFactory
from ..datasources.redis.repositories.registry import RedisInstanceRegistry
from ..services.control_runtime import ControlRuntime, RuntimeJob
from ..services.dispatcher import Dispatcher
from ..services.outbox import OutboxRelay
from ..services.settlement import SettlementService
from ..types.protocols.registry import RegistryRedis


async def run() -> None:
    config = ControlRuntimeConfig()  # type: ignore[call-arg]
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    signals = (signal.SIGINT, signal.SIGTERM)
    installed = []
    try:
        for signum in signals:
            loop.add_signal_handler(signum, stop.set)
            installed.append(signum)
        async with (
            PostgreSQLConnection(options=config.postgres).open() as engine,
            RedisConnection(options=config.redis_runtime).open() as redis,
            RabbitMQConnection(options=config.rabbitmq).open() as connection,
            connection.channel(publisher_confirms=True, on_return_raises=True) as channel,
        ):
            sessions = PostgreSQLSessionFactory(engine=engine)
            dispatcher = Dispatcher(
                repository=DispatchRepository(sessions=sessions),
                registry=RedisInstanceRegistry(redis_runtime=cast(RegistryRedis, redis)),
                catalog=RegistryCatalogRepository(sessions=sessions),
            )
            relay = OutboxRelay(
                repository=OutboxRepository(sessions=sessions),
                publisher=ConfirmedOutboxPublisher(channel=channel),
            )
            intents = PostgreSQLSubmitIntents(sessions=sessions)
            reserved = PostgreSQLReservedRecovery(sessions=sessions)
            settlement = SettlementService(uow=SettlementUnitOfWorkFactory(sessions=sessions))

            async def recover() -> None:
                await intents.quarantine_expired(limit=ATTEMPT_RECOVERY_BATCH_SIZE)
                await reserved.recover_expired(limit=ATTEMPT_RECOVERY_BATCH_SIZE)

            runtime = ControlRuntime(
                jobs=(
                    RuntimeJob("dispatch", dispatcher.run_once, config.dispatch_interval),
                    RuntimeJob("outbox", relay.run_once, config.outbox_interval),
                    RuntimeJob("recovery", recover, config.recovery_interval),
                    RuntimeJob("settlement", settlement.run_once, config.settlement_interval),
                )
            )
            await runtime.run(stop=stop)
    finally:
        for signum in installed:
            loop.remove_signal_handler(signum)


def main() -> None:
    try:
        asyncio.run(run())
    except Exception:
        raise SystemExit("Control runtime stopped; inspect durable state and job logs") from None
