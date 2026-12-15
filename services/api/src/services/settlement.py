from sqlalchemy.exc import SQLAlchemyError

from ..config.constants import SETTLEMENT_BATCH_SIZE
from ..errors.billing import BillingConflict, BillingUnavailable
from ..types.dataclasses.settlement import SettlementCandidate
from ..types.enums.generation import GenerationStatus
from ..types.protocols.settlement import SettlementUnitOfWorkProtocol
from .billing import WalletService


class SettlementService:
    def __init__(self, *, uow: SettlementUnitOfWorkProtocol) -> None:
        self._uow = uow

    async def complete(self, *, candidate: SettlementCandidate) -> bool:
        return await self._settle(candidate=candidate, capture=True)

    async def release(self, *, candidate: SettlementCandidate) -> bool:
        return await self._settle(candidate=candidate, capture=False)

    async def _settle(self, *, candidate: SettlementCandidate, capture: bool) -> bool:
        try:
            async with self._uow.open() as (transaction, repository):
                wallet = WalletService(transaction=transaction)
                await wallet.lock_wallet(user_id=candidate.user_id)
                finalize = repository.complete if capture else repository.release
                if not await finalize(candidate=candidate):
                    return False
                if await transaction.ledger.find(f"settle:{candidate.generation_id}") is not None:
                    raise BillingConflict()
                settle_wallet = wallet.capture if capture else wallet.release
                await settle_wallet(
                    user_id=candidate.user_id, generation_id=candidate.generation_id
                )
                return True
        except SQLAlchemyError:
            raise BillingUnavailable() from None

    async def run_once(self) -> int:
        try:
            candidates = await self._uow.due(limit=SETTLEMENT_BATCH_SIZE)
        except SQLAlchemyError:
            raise BillingUnavailable() from None
        count = 0
        for candidate in candidates:
            # A financial inconsistency is fail-closed and surfaced to the operator.
            handler = {
                GenerationStatus.UPLOADING: self.complete,
                GenerationStatus.NEEDS_RECONCILIATION: self.release,
            }.get(candidate.status)
            if handler is None:
                raise BillingConflict()
            count += int(await handler(candidate=candidate))
        return count
