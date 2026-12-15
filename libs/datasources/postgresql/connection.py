from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from ai_config.options import PostgreSQLOptions
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from .queries import HEALTH_CHECK


class PostgreSQLConnection:
    def __init__(self, *, options: PostgreSQLOptions) -> None:
        self._options = options

    @asynccontextmanager
    async def open(self) -> AsyncIterator[AsyncEngine]:
        options = self._options
        engine = create_async_engine(
            URL.create(
                "postgresql+asyncpg",
                username=options.username,
                password=options.password.get_secret_value(),
                host=options.host,
                port=options.port,
                database=options.database,
            ),
            pool_size=options.pool_size,
            max_overflow=options.max_overflow,
            pool_timeout=options.timeout,
            pool_pre_ping=options.pool_pre_ping,
            pool_recycle=options.pool_recycle,
            connect_args={"timeout": options.timeout, "command_timeout": 30},
            hide_parameters=True,
        )
        try:
            yield engine
        finally:
            await engine.dispose()


async def ping(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        await connection.execute(HEALTH_CHECK)
