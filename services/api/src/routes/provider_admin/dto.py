from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from ai_types.interfaces import BModel
from pydantic import Field, SecretStr, StringConstraints

from ...config.constants import PROVIDER_ACCOUNT_IMPORT_LIMIT, PROVIDER_ACCOUNT_MAX_CONCURRENCY
from ...types.dataclasses.credentials import ProviderSecrets
from ...types.dataclasses.providers import ProviderAccountSnapshot, ProviderImportItem
from ...types.enums.providers import ProviderAccountStatus, ProviderAuthType


class CredentialRequest(BModel):
    auth_type: ProviderAuthType
    username: SecretStr | None = Field(default=None, repr=False, max_length=4096)
    password: SecretStr | None = Field(default=None, repr=False, max_length=4096)
    api_key: SecretStr | None = Field(default=None, repr=False, max_length=4096)
    client_id: SecretStr | None = Field(default=None, repr=False, max_length=4096)
    client_secret: SecretStr | None = Field(default=None, repr=False, max_length=4096)

    def secrets(self) -> ProviderSecrets:
        return ProviderSecrets(
            username=self.username,
            password=self.password,
            api_key=self.api_key,
            client_id=self.client_id,
            client_secret=self.client_secret,
        )


class CreateAccountRequest(BModel):
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    max_concurrent_tasks: int = Field(
        default=1, ge=1, le=PROVIDER_ACCOUNT_MAX_CONCURRENCY, strict=True
    )
    credential: CredentialRequest = Field(repr=False)


class AccountResponse(BModel):
    id: UUID
    provider_id: UUID
    label: str
    status: ProviderAccountStatus
    balance: Decimal | None
    reserved_balance: Decimal
    balance_unit: str | None
    max_concurrent_tasks: int
    active_tasks: int

    @classmethod
    def from_snapshot(cls, value: ProviderAccountSnapshot) -> "AccountResponse":
        return cls(
            id=value.id,
            provider_id=value.provider_id,
            label=value.label,
            status=ProviderAccountStatus(value.status),
            balance=value.balance,
            reserved_balance=value.reserved_balance,
            balance_unit=value.balance_unit,
            max_concurrent_tasks=value.max_concurrent_tasks,
            active_tasks=value.active_tasks,
        )


class AccountsResponse(BModel):
    items: tuple[AccountResponse, ...]
    next_after: UUID | None


class CredentialVersionResponse(BModel):
    version: int


class AccountStatusRequest(BModel):
    status: ProviderAccountStatus


class ModelAccessRequest(BModel):
    enabled: bool = Field(strict=True)


class ImportAccountsRequest(BModel):
    dry_run: bool = Field(default=True, strict=True)
    items: list[CreateAccountRequest] = Field(
        min_length=1, max_length=PROVIDER_ACCOUNT_IMPORT_LIMIT, repr=False
    )

    def to_items(self) -> tuple[ProviderImportItem, ...]:
        return tuple(
            ProviderImportItem(
                label=item.label,
                max_concurrent_tasks=item.max_concurrent_tasks,
                auth_type=item.credential.auth_type,
                secrets=item.credential.secrets(),
            )
            for item in self.items
        )


class ImportRowResponse(BModel):
    index: int
    status: Literal["valid", "created", "invalid", "conflict", "unavailable"]
    account_id: UUID | None


class ImportAccountsResponse(BModel):
    dry_run: bool
    items: tuple[ImportRowResponse, ...]


class CredentialMetadataResponse(BModel):
    id: UUID
    version: int
    auth_type: str
    status: str
    created_at: datetime
    expires_at: datetime | None


class CredentialMetadataPage(BModel):
    items: tuple[CredentialMetadataResponse, ...]
    next_before: int | None
