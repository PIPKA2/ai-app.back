from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from redis.asyncio import Redis


@dataclass(frozen=True, slots=True)
class RedisOptions:
    host: str
    password: str = field(repr=False)
    port: int = 6379
    max_connections: int = 50
    timeout: float = 3.0
    ssl: bool = False


class RedisConnection:
    def __init__(self, *, options: RedisOptions) -> None:
        self._options = options

    @asynccontextmanager
    async def open(self) -> AsyncIterator["Redis"]:
        from redis.asyncio import Redis

        options = self._options
        client = Redis(
            host=options.host, port=options.port, password=options.password,
            max_connections=options.max_connections,
            socket_connect_timeout=options.timeout, socket_timeout=options.timeout,
            ssl=options.ssl, decode_responses=False,
        )
        try:
            yield client
        finally:
            await client.aclose()
