"""Opt-in tests against a dedicated Redis Auth instance (no FLUSH or global changes)."""
import asyncio
import os
from uuid import uuid4

import pytest
from redis.asyncio import Redis

from ai_api.errors.identity import InvalidSession
from ai_api.datasources.redis.repositories.user_sessions import UserSessionStore
from ai_api.types.dataclasses.user_sessions import SessionPolicy, TokenPair


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("TEST_REDIS_AUTH_URL"), reason="dedicated Redis Auth not configured")
async def test_real_redis_rotation_replay_and_logout() -> None:
    client = Redis.from_url(os.environ["TEST_REDIS_AUTH_URL"], decode_responses=False)
    store = UserSessionStore(redis_auth=client, policy=SessionPolicy(access_ttl=20, refresh_ttl=40,
                                                                    absolute_ttl=60))
    try:
        initial = await store.issue(user_id=uuid4(), auth_version=1)
        assert await store.resolve(initial.access_token) == initial.identity
        rotated = await store.rotate(initial.refresh_token)
        with pytest.raises(InvalidSession):
            await store.resolve(initial.access_token)
        assert await store.resolve(rotated.access_token) == initial.identity
        with pytest.raises(InvalidSession):
            await store.rotate(initial.refresh_token)
        with pytest.raises(InvalidSession):
            await store.resolve(rotated.access_token)
        second = await store.issue(user_id=uuid4(), auth_version=0)
        results = await asyncio.gather(store.rotate(second.refresh_token), store.rotate(second.refresh_token),
                                       return_exceptions=True)
        pairs = [x for x in results if isinstance(x, TokenPair)]
        assert len(pairs) == 1 and sum(isinstance(x, InvalidSession) for x in results) == 1
        with pytest.raises(InvalidSession):
            await store.resolve(pairs[0].access_token)
        third = await store.issue(user_id=uuid4(), auth_version=0)
        await store.revoke(third.identity)
        with pytest.raises(InvalidSession):
            await store.rotate(third.refresh_token)
    finally:
        await client.aclose()
