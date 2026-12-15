from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from ..config.constants import (
    MAX_ADJUSTMENT_REASON_LENGTH,
    MAX_CREDIT_BALANCE,
    MAX_IDEMPOTENCY_KEY_LENGTH,
    MAX_LEDGER_PAGE_SIZE,
)
from ..errors.billing import (
    BillingConflict,
    BillingUnavailable,
    InsufficientCredits,
    InvalidBillingOperation,
)
from ..errors.identity import PermissionDenied, ResourceNotFound
from ..types.dataclasses.authenticated_user import AuthenticatedUser
from ..types.dataclasses.billing import (
    GenerationCharge,
    LedgerCursor,
    LedgerEntry,
    LedgerPage,
    WalletHold,
    WalletSnapshot,
)
from ..types.dataclasses.uow import UnitOfWork
from ..types.dataclasses.wallet import WalletBalance
from ..types.enums.billing import HoldStatus, LedgerEntryType
from ..types.enums.generation import GenerationStatus
from ..types.protocols.uow import UnitOfWorkProtocol


class WalletService:
    """Transaction-scoped financial primitives; callers own commit and generation events."""

    def __init__(self, *, transaction: UnitOfWork) -> None:
        self._transaction = transaction

    async def lock_wallet(self, *, user_id: UUID) -> WalletSnapshot:
        wallet = await self._transaction.wallets.get(user_id, for_update=True)
        if wallet is None:
            raise ResourceNotFound()
        return wallet

    async def _lock_charge(self, *, user_id: UUID, generation_id: UUID) -> GenerationCharge:
        charge = await self._transaction.generation_charges.lock(
            user_id=user_id,
            generation_id=generation_id,
        )
        if charge is None:
            raise ResourceNotFound()
        return charge

    @staticmethod
    def _check_balance(balance: WalletBalance) -> None:
        if balance.available + balance.reserved > MAX_CREDIT_BALANCE:
            raise InvalidBillingOperation()

    @staticmethod
    def _check_replay(
        previous: LedgerEntry,
        *,
        wallet: WalletSnapshot,
        kind: LedgerEntryType,
        delta_available: int,
        delta_reserved: int,
        generation_id: UUID | None = None,
        actor_id: UUID | None = None,
        reason: str | None = None,
    ) -> LedgerEntry:
        if (
            previous.wallet_id != wallet.id
            or previous.user_id != wallet.user_id
            or previous.entry_type != kind
            or previous.delta_available != delta_available
            or previous.delta_reserved != delta_reserved
            or previous.generation_id != generation_id
            or previous.actor_id != actor_id
            or previous.reason != reason
        ):
            raise BillingConflict()
        return previous

    async def _record(
        self,
        *,
        wallet: WalletSnapshot,
        balance: WalletBalance,
        operation_key: str,
        kind: LedgerEntryType,
        generation_id: UUID | None = None,
        reference_id: UUID | None = None,
        actor_id: UUID | None = None,
        reason: str | None = None,
    ) -> LedgerEntry:
        self._check_balance(balance)
        entry = LedgerEntry(
            id=uuid4(),
            wallet_id=wallet.id,
            user_id=wallet.user_id,
            entry_type=kind,
            delta_available=balance.available - wallet.balance.available,
            delta_reserved=balance.reserved - wallet.balance.reserved,
            balance=balance,
            operation_key=operation_key,
            created_at=datetime.now(UTC),
            generation_id=generation_id,
            reference_id=reference_id,
            actor_id=actor_id,
            reason=reason,
        )
        await self._transaction.wallets.update_balance(wallet=wallet, balance=balance)
        await self._transaction.ledger.append(entry)
        return entry

    async def adjust(
        self,
        *,
        actor_id: UUID,
        user_id: UUID,
        amount: int,
        reason: str,
        key: str,
    ) -> LedgerEntry:
        reason = reason.strip()
        if (
            type(amount) is not int
            or not 0 < abs(amount) <= MAX_CREDIT_BALANCE
            or not 1 <= len(reason) <= MAX_ADJUSTMENT_REASON_LENGTH
            or not 1 <= len(key) <= MAX_IDEMPOTENCY_KEY_LENGTH
            or any(not 33 <= ord(char) <= 126 for char in key)
        ):
            raise InvalidBillingOperation()
        wallet = await self.lock_wallet(user_id=user_id)
        operation_key = f"admin-adjust:{actor_id}:{key}"
        previous = await self._transaction.ledger.find(operation_key)
        if previous is not None:
            return self._check_replay(
                previous,
                wallet=wallet,
                kind=LedgerEntryType.ADJUSTMENT,
                delta_available=amount,
                delta_reserved=0,
                actor_id=actor_id,
                reason=reason,
            )
        if wallet.balance.available + amount < 0:
            raise InsufficientCredits()
        balance = replace(wallet.balance, available=wallet.balance.available + amount)
        entry = await self._record(
            wallet=wallet,
            balance=balance,
            operation_key=operation_key,
            kind=LedgerEntryType.ADJUSTMENT,
            actor_id=actor_id,
            reason=reason,
        )
        await self._transaction.ledger.audit_adjustment(entry)
        return entry

    async def reserve(self, *, user_id: UUID, generation_id: UUID) -> LedgerEntry:
        # Global lock order: wallet -> generation -> hold. For create, the caller
        # must lock the wallet BEFORE inserting the new generation in this UoW.
        wallet = await self.lock_wallet(user_id=user_id)
        charge = await self._lock_charge(user_id=user_id, generation_id=generation_id)
        amount = charge.quoted_price
        key = f"hold:{generation_id}"
        previous = await self._transaction.ledger.find(key)
        if previous is not None:
            return self._check_replay(
                previous,
                wallet=wallet,
                kind=LedgerEntryType.HOLD,
                delta_available=-amount,
                delta_reserved=amount,
                generation_id=generation_id,
            )
        if charge.status != GenerationStatus.QUEUED or amount < 0:
            raise BillingConflict()
        if await self._transaction.holds.get(generation_id) is not None:
            raise BillingConflict()
        balance = wallet.balance.reserve(amount)
        hold = WalletHold(
            id=uuid4(),
            wallet_id=wallet.id,
            user_id=user_id,
            generation_id=generation_id,
            amount=amount,
            status=HoldStatus.HELD,
        )
        await self._transaction.holds.create(hold)
        return await self._record(
            wallet=wallet,
            balance=balance,
            operation_key=key,
            kind=LedgerEntryType.HOLD,
            generation_id=generation_id,
            reference_id=hold.id,
        )

    async def capture(self, *, user_id: UUID, generation_id: UUID) -> LedgerEntry:
        return await self._settle(user_id=user_id, generation_id=generation_id, capture=True)

    async def release(self, *, user_id: UUID, generation_id: UUID) -> LedgerEntry:
        return await self._settle(user_id=user_id, generation_id=generation_id, capture=False)

    async def _settle(
        self,
        *,
        user_id: UUID,
        generation_id: UUID,
        capture: bool,
    ) -> LedgerEntry:
        # Caller must lock wallet before changing generation state in the same UoW.
        wallet = await self.lock_wallet(user_id=user_id)
        charge = await self._lock_charge(user_id=user_id, generation_id=generation_id)
        hold = await self._transaction.holds.get(generation_id)
        if (
            hold is None
            or hold.wallet_id != wallet.id
            or hold.user_id != user_id
            or hold.amount != charge.quoted_price
        ):
            raise BillingConflict()
        key = f"settle:{generation_id}"
        kind = LedgerEntryType.CAPTURE if capture else LedgerEntryType.RELEASE
        previous = await self._transaction.ledger.find(key)
        if previous is not None:
            return self._check_replay(
                previous,
                wallet=wallet,
                kind=kind,
                delta_available=0 if capture else hold.amount,
                delta_reserved=-hold.amount,
                generation_id=generation_id,
            )
        if hold.status != HoldStatus.HELD or wallet.balance.reserved < hold.amount:
            raise BillingConflict()
        if capture and charge.status != GenerationStatus.COMPLETED:
            raise BillingConflict()
        if not capture and charge.status not in (
            GenerationStatus.FAILED,
            GenerationStatus.CANCELLED,
            GenerationStatus.EXPIRED,
        ):
            raise BillingConflict()
        has_output = await self._transaction.generation_charges.has_ready_output(
            user_id=user_id,
            generation_id=generation_id,
        )
        if has_output != capture:
            raise BillingConflict()
        if capture:
            balance = wallet.balance.capture(hold.amount)
            settled = replace(hold, status=HoldStatus.CAPTURED, captured_amount=hold.amount)
        else:
            balance = wallet.balance.release(hold.amount)
            settled = replace(hold, status=HoldStatus.RELEASED)
        await self._transaction.holds.settle(settled, at=datetime.now(UTC))
        return await self._record(
            wallet=wallet,
            balance=balance,
            operation_key=key,
            kind=kind,
            generation_id=generation_id,
            reference_id=hold.id,
        )


