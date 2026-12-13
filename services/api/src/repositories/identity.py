from typing import Protocol
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.identity import UserAccount
from ..models import UserAccountModel


class UserRepositoryProtocol(Protocol):
    async def get(self, user_id: UUID, *, for_update: bool = False) -> UserAccount | None: ...
    async def get_by_email(self, email: str) -> UserAccount | None: ...


class UserRepository:
    def __init__(
        self,
        *,
        session: AsyncSession,
    ) -> None:
        self._session = session

    @staticmethod
    def _to_domain(row: UserAccountModel) -> UserAccount:
        return UserAccount(
            id=row.id,
            email=row.email,
            status=row.status,
            role=row.role,
            display_name=row.display_name,
        )

    async def get(
        self,
        user_id: UUID,
        *,
        for_update: bool = False,
    ) -> UserAccount | None:
        stmt = select(UserAccountModel).where(UserAccountModel.id == user_id)
        if for_update:
            stmt = stmt.with_for_update()
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return self._to_domain(row) if row is not None else None

    async def get_by_email(self, email: str) -> UserAccount | None:
        stmt = select(UserAccountModel).where(func.lower(UserAccountModel.email) == func.lower(email))
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return self._to_domain(row) if row is not None else None
