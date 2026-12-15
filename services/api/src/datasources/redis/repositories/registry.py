from collections.abc import Mapping
from uuid import UUID

from ai_types.dtos.v1.registry import InstanceHeartbeat, InstanceLease

from ....config.constants import (
    REGISTRY_HEARTBEAT_ERRORS,
    REGISTRY_MAX_INSTANCES,
    REGISTRY_MAX_SCAN_PAGES,
    REGISTRY_PREFIX,
    REGISTRY_REGISTER_ERRORS,
    REGISTRY_REGISTER_SUCCESS,
    REGISTRY_SCAN_COUNT,
    REGISTRY_TTL,
    REGISTRY_UNREGISTER_ERRORS,
    REGISTRY_UNREGISTER_SUCCESS,
)
from ....errors.registry import RegistryError, RegistryUnavailable
from ....types.dataclasses.registry import ServiceIdentity
from ....types.protocols.registry import RegistryRedis
from ..scripts import REGISTRY_HEARTBEAT, REGISTRY_REGISTER, REGISTRY_UNREGISTER


class RedisInstanceRegistry:
    def __init__(self, *, redis_runtime: RegistryRedis) -> None:
        self._redis = redis_runtime

    @staticmethod
    def _key(provider: str, instance_id: UUID) -> str:
        return f"{REGISTRY_PREFIX}{provider}:{instance_id}"

    async def _eval(self, script: str, key: str, *args: object) -> object:
        try:
            return await self._redis.eval(script, 1, key, *args)
        except Exception:
            # Driver failures are contained at the adapter boundary; no raw Redis
            # response or connection parameters enter the HTTP error response.
            raise RegistryUnavailable() from None

    @staticmethod
    def _check_result(
        result: object,
        *,
        errors: Mapping[int, type[RegistryError]],
        success: frozenset[int],
    ) -> None:
        # Redis Lua integer replies must not accept bool, float or numeric strings.
        if type(result) is not int:
            raise RegistryUnavailable()
        if result not in success:
            raise errors.get(result, RegistryUnavailable)()

    async def register(self, lease: InstanceLease) -> InstanceLease:
        result = await self._eval(
            REGISTRY_REGISTER,
            self._key(lease.provider, lease.instance_id),
            lease.model_dump_json(),
            REGISTRY_TTL,
        )
        self._check_result(
            result, errors=REGISTRY_REGISTER_ERRORS, success=REGISTRY_REGISTER_SUCCESS
        )
        return lease

    async def heartbeat(
        self, *, identity: ServiceIdentity, heartbeat: InstanceHeartbeat
    ) -> InstanceLease:
        result = await self._eval(
            REGISTRY_HEARTBEAT,
            self._key(identity.provider, heartbeat.instance_id),
            str(identity.id),
            int(heartbeat.ready),
            int(heartbeat.draining),
            REGISTRY_TTL,
            identity.auth_version,
        )
        if not isinstance(result, (str, bytes)):
            self._check_result(result, errors=REGISTRY_HEARTBEAT_ERRORS, success=frozenset())
            raise RegistryUnavailable()  # heartbeat must return a serialized lease
        try:
            return InstanceLease.model_validate_json(result)
        except ValueError:
            raise RegistryUnavailable() from None

    async def unregister(self, *, identity: ServiceIdentity, instance_id: UUID) -> None:
        result = await self._eval(
            REGISTRY_UNREGISTER,
            self._key(identity.provider, instance_id),
            str(identity.id),
            identity.auth_version,
        )
        self._check_result(
            result, errors=REGISTRY_UNREGISTER_ERRORS, success=REGISTRY_UNREGISTER_SUCCESS
        )

    async def get_live(
        self, *, identity: ServiceIdentity, instance_id: UUID
    ) -> InstanceLease | None:
        try:
            raw = await self._redis.get(self._key(identity.provider, instance_id))
            if raw is None:
                return None
            lease = InstanceLease.model_validate_json(raw)
        except Exception:
            raise RegistryUnavailable() from None
        if (
            lease.instance_id != instance_id
            or lease.provider != identity.provider
            or lease.service_id != identity.id
            or lease.auth_version != identity.auth_version
        ):
            return None
        return lease

    async def ready(self, *, provider: str, manifest_digest: str) -> tuple[InstanceLease, ...]:
        # Caller passes the exact approved manifest digest from PG, not latest discovered data.
        if not provider or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in provider):
            raise ValueError("Invalid provider")
        cursor = 0
        seen: set[bytes] = set()
        leases: list[InstanceLease] = []
        try:
            for _ in range(REGISTRY_MAX_SCAN_PAGES):
                cursor, keys = await self._redis.scan(
                    cursor, match=f"{REGISTRY_PREFIX}{provider}:*", count=REGISTRY_SCAN_COUNT
                )
                unique = list(set(keys) - seen)
                seen.update(unique)
                if len(seen) > REGISTRY_MAX_INSTANCES:
                    raise RegistryUnavailable()
                if unique:
                    for raw in await self._redis.mget(unique):
                        if raw is None:
                            continue  # expired between SCAN and MGET
                        lease = InstanceLease.model_validate_json(raw)
                        if (
                            lease.provider == provider
                            and lease.manifest_digest == manifest_digest
                            and lease.ready
                            and not lease.draining
                        ):
                            leases.append(lease)
                if cursor == 0:
                    return tuple(sorted(leases, key=lambda lease: lease.instance_id))
        except Exception:
            raise RegistryUnavailable() from None
        raise RegistryUnavailable()


    async def observed(self, *, provider: str | None = None) -> tuple[InstanceLease, ...]:
        """Bounded operator snapshot of leases; not an authorization decision."""
        if provider is not None and (
            not provider or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in provider)
        ):
            raise ValueError("Invalid provider")
        pattern = f"{REGISTRY_PREFIX}{provider}:*" if provider else f"{REGISTRY_PREFIX}*"
        cursor = 0
        seen: set[bytes] = set()
        leases: list[InstanceLease] = []
        try:
            for _ in range(REGISTRY_MAX_SCAN_PAGES):
                cursor, keys = await self._redis.scan(
                    cursor, match=pattern, count=REGISTRY_SCAN_COUNT
                )
                unique = sorted(set(keys) - seen)
                seen.update(unique)
                if len(seen) > REGISTRY_MAX_INSTANCES:
                    raise RegistryUnavailable()
                if unique:
                    for key, raw in zip(unique, await self._redis.mget(unique), strict=True):
                        if raw is None:
                            continue
                        lease = InstanceLease.model_validate_json(raw)
                        if key != self._key(lease.provider, lease.instance_id).encode():
                            raise RegistryUnavailable()
                        if provider is None or lease.provider == provider:
                            leases.append(lease)
                if cursor == 0:
                    return tuple(sorted(leases, key=lambda item: (item.provider, item.instance_id)))
        except Exception:
            raise RegistryUnavailable() from None
        raise RegistryUnavailable()
