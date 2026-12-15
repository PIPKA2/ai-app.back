from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aio_pika.abc import AbstractRobustConnection


from ai_config.options import RabbitMQOptions


class RabbitMQConnection:
    def __init__(self, *, options: RabbitMQOptions) -> None:
        self._options = options

    @asynccontextmanager
    async def open(self) -> AsyncIterator["AbstractRobustConnection"]:
        import aio_pika

        options = self._options
        connection = await aio_pika.connect_robust(
            host=options.host,
            port=options.port,
            login=options.username,
            password=options.password.get_secret_value(),
            virtualhost=options.virtualhost,
            ssl=options.ssl,
            timeout=options.timeout,
            # aio-pika serializes extra kwargs into the URL query. Its default
            # fail-fast is enabled; passing a bool breaks yarl URL construction.
        )
        try:
            yield connection
        finally:
            await connection.close()
