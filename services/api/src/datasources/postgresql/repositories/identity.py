from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from ....types.dataclasses.identity import LoginIdentity
from ....types.dataclasses.user import UserAccount
from .. import queries
from ..models import UserAccountModel
from ..models.identity import UserAuthEventModel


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
        stmt = queries.user_by_id(user_id, for_update=for_update)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return self._to_domain(row) if row is not None else None

    async def get_by_email(self, email: str) -> UserAccount | None:
        stmt = queries.user_by_email(email)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return self._to_domain(row) if row is not None else None

    async def credentials(self, email: str) -> LoginIdentity | None:
        stmt = queries.user_login(email)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return LoginIdentity(user=self._to_domain(row), password_hash=row.password_hash)

    async def create(self, *, user_id: UUID, email: str, password_hash: str) -> bool:
        stmt = queries.insert_user(user_id=user_id, email=email, password_hash=password_hash)
        return (await self._session.execute(stmt)).scalar_one_or_none() is not None

    async def audit(
        self,
        *,
        user_id: UUID,
        event_type: str,
        session_id: UUID | None = None,
    ) -> None:
        self._session.add(
            UserAuthEventModel(
                id=uuid4(),
                user_id=user_id,
                event_type=event_type,
                session_id=session_id,
            )
        )
