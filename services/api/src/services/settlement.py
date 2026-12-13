from sqlalchemy.exc import SQLAlchemyError

from ..config.constants import SETTLEMENT_BATCH_SIZE
from ..errors.billing import BillingConflict, BillingUnavailable
from ..types.dataclasses.settlement import SettlementCandidate
from ..types.protocols.settlement import SettlementUnitOfWorkProtocol
from .billing import WalletService


class SettlementService:
    def __init__(self, *, uow: SettlementUnitOfWorkProtocol) -> None:
        self._uow = uow

    async def complete(self, *, candidate: SettlementCandidate) -> bool:
        try:
            async with self._uow.open() as (transaction, repository):
                wallet = WalletService(transaction=transaction)
                await wallet.lock_wallet(user_id=candidate.user_id)
                if not await repository.complete(candidate=candidate):
                    return False
                if await transaction.ledger.find(f"settle:{candidate.generation_id}") is not None:
                    raise BillingConflict()
                # Capture, ready assets, provider reservation release and event commit together.
                await wallet.capture(user_id=candidate.user_id, generation_id=candidate.generation_id)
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
            count += int(await self.complete(candidate=candidate))
        return count
