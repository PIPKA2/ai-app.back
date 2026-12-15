from uuid import UUID, uuid4

from ..config.constants import (
    ADMIN_ACCOUNT_STATUSES,
    PROVIDER_ACCOUNT_MAX_CONCURRENCY,
    PROVIDER_ACCOUNT_MAX_PAGE_SIZE,
    PROVIDER_AUTH_FIELDS,
)
from ..errors.identity import PermissionDenied
from ..errors.provider_accounts import InvalidProviderAccount, ProviderAccountUnavailable
from ..types.dataclasses.authenticated_user import AuthenticatedUser
from ..types.dataclasses.credentials import CredentialScope, EncryptedCredential, ProviderSecrets
from ..types.dataclasses.providers import ProviderAccountSnapshot
from ..types.enums.providers import ProviderAccountStatus, ProviderAuthType
from ..types.protocols.provider_admin import ProviderAdminRepositoryProtocol
from .credentials import CredentialCipher


class ProviderAdminService:
    def __init__(
        self, *, accounts: ProviderAdminRepositoryProtocol, cipher: CredentialCipher | None
    ) -> None:
        self._accounts = accounts
        self._cipher = cipher

    @staticmethod
    def _require_admin(actor: AuthenticatedUser) -> None:
        if actor.user.role != "admin" or actor.user.status != "active":
            raise PermissionDenied()

    async def _encrypt(
        self,
        *,
        account_id: UUID,
        version: int,
        auth_type: ProviderAuthType,
        secrets: ProviderSecrets,
    ) -> EncryptedCredential:
        expected = PROVIDER_AUTH_FIELDS.get(auth_type)
        supplied = frozenset(
            name
            for name in ProviderSecrets.__dataclass_fields__
            if getattr(secrets, name) is not None
        )
        if supplied != expected:
            raise InvalidProviderAccount()
        if self._cipher is None:
            raise ProviderAccountUnavailable()
        scope = CredentialScope(
            id=uuid4(),
            account_id=account_id,
            purpose="generation",
            auth_type=auth_type.value,
            version=version,
        )
        try:
            return await self._cipher.encrypt(scope=scope, secrets=secrets)
        except ValueError:
            raise InvalidProviderAccount() from None
        except Exception:
            # Never surface KMS or encryption inputs in the HTTP error.
            raise ProviderAccountUnavailable() from None

    async def create(
        self,
        *,
        actor: AuthenticatedUser,
        provider: str,
        label: str,
        max_concurrent_tasks: int,
        auth_type: ProviderAuthType,
        secrets: ProviderSecrets,
    ) -> ProviderAccountSnapshot:
        self._require_admin(actor)
        if not 1 <= max_concurrent_tasks <= PROVIDER_ACCOUNT_MAX_CONCURRENCY or not label.strip():
            raise InvalidProviderAccount()
        envelope = await self._encrypt(
            account_id=uuid4(), version=1, auth_type=auth_type, secrets=secrets
        )
        return await self._accounts.create(
            actor=actor,
            provider=provider,
            label=label,
            max_concurrent_tasks=max_concurrent_tasks,
            credential=envelope,
        )

    async def list_accounts(
        self, *, actor: AuthenticatedUser, provider: str, after: UUID | None, limit: int
    ) -> tuple[ProviderAccountSnapshot, ...]:
        self._require_admin(actor)
        if not 1 <= limit <= PROVIDER_ACCOUNT_MAX_PAGE_SIZE:
            raise InvalidProviderAccount()
        return await self._accounts.list_accounts(
            actor=actor, provider=provider, after=after, limit=limit
        )

    async def rotate(
        self,
        *,
        actor: AuthenticatedUser,
        account_id: UUID,
        auth_type: ProviderAuthType,
        secrets: ProviderSecrets,
    ) -> int:
        self._require_admin(actor)
        version = await self._accounts.next_version(actor=actor, account_id=account_id)
        envelope = await self._encrypt(
            account_id=account_id, version=version, auth_type=auth_type, secrets=secrets
        )
        return await self._accounts.rotate(actor=actor, credential=envelope)

    async def set_status(
        self, *, actor: AuthenticatedUser, account_id: UUID, status: ProviderAccountStatus
    ) -> None:
        self._require_admin(actor)
        if status not in ADMIN_ACCOUNT_STATUSES:
            raise InvalidProviderAccount()
        await self._accounts.set_status(actor=actor, account_id=account_id, status=status)

    async def set_model_access(
        self, *, actor: AuthenticatedUser, account_id: UUID, provider_model_id: UUID, enabled: bool
    ) -> None:
        self._require_admin(actor)
        await self._accounts.set_model_access(
            actor=actor, account_id=account_id, provider_model_id=provider_model_id, enabled=enabled
        )
