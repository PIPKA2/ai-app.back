from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from ....errors.billing import BillingConflict
from ....types.dataclasses.billing import (
    GenerationCharge,
    LedgerCursor,
    LedgerEntry,
    WalletHold,
    WalletSnapshot,
)
from ....types.dataclasses.wallet import WalletBalance
from ....types.enums.billing import HoldStatus, LedgerEntryType
from ....types.enums.generation import GenerationStatus
from .. import queries
from ..models.billing import WalletHoldModel, WalletLedgerModel, WalletModel


class WalletRepository:
    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session

    async def get(
        self,
        user_id: UUID,
        *,
        unit: str = "CREDIT",
        for_update: bool = False,
    ) -> WalletSnapshot | None:
        stmt = queries.wallet_by_user(user_id, unit=unit, for_update=for_update)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return WalletSnapshot(
            id=row.id,
            user_id=row.user_id,
            unit=row.unit,
            balance=WalletBalance(row.available_balance, row.reserved_balance),
            version=row.version,
        )

    async def create(self, *, user_id: UUID, wallet_id: UUID) -> None:
        self._session.add(WalletModel(id=wallet_id, user_id=user_id, unit="CREDIT"))

    async def update_balance(self, *, wallet: WalletSnapshot, balance: WalletBalance) -> None:
        stmt = queries.update_wallet_balance(wallet=wallet, balance=balance)
        if (await self._session.execute(stmt)).scalar_one_or_none() is None:
            raise BillingConflict()


class LedgerRepository:
    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _entry(row: WalletLedgerModel) -> LedgerEntry:
        return LedgerEntry(
            id=row.id,
            wallet_id=row.wallet_id,
            user_id=row.user_id,
            entry_type=LedgerEntryType(row.entry_type),
            delta_available=row.delta_available,
            delta_reserved=row.delta_reserved,
            balance=WalletBalance(row.available_after, row.reserved_after),
            operation_key=row.operation_key,
            created_at=row.created_at,
            generation_id=row.generation_id,
            reference_id=row.reference_id,
            actor_id=row.actor_id,
            reason=row.reason,
        )

    async def find(self, operation_key: str) -> LedgerEntry | None:
        stmt = queries.ledger_by_operation(operation_key)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return self._entry(row) if row is not None else None

    async def append(self, entry: LedgerEntry) -> None:
        self._session.add(
            WalletLedgerModel(
                id=entry.id,
                wallet_id=entry.wallet_id,
                user_id=entry.user_id,
                entry_type=entry.entry_type.value,
                delta_available=entry.delta_available,
                delta_reserved=entry.delta_reserved,
                available_after=entry.balance.available,
                reserved_after=entry.balance.reserved,
                operation_key=entry.operation_key,
                created_at=entry.created_at,
                generation_id=entry.generation_id,
                reference_id=entry.reference_id,
                actor_id=entry.actor_id,
                reason=entry.reason,
            )
        )
        await self._session.flush()
        if (
            await self._session.execute(queries.LEDGER_ANALYTICS_OUTBOX, {"ledger_id": entry.id})
        ).scalar_one_or_none() != entry.id:
            raise BillingConflict()

    async def history(
        self,
        *,
        wallet_id: UUID,
        cursor: LedgerCursor | None,
        limit: int,
    ) -> tuple[LedgerEntry, ...]:
        stmt = queries.ledger_history(wallet_id=wallet_id, cursor=cursor, limit=limit)
        rows = (await self._session.execute(stmt)).scalars().all()
        return tuple(self._entry(row) for row in rows)

    async def audit_adjustment(self, entry: LedgerEntry) -> None:
        stmt = queries.AUDIT_WALLET_ADJUSTMENT
        await self._session.execute(
            stmt,
            {
                "id": uuid4(),
                "actor": str(entry.actor_id),
                "wallet": str(entry.wallet_id),
                "metadata": {
                    "ledger_id": str(entry.id),
                    "amount": entry.delta_available,
                    "reason": entry.reason,
                },
            },
        )


class HoldRepository:
    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session

    async def get(self, generation_id: UUID) -> WalletHold | None:
        stmt = queries.lock_wallet_hold(generation_id)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return WalletHold(
            id=row.id,
            wallet_id=row.wallet_id,
            user_id=row.user_id,
            generation_id=row.generation_id,
            amount=row.amount,
            status=HoldStatus(row.status),
            captured_amount=row.captured_amount,
        )

    async def create(self, hold: WalletHold) -> None:
        self._session.add(
            WalletHoldModel(
                id=hold.id,
                wallet_id=hold.wallet_id,
                user_id=hold.user_id,
                generation_id=hold.generation_id,
                amount=hold.amount,
                status=hold.status.value,
                captured_amount=hold.captured_amount,
            )
        )
        await self._session.flush()

    async def settle(self, hold: WalletHold, *, at: datetime) -> None:
        stmt = queries.settle_wallet_hold(hold, at=at)
        if (await self._session.execute(stmt)).scalar_one_or_none() is None:
            raise BillingConflict()


class GenerationChargeRepository:
    """Minimal projection until the generation repositories are implemented."""

    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session

    async def lock(self, *, generation_id: UUID, user_id: UUID) -> GenerationCharge | None:
        stmt = queries.LOCK_GENERATION_CHARGE
        row = (
            (
                await self._session.execute(
                    stmt,
                    {
                        "generation_id": generation_id,
                        "user_id": user_id,
                    },
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            return None
        return GenerationCharge(
            id=row["id"],
            user_id=row["user_id"],
            quoted_price=row["quoted_price"],
            status=GenerationStatus(row["status"]),
        )

    async def has_ready_output(self, *, generation_id: UUID, user_id: UUID) -> bool:
        stmt = queries.HAS_READY_GENERATION_OUTPUT
        return bool(
            (
                await self._session.execute(
                    stmt,
                    {
                        "generation_id": generation_id,
                        "user_id": user_id,
                    },
                )
            ).scalar_one()
        )
