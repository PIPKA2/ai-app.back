from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from ai_api.config.constants import REGISTRY_PREFIX, REGISTRY_TTL
from ai_api.datasources.redis.repositories.registry import RedisInstanceRegistry
from ai_api.datasources.redis.scripts import (
    REGISTRY_HEARTBEAT,
    REGISTRY_REGISTER,
    REGISTRY_UNREGISTER,
)
from ai_api.errors.registry import (
    InvalidManifest,
    RegistryConflict,
    RegistryLeaseExpired,
    RegistryPermissionDenied,
    RegistryUnavailable,
)
from ai_api.services.registry import RegistryService, manifest_digest
from ai_api.types.dataclasses.registry import ServiceIdentity
from ai_types.dtos.v1.manifest import ModelCapability, ProviderManifest
from ai_types.dtos.v1.registry import InstanceHeartbeat, InstanceLease, RegisterInstance


def manifest(*, provider="mock", schema=None, version=1):
    return ProviderManifest(
        provider=provider,
        protocol_version=1,
        manifest_version=version,
        models=(
            ModelCapability(
                external_model_id="mock-image",
                operation="text-to-image",
                input_schema=schema if schema is not None else {"type": "object"},
                output_schema={"type": "object"},
            ),
        ),
    )


def identity():
    return ServiceIdentity(id=uuid4(), provider_id=uuid4(), provider="mock")


def lease(*, owner=None, ready=True, draining=False, digest=None):
    owner = owner or identity()
    return InstanceLease(
        instance_id=uuid4(),
        service_id=owner.id,
        provider=owner.provider,
        adapter_version="1.0.0",
        manifest_version=1,
        manifest_digest=digest or manifest_digest(manifest()),
        ready=ready,
        draining=draining,
    )


def request(*, provider="mock"):
    return RegisterInstance(
        instance_id=uuid4(),
        adapter_version="1.0.0",
        ready=True,
        manifest=manifest(provider=provider),
    )


def test_manifest_hash_is_stable_and_changes_with_version():
    first = manifest(schema={"type": "object", "additionalProperties": False})
    second = manifest(schema={"additionalProperties": False, "type": "object"})
    assert manifest_digest(first) == manifest_digest(second)
    assert manifest_digest(first) != manifest_digest(
        first.model_copy(update={"manifest_version": 2})
    )


@pytest.mark.parametrize(
    "schema",
    [
        {"$ref": "https://example.invalid/schema"},
        {"type": "invalid"},
        {"properties": {"x": {"pattern": "a+"}}},
        {"description": "a" * 132000},
    ],
)
def test_manifest_rejects_unsafe_or_invalid_schema(schema):
    with pytest.raises(InvalidManifest):
        manifest_digest(manifest(schema=schema))


@pytest.mark.asyncio
async def test_registry_service_checks_identity_and_persists_discovery_before_lease():
    owner = identity()
    calls = []
    catalog = MagicMock()

    async def discover(**kwargs):
        assert kwargs["identity"] == owner
        calls.append("discovered")

    catalog.discover = AsyncMock(side_effect=discover)
    catalog.authorize = AsyncMock(return_value=False)
    registry = MagicMock()

    async def register(value):
        assert calls == ["discovered"]
        assert value.service_id == owner.id
        return value

    registry.register = AsyncMock(side_effect=register)
    registry.heartbeat = AsyncMock()
    svc = RegistryService(catalog=catalog, registry=registry)
    with pytest.raises(RegistryPermissionDenied):
        await svc.register(identity=owner, request=request(provider="other"))
    catalog.discover.assert_not_awaited()
    value = await svc.register(identity=owner, request=request())
    assert value.ready
    with pytest.raises(RegistryPermissionDenied):
        await svc.heartbeat(
            identity=owner, request=InstanceHeartbeat(instance_id=value.instance_id, ready=True)
        )
    registry.heartbeat.assert_not_awaited()


