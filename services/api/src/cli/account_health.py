import asyncio
import signal
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from pydantic import Field, HttpUrl, field_validator

from libs.datasources.postgresql.connection import PostgreSQLConnection
from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ..clients.mock_health import MockAccountProbe
from ..config.credential_keys import DevelopmentKeyOptions
from ..config.resources import PostgreSQLCoreConfig
from ..datasources.postgresql.repositories.account_health import PostgreSQLAccountHealth
from ..services.account_health import AccountHealthService
from ..services.control_runtime import ControlRuntime, RuntimeJob
from ..services.credentials import CredentialCipher


class MockHealthConfig(PostgreSQLCoreConfig):
    development_keys: DevelopmentKeyOptions
    mock_upstream_url: HttpUrl
    health_interval: float = Field(default=5, gt=0, le=300, allow_inf_nan=False)

    @field_validator("mock_upstream_url")
    @classmethod
    def origin_only(cls, value: HttpUrl) -> HttpUrl:
        if (
            value.username
            or value.password
            or value.query
            or value.fragment
            or value.path not in (None, "/")
        ):
            raise ValueError("Expected a mock HTTP origin")
        return value


@asynccontextmanager
async def open_service(config: MockHealthConfig) -> AsyncIterator[AccountHealthService]:
    async with (
        PostgreSQLConnection(options=config.postgres).open() as engine,
        httpx.AsyncClient(
            base_url=str(config.mock_upstream_url),
            timeout=5,
            trust_env=False,
            follow_redirects=False,
        ) as client,
    ):
        service = AccountHealthService(
            repository=PostgreSQLAccountHealth(sessions=PostgreSQLSessionFactory(engine=engine)),
            probe=MockAccountProbe(client=client),
            cipher=CredentialCipher(keys=config.development_keys.build()),
        )
        yield service


async def run() -> int:
    async with open_service(MockHealthConfig.from_env()) as service:
        return await service.run_once()


async def run_scheduler() -> None:
    config = MockHealthConfig.from_env()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    installed = []
    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(signum, stop.set)
            installed.append(signum)
        async with open_service(config) as service:
            runtime = ControlRuntime(
                jobs=(RuntimeJob("mock-account-health", service.run_once, config.health_interval),)
            )
            await runtime.run(stop=stop)
    finally:
        for signum in installed:
            loop.remove_signal_handler(signum)


def scheduler_main() -> None:
    try:
        asyncio.run(run_scheduler())
    except Exception:
        raise SystemExit("Mock health scheduler stopped") from None


def main() -> None:
    try:
        count = asyncio.run(run())
    except Exception:
        raise SystemExit("Mock health check failed") from None
    print(f"recorded={count}")
