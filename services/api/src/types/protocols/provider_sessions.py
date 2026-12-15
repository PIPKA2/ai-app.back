from typing import Protocol

from pydantic import SecretStr

from ..dataclasses.provider_sessions import IssuedTokenPair, ProviderSessionScope, RefreshGrant
from ..enums.providers import ProviderAuthType


class RedisAuthClient(Protocol):
    async def eval(self, script: str, numkeys: int, *args: object) -> object: ...
    async def get(self, key: str) -> bytes | None: ...


class ProviderSessionRepository(Protocol):
    async def get_access(self, *, scope: ProviderSessionScope) -> SecretStr | None: ...

    async def take_refresh(self, *, scope: ProviderSessionScope) -> RefreshGrant | None: ...

    async def commit_refresh(
        self,
        *,
        scope: ProviderSessionScope,
        grant: RefreshGrant,
        access: SecretStr,
        refresh: SecretStr,
        access_ttl: int,
        refresh_ttl: int,
    ) -> bool: ...


class TokenAuthStrategy(Protocol):
    async def refresh(self, *, token: SecretStr) -> IssuedTokenPair: ...


class ProviderSessionAuthorizer(Protocol):
    async def resolve(self, *, scope: ProviderSessionScope) -> ProviderAuthType | None: ...
