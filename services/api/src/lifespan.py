import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from ai_postgresql.connection import PostgreSQLConnection, ping
from ai_postgresql.session import PostgreSQLSessionFactory
from ai_redis.connection import RedisConnection
from fastapi import FastAPI

from .config.resources import ResourceConfig

if TYPE_CHECKING:
    from redis.asyncio import Redis
    from sqlalchemy.ext.asyncio import AsyncEngine


class Readiness(Protocol):
    async def check(self) -> dict[str, bool]: ...


class DependencyReadiness:
    def __init__(self, checks: dict[str, Callable[[], Awaitable[object]]]) -> None:
        self._checks = checks

    async def check(self) -> dict[str, bool]:
        async def probe(check: Callable[[], Awaitable[object]]) -> bool:
            try:
                async with asyncio.timeout(3):
                    await check()
                return True
            except Exception:
                # Health responses never include driver exceptions/connection strings.
                return False

        results = await asyncio.gather(*(probe(check) for check in self._checks.values()))
        return dict(zip(self._checks, results, strict=True))


@dataclass(frozen=True, slots=True)
class Resources:
    postgres: "AsyncEngine"
    sessions: PostgreSQLSessionFactory
    redis_auth: "Redis"
    redis_runtime: "Redis"
    readiness: Readiness


@asynccontextmanager
async def open_resources() -> AsyncIterator[Resources]:
    config = ResourceConfig.from_env()
    async with AsyncExitStack() as stack:
        engine = await stack.enter_async_context(PostgreSQLConnection(options=config.postgres).open())
        auth = await stack.enter_async_context(RedisConnection(options=config.redis_auth).open())
        runtime = await stack.enter_async_context(RedisConnection(options=config.redis_runtime).open())
        async def auth_ping() -> None:
            if not await auth.ping():
                raise RuntimeError("Redis Auth ping failed")

        async def runtime_ping() -> None:
            if not await runtime.ping():
                raise RuntimeError("Redis Runtime ping failed")

        yield Resources(
            postgres=engine, sessions=PostgreSQLSessionFactory(engine=engine),
            redis_auth=auth, redis_runtime=runtime,
            readiness=DependencyReadiness({
                "postgres": lambda: ping(engine), "redis_auth": auth_ping,
                "redis_runtime": runtime_ping,
            }),
        )


ResourceFactory = Callable[[], AbstractAsyncContextManager[Resources]]


def create_lifespan(
    factory: ResourceFactory,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with factory() as resources:
            app.state.resources = resources
            try:
                yield
            finally:
                del app.state.resources
    return lifespan
