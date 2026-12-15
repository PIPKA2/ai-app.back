from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import cast

import pytest
from ai_api.app import create_control, create_gateway
from ai_api.config.lifespan import DependencyReadiness
from ai_api.config.resources import ResourceConfig
from ai_api.types.dataclasses.resources import Resources
from ai_redis.lease import RedisLease
from fastapi.testclient import TestClient
from pydantic import ValidationError

from libs.datasources.postgresql.connection import PostgreSQLOptions


class FakeRedis:
    def __init__(self) -> None:
        self.owner: str | None = None

    async def set(self, key: str, value: str, *, nx: bool, px: int) -> bool:
        if self.owner is not None:
            return False
        self.owner = value
        return True

    async def eval(self, script: str, numkeys: int, *args: str | int) -> int:
        if args[1] != self.owner:
            return 0
        if "redis.call('del'" in script:
            self.owner = None
        return 1


@pytest.mark.asyncio
async def test_lease_owner_check() -> None:
    client = FakeRedis()
    lease = RedisLease(client=client, key="test", ttl_ms=1000)
    owner = await lease.acquire()
    assert owner is not None
    assert await lease.acquire() is None
    assert not await lease.release("stale")
    assert not await lease.renew("stale")
    assert await lease.renew(owner)
    assert await lease.release(owner)
    new_owner = await lease.acquire()
    assert new_owner is not None and new_owner != owner
    assert not await lease.release(owner)
    assert client.owner == new_owner


def test_lease_rejects_invalid_ttl() -> None:
    with pytest.raises(ValueError):
        RedisLease(client=FakeRedis(), key="test", ttl_ms=0)


def test_connection_options_hide_password() -> None:
    options = PostgreSQLOptions(
        host="postgres", database="test", username="test", password="secret-fixture"
    )
    assert "secret-fixture" not in repr(options)


@pytest.mark.parametrize("create", [create_gateway, create_control])
def test_readiness_and_lifecycle(create) -> None:
    closed = False

    async def ok() -> None:
        return None

    async def failed() -> None:
        raise RuntimeError("secret-driver-error")

    checker = DependencyReadiness({"postgres": ok, "redis_auth": failed, "redis_runtime": ok})

    @asynccontextmanager
    async def factory() -> AsyncIterator[Resources]:
        nonlocal closed

        class FakeResources:
            readiness = checker

        try:
            yield cast(Resources, FakeResources())
        finally:
            closed = True

    app = create(resource_factory=factory)
    with TestClient(app) as client:
        assert client.get("/health/live").status_code == 200
        response = client.get("/health/ready")
        assert response.status_code == 503
        assert response.json()["checks"] == {
            "postgres": True,
            "redis_auth": False,
            "redis_runtime": True,
        }
        assert "secret-driver-error" not in response.text
        assert not closed
    assert closed
    assert not hasattr(app.state, "resources")


def test_redis_instances_must_be_distinct(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("REDIS_AUTH_HOST", "REDIS_RUNTIME_HOST"):
        monkeypatch.setenv(key, "redis")
    for key in ("REDIS_AUTH_PASSWORD", "REDIS_RUNTIME_PASSWORD"):
        monkeypatch.setenv(key, "fixture")
    for key in ("POSTGRES_HOST", "POSTGRES_DB", "POSTGRES_CORE_USER", "POSTGRES_CORE_PASSWORD"):
        monkeypatch.setenv(key, "fixture")
    with pytest.raises(ValidationError, match="separate instances"):
        ResourceConfig.from_env()