@pytest.mark.asyncio
async def test_registry_redis_commands_and_fail_closed_results():
    owner = identity()
    value = lease(owner=owner)
    redis = MagicMock()
    redis.eval = AsyncMock(
        side_effect=[1, value.model_dump_json().encode(), 0, -1, 1, OSError("fixture")]
    )
    store = RedisInstanceRegistry(redis_runtime=redis)
    heartbeat = InstanceHeartbeat(instance_id=value.instance_id, ready=True)
    assert await store.register(value) == value
    assert await store.heartbeat(identity=owner, heartbeat=heartbeat) == value
    with pytest.raises(RegistryLeaseExpired):
        await store.heartbeat(identity=owner, heartbeat=heartbeat)
    with pytest.raises(RegistryConflict):
        await store.unregister(identity=owner, instance_id=value.instance_id)
    await store.unregister(identity=owner, instance_id=value.instance_id)
    with pytest.raises(RegistryUnavailable):
        await store.register(value)
    key = f"{REGISTRY_PREFIX}mock:{value.instance_id}"
    assert redis.eval.await_args_list[0].args == (
        REGISTRY_REGISTER,
        1,
        key,
        value.model_dump_json(),
        REGISTRY_TTL,
    )
    assert redis.eval.await_args_list[1].args == (
        REGISTRY_HEARTBEAT,
        1,
        key,
        str(owner.id),
        1,
        0,
        REGISTRY_TTL,
        owner.auth_version,
    )
    assert redis.eval.await_args_list[4].args == (
        REGISTRY_UNREGISTER,
        1,
        key,
        str(owner.id),
        owner.auth_version,
    )


@pytest.mark.asyncio
async def test_ready_filters_drain_wrong_version_expired_and_deduplicates():
    good = lease()
    drained = lease(ready=False, draining=True)
    incompatible = lease(digest="0" * 64)
    values = {
        b"a": good.model_dump_json(),
        b"b": drained.model_dump_json(),
        b"c": incompatible.model_dump_json(),
        b"expired": None,
    }
    redis = MagicMock()
    redis.scan = AsyncMock(side_effect=[(1, [b"a", b"b", b"expired"]), (0, [b"a", b"c"])])
    redis.mget = AsyncMock(side_effect=lambda keys: [values[key] for key in keys])
    result = await RedisInstanceRegistry(redis_runtime=redis).ready(
        provider="mock", manifest_digest=good.manifest_digest
    )
    assert result == (good,)
    assert redis.scan.await_args_list[0].kwargs["match"] == f"{REGISTRY_PREFIX}mock:*"
    redis.scan = AsyncMock(side_effect=OSError("unavailable"))
    with pytest.raises(RegistryUnavailable):
        await RedisInstanceRegistry(redis_runtime=redis).ready(
            provider="mock", manifest_digest=good.manifest_digest
        )


@pytest.mark.parametrize("raw", [True, False, 1.0, "1", b"1", None, [], 42])
@pytest.mark.asyncio
async def test_registry_rejects_unexpected_register_and_unregister_codes(raw):
    owner = identity()
    value = lease(owner=owner)
    redis = MagicMock()
    redis.eval = AsyncMock(return_value=raw)
    store = RedisInstanceRegistry(redis_runtime=redis)
    with pytest.raises(RegistryUnavailable):
        await store.register(value)
    with pytest.raises(RegistryUnavailable):
        await store.unregister(identity=owner, instance_id=value.instance_id)


@pytest.mark.asyncio
async def test_registry_zero_is_operation_specific():
    owner = identity()
    value = lease(owner=owner)
    redis = MagicMock()
    redis.eval = AsyncMock(return_value=0)
    store = RedisInstanceRegistry(redis_runtime=redis)
    with pytest.raises(RegistryUnavailable):
        await store.register(value)
    with pytest.raises(RegistryLeaseExpired):
        await store.heartbeat(
            identity=owner, heartbeat=InstanceHeartbeat(instance_id=value.instance_id, ready=True)
        )
    await store.unregister(identity=owner, instance_id=value.instance_id)


@pytest.mark.asyncio
async def test_operator_snapshot_includes_draining_and_skips_expired():
    good = lease()
    drained = lease(ready=False, draining=True)
    def key(item):
        return f"{REGISTRY_PREFIX}{item.provider}:{item.instance_id}".encode()

    expired = f"{REGISTRY_PREFIX}mock:{uuid4()}".encode()
    values = {
        key(good): good.model_dump_json(),
        key(drained): drained.model_dump_json(),
        expired: None,
    }
    redis = MagicMock()
    redis.scan = AsyncMock(side_effect=[
        (1, [key(good), expired]), (0, [key(good), key(drained)])
    ])
    redis.mget = AsyncMock(side_effect=lambda keys: [values[item] for item in keys])
    store = RedisInstanceRegistry(redis_runtime=redis)
    observed = await store.observed(provider="mock")
    assert {item.instance_id for item in observed} == {good.instance_id, drained.instance_id}
