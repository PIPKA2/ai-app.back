"""Run against a disposable, private Redis Auth server only."""

import os
from uuid import uuid4

import pytest
from ai_api.datasources.redis.repositories.service_sessions import ServiceSessionStore
from ai_api.errors.service_auth import InvalidServiceSession


@pytest.mark.asyncio
async def test_live_service_rotation_and_replay():
    url = os.getenv("TEST_SERVICE_REDIS_URL")
    if not url:
        pytest.skip("TEST_SERVICE_REDIS_URL is not configured")
    redis_module = pytest.importorskip("redis.asyncio")
    client = redis_module.from_url(url, decode_responses=False)
    store = ServiceSessionStore(redis_auth=client)
    pair = await store.issue(service_id=uuid4(), auth_version=1)
    try:
        assert await store.resolve(pair.access_token) == pair.session
        rotated = await store.rotate(pair.refresh_token)
        assert await store.resolve(rotated.access_token) == pair.session
        with pytest.raises(InvalidServiceSession):
            await store.resolve(pair.access_token)
        with pytest.raises(InvalidServiceSession):
            await store.rotate(pair.refresh_token)
        with pytest.raises(InvalidServiceSession):
            await store.resolve(rotated.access_token)
    finally:
        await store.revoke(pair.session)
        await client.aclose()
