from contextlib import asynccontextmanager
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from ai_api.datasources.postgresql import queries
from ai_api.datasources.postgresql.repositories.settlement import PostgreSQLSettlement
from ai_api.errors.billing import BillingConflict, BillingUnavailable
from ai_api.services.settlement import SettlementService
from ai_api.types.dataclasses.billing import GenerationCharge, WalletHold, WalletSnapshot
from ai_api.types.dataclasses.settlement import SettlementCandidate
from ai_api.types.dataclasses.uow import UnitOfWork
from ai_api.types.dataclasses.wallet import WalletBalance
from ai_api.types.enums.billing import HoldStatus, LedgerEntryType
from ai_api.types.enums.generation import GenerationStatus
from sqlalchemy.exc import SQLAlchemyError


class Session:
    def __init__(self, candidate, mode):
        self.candidate = candidate
        self.mode = mode
        self.calls = []
        self.attempt = dict(
            attempt_id=uuid4(),
            fence=4,
            account_id=uuid4(),
            estimated_cost=Decimal("1.5"),
            cost_unit="VENDOR",
            result_count=1,
        )
        self.receipt = dict(
            output_index=0,
            content_type="video/mp4",
            byte_size=1024,
            sha256=b"a" * 32,
            object_key=f"users/{candidate.user_id}/generations/{candidate.generation_id}/attempts/{self.attempt['attempt_id']}/0.mp4",
        )

    async def execute(self, statement, params):
        self.calls.append((statement, dict(params)))
        result = MagicMock()
        if statement is queries.SETTLEMENT_LOCK_GENERATION:
            result.mappings.return_value.one_or_none.return_value = dict(
                status="completed" if self.mode == "replay" else "uploading",
                operation="text-to-video",
            )
        elif statement is queries.SETTLEMENT_LOCK_ATTEMPT:
            result.mappings.return_value.one_or_none.return_value = self.attempt
        elif statement is queries.SETTLEMENT_RECEIPTS:
            result.mappings.return_value.all.return_value = (
                [] if self.mode == "missing" else [self.receipt]
            )
        elif statement is queries.SETTLEMENT_RELEASE_ACCOUNT and self.mode == "account_conflict":
            result.scalar_one_or_none.return_value = None
        elif statement is queries.SETTLEMENT_TERMINAL_FACTS:
            result.mappings.return_value.one_or_none.return_value = dict(
                user_ref=self.candidate.user_id, model_id=uuid4(), provider_id=uuid4(),
                account_id=self.attempt['account_id'], operation="text-to-video",
                quoted_credits=30, captured_credits=30, queue_latency_ms=10,
                duration_ms=100, attempt_duration_ms=90, error_code=None,
            )
        elif statement is queries.SETTLEMENT_FINISH_GENERATION:
            result.scalar_one_or_none.return_value = 6
        else:
            result.scalar_one_or_none.return_value = uuid4()
        return result


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    [
        "success",
        "replay",
        "missing",
        "wrong_key",
        "wrong_type",
        "incomplete",
        "wrong_index",
        "account_conflict",
    ],
)
async def test_settlement_repository(mode):
    candidate = SettlementCandidate(generation_id=uuid4(), user_id=uuid4())
    session = Session(candidate, mode)
    if mode == "wrong_key":
        session.receipt["object_key"] = "users/other/result.mp4"
    elif mode == "wrong_type":
        session.receipt["content_type"] = "image/png"
    elif mode == "incomplete":
        session.attempt["result_count"] = 2
    elif mode == "wrong_index":
        session.receipt["output_index"] = 1
    repo = PostgreSQLSettlement(session=session)
    if mode in ("success", "replay", "missing"):
        assert await repo.complete(candidate=candidate) is (mode == "success")
    else:
        with pytest.raises(BillingConflict):
            await repo.complete(candidate=candidate)
    statements = [q for q, _ in session.calls]
    if mode == "success":
        assert statements == [
            queries.SETTLEMENT_LOCK_GENERATION,
            queries.SETTLEMENT_LOCK_ATTEMPT,
            queries.SETTLEMENT_RECEIPTS,
            queries.SETTLEMENT_LOCK_ACCOUNT,
            queries.SETTLEMENT_RELEASE_RESERVATION,
            queries.SETTLEMENT_RELEASE_ACCOUNT,
            queries.SETTLEMENT_INSERT_ASSET,
            queries.SETTLEMENT_FINISH_ATTEMPT,
            queries.SETTLEMENT_FINISH_GENERATION,
            queries.SETTLEMENT_TERMINAL_FACTS,
            queries.INTENT_EVENT,
            queries.DISPATCH_OUTBOX,
        ]
        event = session.calls[-1][1]["payload"]
        assert event["status"] == "completed" and event["state_version"] == 6
        assert event["schema_version"] == 2
        assert event["terminal"]["captured_credits"] == 30
        assert "object_key" not in event and "sha256" not in event
    else:
        assert queries.SETTLEMENT_INSERT_ASSET not in statements
        assert queries.INTENT_EVENT not in statements


