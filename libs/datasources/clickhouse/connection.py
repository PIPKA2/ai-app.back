from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from clickhouse_connect.driver.asyncclient import AsyncClient


from ai_config.options import ClickHouseOptions


class ClickHouseConnection:
    def __init__(self, *, options: ClickHouseOptions) -> None:
        self._options = options

    @asynccontextmanager
    async def open(self) -> AsyncIterator["AsyncClient"]:
        import clickhouse_connect

        options = self._options
        client = await clickhouse_connect.get_async_client(
            host=options.host,
            port=options.port,
            database=options.database,
            username=options.username,
            password=options.password.get_secret_value(),
            secure=options.secure,
            connect_timeout=options.timeout,
            send_receive_timeout=30,
            executor_threads=4,
        )
        try:
            yield client
        finally:
            await client.close()
