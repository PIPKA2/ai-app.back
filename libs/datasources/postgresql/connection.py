from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


@dataclass(frozen=True, slots=True)
class PostgreSQLOptions:
    host: str
    database: str
    username: str
    password: str = field(repr=False)
    port: int = 5432
    pool_size: int = 10
    max_overflow: int = 5
    timeout: float = 5.0


class PostgreSQLConnection:
    def __init__(self, *, options: PostgreSQLOptions) -> None:
        self._options = options

    @asynccontextmanager
    async def open(self) -> AsyncIterator[AsyncEngine]:
        options = self._options
        engine = create_async_engine(
            URL.create("postgresql+asyncpg", username=options.username,
                       password=options.password, host=options.host,
                       port=options.port, database=options.database),
            pool_size=options.pool_size,
            max_overflow=options.max_overflow,
            pool_timeout=options.timeout,
            pool_pre_ping=True,
            connect_args={"timeout": options.timeout, "command_timeout": 30},
            hide_parameters=True,
        )
        try:
            yield engine
        finally:
            await engine.dispose()


async def ping(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