class Factory:
    def __init__(self, tx, repository, candidate):
        self.tx, self.repository, self.candidate = tx, repository, candidate
        self.committed = self.rolled_back = False

    @asynccontextmanager
    async def open(self):
        try:
            yield self.tx, self.repository
        except Exception:
            self.rolled_back = True
            raise
        else:
            self.committed = True

    async def due(self, *, limit):
        return (self.candidate,)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode", ["success", "replay", "capture_conflict", "ledger_failure", "prior_settlement"]
)
async def test_wallet_and_completion_share_transaction(mode):
    candidate = SettlementCandidate(generation_id=uuid4(), user_id=uuid4())
    wallet = WalletSnapshot(
        id=uuid4(),
        user_id=candidate.user_id,
        unit="CREDIT",
        balance=WalletBalance(70, 30),
        version=1,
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
    tx.ledger.find.return_value = None if mode != "prior_settlement" else object()
    tx.holds.get.return_value = WalletHold(
        id=uuid4(),
        wallet_id=wallet.id,
        user_id=wallet.user_id,
        generation_id=candidate.generation_id,
        amount=30,
        status=HoldStatus.HELD,
    )
    tx.generation_charges.lock.return_value = GenerationCharge(
        id=candidate.generation_id,
        user_id=wallet.user_id,
        quoted_price=30,
        status=GenerationStatus.COMPLETED,
    )
    tx.generation_charges.has_ready_output.return_value = mode != "capture_conflict"
    if mode == "ledger_failure":
        tx.ledger.append.side_effect = SQLAlchemyError("fixture")
    repository = AsyncMock()

    async def complete(*, candidate):
        tx.wallets.get.assert_awaited_once_with(candidate.user_id, for_update=True)
        return mode != "replay"

    repository.complete.side_effect = complete
    factory = Factory(tx, repository, candidate)
    service = SettlementService(uow=factory)
    if mode in ("success", "replay"):
        assert await service.run_once() == int(mode == "success")
        assert factory.committed
        if mode == "success":
            entry = tx.ledger.append.await_args.args[0]
            assert entry.entry_type is LedgerEntryType.CAPTURE
            assert entry.balance == WalletBalance(70, 0)
            assert entry.operation_key == f"settle:{candidate.generation_id}"
        else:
            tx.ledger.append.assert_not_awaited()
    else:
        with pytest.raises(BillingUnavailable if mode == "ledger_failure" else BillingConflict):
            await service.complete(candidate=candidate)
        assert factory.rolled_back and not factory.committed


def test_settlement_fences_and_account_refresh():
    assert "mr.fence = a.fence" in str(queries.SETTLEMENT_DUE)
    assert "fence = :fence" in str(queries.SETTLEMENT_RECEIPTS)
    assert "generation.media_receipts" in str(queries.MEDIA_LOCK_GENERATION)
    assert "generation.media_receipts" in str(queries.MEDIA_LOCK_ATTEMPT)
    assert "generation.media_receipts" in str(queries.MEDIA_BIND_ATTEMPT)
    assert "balance_checked_at = NULL" in str(queries.SETTLEMENT_RELEASE_ACCOUNT)
    assert "actual_cost" not in str(queries.SETTLEMENT_FINISH_ATTEMPT)


def test_settlement_configuration_without_redis(monkeypatch):
    from ai_api.config.resources import PostgreSQLCoreConfig, ResourceConfig
    from pydantic import ValidationError

    for key, value in {
        "POSTGRES_HOST": "postgres",
        "POSTGRES_DB": "fixture",
        "POSTGRES_CORE_USER": "ai_core",
        "POSTGRES_CORE_PASSWORD": "fixture",
    }.items():
        monkeypatch.setenv(key, value)
    for key in (
        "REDIS_AUTH_HOST",
        "REDIS_AUTH_PASSWORD",
        "REDIS_RUNTIME_HOST",
        "REDIS_RUNTIME_PASSWORD",
    ):
        monkeypatch.delenv(key, raising=False)
    assert PostgreSQLCoreConfig.from_env().postgres.host == "postgres"
    with pytest.raises(ValidationError):
        ResourceConfig.from_env()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    [
        "failed",
        "cancelled",
        "unknown",
        "missing",
        "replay",
        "wrong_error",
        "wrong_generation_error",
        "has_success",
        "has_receipts",
        "nonzero_results",
        "account_conflict",
        "generation_conflict",
    ],
)
async def test_release_repository(mode):
    candidate = SettlementCandidate(
        generation_id=uuid4(), user_id=uuid4(), status=GenerationStatus.NEEDS_RECONCILIATION
    )
    state = "cancelled" if mode == "cancelled" else "failed"
    error = f"UPSTREAM_{state.upper()}"
    attempt = dict(
        attempt_id=uuid4(),
        fence=5,
        account_id=uuid4(),
        estimated_cost=Decimal("1.5"),
        cost_unit="VENDOR",
        error_code=error,
        observed_state=state,
        result_count=0,
        has_success=False,
        has_receipts=False,
    )
    generation = dict(status="needs_reconciliation", error_code=error)
    mutations = {
        "unknown": {"observed_state": "unknown"},
        "wrong_error": {"error_code": "UPSTREAM_STATUS_UNKNOWN"},
        "has_success": {"has_success": True},
        "has_receipts": {"has_receipts": True},
        "nonzero_results": {"result_count": 1},
    }
    attempt.update(mutations.get(mode, {}))
    if mode == "replay":
        generation["status"] = "failed"
    elif mode == "wrong_generation_error":
        generation["error_code"] = "UPSTREAM_STATUS_UNKNOWN"
    session = AsyncMock()

    async def execute(statement, params):
        result = MagicMock()
        if statement is queries.SETTLEMENT_LOCK_GENERATION:
            result.mappings.return_value.one_or_none.return_value = generation
        elif statement is queries.SETTLEMENT_LOCK_FAILED_ATTEMPT:
            result.mappings.return_value.one_or_none.return_value = (
                None if mode == "missing" else attempt
            )
        elif statement is queries.SETTLEMENT_TERMINAL_FACTS:
            result.mappings.return_value.one_or_none.return_value = dict(
                user_ref=candidate.user_id, model_id=uuid4(), provider_id=uuid4(),
                account_id=attempt['account_id'], operation="text-to-video",
                quoted_credits=30, captured_credits=0, queue_latency_ms=10,
                duration_ms=100, attempt_duration_ms=90, error_code=error,
            )
        elif (statement is queries.SETTLEMENT_RELEASE_ACCOUNT and mode == "account_conflict") or (
            statement is queries.SETTLEMENT_FAIL_GENERATION and mode == "generation_conflict"
        ):
            result.scalar_one_or_none.return_value = None
        else:
            result.scalar_one_or_none.return_value = 7
        return result

    session.execute.side_effect = execute
    repo = PostgreSQLSettlement(session=session)
    if mode in ("failed", "cancelled", "missing", "replay"):
        assert await repo.release(candidate=candidate) is (mode in ("failed", "cancelled"))
    else:
        with pytest.raises(BillingConflict):
            await repo.release(candidate=candidate)
    statements = [call.args[0] for call in session.execute.await_args_list]
    assert queries.SETTLEMENT_INSERT_ASSET not in statements
    if mode in ("failed", "cancelled"):
        assert statements == [
            queries.SETTLEMENT_LOCK_GENERATION,
            queries.SETTLEMENT_LOCK_FAILED_ATTEMPT,
            queries.SETTLEMENT_LOCK_ACCOUNT,
            queries.SETTLEMENT_RELEASE_RESERVATION,
            queries.SETTLEMENT_RELEASE_ACCOUNT,
            queries.SETTLEMENT_FAIL_ATTEMPT,
            queries.SETTLEMENT_FAIL_GENERATION,
            queries.SETTLEMENT_TERMINAL_FACTS,
            queries.INTENT_EVENT,
            queries.DISPATCH_OUTBOX,
        ]
        assert session.execute.await_args_list[-1].args[1]["event_type"] == f"generation.{state}"
        assert session.execute.await_args_list[-1].args[1]["payload"]["status"] == state
    else:
        assert queries.DISPATCH_OUTBOX not in statements
    if mode not in ("failed", "cancelled", "account_conflict", "generation_conflict"):
        assert queries.SETTLEMENT_RELEASE_RESERVATION not in statements


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    [
        "failed",
        "cancelled",
        "replay",
        "ready_output",
        "wrong_status",
        "ledger_failure",
        "prior_settlement",
    ],
)
async def test_release_and_terminal_state_share_transaction(mode):
    candidate = SettlementCandidate(
        generation_id=uuid4(), user_id=uuid4(), status=GenerationStatus.NEEDS_RECONCILIATION
    )
    wallet = WalletSnapshot(
        id=uuid4(),
        user_id=candidate.user_id,
        unit="CREDIT",
        balance=WalletBalance(70, 30),
        version=1,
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
    tx.ledger.find.return_value = object() if mode == "prior_settlement" else None
    tx.holds.get.return_value = WalletHold(
        id=uuid4(),
        wallet_id=wallet.id,
        user_id=wallet.user_id,
        generation_id=candidate.generation_id,
        amount=30,
        status=HoldStatus.HELD,
    )
    status = {
        "cancelled": GenerationStatus.CANCELLED,
        "wrong_status": GenerationStatus.NEEDS_RECONCILIATION,
    }.get(mode, GenerationStatus.FAILED)
    tx.generation_charges.lock.return_value = GenerationCharge(
        id=candidate.generation_id, user_id=wallet.user_id, quoted_price=30, status=status
    )
    tx.generation_charges.has_ready_output.return_value = mode == "ready_output"
    if mode == "ledger_failure":
        tx.ledger.append.side_effect = SQLAlchemyError("fixture")
    repository = AsyncMock()

    async def release(*, candidate):
        tx.wallets.get.assert_awaited_once_with(candidate.user_id, for_update=True)
        return mode != "replay"

    repository.release.side_effect = release
    factory = Factory(tx, repository, candidate)
    service = SettlementService(uow=factory)
    if mode in ("failed", "cancelled", "replay"):
        assert await service.run_once() == int(mode != "replay")
        assert factory.committed
        if mode != "replay":
            entry = tx.ledger.append.await_args.args[0]
            assert entry.entry_type is LedgerEntryType.RELEASE
            assert entry.balance == WalletBalance(100, 0)
            assert entry.operation_key == f"settle:{candidate.generation_id}"
            assert tx.holds.settle.await_args.args[0].status is HoldStatus.RELEASED
        else:
            tx.ledger.append.assert_not_awaited()
    else:
        with pytest.raises(BillingUnavailable if mode == "ledger_failure" else BillingConflict):
            await service.run_once()
        assert factory.rolled_back and not factory.committed
    repository.complete.assert_not_awaited()


def test_failure_settlement_requires_current_terminal_observation():
    from ai_api.config.constants import OUTBOX_EVENT_TYPES

    for query in (queries.SETTLEMENT_DUE, queries.SETTLEMENT_LOCK_FAILED_ATTEMPT):
        sql = str(query)
        assert "obs.fence = a.fence" in sql
        assert "obs.state IN ('failed', 'cancelled')" in sql
        assert "obs.result_count = 0" in sql
        assert "a.external_task_id IS NOT NULL" in sql
        assert "a.submitted_at IS NOT NULL" in sql
    assert {"generation.failed", "generation.cancelled"} <= OUTBOX_EVENT_TYPES
    assert "actual_cost" not in str(queries.SETTLEMENT_FAIL_ATTEMPT)
