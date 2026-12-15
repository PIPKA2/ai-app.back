from typing import Protocol
from uuid import UUID

from ..dataclasses.authenticated_user import AuthenticatedUser
from ..dataclasses.registry import ServiceIdentity
from ..dataclasses.service_auth import ServiceCredential, ServiceSession, ServiceTokenPair


class ServiceIdentityRepositoryProtocol(Protocol):
    async def get(self, service_id: UUID) -> ServiceCredential | None: ...


class ServiceSessionProtocol(Protocol):
    async def issue(self, *, service_id: UUID, auth_version: int) -> ServiceTokenPair: ...
    async def resolve(self, token: str) -> ServiceSession: ...
    async def rotate(self, token: str) -> ServiceTokenPair: ...
    async def revoke(self, session: ServiceSession) -> None: ...
    async def rate_limit(
        self, *, operation: str, ip: str, service_id: UUID | None = None
    ) -> None: ...


class ServiceAuthRedis(Protocol):
    async def eval(self, script: str, numkeys: int, *args: object) -> object: ...


class ServiceAdminRepositoryProtocol(Protocol):
    async def provision(
        self,
        *,
        actor: AuthenticatedUser,
        provider: str,
        name: str,
        service_id: UUID,
        bootstrap_hash: str,
    ) -> ServiceIdentity: ...
    async def rotate(
        self, *, actor: AuthenticatedUser, service_id: UUID, bootstrap_hash: str
    ) -> ServiceIdentity: ...
    async def set_enabled(
        self, *, actor: AuthenticatedUser, service_id: UUID, enabled: bool
    ) -> ServiceIdentity: ...