class BillingService:
    def __init__(self, *, uow: UnitOfWorkProtocol) -> None:
        self._uow = uow

    async def balance(self, *, user_id: UUID) -> WalletSnapshot:
        try:
            async with self._uow.open() as transaction:
                wallet = await transaction.wallets.get(user_id)
        except SQLAlchemyError as exc:
            raise BillingUnavailable() from exc
        if wallet is None:
            raise ResourceNotFound()
        return wallet

    async def history(
        self,
        *,
        user_id: UUID,
        cursor: LedgerCursor | None,
        limit: int,
    ) -> LedgerPage:
        if not 1 <= limit <= MAX_LEDGER_PAGE_SIZE or (
            cursor is not None and cursor.created_at.utcoffset() is None
        ):
            raise InvalidBillingOperation()
        try:
            async with self._uow.open() as transaction:
                wallet = await transaction.wallets.get(user_id)
                if wallet is None:
                    raise ResourceNotFound()
                entries = await transaction.ledger.history(
                    wallet_id=wallet.id,
                    cursor=cursor,
                    limit=limit + 1,
                )
        except SQLAlchemyError as exc:
            raise BillingUnavailable() from exc
        next_cursor = None
        if len(entries) > limit:
            last = entries[limit - 1]
            next_cursor = LedgerCursor(id=last.id, created_at=last.created_at)
        return LedgerPage(entries=entries[:limit], next_cursor=next_cursor)

    async def adjust(
        self,
        *,
        actor: AuthenticatedUser,
        user_id: UUID,
        amount: int,
        reason: str,
        key: str,
    ) -> LedgerEntry:
        try:
            async with self._uow.open() as transaction:
                admin = await transaction.users.get(actor.user.id, for_update=True)
                if (
                    admin is None
                    or admin.role != "admin"
                    or admin.status != "active"
                    or admin.auth_version != actor.session.auth_version
                ):
                    raise PermissionDenied()
                return await WalletService(transaction=transaction).adjust(
                    actor_id=admin.id,
                    user_id=user_id,
                    amount=amount,
                    reason=reason,
                    key=key,
                )
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == "23505":
                raise BillingConflict() from exc
            raise BillingUnavailable() from exc
        except SQLAlchemyError as exc:
            raise BillingUnavailable() from exc
