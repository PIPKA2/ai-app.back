from dataclasses import dataclass, field
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.identity import UserAccount
from ..models import UserAccountModel
from ..models.identity import UserAuthEventModel


@dataclass(frozen=True, slots=True, kw_only=True)
class LoginIdentity:
    user: UserAccount
    password_hash: str | None = field(repr=False)


class UserRepositoryProtocol(Protocol):
    async def get(self, user_id: UUID, *, for_update: bool = False) -> UserAccount | None: ...
    async def get_by_email(self, email: str) -> UserAccount | None: ...
    async def credentials(self, email: str) -> LoginIdentity | None: ...
    async def create(self, *, user_id: UUID, email: str, password_hash: str) -> bool: ...
    async def audit(self, *, user_id: UUID, event_type: str, session_id: UUID | None = None) -> None: ...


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
            auth_version=row.auth_version,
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

    async def credentials(self, email: str) -> LoginIdentity | None:
        stmt = select(UserAccountModel).where(func.lower(UserAccountModel.email) == email)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return LoginIdentity(user=self._to_domain(row), password_hash=row.password_hash)

    async def create(self, *, user_id: UUID, email: str, password_hash: str) -> bool:
        stmt = (
            insert(UserAccountModel)
            .values(id=user_id, email=email, password_hash=password_hash, role="user", status="active")
            .on_conflict_do_nothing(index_elements=[func.lower(UserAccountModel.email)])
            .returning(UserAccountModel.id)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none() is not None

    async def audit(
        self, *, user_id: UUID, event_type: str, session_id: UUID | None = None,
    ) -> None:
        self._session.add(UserAuthEventModel(
            id=uuid4(), user_id=user_id, event_type=event_type, session_id=session_id,
        ))
