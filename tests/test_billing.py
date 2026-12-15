from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from typing import cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql.uow import UnitOfWorkFactory
from ai_api.errors.billing import BillingConflict, InsufficientCredits, InvalidBillingOperation
from ai_api.errors.identity import PermissionDenied
from ai_api.services.billing import BillingService, WalletService
from ai_api.types.dataclasses.authenticated_user import AuthenticatedUser
from ai_api.types.dataclasses.billing import GenerationCharge, LedgerCursor, WalletSnapshot
from ai_api.types.dataclasses.uow import UnitOfWork
from ai_api.types.dataclasses.user import UserAccount
from ai_api.types.dataclasses.user_sessions import SessionIdentity
from ai_api.types.dataclasses.wallet import WalletBalance
from ai_api.types.enums.billing import HoldStatus, LedgerEntryType
from ai_api.types.enums.generation import GenerationStatus


@pytest.fixture
def wallet_context():
    wallet = WalletSnapshot(
        id=uuid4(), user_id=uuid4(), unit="CREDIT", balance=WalletBalance(100), version=0
    )
    charge = GenerationCharge(
        id=uuid4(), user_id=wallet.user_id, quoted_price=30, status=GenerationStatus.QUEUED
    )
    tx = UnitOfWork(
        api_keys=AsyncMock(),
        users=AsyncMock(),
        wallets=AsyncMock(),
        subscriptions=AsyncMock(),
        provider_accounts=AsyncMock(),
        ledger=AsyncMock(),
        holds=AsyncMock(),
        generation_charges=AsyncMock(),
        generations=AsyncMock(),
    )
    tx.wallets.get.return_value = wallet
    tx.generation_charges.lock.return_value = charge
    tx.ledger.find.return_value = None
    tx.holds.get.return_value = None
    return tx, wallet, charge


@pytest.mark.asyncio
async def test_hold_and_idempotent_replay(wallet_context):
    tx, wallet, charge = wallet_context
    service = WalletService(transaction=tx)
    entry = await service.reserve(user_id=wallet.user_id, generation_id=charge.id)
    assert entry.balance == WalletBalance(70, 30)
    assert entry.operation_key == f"hold:{charge.id}"
    assert entry.entry_type == LedgerEntryType.HOLD
    hold = tx.holds.create.call_args.args[0]
    assert hold.amount == 30 and hold.status == HoldStatus.HELD
    tx.wallets.get.assert_awaited_once_with(wallet.user_id, for_update=True)
    tx.ledger.find.return_value = entry
    tx.generation_charges.lock.return_value = replace(charge, status=GenerationStatus.PROCESSING)
    assert await service.reserve(user_id=wallet.user_id, generation_id=charge.id) == entry
    tx.ledger.append.assert_awaited_once()
    tx.wallets.update_balance.assert_awaited_once()


@pytest.mark.asyncio
async def test_insufficient_hold_never_writes(wallet_context):
    tx, wallet, charge = wallet_context
    tx.wallets.get.return_value = replace(wallet, balance=WalletBalance(29))
    with pytest.raises(InsufficientCredits):
        await WalletService(transaction=tx).reserve(user_id=wallet.user_id, generation_id=charge.id)
    tx.holds.create.assert_not_awaited()
    tx.wallets.update_balance.assert_not_awaited()
    tx.ledger.append.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("capture", [True, False])
async def test_settlement_once_and_opposite_conflicts(wallet_context, capture):
    tx, wallet, charge = wallet_context
    service = WalletService(transaction=tx)
    await service.reserve(user_id=wallet.user_id, generation_id=charge.id)
    hold = tx.holds.create.call_args.args[0]
    tx.holds.get.return_value = hold
    tx.wallets.get.return_value = replace(wallet, balance=WalletBalance(70, 30), version=1)
    tx.generation_charges.lock.return_value = replace(
        charge,
        status=GenerationStatus.COMPLETED if capture else GenerationStatus.FAILED,
    )
    tx.generation_charges.has_ready_output.return_value = capture
    settle = service.capture if capture else service.release
    opposite = service.release if capture else service.capture
    entry = await settle(user_id=wallet.user_id, generation_id=charge.id)
    assert entry.balance == (WalletBalance(70) if capture else WalletBalance(100))
    assert entry.operation_key == f"settle:{charge.id}"
    assert entry.delta_reserved == -30
    assert entry.delta_available == (0 if capture else 30)
    tx.ledger.find.return_value = entry
    tx.holds.get.return_value = tx.holds.settle.call_args.args[0]
    assert await settle(user_id=wallet.user_id, generation_id=charge.id) == entry
    with pytest.raises(BillingConflict):
        await opposite(user_id=wallet.user_id, generation_id=charge.id)
    tx.holds.settle.assert_awaited_once()
    assert tx.ledger.append.await_count == 2


