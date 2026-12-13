from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from clickhouse_connect.driver.asyncclient import AsyncClient


@dataclass(frozen=True, slots=True)
class ClickHouseOptions:
    host: str
    database: str
    username: str
    password: str = field(repr=False)
    port: int = 8123
    secure: bool = False
    timeout: int = 5


class ClickHouseConnection:
    def __init__(self, *, options: ClickHouseOptions) -> None:
        self._options = options

    @asynccontextmanager
    async def open(self) -> AsyncIterator["AsyncClient"]:
        import clickhouse_connect

        options = self._options
        client = await clickhouse_connect.get_async_client(
            host=options.host, port=options.port, database=options.database,
            username=options.username, password=options.password,
            secure=options.secure, connect_timeout=options.timeout,
            send_receive_timeout=30, executor_threads=4,
        )
        try:
            yield client
        finally:
            await client.close()
