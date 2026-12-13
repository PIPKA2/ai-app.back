from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aio_pika.abc import AbstractRobustConnection


@dataclass(frozen=True, slots=True)
class RabbitMQOptions:
    host: str
    username: str
    password: str = field(repr=False)
    port: int = 5672
    virtualhost: str = "/"
    ssl: bool = False
    timeout: float = 5.0


class RabbitMQConnection:
    def __init__(self, *, options: RabbitMQOptions) -> None:
        self._options = options

    @asynccontextmanager
    async def open(self) -> AsyncIterator["AbstractRobustConnection"]:
        import aio_pika

        options = self._options
        connection = await aio_pika.connect_robust(
            host=options.host, port=options.port, login=options.username,
            password=options.password, virtualhost=options.virtualhost,
            ssl=options.ssl, timeout=options.timeout, fail_fast=True,
        )
        try:
            yield connection
        finally:
            await connection.close()