@pytest.mark.asyncio
async def test_nonterminal_or_missing_asset_blocks_settlement(wallet_context):
    tx, wallet, charge = wallet_context
    service = WalletService(transaction=tx)
    await service.reserve(user_id=wallet.user_id, generation_id=charge.id)
    tx.holds.get.return_value = tx.holds.create.call_args.args[0]
    tx.wallets.get.return_value = replace(wallet, balance=WalletBalance(70, 30))
    for status in (GenerationStatus.NEEDS_RECONCILIATION, GenerationStatus.CANCEL_REQUESTED):
        tx.generation_charges.lock.return_value = replace(charge, status=status)
        with pytest.raises(BillingConflict):
            await service.release(user_id=wallet.user_id, generation_id=charge.id)
    tx.generation_charges.lock.return_value = replace(charge, status=GenerationStatus.COMPLETED)
    tx.generation_charges.has_ready_output.return_value = False
    with pytest.raises(BillingConflict):
        await service.capture(user_id=wallet.user_id, generation_id=charge.id)
    tx.holds.settle.assert_not_awaited()


@pytest.mark.asyncio
async def test_adjustment_audit_and_payload_conflict(wallet_context):
    tx, wallet, _ = wallet_context
    service = WalletService(transaction=tx)
    args = dict(actor_id=uuid4(), user_id=wallet.user_id, amount=20, reason="test credit", key="a")
    entry = await service.adjust(**args)
    assert entry.balance == WalletBalance(120)
    tx.ledger.audit_adjustment.assert_awaited_once_with(entry)
    tx.ledger.find.return_value = entry
    assert await service.adjust(**args) == entry
    with pytest.raises(BillingConflict):
        await service.adjust(**{**args, "amount": 21})
    with pytest.raises(BillingConflict):
        await service.adjust(**{**args, "reason": "different"})
    tx.ledger.find.return_value = None
    with pytest.raises(InsufficientCredits):
        await service.adjust(**{**args, "amount": -101})
    with pytest.raises(InvalidBillingOperation):
        await service.adjust(**{**args, "amount": 0})
    with pytest.raises(InvalidBillingOperation):
        await service.adjust(**{**args, "amount": 2**63 - 1})
    tx.ledger.append.assert_awaited_once()


@pytest.mark.asyncio
async def test_history_cursor_and_admin_revalidation(wallet_context):
    tx, wallet, _ = wallet_context
    entry = await WalletService(transaction=tx).adjust(
        actor_id=uuid4(),
        user_id=wallet.user_id,
        amount=10,
        reason="test",
        key="key",
    )
    tx.ledger.history.return_value = (entry, replace(entry, id=uuid4()))

    class FakeUow:
        @asynccontextmanager
        async def open(self) -> AsyncIterator[UnitOfWork]:
            yield tx

    service = BillingService(uow=cast(UnitOfWorkFactory, FakeUow()))
    page = await service.history(user_id=wallet.user_id, cursor=None, limit=1)
    assert page.entries == (entry,)
    assert page.next_cursor == LedgerCursor(id=entry.id, created_at=entry.created_at)
    tx.ledger.history.assert_awaited_once_with(wallet_id=wallet.id, cursor=None, limit=2)
    with pytest.raises(InvalidBillingOperation):
        await service.history(
            user_id=wallet.user_id,
            cursor=LedgerCursor(id=uuid4(), created_at=datetime.now(UTC).replace(tzinfo=None)),
            limit=1,
        )
    user = UserAccount(id=uuid4(), email="admin@example.test", role="admin", status="active")
    actor = AuthenticatedUser(
        user=user, session=SessionIdentity(user_id=user.id, session_id=uuid4(), auth_version=0)
    )
    tx.users.get.return_value = replace(user, role="user")
    with pytest.raises(PermissionDenied):
        await service.adjust(actor=actor, user_id=wallet.user_id, amount=10, reason="test", key="a")
    tx.users.get.assert_awaited_once_with(user.id, for_update=True)
