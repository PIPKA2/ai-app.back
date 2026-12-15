from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from redis.asyncio import Redis


from ai_config.options import RedisOptions


class RedisConnection:
    def __init__(self, *, options: RedisOptions) -> None:
        self._options = options

    @asynccontextmanager
    async def open(self) -> AsyncIterator["Redis"]:
        from redis.asyncio import Redis

        options = self._options
        client = Redis(
            host=options.host,
            port=options.port,
            password=options.password.get_secret_value(),
            max_connections=options.max_connections,
            socket_connect_timeout=options.timeout,
            socket_timeout=options.timeout,
            ssl=options.ssl,
            decode_responses=False,
        )
        try:
            yield client
        finally:
            await client.aclose()
