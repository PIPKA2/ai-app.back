from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from ....types.dataclasses.api_keys import APIKey
from ....types.enums.identity import UserScope
from .. import queries
from ..models.identity import UserAPIKeyModel


class APIKeyRepository:
    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session

    async def count_active(self, *, user_id: UUID, now: datetime) -> int:
        stmt = queries.count_active_keys(user_id=user_id, now=now)
        return int((await self._session.execute(stmt)).scalar_one())

    async def create(self, *, key: APIKey, digest: bytes) -> None:
        self._session.add(
            UserAPIKeyModel(
                id=key.id,
                user_id=key.user_id,
                prefix=key.prefix,
                key_hash=digest,
                scopes=sorted(key.scopes),
                created_at=key.created_at,
                expires_at=key.expires_at,
            )
        )

    async def find(self, *, digest: bytes, now: datetime) -> APIKey | None:
        stmt = queries.find_api_key(digest=digest, now=now)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return APIKey(
            id=row.id,
            user_id=row.user_id,
            prefix=row.prefix,
            scopes=frozenset(UserScope(scope) for scope in row.scopes),
            created_at=row.created_at,
            expires_at=row.expires_at,
            revoked_at=row.revoked_at,
        )

    async def revoke(self, *, user_id: UUID, key_id: UUID, now: datetime) -> bool:
        stmt = queries.revoke_api_key(user_id=user_id, key_id=key_id, now=now)
        return (await self._session.execute(stmt)).scalar_one_or_none() is not None
