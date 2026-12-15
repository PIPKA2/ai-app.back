import asyncio
from collections.abc import Mapping
from time import monotonic
from types import MappingProxyType
from uuid import UUID

from pydantic import SecretStr

from ..errors.security import CredentialError
from ..types.dataclasses.provider_sessions import ProviderSessionScope
from ..types.enums.providers import ProviderAuthType
from ..types.protocols.provider_sessions import (
    ProviderSessionAuthorizer,
    ProviderSessionRepository,
    TokenAuthStrategy,
)


class ProviderAuthenticationManager:
    """Internal building block, not an HTTP credential-grant endpoint."""

    def __init__(
        self,
        *,
        sessions: ProviderSessionRepository,
        authorizer: ProviderSessionAuthorizer,
        strategies: Mapping[tuple[UUID, ProviderAuthType], TokenAuthStrategy],
    ) -> None:
        self._sessions = sessions
        self._authorizer = authorizer
        self._strategies = MappingProxyType(dict(strategies))

    async def access(self, *, scope: ProviderSessionScope) -> SecretStr:
        try:
            async with asyncio.timeout(20):
                auth_type = await self._authorizer.resolve(scope=scope)
                if auth_type is None:
                    raise CredentialError("Provider session unavailable")
                strategy = self._strategies.get((scope.provider_id, auth_type))
                if strategy is None:
                    raise CredentialError("Unsupported token authentication")
                cached = await self._sessions.get_access(scope=scope)
                if cached is not None:
                    if await self._authorizer.resolve(scope=scope) != auth_type:
                        raise CredentialError("Provider session unavailable")
                    return cached
                grant = await self._sessions.take_refresh(scope=scope)
                if grant is None:
                    raise CredentialError("Provider session unavailable")
                if await self._authorizer.resolve(scope=scope) != auth_type:
                    raise CredentialError("Provider session unavailable")
                started = monotonic()
                pair = await strategy.refresh(token=grant.token)
                if await self._authorizer.resolve(scope=scope) != auth_type:
                    raise CredentialError("Provider session unavailable")
                # Never extend vendor expiry by time spent refreshing/authorizing.
                elapsed = int(monotonic() - started) + 1
                access_ttl = pair.access_ttl - elapsed
                refresh_ttl = pair.refresh_ttl - elapsed
                if min(access_ttl, refresh_ttl) <= 0:
                    raise CredentialError("Provider session unavailable")
                if not await self._sessions.commit_refresh(
                    scope=scope,
                    grant=grant,
                    access=pair.access,
                    refresh=pair.refresh,
                    access_ttl=access_ttl,
                    refresh_ttl=refresh_ttl,
                ):
                    raise CredentialError("Provider session unavailable")
                if await self._authorizer.resolve(scope=scope) != auth_type:
                    raise CredentialError("Provider session unavailable")
                return pair.access
        except Exception:
            raise CredentialError("Provider session unavailable") from None
