from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID, uuid4

from ....config.constants import (
    SERVICE_ACCESS_PREFIX,
    SERVICE_ACCESS_TTL,
    SERVICE_AUTH_PREFIX,
    SERVICE_AUTH_RATE_LIMIT,
    SERVICE_AUTH_RATE_WINDOW,
    SERVICE_REFRESH_PREFIX,
    SERVICE_REFRESH_TTL,
    SERVICE_SESSION_TTL,
    TOKEN_BYTES,
    TOKEN_LENGTH,
)
from ....errors.service_auth import (
    InvalidServiceSession,
    ServiceAuthUnavailable,
    ServiceRateLimited,
)
from ....types.dataclasses.service_auth import ServiceSession, ServiceTokenPair
from ....types.protocols.service_auth import ServiceAuthRedis
from ..scripts import (
    USER_SESSION_ACCESS,
    USER_SESSION_CREATE,
    USER_SESSION_RATE,
    USER_SESSION_REVOKE,
    USER_SESSION_ROTATE,
)


def _digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def _token_digest(value: str, prefix: str) -> str:
    raw = value[len(prefix) :]
    if (
        not value.startswith(prefix)
        or len(raw) != TOKEN_LENGTH
        or not raw.isascii()
        or not all(c.isalnum() or c in "-_" for c in raw)
    ):
        raise InvalidServiceSession()
    return _digest(value)


def _text(value: object) -> str:
    return value.decode("ascii") if isinstance(value, bytes) else str(value)


class ServiceSessionStore:
    """The shared atomic session scripts operate on a disjoint service namespace."""

    def __init__(self, *, redis_auth: ServiceAuthRedis) -> None:
        self._redis = redis_auth

    async def _eval(self, script: str, count: int, *args: object) -> object:
        try:
            return await self._redis.eval(script, count, *args)
        except Exception:
            raise ServiceAuthUnavailable() from None

    @staticmethod
    def _session(result: list[object]) -> ServiceSession:
        try:
            return ServiceSession(
                service_id=UUID(_text(result[0])),
                session_id=UUID(_text(result[1])),
                auth_version=int(_text(result[2])),
            )
        except (ValueError, IndexError, TypeError):
            raise ServiceAuthUnavailable() from None

    @staticmethod
    def _tokens() -> tuple[str, str]:
        return SERVICE_ACCESS_PREFIX + token_urlsafe(
            TOKEN_BYTES
        ), SERVICE_REFRESH_PREFIX + token_urlsafe(TOKEN_BYTES)

    async def issue(self, *, service_id: UUID, auth_version: int) -> ServiceTokenPair:
        access, refresh = self._tokens()
        session = ServiceSession(
            service_id=service_id, session_id=uuid4(), auth_version=auth_version
        )
        result = await self._eval(
            USER_SESSION_CREATE,
            0,
            SERVICE_AUTH_PREFIX,
            str(session.session_id),
            str(service_id),
            auth_version,
            _digest(access),
            _digest(refresh),
            SERVICE_ACCESS_TTL,
            SERVICE_REFRESH_TTL,
            SERVICE_SESSION_TTL,
        )
        if result != 1:
            raise ServiceAuthUnavailable()
        return ServiceTokenPair(
            access_token=access,
            refresh_token=refresh,
            session=session,
            expires_in=SERVICE_ACCESS_TTL,
            refresh_expires_in=SERVICE_REFRESH_TTL,
        )

    async def resolve(self, token: str) -> ServiceSession:
        result = await self._eval(
            USER_SESSION_ACCESS, 0, SERVICE_AUTH_PREFIX, _token_digest(token, SERVICE_ACCESS_PREFIX)
        )
        if not isinstance(result, list) or len(result) != 3:
            raise InvalidServiceSession()
        return self._session(result)

    async def rotate(self, token: str) -> ServiceTokenPair:
        old = _token_digest(token, SERVICE_REFRESH_PREFIX)
        access, refresh = self._tokens()
        result = await self._eval(
            USER_SESSION_ROTATE,
            0,
            SERVICE_AUTH_PREFIX,
            old,
            _digest(access),
            _digest(refresh),
            SERVICE_ACCESS_TTL,
            SERVICE_REFRESH_TTL,
        )
        if not isinstance(result, list) or len(result) != 5:
            raise InvalidServiceSession()
        try:
            access_ttl, refresh_ttl = int(_text(result[3])), int(_text(result[4]))
        except (ValueError, TypeError):
            raise ServiceAuthUnavailable() from None
        if not 0 < access_ttl <= refresh_ttl <= SERVICE_REFRESH_TTL:
            raise ServiceAuthUnavailable()
        return ServiceTokenPair(
            access_token=access,
            refresh_token=refresh,
            session=self._session(result),
            expires_in=access_ttl,
            refresh_expires_in=refresh_ttl,
        )

    async def revoke(self, session: ServiceSession) -> None:
        await self._eval(USER_SESSION_REVOKE, 0, SERVICE_AUTH_PREFIX, str(session.session_id))

    async def rate_limit(self, *, operation: str, ip: str, service_id: UUID | None = None) -> None:
        keys = [f"{SERVICE_AUTH_PREFIX}rate:{operation}:ip:{_digest(ip)}"]
        if service_id is not None:
            keys.append(f"{SERVICE_AUTH_PREFIX}rate:{operation}:service:{service_id}")
        result = await self._eval(
            USER_SESSION_RATE,
            len(keys),
            *keys,
            *([SERVICE_AUTH_RATE_LIMIT] * len(keys)),
            SERVICE_AUTH_RATE_WINDOW,
        )
        if result != 1:
            raise ServiceRateLimited()
