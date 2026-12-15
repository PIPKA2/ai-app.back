from secrets import token_urlsafe
from uuid import UUID, uuid4

from ..config.constants import TOKEN_BYTES, TOKEN_LENGTH
from ..errors.service_auth import InvalidServiceCredentials, InvalidServiceSession
from ..types.dataclasses.authenticated_user import AuthenticatedUser
from ..types.dataclasses.registry import ServiceIdentity
from ..types.dataclasses.service_auth import ProvisionedService, ServiceSession, ServiceTokenPair
from ..types.protocols.service_auth import (
    ServiceAdminRepositoryProtocol,
    ServiceIdentityRepositoryProtocol,
    ServiceSessionProtocol,
)
from .passwords import PasswordService


class ServiceAuthService:
    def __init__(
        self,
        *,
        identities: ServiceIdentityRepositoryProtocol,
        sessions: ServiceSessionProtocol,
        passwords: PasswordService,
    ) -> None:
        self._identities = identities
        self._sessions = sessions
        self._passwords = passwords

    async def exchange(
        self, *, service_id: UUID, bootstrap_secret: str, ip: str
    ) -> ServiceTokenPair:
        await self._sessions.rate_limit(operation="exchange", ip=ip, service_id=service_id)
        if (
            len(bootstrap_secret) != TOKEN_LENGTH
            or not bootstrap_secret.isascii()
            or not all(c.isalnum() or c in "-_" for c in bootstrap_secret)
        ):
            raise InvalidServiceCredentials()
        credential = await self._identities.get(service_id)
        valid = await self._passwords.verify(
            bootstrap_secret, credential.bootstrap_hash if credential else None
        )
        if not valid or credential is None or not credential.enabled:
            raise InvalidServiceCredentials()
        current = await self._identities.get(service_id)
        if current != credential:
            raise InvalidServiceCredentials()
        return await self._sessions.issue(
            service_id=service_id, auth_version=credential.identity.auth_version
        )

    async def _current(self, session: ServiceSession) -> ServiceIdentity:
        credential = await self._identities.get(session.service_id)
        if (
            credential is None
            or not credential.enabled
            or credential.identity.auth_version != session.auth_version
        ):
            await self._sessions.revoke(session)
            raise InvalidServiceSession()
        return credential.identity

    async def authenticate(self, token: str) -> ServiceIdentity:
        return await self._current(await self._sessions.resolve(token))

    async def refresh(self, *, token: str, ip: str) -> ServiceTokenPair:
        await self._sessions.rate_limit(operation="refresh", ip=ip)
        pair = await self._sessions.rotate(token)
        await self._current(pair.session)
        return pair


class ServiceAdminService:
    """Bootstrap secrets are generated server-side and returned only once."""

    def __init__(
        self, *, identities: ServiceAdminRepositoryProtocol, passwords: PasswordService
    ) -> None:
        self._identities = identities
        self._passwords = passwords

    async def provision(
        self, *, actor: AuthenticatedUser, provider: str, name: str
    ) -> ProvisionedService:
        secret = token_urlsafe(TOKEN_BYTES)
        encoded = await self._passwords.hash(secret)
        identity = await self._identities.provision(
            actor=actor, provider=provider, name=name, service_id=uuid4(), bootstrap_hash=encoded
        )
        return ProvisionedService(identity=identity, bootstrap_secret=secret)

    async def rotate(self, *, actor: AuthenticatedUser, service_id: UUID) -> ProvisionedService:
        secret = token_urlsafe(TOKEN_BYTES)
        encoded = await self._passwords.hash(secret)
        identity = await self._identities.rotate(
            actor=actor, service_id=service_id, bootstrap_hash=encoded
        )
        return ProvisionedService(identity=identity, bootstrap_secret=secret)

    async def set_enabled(
        self, *, actor: AuthenticatedUser, service_id: UUID, enabled: bool
    ) -> ServiceIdentity:
        return await self._identities.set_enabled(
            actor=actor, service_id=service_id, enabled=enabled
        )
