from typing import Protocol
from uuid import UUID

from ..dataclasses.authenticated_user import AuthenticatedUser
from ..dataclasses.credentials import EncryptedCredential
from ..dataclasses.providers import CredentialMetadata, ProviderAccountSnapshot
from ..enums.providers import ProviderAccountStatus


class ProviderAdminRepositoryProtocol(Protocol):
    async def create(
        self,
        *,
        actor: AuthenticatedUser,
        provider: str,
        label: str,
        max_concurrent_tasks: int,
        credential: EncryptedCredential,
    ) -> ProviderAccountSnapshot: ...

    async def list_accounts(
        self, *, actor: AuthenticatedUser, provider: str, after: UUID | None, limit: int
    ) -> tuple[ProviderAccountSnapshot, ...]: ...

    async def existing_labels(
        self, *, actor: AuthenticatedUser, provider: str, labels: tuple[str, ...]
    ) -> frozenset[str]: ...

    async def credentials(
        self, *, actor: AuthenticatedUser, account_id: UUID, before: int | None, limit: int
    ) -> tuple[CredentialMetadata, ...]: ...

    async def revoke(
        self, *, actor: AuthenticatedUser, account_id: UUID, credential_id: UUID
    ) -> None: ...

    async def next_version(self, *, actor: AuthenticatedUser, account_id: UUID) -> int: ...

    async def rotate(self, *, actor: AuthenticatedUser, credential: EncryptedCredential) -> int: ...

    async def set_status(
        self, *, actor: AuthenticatedUser, account_id: UUID, status: ProviderAccountStatus
    ) -> None: ...

    async def set_model_access(
        self, *, actor: AuthenticatedUser, account_id: UUID, provider_model_id: UUID, enabled: bool
    ) -> None: ...
