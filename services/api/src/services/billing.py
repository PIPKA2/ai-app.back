from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from ..errors.identity import AuthUnavailable, ResourceNotFound
from ..types.dataclasses.billing import WalletSnapshot
from ..uow import UnitOfWorkFactory


class BillingService:
    def __init__(self, *, uow: UnitOfWorkFactory) -> None:
        self._uow = uow

    async def balance(self, *, user_id: UUID) -> WalletSnapshot:
        try:
            async with self._uow.open() as transaction:
                wallet = await transaction.wallets.get(user_id)
        except SQLAlchemyError as exc:
            raise AuthUnavailable() from exc
        if wallet is None:
            raise ResourceNotFound()
        return wallet
