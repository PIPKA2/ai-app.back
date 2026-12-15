from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from ..enums.providers import ProviderAuthType
from .credentials import ProviderSecrets


@dataclass(frozen=True, slots=True, kw_only=True)
class ProviderAccountSnapshot:
    id: UUID
    provider_id: UUID
    label: str
    status: str
    balance: Decimal | None
    reserved_balance: Decimal
    balance_unit: str | None
    max_concurrent_tasks: int
    active_tasks: int


@dataclass(frozen=True, slots=True, kw_only=True)
class ProviderImportItem:
    label: str
    max_concurrent_tasks: int
    auth_type: ProviderAuthType
    secrets: ProviderSecrets


@dataclass(frozen=True, slots=True, kw_only=True)
class ProviderImportResult:
    index: int
    status: Literal["valid", "created", "invalid", "conflict", "unavailable"]
    account_id: UUID | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class CredentialMetadata:
    id: UUID
    version: int
    auth_type: str
    status: str
    created_at: datetime
    expires_at: datetime | None
