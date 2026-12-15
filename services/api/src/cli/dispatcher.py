import asyncio
from typing import cast

from ..config.lifespan import open_resources
from ..datasources.postgresql.repositories.dispatcher import DispatchRepository
from ..datasources.postgresql.repositories.registry import RegistryCatalogRepository
from ..datasources.redis.repositories.registry import RedisInstanceRegistry
from ..services.dispatcher import Dispatcher
from ..types.protocols.registry import RegistryRedis


async def dispatch_once() -> None:
    async with open_resources() as resources:
        dispatcher = Dispatcher(
            repository=DispatchRepository(sessions=resources.sessions),
            registry=RedisInstanceRegistry(
                redis_runtime=cast(RegistryRedis, resources.redis_runtime)
            ),
            catalog=RegistryCatalogRepository(sessions=resources.sessions),
        )
        await dispatcher.run_once()


def main() -> None:
    # Explicit operator invocation until the scheduler and recovery loop exist.
    asyncio.run(dispatch_once())
