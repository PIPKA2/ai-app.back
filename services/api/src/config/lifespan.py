import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from typing import cast

import httpx

from ai_clickhouse.connection import ClickHouseConnection
from ai_redis.connection import RedisConnection
from ai_storage.connection import S3Connection
from ai_storage.download import S3DownloadSigner
from ai_storage.media import S3MediaStore
from anyio import CapacityLimiter
from fastapi import FastAPI

from libs.datasources.postgresql.connection import PostgreSQLConnection, ping
from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ..datasources.clickhouse.repositories.analytics import AnalyticsRepository
from ..datasources.postgresql.repositories.media_staging import PostgreSQLMediaStaging
from ..datasources.rabbitmq.repositories.queues import QueueRepository
from ..datasources.redis.repositories.registry import RedisInstanceRegistry
from ..errors.identity import AuthUnavailable
from ..services.media_staging import MediaStagingService
from ..services.media_upload import MediaUploadService
from ..services.passwords import PasswordService, create_password_service
from ..types.dataclasses.resources import Resources
from ..types.protocols.registry import RegistryRedis
from .constants import (
    ANALYTICS_QUERY_CONCURRENCY,
    MEDIA_UPLOAD_CONCURRENCY,
    QUEUE_MONITOR_CONCURRENCY,
)
from .resources import ResourceConfig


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
async def open_resources(*, control: bool = False) -> AsyncIterator[Resources]:
    config = ResourceConfig.from_env()
    credential_keys = config.development_keys.build() if config.development_keys else None
    async with AsyncExitStack() as stack:
        engine = await stack.enter_async_context(
            PostgreSQLConnection(options=config.postgres).open()
        )
        auth = await stack.enter_async_context(RedisConnection(options=config.redis_auth).open())
        runtime = await stack.enter_async_context(
            RedisConnection(options=config.redis_runtime).open()
        )

        async def auth_ping() -> None:
            if not await auth.ping():
                raise RuntimeError("Redis Auth ping failed")

        async def runtime_ping() -> None:
            if not await runtime.ping():
                raise RuntimeError("Redis Runtime ping failed")

        signer = None
        if not control and config.asset_download is not None:
            download_client = await stack.enter_async_context(
                S3Connection(options=config.asset_download).open()
            )
            signer = S3DownloadSigner(client=download_client, bucket=config.asset_download.bucket)

        sessions = PostgreSQLSessionFactory(engine=engine)
        media_upload = None
        if control and config.media_staging is not None:
            staging_client = await stack.enter_async_context(
                S3Connection(options=config.media_staging).open()
            )
            staging = MediaStagingService(
                repository=PostgreSQLMediaStaging(sessions=sessions),
                leases=RedisInstanceRegistry(redis_runtime=cast(RegistryRedis, runtime)),
                store=S3MediaStore(client=staging_client, bucket=config.media_staging.bucket),
            )
            media_upload = MediaUploadService(
                staging=staging, limiter=CapacityLimiter(MEDIA_UPLOAD_CONCURRENCY)
            )

        analytics = None
        if not control and config.analytics_read is not None:
            analytics = AnalyticsRepository(
                connection=ClickHouseConnection(options=config.analytics_read),
                limiter=CapacityLimiter(ANALYTICS_QUERY_CONCURRENCY),
            )

        queues = None
        if not control and config.queue_monitor is not None:
            monitor = config.queue_monitor
            client = await stack.enter_async_context(httpx.AsyncClient(
                base_url=str(monitor.origin),
                auth=(monitor.username, monitor.password.get_secret_value()),
                timeout=5,
                follow_redirects=False,
                trust_env=False,
            ))
            queues = QueueRepository(
                client=client, vhost=monitor.vhost,
                limiter=CapacityLimiter(QUEUE_MONITOR_CONCURRENCY),
            )

        yield Resources(
            analytics_reader=analytics,
            queue_reader=queues,
            postgres=engine,
            sessions=sessions,
            media_upload=media_upload,
            credential_keys=credential_keys,
            redis_auth=auth,
            redis_runtime=runtime,
            asset_download_signer=signer,
            readiness=DependencyReadiness(
                {
                    "postgres": lambda: ping(engine),
                    "redis_auth": auth_ping,
                    "redis_runtime": runtime_ping,
                }
            ),
        )


@asynccontextmanager
async def open_control_resources() -> AsyncIterator[Resources]:
    async with open_resources(control=True) as resources:
        yield resources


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
