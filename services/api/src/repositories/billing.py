from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.billing.wallet import WalletBalance
from ..models import WalletModel


@dataclass(frozen=True, slots=True, kw_only=True)
class WalletSnapshot:
    id: UUID
    user_id: UUID
    unit: str
    balance: WalletBalance
    version: int


class WalletRepositoryProtocol(Protocol):
    async def create(self, *, user_id: UUID, wallet_id: UUID) -> None: ...

    async def get(
        self, user_id: UUID, *, unit: str = "CREDIT", for_update: bool = False,
    ) -> WalletSnapshot | None: ...


class WalletRepository:
    def __init__(
        self,
        *,
        session: AsyncSession,
    ) -> None:
        self._session = session

    async def get(
        self,
        user_id: UUID,
        *,
        unit: str = "CREDIT",
        for_update: bool = False,
    ) -> WalletSnapshot | None:
        stmt = select(WalletModel).where(
            WalletModel.user_id == user_id,
            WalletModel.unit == unit,
        )
        if for_update:
            stmt = stmt.with_for_update()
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
