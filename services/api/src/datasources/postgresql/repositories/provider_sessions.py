from sqlalchemy.exc import SQLAlchemyError

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....errors.security import CredentialError
from ....types.dataclasses.provider_sessions import ProviderSessionScope
from ....types.enums.providers import ProviderAuthType
from .. import queries


class PostgreSQLSessionAuthorizer:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    async def resolve(self, *, scope: ProviderSessionScope) -> ProviderAuthType | None:
        try:
            async with self._sessions.session() as session:
                result = await session.execute(
                    queries.AUTHORIZE_PROVIDER_SESSION,
                    {
                        "provider_id": scope.provider_id,
                        "account_id": scope.account_id,
                        "credential_version": scope.credential_version,
                    },
                )
                value = result.scalar_one_or_none()
                return ProviderAuthType(value) if value is not None else None
        except (SQLAlchemyError, ValueError):
            raise CredentialError("Provider session unavailable") from None

    async def authorize(self, *, scope: ProviderSessionScope) -> bool:
        return await self.resolve(scope=scope) is not None
