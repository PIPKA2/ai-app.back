import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, AbstractAsyncContextManager, asynccontextmanager

from libs.datasources.postgresql.connection import PostgreSQLConnection, ping
from libs.datasources.postgresql.session import PostgreSQLSessionFactory
from ai_redis.connection import RedisConnection
from ai_storage.connection import S3Connection
from ai_storage.download import S3DownloadSigner
from fastapi import FastAPI

from .resources import ResourceConfig
from ..errors.identity import AuthUnavailable
from ..services.passwords import PasswordService, create_password_service
from ..types.dataclasses.resources import Resources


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

        signer = None
        if config.asset_download is not None:
            download_client = await stack.enter_async_context(S3Connection(options=config.asset_download).open())
            signer = S3DownloadSigner(client=download_client, bucket=config.asset_download.bucket)

        yield Resources(
            postgres=engine, sessions=PostgreSQLSessionFactory(engine=engine),
            redis_auth=auth, redis_runtime=runtime, asset_download_signer=signer,
            readiness=DependencyReadiness({
                "postgres": lambda: ping(engine), "redis_auth": auth_ping,
                "redis_runtime": runtime_ping,
            }),
        )


ResourceFactory = Callable[[], AbstractAsyncContextManager[Resources]]


class ResourceScope:
    """One resource scope per FastAPI instance, bound only during lifespan."""

    def __init__(self, *, factory: ResourceFactory) -> None:
        self._factory = factory
        self._resources: Resources | None = None
        self._passwords: PasswordService | None = None

    async def resources(self) -> Resources:
        if self._resources is None:
            raise AuthUnavailable()
        return self._resources

    async def passwords(self) -> PasswordService:
        if self._passwords is None:
            raise AuthUnavailable()
        return self._passwords

    @asynccontextmanager
    async def lifespan(self, _app: FastAPI) -> AsyncIterator[None]:
        async with self._factory() as resources:
            self._resources = resources
            try:
                self._passwords = create_password_service()
                yield
            finally:
                self._passwords = None
                self._resources = None
