from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.sql.elements import TextClause

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from ....errors.support_admin import SupportReadUnavailable
from ....types.dtos.support_admin import GenerationQuery, SupportPageQuery, UserQuery
from ....types.protocols.support_admin import SupportRow
from .. import queries


def page_params(query: SupportPageQuery) -> dict[str, object]:
    return {
        "before_at": query.before_at,
        "before_id": query.before_id,
        "limit": query.limit + 1,
    }


class SupportRepository:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    async def _page(self, stmt: TextClause, params: dict[str, object]) -> list[SupportRow]:
        try:
            async with self._sessions.transaction() as session:
                await session.execute(queries.SUPPORT_READ_ONLY)
                await session.execute(queries.SUPPORT_READ_TIMEOUT)
                result = await session.execute(stmt, params)
                return [dict(row) for row in result.mappings().all()]
        except SQLAlchemyError:
            raise SupportReadUnavailable() from None

    async def providers(self, query: SupportPageQuery) -> list[SupportRow]:
        return await self._page(queries.SUPPORT_PROVIDERS, page_params(query))

    async def users(self, query: UserQuery) -> list[SupportRow]:
        return await self._page(
            queries.SUPPORT_USERS,
            {**page_params(query), "user_id": query.user_id, "email": query.email},
        )

    async def generations(self, query: GenerationQuery) -> list[SupportRow]:
        return await self._page(
            queries.SUPPORT_GENERATIONS,
            {
                **page_params(query), "generation_id": query.generation_id,
                "user_id": query.user_id, "status": query.status,
            },
        )

    async def wallet(
        self, user_id: UUID, query: SupportPageQuery
    ) -> tuple[SupportRow, list[SupportRow]] | None:
        try:
            async with self._sessions.transaction() as session:
                await session.execute(
                    queries.SUPPORT_SNAPSHOT
                )
                await session.execute(queries.SUPPORT_READ_TIMEOUT)
                result = await session.execute(queries.SUPPORT_WALLET, {"user_id": user_id})
                wallet = result.mappings().one_or_none()
                if wallet is None:
                    return None
                entries = await session.execute(
                    queries.SUPPORT_LEDGER, {**page_params(query), "wallet_id": wallet["id"]}
                )
                return dict(wallet), [dict(row) for row in entries.mappings().all()]
        except SQLAlchemyError:
            raise SupportReadUnavailable() from None
