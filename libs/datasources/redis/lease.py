from typing import Protocol
from uuid import uuid4


class RedisLeaseClient(Protocol):
    async def set(self, key: str, value: str, *, nx: bool, px: int) -> object: ...
    async def eval(self, script: str, numkeys: int, *keys_and_args: str | int) -> object: ...


_RELEASE = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
end
return 0
"""
_RENEW = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('pexpire', KEYS[1], ARGV[2])
end
return 0
"""


class RedisLease:
    """Technical ownership lease only; not a guarantee of exactly-once external I/O."""

    def __init__(self, *, client: RedisLeaseClient, key: str, ttl_ms: int) -> None:
        if ttl_ms <= 0:
            raise ValueError("ttl_ms must be positive")
        self._client = client
        self._key = key
        self._ttl_ms = ttl_ms

    async def acquire(self) -> str | None:
        owner = uuid4().hex
        acquired = await self._client.set(self._key, owner, nx=True, px=self._ttl_ms)
        return owner if acquired else None

    async def renew(self, owner: str) -> bool:
        return bool(await self._client.eval(_RENEW, 1, self._key, owner, self._ttl_ms))

    async def release(self, owner: str) -> bool:
        return bool(await self._client.eval(_RELEASE, 1, self._key, owner))
