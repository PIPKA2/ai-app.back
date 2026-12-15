from collections import Counter
from uuid import UUID, uuid4

from ..config.constants import (
    ADMIN_ACCOUNT_STATUSES,
    PROVIDER_ACCOUNT_IMPORT_LIMIT,
    PROVIDER_ACCOUNT_MAX_CONCURRENCY,
    PROVIDER_ACCOUNT_MAX_PAGE_SIZE,
    PROVIDER_AUTH_FIELDS,
)
from ..errors.identity import PermissionDenied
from ..errors.provider_accounts import (
    InvalidProviderAccount,
    ProviderAccountConflict,
    ProviderAccountUnavailable,
)
from ..types.dataclasses.authenticated_user import AuthenticatedUser
from ..types.dataclasses.credentials import CredentialScope, EncryptedCredential, ProviderSecrets
from ..types.dataclasses.providers import (
    CredentialMetadata,
    ProviderAccountSnapshot,
    ProviderImportItem,
    ProviderImportResult,
)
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

    async def import_accounts(
        self,
        *,
        actor: AuthenticatedUser,
        provider: str,
        items: tuple[ProviderImportItem, ...],
        dry_run: bool,
    ) -> tuple[ProviderImportResult, ...]:
        self._require_admin(actor)
        if not 1 <= len(items) <= PROVIDER_ACCOUNT_IMPORT_LIMIT:
            raise InvalidProviderAccount()
        counts = Counter(item.label for item in items)
        existing = await self._accounts.existing_labels(
            actor=actor, provider=provider, labels=tuple(counts)
        )
        results: list[ProviderImportResult] = []
        for index, item in enumerate(items):
            if counts[item.label] > 1 or item.label in existing:
                results.append(ProviderImportResult(index=index, status="conflict"))
                continue
            try:
                if (
                    not item.label.strip()
                    or len(item.label) > 128
                    or not 1 <= item.max_concurrent_tasks <= PROVIDER_ACCOUNT_MAX_CONCURRENCY
                ):
                    raise InvalidProviderAccount()
                envelope = await self._encrypt(
                    account_id=uuid4(), version=1, auth_type=item.auth_type, secrets=item.secrets
                )
                if dry_run:
                    results.append(ProviderImportResult(index=index, status="valid"))
                    continue
                account = await self._accounts.create(
                    actor=actor,
                    provider=provider,
                    label=item.label,
                    max_concurrent_tasks=item.max_concurrent_tasks,
                    credential=envelope,
                )
                results.append(
                    ProviderImportResult(index=index, status="created", account_id=account.id)
                )
            except InvalidProviderAccount:
                results.append(ProviderImportResult(index=index, status="invalid"))
            except ProviderAccountConflict:
                results.append(ProviderImportResult(index=index, status="conflict"))
            except ProviderAccountUnavailable:
                results.append(ProviderImportResult(index=index, status="unavailable"))
        return tuple(results)

    async def list_accounts(
        self, *, actor: AuthenticatedUser, provider: str, after: UUID | None, limit: int
    ) -> tuple[ProviderAccountSnapshot, ...]:
        self._require_admin(actor)
        if not 1 <= limit <= PROVIDER_ACCOUNT_MAX_PAGE_SIZE:
            raise InvalidProviderAccount()
        return await self._accounts.list_accounts(
            actor=actor, provider=provider, after=after, limit=limit
        )

    async def credentials(
        self, *, actor: AuthenticatedUser, account_id: UUID, before: int | None, limit: int
    ) -> tuple[CredentialMetadata, ...]:
        self._require_admin(actor)
        if not 1 <= limit <= PROVIDER_ACCOUNT_MAX_PAGE_SIZE or (before is not None and before < 1):
            raise InvalidProviderAccount()
        return await self._accounts.credentials(
            actor=actor, account_id=account_id, before=before, limit=limit
        )

    async def revoke(
        self, *, actor: AuthenticatedUser, account_id: UUID, credential_id: UUID
    ) -> None:
        self._require_admin(actor)
        await self._accounts.revoke(actor=actor, account_id=account_id, credential_id=credential_id)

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
