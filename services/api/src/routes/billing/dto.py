from datetime import datetime
from typing import Annotated
from uuid import UUID

from ai_types.interfaces import BModel
from pydantic import Field, StringConstraints

from ...config.constants import MAX_ADJUSTMENT_REASON_LENGTH, MAX_CREDIT_BALANCE
from ...types.dataclasses.billing import LedgerEntry, LedgerPage, WalletSnapshot
from ...types.enums.billing import LedgerEntryType


class BalanceResponse(BModel):
    unit: str
    available_balance: int
    reserved_balance: int
    total_balance: int

    @classmethod
    def from_snapshot(cls, wallet: WalletSnapshot) -> "BalanceResponse":
        return cls(
            unit=wallet.unit,
            available_balance=wallet.balance.available,
            reserved_balance=wallet.balance.reserved,
            total_balance=wallet.balance.available + wallet.balance.reserved,
        )


class LedgerCursorResponse(BModel):
    created_at: datetime
    id: UUID


class TransactionResponse(BModel):
    id: UUID
    entry_type: LedgerEntryType
    delta_available: int
    delta_reserved: int
    available_after: int
    reserved_after: int
    generation_id: UUID | None
    created_at: datetime

    @classmethod
    def from_entry(cls, entry: LedgerEntry) -> "TransactionResponse":
        return cls(
            id=entry.id,
            entry_type=entry.entry_type,
            delta_available=entry.delta_available,
            delta_reserved=entry.delta_reserved,
            available_after=entry.balance.available,
            reserved_after=entry.balance.reserved,
            generation_id=entry.generation_id,
            created_at=entry.created_at,
        )


class TransactionPageResponse(BModel):
    items: list[TransactionResponse]
    next_cursor: LedgerCursorResponse | None

    @classmethod
    def from_page(cls, page: LedgerPage) -> "TransactionPageResponse":
        cursor = page.next_cursor
        return cls(
            items=[TransactionResponse.from_entry(entry) for entry in page.entries],
            next_cursor=(
                LedgerCursorResponse(id=cursor.id, created_at=cursor.created_at)
                if cursor is not None
                else None
            ),
        )


class AdjustmentRequest(BModel):
    amount: Annotated[int, Field(strict=True, ge=-MAX_CREDIT_BALANCE, le=MAX_CREDIT_BALANCE)]
    reason: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=MAX_ADJUSTMENT_REASON_LENGTH
        ),
    ]
