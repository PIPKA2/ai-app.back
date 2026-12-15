from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from ....types.dataclasses.providers import ProviderAccountSnapshot
from .. import queries


class ProviderAccountRepository:
    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session

    async def list_accounts(
        self,
        *,
        provider_id: UUID,
        after: UUID | None = None,
        limit: int = 50,
    ) -> tuple[ProviderAccountSnapshot, ...]:
        if not 1 <= limit <= 100:
            raise ValueError("Invalid page size")
        stmt = queries.provider_accounts(provider_id=provider_id, after=after, limit=limit)
        rows = (await self._session.scalars(stmt)).all()
        return tuple(
            ProviderAccountSnapshot(
                id=row.id,
                provider_id=row.provider_id,
                label=row.label,
                status=row.status,
                balance=row.balance,
                reserved_balance=row.reserved_balance,
                balance_unit=row.balance_unit,
                max_concurrent_tasks=row.max_concurrent_tasks,
                active_tasks=row.active_tasks,
            )
            for row in rows
        )
