"""Opt-in contract checks against a disposable Redis Runtime instance."""

import os
from uuid import uuid4

import pytest
from ai_api.datasources.redis.repositories.registry import RedisInstanceRegistry
from ai_api.errors.registry import RegistryConflict, RegistryLeaseExpired
from ai_api.types.dataclasses.registry import ServiceIdentity
from ai_types.dtos.v1.registry import InstanceHeartbeat, InstanceLease


@pytest.mark.asyncio
async def test_live_redis_registry_ownership_and_expiry():
    url = os.getenv("TEST_REGISTRY_REDIS_URL")
    if not url:
        pytest.skip("TEST_REGISTRY_REDIS_URL is not configured")
    redis_module = pytest.importorskip("redis.asyncio")
    client = redis_module.from_url(url, decode_responses=False)
    provider = f"test-{uuid4().hex}"
    owner = ServiceIdentity(id=uuid4(), provider_id=uuid4(), provider=provider)
    foreign = ServiceIdentity(id=uuid4(), provider_id=owner.provider_id, provider=provider)
    value = InstanceLease(
        instance_id=uuid4(),
        service_id=owner.id,
        provider=provider,
        adapter_version="test",
        manifest_version=1,
        manifest_digest="a" * 64,
        ready=True,
    )
    store = RedisInstanceRegistry(redis_runtime=client)
    key = store._key(provider, value.instance_id)
    try:
        await store.register(value)
        assert 0 < await client.ttl(key) <= 30
        assert await store.ready(provider=provider, manifest_digest=value.manifest_digest) == (
            value,
        )
        heartbeat = InstanceHeartbeat(instance_id=value.instance_id, ready=True)
        with pytest.raises(RegistryConflict):
            await store.heartbeat(identity=foreign, heartbeat=heartbeat)
        assert (await store.heartbeat(identity=owner, heartbeat=heartbeat)).ready
        drained = await store.heartbeat(
            identity=owner, heartbeat=heartbeat.model_copy(update={"draining": True})
        )
        assert drained.draining and not drained.ready
        with pytest.raises(RegistryConflict):
            await store.register(value)
        assert await store.ready(provider=provider, manifest_digest=value.manifest_digest) == ()
        await client.delete(key)  # simulate expiry without sleeping
        with pytest.raises(RegistryLeaseExpired):
            await store.heartbeat(identity=owner, heartbeat=heartbeat)
        assert await client.exists(key) == 0
    finally:
        await client.delete(key)
        await client.aclose()
