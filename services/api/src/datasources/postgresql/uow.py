from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from libs.datasources.postgresql.session import PostgreSQLSessionFactory

from . import queries
from .repositories.settlement import PostgreSQLSettlement
from ...types.dataclasses.settlement import SettlementCandidate
from ...types.enums.generation import GenerationStatus
from ...types.protocols.settlement import SettlementRepositoryProtocol

from .repositories import (
    UserRepository,
    WalletRepository,
)
from .repositories.billing import (
    GenerationChargeRepository, HoldRepository, LedgerRepository,
)
from .repositories.generation import GenerationRepository
from .repositories.api_keys import APIKeyRepository
from .repositories.providers import ProviderAccountRepository
from .repositories.subscriptions import SubscriptionRepository
from ...types.dataclasses.uow import UnitOfWork


class UnitOfWorkFactory:
    def __init__(
        self,
        *,
        sessions: PostgreSQLSessionFactory,
    ) -> None:
        self._sessions = sessions

    @asynccontextmanager
    async def open(self) -> AsyncIterator[UnitOfWork]:
        async with self._sessions.transaction() as session:
            yield self.bind(session)

    @staticmethod
    def bind(session: AsyncSession) -> UnitOfWork:
        return UnitOfWork(
            api_keys=APIKeyRepository(session=session),
            users=UserRepository(session=session),
            wallets=WalletRepository(session=session),
            ledger=LedgerRepository(session=session),
            holds=HoldRepository(session=session),
            generation_charges=GenerationChargeRepository(session=session),
            generations=GenerationRepository(session=session),
            subscriptions=SubscriptionRepository(session=session),
            provider_accounts=ProviderAccountRepository(session=session),
        )


class SettlementUnitOfWorkFactory:
    def __init__(self, *, sessions: PostgreSQLSessionFactory) -> None:
        self._sessions = sessions

    async def due(self, *, limit: int) -> tuple[SettlementCandidate, ...]:
        async with self._sessions.session() as session:
            rows = (await session.execute(queries.SETTLEMENT_DUE, {'limit': limit})).mappings().all()
            return tuple(SettlementCandidate(generation_id=row['generation_id'], user_id=row['user_id'],
                                             status=GenerationStatus(row['status'])) for row in rows)

    @asynccontextmanager
    async def open(self) -> AsyncIterator[tuple[UnitOfWork, SettlementRepositoryProtocol]]:
        async with self._sessions.transaction() as session:
            yield UnitOfWorkFactory.bind(session), PostgreSQLSettlement(session=session)
