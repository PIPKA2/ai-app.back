import asyncio

import httpx
from pydantic import HttpUrl, field_validator

from ..clients.mock_health import MockAccountProbe
from ..config.resources import PostgreSQLCoreConfig
from ..config.credential_keys import DevelopmentKeyOptions
from ..datasources.postgresql.repositories.account_health import PostgreSQLAccountHealth
from ..services.account_health import AccountHealthService
from ..services.credentials import CredentialCipher
from libs.datasources.postgresql.connection import PostgreSQLConnection
from libs.datasources.postgresql.session import PostgreSQLSessionFactory


class MockHealthConfig(PostgreSQLCoreConfig):
    development_keys: DevelopmentKeyOptions
    mock_upstream_url: HttpUrl

    @field_validator("mock_upstream_url")
    @classmethod
    def origin_only(cls, value: HttpUrl) -> HttpUrl:
        if value.username or value.password or value.query or value.fragment or value.path not in (None, "/"):
            raise ValueError("Expected a mock HTTP origin")
        return value


async def run() -> int:
    config = MockHealthConfig.from_env()
    async with (
        PostgreSQLConnection(options=config.postgres).open() as engine,
        httpx.AsyncClient(base_url=str(config.mock_upstream_url), timeout=5,
                          trust_env=False, follow_redirects=False) as client,
    ):
        service = AccountHealthService(
            repository=PostgreSQLAccountHealth(sessions=PostgreSQLSessionFactory(engine=engine)),
            probe=MockAccountProbe(client=client),
            cipher=CredentialCipher(keys=config.development_keys.build()),
        )
        return await service.run_once()


def main() -> None:
    try:
        count = asyncio.run(run())
    except Exception:
        raise SystemExit("Mock health check failed") from None
    print(f"recorded={count}")
