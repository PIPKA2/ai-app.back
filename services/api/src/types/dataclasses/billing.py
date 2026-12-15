from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from ..enums.billing import HoldStatus, LedgerEntryType
from ..enums.generation import GenerationStatus
from .wallet import WalletBalance


@dataclass(frozen=True, slots=True, kw_only=True)
class WalletSnapshot:
    id: UUID
    user_id: UUID
    unit: str
    balance: WalletBalance
    version: int


@dataclass(frozen=True, slots=True, kw_only=True)
class LedgerEntry:
    id: UUID
    wallet_id: UUID
    user_id: UUID
    entry_type: LedgerEntryType
    delta_available: int
    delta_reserved: int
    balance: WalletBalance
    operation_key: str
    created_at: datetime
    generation_id: UUID | None = None
    reference_id: UUID | None = None
    actor_id: UUID | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class WalletHold:
    id: UUID
    wallet_id: UUID
    user_id: UUID
    generation_id: UUID
    amount: int
    status: HoldStatus
    captured_amount: int = 0


@dataclass(frozen=True, slots=True, kw_only=True)
class GenerationCharge:
    id: UUID
    user_id: UUID
    quoted_price: int
    status: GenerationStatus


@dataclass(frozen=True, slots=True, kw_only=True)
class LedgerCursor:
    created_at: datetime
    id: UUID


@dataclass(frozen=True, slots=True, kw_only=True)
class LedgerPage:
    entries: tuple[LedgerEntry, ...]
    next_cursor: LedgerCursor | None
