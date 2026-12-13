from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.providers import ProviderAccountModel


@dataclass(frozen=True, slots=True, kw_only=True)
class ProviderAccountSnapshot:
    id: UUID
    provider_id: UUID
    label: str
    status: str
    balance: Decimal | None
    reserved_balance: Decimal
    balance_unit: str | None
    max_concurrent_tasks: int
    active_tasks: int


class ProviderAccountRepositoryProtocol(Protocol):
    async def list_accounts(
        self, *, provider_id: UUID, after: UUID | None = None, limit: int = 50,
    ) -> tuple[ProviderAccountSnapshot, ...]: ...


class ProviderAccountRepository:
    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session

    async def list_accounts(
        self, *, provider_id: UUID, after: UUID | None = None, limit: int = 50,
    ) -> tuple[ProviderAccountSnapshot, ...]:
        if not 1 <= limit <= 100:
            raise ValueError("Invalid page size")
        stmt = select(ProviderAccountModel).where(ProviderAccountModel.provider_id == provider_id)
        if after is not None:
            stmt = stmt.where(ProviderAccountModel.id > after)
        stmt = stmt.order_by(ProviderAccountModel.id).limit(limit)
        rows = (await self._session.scalars(stmt)).all()
        return tuple(ProviderAccountSnapshot(
            id=row.id, provider_id=row.provider_id, label=row.label, status=row.status,
            balance=row.balance, reserved_balance=row.reserved_balance, balance_unit=row.balance_unit,
            max_concurrent_tasks=row.max_concurrent_tasks, active_tasks=row.active_tasks,
        ) for row in rows)
